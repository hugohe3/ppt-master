#!/usr/bin/env python3
"""
PPT Master - Cross-Format Project Adaptation

Read-only inventory, isolated atomic child-project derivation, page-level
source-use recording, and adaptation lifecycle status updates. See
workflows/profiles/adapt-format.md and scripts/docs/project.md.

Usage:
    python3 scripts/project_manager.py adapt <parent_project> --to <format> --dry-run --json
    python3 scripts/project_manager.py adapt <parent_project> --to <format> --expect <digest> [options] --json
    python3 scripts/project_manager.py adapt-uses <child_project> --uses <json_path_or_-> --json

Examples:
    python3 scripts/project_manager.py adapt projects/demo_ppt169_20261231 --to xiaohongshu --dry-run --json
    python3 scripts/project_manager.py adapt projects/demo_ppt169_20261231 --to wechat --name demo_wechat --all-sources --asset images/hero.jpg --expect <digest> --json
    python3 scripts/project_manager.py adapt-uses projects/demo_wechat_wechat_20261231 --uses uses.json --json

Dependencies:
    Standard library; Pillow/analyze_images are loaded lazily only when reading image dimensions.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from collections import Counter
from contextlib import contextmanager, redirect_stdout
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree as ET

from delivery_artifacts import utc_timestamp, write_atomic_json
from project_utils import (
    CANVAS_FORMATS,
    _DESIGN_SPEC_NAMES,
    adaptation_canvas,
    normalize_canvas_format,
    parse_project_name,
)
from slide_roster import discover_slide_svgs
from svg_quality.image_references import (
    expanded_svg_tree,
    has_non_visual_ancestor,
    has_zero_opacity,
    is_hidden_element,
    read_image_sources_manifest,
    visible_image_references,
)
from svg_to_pptx.canvas_contract import CanvasContractError, parse_project_svg_root
from svg_to_pptx.drawingml.text_properties import iter_visible_text_styles
from svg_to_pptx.drawingml.theme_fonts import load_theme_font_spec_from_pages
from svg_to_pptx.drawingml.utils import (
    accumulated_transform_matrix,
    parse_inline_style,
    transform_point,
)
from svg_write_guard import directory_write_lock
from workflow_log import append_note
from workflow_transcript import DISABLE_TRANSCRIPT_ENV, PROJECT_PATH_ENV

from .commands import next_commands_hint
from .paths import SOURCE_TO_MD_DIR

if str(SOURCE_TO_MD_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_TO_MD_DIR))

from _dispatcher import (  # noqa: E402
    DOC_SUFFIXES,
    EXCEL_SUFFIXES,
    MARKDOWN_SUFFIXES,
    PDF_SUFFIXES,
    PRESENTATION_SUFFIXES,
    TEXT_SUFFIXES,
)

if TYPE_CHECKING:
    from .cli import ProjectManager


ADAPTATION_SCHEMA = "ppt-master.adaptation.v1"
INVENTORY_SCHEMA = "ppt-master.adaptation-inventory.v1"

_IMAGE_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".tif",
    ".emf", ".wmf", ".svg",
})
_BITMAP_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".tif",
})
_CONSUMABLE_TEXT_SUFFIXES = frozenset({
    *MARKDOWN_SUFFIXES, *TEXT_SUFFIXES, ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml",
})
_CONVERTIBLE_DOC_SUFFIXES = frozenset(
    DOC_SUFFIXES | EXCEL_SUFFIXES | PDF_SUFFIXES | PRESENTATION_SUFFIXES
)
_RESERVED_IMAGE_METADATA_FILES = frozenset({
    "image_sources.json",
    "image_manifest.json",
    "image_queries.json",
    "image_prompts.json",
})
_DYNAMIC_FORMATS = frozenset({"ppt169", "ppt43", "ppt1610", "cinema219", "ultrawide"})
_DEFAULT_PURPOSE_BY_FORMAT = {
    "ppt169": "slides",
    "ppt43": "slides",
    "ppt1610": "slides",
    "ig_portrait": "carousel",
    "xiaohongshu": "carousel",
    "moments": "square_post",
    "story": "vertical_story",
    "pinterest": "pin",
    "wechat": "cover",
    "og_card": "link_card",
    "fb_cover": "cover",
    "banner": "banner",
    "youtube_banner": "channel_art",
    "social_header": "header",
    "linkedin_banner": "banner",
    "a4": "handout",
    "a4_landscape": "handout",
    "letter": "handout",
    "letter_landscape": "handout",
    "invitation": "invitation",
    "business_card": "business_card",
    "ecommerce_detail": "detail_strip",
    "cinema219": "led_display",
    "ultrawide": "led_display",
    "rollup": "standee",
}
_DOCUMENTARY_NAME_RE = re.compile(
    r"^(?:photo|real|doc|documentary|camera|specimen|现场|实拍|照片)[-_0-9]",
    re.IGNORECASE,
)
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_TITLE_ID_RE = re.compile(
    r"(?:^|[-_])(?:(?:slide|page)?title|headline|heading|h1)(?:[-_0-9]|$)",
    re.IGNORECASE,
)
_SPEAKER_NOTES_HEADING_RE = re.compile(r"(?m)^#{2,6}\s+Speaker Notes\b", re.IGNORECASE)
_HIDDEN_SLIDE_MARKER_RE = re.compile(
    r"(?im)^(?:##\s+Slide\s+\d+.*\bhidden\b|\*\*Hidden\*\*:\s*true|<!--\s*hidden\s*-->)"
)
_PAGE_KEY_RE = re.compile(r"^P([0-9]{2,})$")
_LINE_LOCATOR_RE = re.compile(r"^L([1-9][0-9]*)(?:-L?([1-9][0-9]*))?$")
_TRANSIENT_FILENAMES = frozenset({
    ".import-sources.lock",
    ".image-sources.lock",
    ".adapt-publish.lock",
    ".DS_Store",
    "Thumbs.db",
})
_PROJECT_MARKERS = ("svg_output", "sources", "images", "notes", *_DESIGN_SPEC_NAMES)
_MAX_SLIDE_SUMMARIES = 30
_MAX_PALETTE_OBSERVATIONS = 6
_MAX_BG_OBSERVATIONS = 3
_MAX_FONT_OBSERVATIONS = 4

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_bytes_nofollow(path: Path) -> bytes:
    """Read a regular file once without following a final symlink component."""
    flags = os.O_RDONLY | _O_NOFOLLOW | _O_BINARY
    fd = os.open(path, flags)
    try:
        chunks: list[bytes] = []
        while chunk := os.read(fd, 65536):
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(_read_bytes_nofollow(path))


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _paths_overlap(first: Path, second: Path) -> bool:
    """Return whether two paths are equal or either nests inside the other."""
    return _is_within(first, second) or _is_within(second, first)


def _has_symlink_component(root: Path, target: Path) -> bool:
    """Return whether target or any path segment inside root is a symlink."""
    rel = target.relative_to(root)
    current = root
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _is_transient_file(path: Path) -> bool:
    name = path.name
    return name in _TRANSIENT_FILENAMES or name.endswith(".tmp") or name.startswith(".")


def _is_eligible_regular_file(root: Path, path: Path) -> bool:
    """Unified file-eligibility predicate across digest, scans, and copies."""
    if path.is_symlink() or not path.is_file():
        return False
    if _is_transient_file(path):
        return False
    try:
        if _has_symlink_component(root, path):
            return False
    except ValueError:
        return False
    return _is_within(path, root)


@contextmanager
def _isolated_transcript_env():
    """Suppress automatic workflow transcript in child converter subprocesses."""
    old_disable = os.environ.get(DISABLE_TRANSCRIPT_ENV)
    old_project = os.environ.get(PROJECT_PATH_ENV)
    os.environ[DISABLE_TRANSCRIPT_ENV] = "1"
    os.environ.pop(PROJECT_PATH_ENV, None)
    try:
        yield
    finally:
        if old_disable is None:
            os.environ.pop(DISABLE_TRANSCRIPT_ENV, None)
        else:
            os.environ[DISABLE_TRANSCRIPT_ENV] = old_disable
        if old_project is None:
            os.environ.pop(PROJECT_PATH_ENV, None)
        else:
            os.environ[PROJECT_PATH_ENV] = old_project


def _normalize_hex(raw: str) -> str | None:
    value = raw.strip()
    if not _HEX_COLOR_RE.fullmatch(value):
        return None
    if len(value) == 4:
        return "#" + "".join(ch * 2 for ch in value[1:]).upper()
    return value.upper()


def _resolve_target_format(raw_format: str) -> tuple[str, dict[str, str]]:
    normalized = normalize_canvas_format(raw_format)
    if normalized not in CANVAS_FORMATS:
        available = ", ".join(sorted(CANVAS_FORMATS.keys()))
        raise ValueError(
            f"Unsupported target canvas format: {raw_format!r} "
            f"(available: {available}; common aliases: xhs -> xiaohongshu, wechat_cover -> wechat)"
        )
    return normalized, CANVAS_FORMATS[normalized]


def _validate_parent_project(parent_arg: Path) -> Path:
    if not parent_arg.exists() and not parent_arg.is_symlink():
        raise FileNotFoundError(f"Parent project not found: {parent_arg}")
    if parent_arg.is_symlink():
        raise ValueError(f"Parent project path must not be a symlink: {parent_arg}")
    if not parent_arg.is_dir():
        raise ValueError(
            f"Parent must be an existing PPT Master project directory, got file: {parent_arg}. "
            "For standalone external PPTX/PDF files, use standard Generate intake "
            "(project_manager.py init + import-sources or inspect-reference)."
        )
    parent = parent_arg.resolve()
    if not any(
        (parent / marker).exists() and not (parent / marker).is_symlink()
        for marker in _PROJECT_MARKERS
    ):
        raise ValueError(
            f"Directory does not look like a PPT Master project (missing unlinked svg_output/, "
            f"sources/, images/, notes/, or design_spec.md): {parent}"
        )
    return parent


def _iter_digest_files(parent: Path) -> list[Path]:
    """Collect adapt-relevant eligible parent files in deterministic POSIX order."""
    collected: list[Path] = []
    for dirname in ("sources", "images", "icons", "svg_output", "notes"):
        directory = parent / dirname
        if not directory.is_dir() or directory.is_symlink():
            continue
        for item in sorted(directory.rglob("*"), key=lambda p: p.relative_to(parent).as_posix()):
            if _is_eligible_regular_file(parent, item):
                collected.append(item)
    for filename in (*_DESIGN_SPEC_NAMES, "spec_lock.md", "README.md"):
        candidate = parent / filename
        if _is_eligible_regular_file(parent, candidate):
            collected.append(candidate)
    confirm_result = parent / "confirm_ui" / "result.json"
    if _is_eligible_regular_file(parent, confirm_result):
        collected.append(confirm_result)
    collected.sort(key=lambda p: p.relative_to(parent).as_posix())
    return collected


def _compute_input_digest(
    parent: Path,
    *,
    capture_rels: frozenset[str] = frozenset(),
) -> tuple[str, dict[str, str], dict[str, bytes]]:
    """Compute SHA-256 input digest, per-file hashes, and optional exact snapshot bytes."""
    hasher = hashlib.sha256()
    file_hashes: dict[str, str] = {}
    captured: dict[str, bytes] = {}
    for path in _iter_digest_files(parent):
        rel = path.relative_to(parent).as_posix()
        raw = _read_bytes_nofollow(path)
        digest = _sha256_bytes(raw)
        file_hashes[rel] = digest
        if rel in capture_rels:
            captured[rel] = raw
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(digest.encode("ascii"))
        hasher.update(b"\n")
    return hasher.hexdigest(), file_hashes, captured


def _parse_image_sources_bytes(
    raw: bytes,
    label: str,
) -> tuple[dict[str, dict[str, Any]], str | None]:
    """Validate and index image_sources.json from exact snapshot bytes (H1)."""
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {}, f"cannot read {label}: {exc}"
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return {}, f"{label} must contain an object with an items array"
    by_name: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(payload["items"]):
        if not isinstance(item, dict):
            return {}, f"{label} items[{idx}] must be an object"
        filename = item.get("filename")
        if (
            not isinstance(filename, str)
            or not filename.strip()
            or filename in {".", ".."}
            or "/" in filename
            or "\\" in filename
            or ":" in filename
            or Path(filename).is_absolute()
        ):
            return {}, f"{label} items[{idx}].filename must be a non-empty bare filename"
        key = filename.casefold()
        if key in by_name:
            return {}, f"{label} contains duplicate filename {filename!r}"
        by_name[key] = item
    return by_name, None


def _parse_image_manifest_bytes(raw: bytes | None) -> dict[str, dict[str, Any]]:
    if raw is None:
        return {}
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, list):
        return {}
    by_name: dict[str, dict[str, Any]] = {}
    for item in payload:
        if isinstance(item, dict) and isinstance(item.get("filename"), str):
            by_name[item["filename"].casefold()] = item
    return by_name


def _load_parent_metadata_from_snapshot(
    parent: Path,
    captured: dict[str, bytes],
) -> tuple[dict[str, dict[str, Any]], str | None, dict[str, dict[str, Any]]]:
    """Parse parent image provenance and manifest strictly from verified snapshot bytes."""
    prov_path = parent / "images" / "image_sources.json"
    if (parent / "images").is_symlink() or prov_path.is_symlink():
        return {}, "images/image_sources.json must be a regular file in an unlinked images directory", {}
    if "images/image_sources.json" in captured:
        by_name, err = _parse_image_sources_bytes(
            captured["images/image_sources.json"], "images/image_sources.json"
        )
    elif prov_path.exists():
        return {}, "images/image_sources.json is not an eligible regular file", {}
    else:
        by_name, err = {}, None
    manifest_by_name = _parse_image_manifest_bytes(captured.get("images/image_manifest.json"))
    return by_name, err, manifest_by_name


def _is_ai_provider(meta: dict[str, Any] | None) -> bool:
    if not meta:
        return False
    if meta.get("lineage_ai_origin") is True:
        return True
    for key in ("provider", "source_sheet_provider", "derived_from_provider"):
        provider = str(meta.get(key) or "").strip().casefold()
        if provider.startswith("ai:") or provider in {"ai", "gemini", "openai", "imagen", "dalle", "midjourney"}:
            return True
    generated_by = str(meta.get("generated_by") or "").strip().casefold()
    return generated_by == "image_gen.py"


def _has_transitive_ai_origin(
    meta: dict[str, Any] | None,
    provenance_by_name: dict[str, dict[str, Any]] | None = None,
) -> bool:
    if _is_ai_provider(meta):
        return True
    if not meta or not provenance_by_name:
        return False
    visited: set[str] = set()
    queue: list[dict[str, Any]] = [meta]
    while queue:
        current = queue.pop(0)
        if _is_ai_provider(current):
            return True
        for ref_key in ("derived_from", "source_sheet", "parent_source_sheet"):
            ref_name = _bare_lineage_filename(current.get(ref_key))
            if not ref_name:
                continue
            key = ref_name.casefold()
            if key in visited:
                continue
            visited.add(key)
            upstream = provenance_by_name.get(key)
            if isinstance(upstream, dict):
                queue.append(upstream)
    return False


def _has_origin_conflict(
    filename: str,
    meta: dict[str, Any] | None,
    provenance_by_name: dict[str, dict[str, Any]] | None = None,
) -> bool:
    return bool(_DOCUMENTARY_NAME_RE.match(filename) and _has_transitive_ai_origin(meta, provenance_by_name))


def _bare_lineage_filename(value: Any) -> str | None:
    """Return a clean bare filename if value is a safe local image reference."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip().replace("\\", "/")
    if not cleaned:
        return None
    if cleaned.startswith("images/"):
        cleaned = cleaned[len("images/"):]
    if (
        cleaned in {".", ".."}
        or "/" in cleaned
        or ":" in cleaned
        or Path(cleaned).is_absolute()
    ):
        return None
    return cleaned


def _sanitize_untrusted_ref(value: str) -> str:
    """Never echo host absolute paths from malformed upstream provenance into child files (M3)."""
    cleaned = value.strip().replace("\\", "/")
    bare = _bare_lineage_filename(cleaned)
    if bare:
        return bare
    return "<invalid_external_ref>"


def _detect_pptx_hidden_slides(pptx_path: Path) -> list[int]:
    """Detect 1-based hidden slide numbers (<p:sld show='0'>) directly from OOXML (M2)."""
    hidden: list[int] = []
    try:
        with zipfile.ZipFile(pptx_path, "r") as zf:
            names = set(zf.namelist())
            if "ppt/presentation.xml" not in names or "ppt/_rels/presentation.xml.rels" not in names:
                return []
            rels_root = ET.fromstring(zf.read("ppt/_rels/presentation.xml.rels"))
            rid_to_target: dict[str, str] = {}
            for rel in rels_root:
                rid = rel.attrib.get("Id")
                target = rel.attrib.get("Target")
                if rid and target:
                    norm = target.lstrip("/")
                    if not norm.startswith("ppt/"):
                        norm = f"ppt/{norm}"
                    rid_to_target[rid] = norm
            pres_root = ET.fromstring(zf.read("ppt/presentation.xml"))
            r_id_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            slide_ids = pres_root.findall(
                ".//{http://schemas.openxmlformats.org/presentationml/2006/main}sldId"
            )
            for idx, sld_id in enumerate(slide_ids, 1):
                rid = sld_id.attrib.get(r_id_attr)
                target = rid_to_target.get(rid or "")
                if not target or target not in names:
                    continue
                sld_root = ET.fromstring(zf.read(target))
                if str(sld_root.attrib.get("show", "1")).strip().lower() in {"0", "false"}:
                    hidden.append(idx)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError):
        return []
    return hidden


def _probe_single_image_dimensions(
    path: Path,
    manifest_meta: dict[str, Any] | None = None,
) -> tuple[int | float | None, int | float | None, float | None]:
    """Measure one validated non-symlink image using O_NOFOLLOW + lazy Pillow import."""
    suffix = path.suffix.lower()
    try:
        raw = _read_bytes_nofollow(path)
    except OSError:
        return None, None, None

    if suffix in _BITMAP_SUFFIXES:
        try:
            import io
            from PIL import Image, ImageOps

            with Image.open(io.BytesIO(raw)) as img:
                oriented = ImageOps.exif_transpose(img)
                try:
                    w, h = oriented.size
                finally:
                    if oriented is not img:
                        oriented.close()
            if w > 0 and h > 0:
                return w, h, round(w / h, 3)
        except (ImportError, OSError, ValueError, SyntaxError):
            return None, None, None
    elif suffix in {".svg", ".emf", ".wmf"}:
        try:
            from svg_to_pptx.drawingml.elements import _read_image_size

            w, h = _read_image_size(raw)
            if w and h:
                return w, h, round(float(w) / float(h), 3)
        except (ImportError, OSError, ValueError):
            pass
        if isinstance(manifest_meta, dict):
            ratio = manifest_meta.get("display_ratio")
            if isinstance(ratio, (int, float)) and ratio > 0:
                width_in = manifest_meta.get("display_width_in")
                height_in = manifest_meta.get("display_height_in")
                if isinstance(width_in, (int, float)) and isinstance(height_in, (int, float)):
                    return int(round(width_in * 96)), int(round(height_in * 96)), round(float(ratio), 3)
                return 960, max(1, int(round(960 / float(ratio)))), round(float(ratio), 3)
    return None, None, None


def _detect_parent_format(parent: Path, observed_viewbox: str | None) -> str:
    """Detect parent canvas format using only validated non-symlink artifacts."""
    readme = parent / "README.md"
    if _is_eligible_regular_file(parent, readme):
        try:
            text = _read_bytes_nofollow(readme).decode("utf-8-sig")
            for line in text.splitlines():
                match = re.match(r"^\s*-\s*Canvas format\s*:\s*(.+?)\s*$", line)
                if match:
                    fmt = normalize_canvas_format(match.group(1))
                    if fmt in CANVAS_FORMATS:
                        return fmt
        except (OSError, UnicodeError):
            pass
    if observed_viewbox:
        for fmt_id, info in CANVAS_FORMATS.items():
            if info["viewbox"] == observed_viewbox:
                return fmt_id
    parsed = parse_project_name(parent.name)
    return str(parsed.get("format", "unknown"))


def _scan_parent_sources(parent: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """List selectable parent sources/ entries, group companions, and flag notes/hidden slides."""
    sources_dir = parent / "sources"
    if not sources_dir.is_dir() or sources_dir.is_symlink():
        return [], []

    markdown_stems: dict[Path, set[str]] = {}
    all_files: list[Path] = []
    for item in sorted(sources_dir.rglob("*"), key=lambda p: p.relative_to(parent).as_posix()):
        if not _is_eligible_regular_file(parent, item):
            continue
        all_files.append(item)
        if item.suffix.lower() in {".md", ".markdown"}:
            markdown_stems.setdefault(item.parent, set()).add(item.stem)

    companion_dirs: set[Path] = set()
    companion_files: set[Path] = set()
    for folder, stems in markdown_stems.items():
        for stem in stems:
            asset_dir = folder / f"{stem}_files"
            if asset_dir.is_dir() and not asset_dir.is_symlink() and not _has_symlink_component(parent, asset_dir):
                companion_dirs.add(asset_dir)
            for suffix in (".conversion_profile.json", ".facts.json"):
                sidecar = folder / f"{stem}{suffix}"
                if _is_eligible_regular_file(parent, sidecar):
                    companion_files.add(sidecar)

    entries: list[dict[str, Any]] = []
    source_gaps: list[dict[str, Any]] = []
    for item in all_files:
        if item in companion_files:
            continue
        if any(item.is_relative_to(comp_dir) for comp_dir in companion_dirs):
            continue
        rel = item.relative_to(parent).as_posix()
        companions: list[str] = []
        flags: list[str] = []
        if item.suffix.lower() in {".md", ".markdown"}:
            asset_dir = item.with_name(f"{item.stem}_files")
            if asset_dir.is_dir() and not asset_dir.is_symlink() and not _has_symlink_component(parent, asset_dir):
                companions.append(asset_dir.relative_to(parent).as_posix() + "/")
            for suffix in (".conversion_profile.json", ".facts.json"):
                sidecar = item.with_name(f"{item.stem}{suffix}")
                if _is_eligible_regular_file(parent, sidecar):
                    companions.append(sidecar.relative_to(parent).as_posix())
            try:
                md_text = _read_bytes_nofollow(item).decode("utf-8", errors="replace")
            except OSError:
                md_text = ""
            if _SPEAKER_NOTES_HEADING_RE.search(md_text):
                flags.append("contains_speaker_notes")
                source_gaps.append({
                    "code": "source_contains_speaker_notes",
                    "item": rel,
                    "disposition": "exclude_unauthorized_notes",
                    "message": (
                        f"{rel} contains '### Speaker Notes' sections; do not promote private "
                        "speaker notes into visible public copy unless explicitly authorized."
                    ),
                })
            sibling_pptx = item.with_suffix(".pptx")
            hidden_slides = (
                _detect_pptx_hidden_slides(sibling_pptx)
                if _is_eligible_regular_file(parent, sibling_pptx)
                else []
            )
            if hidden_slides or _HIDDEN_SLIDE_MARKER_RE.search(md_text):
                flags.append("contains_hidden_slides")
                detail = f" (slides {hidden_slides})" if hidden_slides else ""
                source_gaps.append({
                    "code": "source_contains_hidden_slides",
                    "item": rel,
                    "hidden_slides": hidden_slides,
                    "disposition": "exclude_hidden_slides",
                    "message": (
                        f"{rel} originates from a deck with hidden slides{detail}; exclude "
                        "hidden slides from public adaptation unless explicitly authorized."
                    ),
                })
        elif item.suffix.lower() == ".pptx":
            hidden_slides = _detect_pptx_hidden_slides(item)
            if hidden_slides:
                flags.append("contains_hidden_slides")
                source_gaps.append({
                    "code": "source_contains_hidden_slides",
                    "item": rel,
                    "hidden_slides": hidden_slides,
                    "disposition": "exclude_hidden_slides",
                    "message": f"{rel} contains hidden slides {hidden_slides}.",
                })

        entries.append({
            "id": item.stem,
            "rel_path": rel,
            "kind": item.suffix.lower().lstrip(".") or "file",
            "bytes": item.stat().st_size,
            "sha256": _sha256_file(item),
            "companions": companions,
            "flags": flags,
        })
    return entries, source_gaps


def _observe_svgs(parent: Path) -> dict[str, Any]:
    """Extract reference-only visual observations, parsing each SVG strictly once via O_NOFOLLOW (H2)."""
    svg_dir = parent / "svg_output"
    result: dict[str, Any] = {
        "page_count": 0,
        "viewbox": None,
        "languages": [],
        "slides": [],
        "slides_truncated": False,
        "image_usage": {},
        "icons_used": [],
        "structured_detected": False,
        "observations": [],
        "parse_errors": [],
    }
    if not svg_dir.is_dir() or svg_dir.is_symlink():
        return result

    valid_svgs = [
        path for path in discover_slide_svgs(svg_dir)
        if _is_eligible_regular_file(parent, path)
    ]
    if not valid_svgs:
        return result

    bg_counts: Counter[str] = Counter()
    bg_first_page: dict[str, str] = {}
    paint_counts: Counter[str] = Counter()
    paint_first_page: dict[str, str] = {}
    font_counts: Counter[str] = Counter()
    font_first_page: dict[str, str] = {}
    languages: set[str] = set()
    icons_used: set[str] = set()
    image_usage: dict[str, list[str]] = {}
    slides: list[dict[str, str]] = []
    parsed_roots: list[ET.Element] = []

    for index, svg_path in enumerate(valid_svgs, 1):
        page_key = f"P{index:02d}"
        try:
            raw_svg = _read_bytes_nofollow(svg_path)
            original = ET.fromstring(raw_svg)
            canvas = parse_project_svg_root(original, context=svg_path.name)
        except (ET.ParseError, CanvasContractError, OSError) as exc:
            result["parse_errors"].append(f"{svg_path.name}: {exc}")
            continue

        parsed_roots.append(original)
        if result["viewbox"] is None:
            result["viewbox"] = canvas.canonical
        lang = original.get("lang") or original.get("{http://www.w3.org/XML/1998/namespace}lang")
        if lang:
            languages.add(lang)

        root, parents = expanded_svg_tree(original)

        placeholders: list[str] = []
        semantic_titles: list[str] = []
        top_texts: list[tuple[float, str]] = []
        frames: dict[ET.Element, dict[ET.Element, None]] = {}
        for frame, node, style in iter_visible_text_styles(root):
            if is_hidden_element(node, parents):
                continue
            frames.setdefault(frame, {})[node] = None
            family = (style.get("font-family") or "").strip()
            if family:
                font_counts[family] += 1
                font_first_page.setdefault(family, page_key)

        for frame, owners in frames.items():
            fragments = [text for node in owners for text in (node.text,) if text]
            text = " ".join("".join(fragments).split())
            if not text:
                continue
            first = next(iter(owners))
            lineage = [first]
            while id(lineage[-1]) in parents:
                lineage.append(parents[id(lineage[-1])])
            if any(node.get("data-pptx-placeholder") == "title" for node in lineage):
                placeholders.append(text)
            if any(node.get("data-pptx-placeholder") for node in lineage):
                result["structured_detected"] = True
            if not any(ch.isalpha() for ch in text):
                continue
            if any(_TITLE_ID_RE.search(node.get("id", "")) for node in lineage):
                semantic_titles.append(text)
            if len(text) <= 100:
                try:
                    raw_x = first.get("x", frame.get("x", "0")).removesuffix("px")
                    raw_y = first.get("y", frame.get("y", "0")).removesuffix("px")
                    _, y = transform_point(
                        accumulated_transform_matrix(first, parents),
                        float(raw_x),
                        float(raw_y),
                    )
                except ValueError:
                    continue
                if 0 <= y <= float(canvas.height) / 3:
                    top_texts.append((y, text))

        title = (
            " ".join(placeholders)
            or next(iter(semantic_titles), "")
            or (min(top_texts, key=lambda item: item[0])[1] if top_texts else "")
            or svg_path.stem
        )
        if len(slides) < _MAX_SLIDE_SUMMARIES:
            slides.append({
                "page": page_key,
                "svg": svg_path.name,
                "role": root.get("data-pptx-page-role", "") or "",
                "title": title[:120],
            })
        else:
            result["slides_truncated"] = True

        canvas_w = float(canvas.width)
        canvas_h = float(canvas.height)
        for node in root.iter():
            if (
                has_non_visual_ancestor(node, root, parents)
                or is_hidden_element(node, parents)
                or has_zero_opacity(node, parents)
            ):
                continue
            tag = node.tag.rsplit("}", 1)[-1]
            if node.get("data-pptx-placeholder"):
                result["structured_detected"] = True
            if tag == "use" and node.get("data-icon"):
                icons_used.add(node.get("data-icon", ""))

            style = parse_inline_style(node.get("style"))
            fill_hex = _normalize_hex(style.get("fill", node.get("fill", "")))
            stroke_hex = _normalize_hex(style.get("stroke", node.get("stroke", "")))

            is_full_bg = False
            if tag == "rect" and fill_hex:
                try:
                    rw = float(node.get("width", "0").removesuffix("px"))
                    rh = float(node.get("height", "0").removesuffix("px"))
                except ValueError:
                    rw = rh = 0.0
                if rw >= canvas_w * 0.95 and rh >= canvas_h * 0.95:
                    is_full_bg = True
                    bg_counts[fill_hex] += 1
                    bg_first_page.setdefault(fill_hex, page_key)

            if fill_hex and not is_full_bg:
                paint_counts[fill_hex] += 1
                paint_first_page.setdefault(fill_hex, page_key)
            if stroke_hex:
                paint_counts[stroke_hex] += 1
                paint_first_page.setdefault(stroke_hex, page_key)

        for ref in visible_image_references(original, svg_path, project_root=parent):
            if ref.inline or not ref.filename:
                continue
            pages_list = image_usage.setdefault(ref.filename.casefold(), [])
            if page_key not in pages_list:
                pages_list.append(page_key)

    result["page_count"] = len(parsed_roots)
    observations: list[dict[str, str]] = []
    for hex_color, _count in bg_counts.most_common(_MAX_BG_OBSERVATIONS):
        observations.append({
            "role": "canvas_background",
            "value": hex_color,
            "evidence": f"parent/{bg_first_page[hex_color]}",
            "strength": "reference",
        })
    for hex_color, _count in paint_counts.most_common(_MAX_PALETTE_OBSERVATIONS):
        if hex_color in bg_first_page:
            continue
        observations.append({
            "role": "palette_color",
            "value": hex_color,
            "evidence": f"parent/{paint_first_page[hex_color]}",
            "strength": "reference",
        })

    # Pass already-parsed roots from O_NOFOLLOW single-read (zero TOCTOU re-open) (H2)
    theme_fonts = load_theme_font_spec_from_pages(parent, svg_roots=parsed_roots)
    if theme_fonts is not None:
        if theme_fonts.major_family:
            observations.append({
                "role": "font_major",
                "value": theme_fonts.major_family,
                "evidence": "parent/svg_output",
                "strength": "reference",
            })
        if theme_fonts.minor_family:
            observations.append({
                "role": "font_minor",
                "value": theme_fonts.minor_family,
                "evidence": "parent/svg_output",
                "strength": "reference",
            })
    for family, _count in font_counts.most_common(_MAX_FONT_OBSERVATIONS):
        observations.append({
            "role": "font_stack",
            "value": family,
            "evidence": f"parent/{font_first_page[family]}",
            "strength": "reference",
        })

    result["languages"] = sorted(languages)
    result["slides"] = slides
    result["image_usage"] = image_usage
    result["icons_used"] = sorted(icons_used)
    result["observations"] = observations
    return result


def _scan_parent_assets(
    parent: Path,
    provenance_by_name: dict[str, dict[str, Any]],
    manifest_by_name: dict[str, dict[str, Any]],
    image_usage: dict[str, list[str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Scan validated top-level parent images/ files without following symlinks."""
    images_dir = parent / "images"
    if not images_dir.is_dir() or images_dir.is_symlink():
        return [], []

    eligible_files: list[Path] = []
    case_groups: dict[str, list[str]] = {}
    for path in sorted(images_dir.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
        if not _is_eligible_regular_file(parent, path):
            continue
        if path.name.casefold() in _RESERVED_IMAGE_METADATA_FILES:
            continue
        if path.suffix.lower() not in _IMAGE_SUFFIXES:
            continue
        eligible_files.append(path)
        case_groups.setdefault(path.name.casefold(), []).append(path.name)

    ambiguous_keys = {k for k, names in case_groups.items() if len(names) > 1}
    exact_names = {p.name for p in eligible_files}
    asset_gaps: list[dict[str, Any]] = []
    for key in sorted(ambiguous_keys):
        asset_gaps.append({
            "code": "case_ambiguous_asset",
            "items": case_groups[key],
            "message": f"Parent images/ contains case-ambiguous filenames: {', '.join(case_groups[key])}",
        })

    assets: list[dict[str, Any]] = []
    for path in eligible_files:
        key = path.name.casefold()
        meta = provenance_by_name.get(key) if key not in ambiguous_keys else None
        manifest_meta = manifest_by_name.get(key) if key not in ambiguous_keys else None
        derived_from = meta.get("derived_from") if isinstance(meta, dict) else None
        source_sheet = meta.get("source_sheet") if isinstance(meta, dict) else None
        reference_image = meta.get("reference_image") if isinstance(meta, dict) else None

        flags: list[str] = []
        if key in ambiguous_keys:
            flags.append("case_ambiguous_asset")
        if meta is None:
            flags.append("missing_provenance")
        if _has_origin_conflict(path.name, meta, provenance_by_name):
            flags.append("origin_conflict")
        if isinstance(derived_from, str) and derived_from.strip():
            flags.append("derived_asset")
            bare_parent = _bare_lineage_filename(derived_from)
            if not bare_parent or bare_parent not in exact_names:
                flags.append("missing_derived_parent")
            elif bare_parent.casefold() in ambiguous_keys:
                flags.append("case_ambiguous_derived_parent")
        if isinstance(source_sheet, str) and source_sheet.strip():
            flags.append("sliced_asset")
            bare_sheet = _bare_lineage_filename(source_sheet)
            if not bare_sheet or bare_sheet not in exact_names:
                flags.append("missing_source_sheet")
        if isinstance(reference_image, str) and reference_image.strip():
            bare_ref = _bare_lineage_filename(reference_image)
            if not bare_ref or bare_ref not in exact_names:
                flags.append("missing_reference_image")

        width, height, aspect_ratio = _probe_single_image_dimensions(path, manifest_meta)
        if width is None and isinstance(meta, dict):
            width = meta.get("width")
        if height is None and isinstance(meta, dict):
            height = meta.get("height")
        if aspect_ratio is None and isinstance(width, (int, float)) and isinstance(height, (int, float)) and height > 0:
            aspect_ratio = round(float(width) / float(height), 3)

        assets.append({
            "rel_path": path.relative_to(parent).as_posix(),
            "filename": path.name,
            "bytes": path.stat().st_size,
            "sha256": _sha256_file(path),
            "width": width,
            "height": height,
            "aspect_ratio": aspect_ratio,
            "provider": str(meta.get("provider", "")) if isinstance(meta, dict) else "",
            "license_tier": str(meta.get("license_tier", "")) if isinstance(meta, dict) else "",
            "attribution_required": bool(meta.get("attribution_required", False)) if isinstance(meta, dict) else False,
            "derived_from": _sanitize_untrusted_ref(derived_from) if isinstance(derived_from, str) and derived_from.strip() else None,
            "source_sheet": _sanitize_untrusted_ref(source_sheet) if isinstance(source_sheet, str) and source_sheet.strip() else None,
            "reference_image": _sanitize_untrusted_ref(reference_image) if isinstance(reference_image, str) and reference_image.strip() else None,
            "used_in_slides": image_usage.get(key, []),
            "flags": flags,
        })
    return assets, asset_gaps


def _scan_parent_icons(parent: Path) -> list[dict[str, Any]]:
    icons_dir = parent / "icons"
    if not icons_dir.is_dir() or icons_dir.is_symlink():
        return []
    icons: list[dict[str, Any]] = []
    for path in sorted(icons_dir.rglob("*.svg"), key=lambda p: p.relative_to(parent).as_posix()):
        if not _is_eligible_regular_file(parent, path):
            continue
        icons.append({
            "rel_path": path.relative_to(parent).as_posix(),
            "sha256": _sha256_file(path),
        })
    return icons


def _check_export_staleness(parent: Path) -> bool:
    svg_dir = parent / "svg_output"
    exports_dir = parent / "exports"
    if not svg_dir.is_dir() or svg_dir.is_symlink() or not exports_dir.is_dir() or exports_dir.is_symlink():
        return False
    svgs = [p for p in discover_slide_svgs(svg_dir) if _is_eligible_regular_file(parent, p)]
    exports = [p for p in exports_dir.glob("*.pptx") if _is_eligible_regular_file(parent, p)]
    if not svgs or not exports:
        return False
    return max(p.stat().st_mtime for p in svgs) > max(p.stat().st_mtime for p in exports) + 1.0


def inspect_parent_for_adaptation(
    parent_path: Path,
    target_format: str,
    *,
    purpose: str | None = None,
) -> dict[str, Any]:
    """Build a strictly read-only inventory of a parent project for adaptation."""
    parent = _validate_parent_project(parent_path)
    normalized_format, target_info = _resolve_target_format(target_format)
    resolved_purpose = (purpose or "").strip() or _DEFAULT_PURPOSE_BY_FORMAT.get(
        normalized_format, "adapted"
    )

    input_digest, _file_hashes, captured = _compute_input_digest(
        parent,
        capture_rels=frozenset({"images/image_sources.json", "images/image_manifest.json"}),
    )
    provenance_by_name, provenance_error, manifest_by_name = _load_parent_metadata_from_snapshot(
        parent, captured
    )
    svg_obs = _observe_svgs(parent)
    sources, source_gaps = _scan_parent_sources(parent)
    assets, asset_gaps = _scan_parent_assets(
        parent, provenance_by_name, manifest_by_name, svg_obs["image_usage"]
    )
    icons = _scan_parent_icons(parent)
    parent_format = _detect_parent_format(parent, svg_obs["viewbox"])

    has_design_spec = any(
        _is_eligible_regular_file(parent, parent / name) for name in _DESIGN_SPEC_NAMES
    )
    visual_basis = (
        "svg_output"
        if svg_obs["page_count"] > 0
        else ("design_spec" if has_design_spec else "none")
    )

    notes_dir = parent / "notes"
    note_files = (
        sorted(
            p.relative_to(parent).as_posix()
            for p in notes_dir.glob("*.md")
            if _is_eligible_regular_file(parent, p)
        )
        if notes_dir.is_dir() and not notes_dir.is_symlink()
        else []
    )

    gaps: list[dict[str, Any]] = [*source_gaps, *asset_gaps]
    if not sources:
        gaps.append({
            "code": "missing_sources",
            "message": "Parent project has no files under sources/; pass --supplement or author from verified brief.",
        })
    if svg_obs["page_count"] == 0:
        gaps.append({
            "code": "svg_output_missing",
            "message": "Parent project has no eligible svg_output/*.svg slides; visual observations are unavailable.",
        })
    if provenance_error:
        gaps.append({
            "code": "broken_image_provenance",
            "message": provenance_error,
        })
    if svg_obs["parse_errors"]:
        gaps.append({
            "code": "svg_parse_errors",
            "items": svg_obs["parse_errors"],
        })
    if svg_obs["structured_detected"]:
        gaps.append({
            "code": "parent_structured_template",
            "message": (
                "Parent uses structured Master/Layout slots; cross-format adaptation defaults to "
                "flat Quick Mode unless a canvas-matched template workspace is created separately."
            ),
        })
    if _check_export_staleness(parent):
        gaps.append({
            "code": "export_stale",
            "message": "Parent svg_output/ is newer than exports/*.pptx; visual observations read svg_output/.",
        })
    for asset in assets:
        if "origin_conflict" in asset["flags"]:
            gaps.append({
                "code": "origin_conflict",
                "item": asset["filename"],
                "disposition": "no_documentary_claim",
                "message": (
                    f"{asset['filename']} uses a documentary-like filename but provenance records "
                    f"AI lineage ({asset['provider'] or 'ai'})."
                ),
            })
        if "missing_derived_parent" in asset["flags"]:
            gaps.append({
                "code": "missing_derived_parent",
                "item": asset["filename"],
                "derived_from": asset["derived_from"],
                "disposition": "degraded_no_original",
                "message": (
                    f"{asset['filename']} is derived from {asset['derived_from']!r}, "
                    "which is missing from parent images/."
                ),
            })
        if "missing_source_sheet" in asset["flags"]:
            gaps.append({
                "code": "missing_source_sheet",
                "item": asset["filename"],
                "source_sheet": asset["source_sheet"],
                "disposition": "historical_sheet_unavailable",
                "message": (
                    f"{asset['filename']} references source_sheet {asset['source_sheet']!r}, "
                    "which is absent from parent images/."
                ),
            })
        if "missing_reference_image" in asset["flags"]:
            gaps.append({
                "code": "missing_reference_image",
                "item": asset["filename"],
                "reference_image": asset["reference_image"],
                "disposition": "historical_reference_unavailable",
                "message": (
                    f"{asset['filename']} references reference_image {asset['reference_image']!r}, "
                    "which is absent from parent images/."
                ),
            })
        if "missing_provenance" in asset["flags"]:
            gaps.append({
                "code": "missing_provenance",
                "item": asset["filename"],
                "disposition": "manual_review_required",
                "message": f"{asset['filename']} has no entry in parent images/image_sources.json.",
            })

    return {
        "schema": INVENTORY_SCHEMA,
        "dry_run": True,
        "input_digest": input_digest,
        "parent": {
            "kind": "project",
            "id": parent.name,
            "path": parent.as_posix(),
            "format": parent_format,
            "viewbox": svg_obs["viewbox"],
            "page_count": svg_obs["page_count"],
            "languages": svg_obs["languages"],
            "has_design_spec": has_design_spec,
            "visual_basis": visual_basis,
            "revision": input_digest,
        },
        "target": {
            "format": normalized_format,
            "name": target_info["name"],
            "dimensions": target_info["dimensions"],
            "viewbox": target_info["viewbox"],
            "purpose": resolved_purpose,
            "default_static": normalized_format not in _DYNAMIC_FORMATS,
        },
        "sources": sources,
        "assets": assets,
        "icons": {
            "files": icons,
            "used_in_svgs": svg_obs["icons_used"],
        },
        "notes": {
            "available": bool(note_files),
            "count": len(note_files),
            "files": note_files,
        },
        "slides": svg_obs["slides"],
        "slides_truncated": svg_obs["slides_truncated"],
        "observations": svg_obs["observations"],
        "gaps": gaps,
    }


def _validate_parent_relative_file(
    parent: Path,
    raw_rel: str,
    allowed_root: str,
    label: str,
    *,
    top_level_only: bool = False,
) -> Path:
    """Resolve and strictly confine a parent-relative selection under allowed_root."""
    cleaned = raw_rel.strip().replace("\\", "/")
    if not cleaned:
        raise ValueError(f"{label} must be a non-empty path relative to parent project")
    rel_path = Path(cleaned)
    if rel_path.is_absolute() or ":" in cleaned or ".." in rel_path.parts:
        raise ValueError(f"{label} must stay within parent {allowed_root}/: {raw_rel!r}")
    if not rel_path.parts or rel_path.parts[0] != allowed_root:
        raise ValueError(
            f"{label} must reference a file under {allowed_root}/, got: {raw_rel!r}"
        )
    if top_level_only and len(rel_path.parts) != 2:
        raise ValueError(
            f"{label} must reference a top-level bare filename directly under {allowed_root}/: {raw_rel!r}"
        )
    allowed_dir = parent / allowed_root
    if not allowed_dir.is_dir() or allowed_dir.is_symlink():
        raise ValueError(f"Parent project has no unlinked {allowed_root}/ directory")
    candidate = parent / rel_path
    if not _is_within(candidate, allowed_dir):
        raise ValueError(f"{label} escapes parent {allowed_root}/: {raw_rel!r}")
    if not candidate.exists() and not candidate.is_symlink():
        raise FileNotFoundError(f"Selected {label} not found in parent project: {raw_rel!r}")
    if _has_symlink_component(parent, candidate):
        raise ValueError(f"Selected {label} must not traverse or be a symlink: {raw_rel!r}")
    if not candidate.is_file():
        raise ValueError(f"Selected {label} must be a regular file: {raw_rel!r}")
    if _is_transient_file(candidate):
        raise ValueError(f"Selected {label} is a transient file and cannot be copied: {raw_rel!r}")
    return candidate


def _default_child_name(parent: Path, target_format: str, purpose: str) -> str:
    stem = parent.name
    stem = re.sub(r"_\d{8}$", "", stem)
    for fmt_id in sorted(CANVAS_FORMATS.keys(), key=len, reverse=True):
        suffix = f"_{fmt_id}"
        if stem.endswith(suffix) and len(stem) > len(suffix):
            stem = stem[:-len(suffix)]
            break
    if not stem:
        stem = "adapted"
    candidate = stem
    date_str = datetime.now().strftime("%Y%m%d")
    if f"{candidate}_{target_format}_{date_str}" == parent.name:
        safe_purpose = re.sub(r"[^A-Za-z0-9_-]+", "_", purpose).strip("_") or "adapted"
        candidate = f"{stem}_{safe_purpose}"
    return candidate


def _project_child_path(base_dir: Path, child_name: str, target_format: str) -> Path:
    date_str = datetime.now().strftime("%Y%m%d")
    if re.search(r"_\d{8}$", child_name):
        dirname = child_name
    else:
        dirname = f"{child_name}_{target_format}_{date_str}"
    return base_dir / dirname


def _copy_regular_tree(
    src_root: Path,
    src_dir: Path,
    dst_dir: Path,
    copied_hashes: dict[str, str] | None = None,
) -> None:
    """Copy a companion directory strictly as regular non-symlink files."""
    if src_dir.is_symlink() or _has_symlink_component(src_root, src_dir):
        raise ValueError(f"Companion directory must not be a symlink: {src_dir.name}")
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in sorted(src_dir.rglob("*"), key=lambda p: p.relative_to(src_dir).as_posix()):
        if item.is_symlink() or _has_symlink_component(src_root, item):
            raise ValueError(f"Companion asset must not be a symlink: {item.name}")
        if not _is_within(item, src_dir):
            raise ValueError(f"Companion asset escapes its directory: {item.name}")
        rel = item.relative_to(src_dir)
        target = dst_dir / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif item.is_file() and not _is_transient_file(item):
            target.parent.mkdir(parents=True, exist_ok=True)
            raw = _read_bytes_nofollow(item)
            target.write_bytes(raw)
            if copied_hashes is not None:
                copied_hashes[item.relative_to(src_root).as_posix()] = _sha256_bytes(raw)


def _copy_selected_sources(
    parent: Path,
    child: Path,
    selected_sources: list[Path],
    copied_parent_hashes: dict[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    review: list[dict[str, Any]] = []
    if not selected_sources:
        return records, review

    copied_rel: set[str] = set()
    for src in selected_sources:
        rel = src.relative_to(parent).as_posix()
        if rel in copied_rel:
            continue
        dst = child / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        raw = _read_bytes_nofollow(src)
        dst.write_bytes(raw)
        copied_rel.add(rel)
        dst_sha = _sha256_bytes(raw)
        copied_parent_hashes[rel] = dst_sha

        companions: list[str] = []
        if src.suffix.lower() in {".md", ".markdown"}:
            asset_dir = src.with_name(f"{src.stem}_files")
            if asset_dir.exists() or asset_dir.is_symlink():
                if not asset_dir.is_dir() or asset_dir.is_symlink() or _has_symlink_component(parent, asset_dir):
                    raise ValueError(f"Companion directory must be an unlinked directory: {asset_dir.name}")
                comp_rel = asset_dir.relative_to(parent).as_posix()
                _copy_regular_tree(parent, asset_dir, child / comp_rel, copied_parent_hashes)
                companions.append(comp_rel + "/")
            for sidecar_suffix in (".conversion_profile.json", ".facts.json"):
                sidecar = src.with_name(f"{src.stem}{sidecar_suffix}")
                if sidecar.exists() or sidecar.is_symlink():
                    if not _is_eligible_regular_file(parent, sidecar):
                        raise ValueError(f"Companion file must be an unlinked regular file: {sidecar.name}")
                    sidecar_rel = sidecar.relative_to(parent).as_posix()
                    sidecar_dst = child / sidecar_rel
                    sidecar_dst.parent.mkdir(parents=True, exist_ok=True)
                    sidecar_raw = _read_bytes_nofollow(sidecar)
                    sidecar_dst.write_bytes(sidecar_raw)
                    copied_parent_hashes[sidecar_rel] = _sha256_bytes(sidecar_raw)
                    companions.append(sidecar_rel)
            md_text = raw.decode("utf-8", errors="replace")
            if _SPEAKER_NOTES_HEADING_RE.search(md_text):
                review.append({
                    "item": rel,
                    "issue": "source_contains_speaker_notes",
                    "disposition": "exclude_unauthorized_notes",
                })
            sibling_pptx = src.with_suffix(".pptx")
            hidden_slides = (
                _detect_pptx_hidden_slides(sibling_pptx)
                if _is_eligible_regular_file(parent, sibling_pptx)
                else []
            )
            if hidden_slides or _HIDDEN_SLIDE_MARKER_RE.search(md_text):
                entry: dict[str, Any] = {
                    "item": rel,
                    "issue": "source_contains_hidden_slides",
                    "disposition": "exclude_hidden_slides",
                }
                if hidden_slides:
                    entry["hidden_slides"] = hidden_slides
                review.append(entry)
        elif src.suffix.lower() == ".pptx":
            hidden_slides = _detect_pptx_hidden_slides(dst)
            if hidden_slides:
                review.append({
                    "item": rel,
                    "issue": "source_contains_hidden_slides",
                    "hidden_slides": hidden_slides,
                    "disposition": "exclude_hidden_slides",
                })

        records.append({
            "id": src.stem,
            "local": rel,
            "origin": f"parent/{rel}",
            "sha256": dst_sha,
            "companions": companions,
        })
    return records, review


def _copy_selected_assets_and_provenance(
    parent: Path,
    child: Path,
    selected_assets: list[Path],
    provenance_by_name: dict[str, dict[str, Any]],
    manifest_by_name: dict[str, dict[str, Any]],
    ambiguous_asset_names: set[str],
    copied_source_hashes: dict[str, str],
    copied_parent_hashes: dict[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[str]]:
    """Copy selected images + exact derived_from originals, preserving full provenance (H3/H4/M3)."""
    if not selected_assets:
        return [], [], set()

    parent_images = parent / "images"
    child_images = child / "images"
    child_images.mkdir(parents=True, exist_ok=True)

    # Exact-case directory index for parent/images/ (H3)
    exact_parent_images: dict[str, Path] = {
        p.name: p
        for p in parent_images.iterdir()
        if _is_eligible_regular_file(parent, p)
        and p.name.casefold() not in _RESERVED_IMAGE_METADATA_FILES
        and p.suffix.lower() in _IMAGE_SUFFIXES
    }

    ordered_assets: list[tuple[Path, bool, list[str]]] = []
    seen_casefold: dict[str, int] = {}
    review: list[dict[str, Any]] = []
    reserved_lineage: set[str] = set()

    def add_asset(asset_path: Path, auto_included: bool, needed_by: str | None = None) -> None:
        key = asset_path.name.casefold()
        if key in seen_casefold:
            idx = seen_casefold[key]
            existing_path, existing_auto, existing_for = ordered_assets[idx]
            if existing_path.resolve() != asset_path.resolve():
                raise ValueError(
                    f"Case-insensitive image filename collision: {existing_path.name!r} vs {asset_path.name!r}"
                )
            if not auto_included and existing_auto:
                ordered_assets[idx] = (existing_path, False, existing_for)
            if needed_by and needed_by not in existing_for:
                existing_for.append(needed_by)
            return
        seen_casefold[key] = len(ordered_assets)
        ordered_assets.append((asset_path, auto_included, [needed_by] if needed_by else []))

    # Track full ancestry chain to detect both self-cycles and multi-node cycles (M3)
    queue: list[tuple[Path, bool, str | None, tuple[str, ...]]] = [
        (path, False, None, (path.name.casefold(),)) for path in selected_assets
    ]
    reported_cycles: set[tuple[str, str]] = set()
    while queue:
        current_path, auto_included, needed_by, chain = queue.pop(0)
        add_asset(current_path, auto_included, needed_by)
        key = current_path.name.casefold()
        meta = provenance_by_name.get(key)
        if not isinstance(meta, dict):
            continue

        derived_from = meta.get("derived_from")
        if isinstance(derived_from, str) and derived_from.strip():
            bare_parent = _bare_lineage_filename(derived_from)
            if not bare_parent:
                review.append({
                    "item": current_path.name,
                    "issue": "invalid_derived_parent",
                    "derived_from": _sanitize_untrusted_ref(derived_from),
                    "disposition": "degraded_no_original",
                })
                continue
            parent_key = bare_parent.casefold()
            # H3: Never auto-include or resolve across case-ambiguous files in parent/images/
            if parent_key in ambiguous_asset_names:
                raise ValueError(
                    f"Auto-included derived_from parent {bare_parent!r} for {current_path.name!r} "
                    "collides case-insensitively with another file in parent images/"
                )
            if parent_key in chain:
                cyc = (current_path.name, bare_parent)
                if cyc not in reported_cycles:
                    reported_cycles.add(cyc)
                    review.append({
                        "item": current_path.name,
                        "issue": "cyclic_derived_parent",
                        "derived_from": bare_parent,
                        "disposition": "degraded_no_original",
                    })
                continue
            # H3: Strict exact-filename lookup
            parent_file = exact_parent_images.get(bare_parent)
            if parent_file is not None:
                queue.append((parent_file, True, current_path.name, (*chain, parent_key)))
            else:
                reserved_lineage.add(parent_key)
                review.append({
                    "item": current_path.name,
                    "issue": "missing_derived_parent",
                    "derived_from": bare_parent,
                    "disposition": "degraded_no_original",
                })

    copied_names_exact = {p.name for p, _, _ in ordered_assets}
    for asset_path, _auto_included, _needed_by in ordered_assets:
        dst = child_images / asset_path.name
        raw = _read_bytes_nofollow(asset_path)
        dst.write_bytes(raw)
        copied_parent_hashes[asset_path.relative_to(parent).as_posix()] = _sha256_bytes(raw)

    provenance_items: list[dict[str, Any]] = []
    manifest_items: list[dict[str, Any]] = []
    asset_records: list[dict[str, Any]] = []

    for asset_path, auto_included, needed_by in ordered_assets:
        key = asset_path.name.casefold()
        dst = child_images / asset_path.name
        upstream = provenance_by_name.get(key)

        if upstream is not None:
            preserved = copy.deepcopy(upstream)
            preserved["filename"] = asset_path.name

            # Persist transitive AI origin so 2nd-generation adaptations never lose it (M3)
            if _has_transitive_ai_origin(preserved, provenance_by_name):
                preserved["lineage_ai_origin"] = True

            # H4: Decouple parent-only source_path so new supplements cannot hijack it
            src_path_val = preserved.get("source_path")
            if isinstance(src_path_val, str) and src_path_val.strip():
                norm_src = src_path_val.strip().replace("\\", "/")
                if norm_src not in copied_source_hashes:
                    preserved["parent_source_path"] = _sanitize_untrusted_ref(norm_src) if Path(norm_src).is_absolute() else norm_src
                    preserved.pop("source_path", None)

            # Sanitize malformed derived_from before storing
            raw_derived = preserved.get("derived_from")
            if isinstance(raw_derived, str) and raw_derived.strip() and not _bare_lineage_filename(raw_derived):
                preserved["derived_from"] = _sanitize_untrusted_ref(raw_derived)

            # M3: Track source_sheet and reference_image historical vs local lineage (sanitized)
            for ref_field, hist_field, missing_issue, hist_issue in (
                ("source_sheet", "parent_source_sheet", "missing_source_sheet", "historical_source_sheet_ref"),
                ("reference_image", "parent_reference_image", "missing_reference_image", "historical_reference_image_ref"),
            ):
                ref_val = preserved.get(ref_field)
                if isinstance(ref_val, str) and ref_val.strip():
                    bare_ref = _bare_lineage_filename(ref_val)
                    safe_ref = bare_ref or _sanitize_untrusted_ref(ref_val)
                    preserved[ref_field] = safe_ref
                    if bare_ref and bare_ref in copied_names_exact:
                        preserved[f"{ref_field}_local"] = True
                    else:
                        preserved[f"{ref_field}_local"] = False
                        if bare_ref:
                            reserved_lineage.add(bare_ref.casefold())
                            ref_meta = provenance_by_name.get(bare_ref.casefold())
                            if ref_meta and ref_meta.get("provider"):
                                preserved.setdefault(f"{ref_field}_provider", ref_meta["provider"])
                            if bare_ref in exact_parent_images:
                                review.append({
                                    "item": asset_path.name,
                                    "issue": hist_issue,
                                    ref_field: bare_ref,
                                    "disposition": "parent_history_only",
                                })
                            else:
                                review.append({
                                    "item": asset_path.name,
                                    "issue": missing_issue,
                                    ref_field: bare_ref,
                                    "disposition": "historical_ref_unavailable",
                                })
                        else:
                            review.append({
                                "item": asset_path.name,
                                "issue": missing_issue,
                                ref_field: safe_ref,
                                "disposition": "historical_ref_unavailable",
                            })
                        preserved[hist_field] = safe_ref

            provenance_items.append(preserved)
            if _has_origin_conflict(asset_path.name, preserved, provenance_by_name):
                review.append({
                    "item": asset_path.name,
                    "issue": "origin_conflict",
                    "disposition": "no_documentary_claim",
                })
        else:
            provenance_items.append({
                "filename": asset_path.name,
                "status": "Existing",
                "provider": "parent-untracked",
                "selection_method": "adapted-parent",
                "license_tier": "manual",
                "attribution_required": False,
                "attribution_text": "",
            })
            review.append({
                "item": asset_path.name,
                "issue": "missing_provenance",
                "disposition": "manual_review_required",
            })

        if key in manifest_by_name:
            manifest_item = copy.deepcopy(manifest_by_name[key])
            manifest_item["filename"] = asset_path.name
            manifest_items.append(manifest_item)

        meta_effective = provenance_items[-1]
        record: dict[str, Any] = {
            "local": f"images/{asset_path.name}",
            "sha256": _sha256_file(dst),
            "origin": f"parent/images/{asset_path.name}",
            "provider": str(meta_effective.get("provider", "")),
            "license_tier": str(meta_effective.get("license_tier", "")),
            "attribution_required": bool(meta_effective.get("attribution_required", False)),
            "derived_from": meta_effective.get("derived_from"),
            "source_sheet": meta_effective.get("source_sheet"),
            "reference_image": meta_effective.get("reference_image"),
            "auto_included": auto_included,
        }
        if auto_included and needed_by:
            record["auto_included_for"] = needed_by
        asset_records.append(record)

    # M4: Write manifest & provenance BEFORE image analysis
    with directory_write_lock(child_images, lock_name=".image-sources.lock"):
        write_atomic_json(
            child_images / "image_sources.json",
            {
                "schema": "ppt-master.image-sources.v1",
                "generated_at": utc_timestamp(),
                "items": provenance_items,
            },
            indent=2,
        )
        if manifest_items:
            write_atomic_json(child_images / "image_manifest.json", manifest_items, indent=2)

    return asset_records, review, reserved_lineage


def _copy_selected_icons(
    parent: Path,
    child: Path,
    selected_icons: list[Path],
    copied_parent_hashes: dict[str, str],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for icon in selected_icons:
        rel = icon.relative_to(parent).as_posix()
        if rel in seen:
            continue
        dst = child / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        raw = _read_bytes_nofollow(icon)
        dst.write_bytes(raw)
        seen.add(rel)
        sha = _sha256_bytes(raw)
        copied_parent_hashes[rel] = sha
        records.append({
            "local": rel,
            "origin": f"parent/{rel}",
            "sha256": sha,
        })
    return records


def _owning_other_project_root(file_path: Path) -> Path | None:
    """Detect ANY initialized PPT Master project owning file_path, regardless of --dir (H4)."""
    resolved = file_path.resolve()
    for ancestor in resolved.parents:
        if ancestor == ancestor.parent:
            break
        has_project_marker = (
            (ancestor / "images" / "image_sources.json").exists()
            or (ancestor / "analysis" / "adaptation.json").is_file()
            or (ancestor / "svg_output").is_dir()
            or (ancestor / "spec_lock.md").is_file()
            or any((ancestor / name).is_file() for name in _DESIGN_SPEC_NAMES)
        )
        if has_project_marker:
            return ancestor
    return None


def _validate_supplements(
    raw_supplements: list[str],
    parent: Path,
    projected_child: Path,
) -> list[Path]:
    """Enforce B1: standalone regular non-symlink files + bidirectional overlap check on companions."""
    validated: list[Path] = []
    for raw in raw_supplements:
        if "://" in raw or raw.startswith(("http:", "https:")):
            raise ValueError(
                f"--supplement accepts local regular files only (not URLs): {raw!r}. "
                "Use standard Generate intake for web URLs."
            )
        sup_path = Path(raw)
        if not sup_path.exists() and not sup_path.is_symlink():
            raise FileNotFoundError(f"Supplement file not found: {raw}")
        if sup_path.is_symlink():
            raise ValueError(f"--supplement must not be a symlink: {raw!r}")
        if not sup_path.is_file():
            raise ValueError(f"--supplement must be a regular file (directories are not allowed): {raw!r}")
        resolved = sup_path.resolve()
        if _paths_overlap(resolved, parent):
            raise ValueError(
                f"--supplement cannot overlap the parent project: {raw!r}. "
                "Use --source / --asset / --icon for approved parent files."
            )
        if _paths_overlap(resolved, projected_child):
            raise ValueError(f"--supplement cannot overlap the target child directory: {raw!r}")

        # B1: Bidirectional overlap + symlink check on implicit Markdown companions
        if resolved.suffix.lower() in {".md", ".markdown"}:
            asset_dir = resolved.with_name(f"{resolved.stem}_files")
            if asset_dir.exists() or asset_dir.is_symlink():
                if asset_dir.is_symlink() or not asset_dir.is_dir():
                    raise ValueError(f"Supplement companion directory must not be a symlink: {asset_dir.name}")
                if _paths_overlap(asset_dir, parent) or _paths_overlap(asset_dir, projected_child):
                    raise ValueError(
                        f"Supplement companion directory {asset_dir.name!r} overlaps parent or target project"
                    )
                for item in asset_dir.rglob("*"):
                    if item.is_symlink() or not _is_within(item, asset_dir):
                        raise ValueError(f"Supplement companion asset must not be a symlink: {item.name}")
                    if _paths_overlap(item, parent) or _paths_overlap(item, projected_child):
                        raise ValueError(
                            f"Supplement companion asset {item.name!r} overlaps parent or target project"
                        )
            for sidecar_suffix in (".conversion_profile.json", ".facts.json"):
                sidecar = resolved.with_name(f"{resolved.stem}{sidecar_suffix}")
                if sidecar.exists() or sidecar.is_symlink():
                    if sidecar.is_symlink() or not sidecar.is_file():
                        raise ValueError(f"Supplement companion file must be a regular file: {sidecar.name}")
                    if _paths_overlap(sidecar, parent) or _paths_overlap(sidecar, projected_child):
                        raise ValueError(
                            f"Supplement companion file {sidecar.name!r} overlaps parent or target project"
                        )
        validated.append(resolved)
    return validated


def _logical_source_stem(path: Path) -> str:
    """Return the package stem, stripping compound sidecar suffixes like .facts.json (H5)."""
    name = path.name
    lower = name.casefold()
    for compound in (".facts.json", ".conversion_profile.json"):
        if lower.endswith(compound) and len(name) > len(compound):
            return name[:-len(compound)]
    if path.is_dir() and lower.endswith("_files") and len(name) > len("_files"):
        return name[:-len("_files")]
    return path.stem


def _allocate_unique_stem(base_stem: str, used_stems: set[str]) -> str:
    candidate = base_stem
    counter = 2
    while candidate.casefold() in used_stems:
        candidate = f"{base_stem}_{counter}"
        counter += 1
    used_stems.add(candidate.casefold())
    return candidate


def _allocate_unique_image_name(base_name: str, reserved_casefold: set[str]) -> str:
    path = Path(base_name)
    candidate = path.name
    counter = 2
    while candidate.casefold() in reserved_casefold:
        candidate = f"{path.stem}_{counter}{path.suffix}"
        counter += 1
    reserved_casefold.add(candidate.casefold())
    return candidate


def _append_provenance_item(images_dir: Path, item: dict[str, Any]) -> None:
    path = images_dir / "image_sources.json"
    with directory_write_lock(images_dir, lock_name=".image-sources.lock"):
        if path.exists():
            payload, error = read_image_sources_manifest(path)
            if error:
                raise RuntimeError(error)
        else:
            payload = {
                "schema": "ppt-master.image-sources.v1",
                "generated_at": utc_timestamp(),
                "items": [],
            }
        known = {entry["filename"].casefold() for entry in payload["items"]}
        if item["filename"].casefold() not in known:
            payload["items"].append(item)
            write_atomic_json(path, payload, indent=2)


def _relocate_reserved_collisions(
    images_dir: Path,
    pre_images: set[str],
    reserved_lineage: set[str],
) -> None:
    """Safely relocate any newly extracted image hitting a reserved lineage name without overwriting (H4)."""
    if not reserved_lineage or not images_dir.is_dir():
        return
    live_names: set[str] = {p.name.casefold() for p in images_dir.iterdir() if p.is_file()} | reserved_lineage
    renames: dict[str, str] = {}
    for img_path in sorted(images_dir.iterdir(), key=lambda p: p.name.casefold()):
        if not img_path.is_file():
            continue
        key = img_path.name.casefold()
        if key in pre_images or key not in reserved_lineage:
            continue
        safe_name = _allocate_unique_image_name(img_path.name, live_names)
        target_path = images_dir / safe_name
        if target_path.exists():
            raise RuntimeError(f"Refusing to overwrite existing image during relocation: {safe_name}")
        img_path.rename(target_path)
        renames[key] = safe_name

    if not renames:
        return

    prov_path = images_dir / "image_sources.json"
    if prov_path.is_file():
        payload, err = read_image_sources_manifest(prov_path)
        if err:
            raise RuntimeError(err)
        for entry in payload["items"]:
            old_key = str(entry.get("filename", "")).casefold()
            if old_key in renames:
                entry["filename"] = renames[old_key]
        write_atomic_json(prov_path, payload, indent=2)

    man_path = images_dir / "image_manifest.json"
    if man_path.is_file():
        try:
            man_data = json.loads(man_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            man_data = None
        if isinstance(man_data, list):
            for entry in man_data:
                if isinstance(entry, dict):
                    old_key = str(entry.get("filename", "")).casefold()
                    if old_key in renames:
                        entry["filename"] = renames[old_key]
            write_atomic_json(man_path, man_data, indent=2)


def _import_supplements_cleanly(
    manager: ProjectManager,
    child_path: Path,
    staging_parent: Path,
    supplements: list[Path],
    reserved_lineage: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Import external supplements with stem isolation, provenance safety, and failure gating (H4/H5/H6)."""
    if not supplements:
        return [], []

    sources_dir = child_path / "sources"
    sources_dir.mkdir(parents=True, exist_ok=True)
    images_dir = child_path / "images"

    used_source_stems: set[str] = set()
    for entry in sources_dir.rglob("*"):
        used_source_stems.add(entry.stem.casefold())
        used_source_stems.add(_logical_source_stem(entry).casefold())
    reserved_image_names: set[str] = set(reserved_lineage)
    if images_dir.is_dir():
        reserved_image_names.update(p.name.casefold() for p in images_dir.iterdir() if p.is_file())

    md_supplements_by_pair: dict[tuple[Path, str], Path] = {
        (p.parent, p.stem): p
        for p in supplements
        if p.suffix.lower() in {".md", ".markdown"}
    }
    consumed_sidecars: set[Path] = set()
    for (folder, stem), _md in md_supplements_by_pair.items():
        for ext in (".facts.json", ".conversion_profile.json"):
            cand = folder / f"{stem}{ext}"
            if cand in supplements:
                consumed_sidecars.add(cand)

    prep_dir = staging_parent / "_supplements_prep"
    prep_dir.mkdir(parents=True, exist_ok=True)

    records: list[dict[str, Any]] = []
    review: list[dict[str, Any]] = []
    convertible_batch: list[tuple[Path, Path, str]] = []  # (prepared_path, original_path, suffix)
    image_batch: list[tuple[Path, Path | None, dict[str, Any] | None, dict[str, dict[str, Any]], str, Path, str]] = []
    per_project_renames: dict[Path, dict[str, str]] = {}

    from _markdown_links import rewrite_local_asset_links

    # Pass 1: Validate and pre-allocate names for all image supplements grouped by source project (H4/M3)
    for sup in supplements:
        if sup in consumed_sidecars or sup.suffix.lower() not in _IMAGE_SUFFIXES:
            continue
        other_project = _owning_other_project_root(sup)
        inherited_meta: dict[str, Any] | None = None
        other_prov: dict[str, dict[str, Any]] = {}
        if other_project is not None:
            other_images_dir = (other_project / "images").resolve()
            if sup.parent.resolve() != other_images_dir:
                raise ValueError(
                    f"Cross-project image supplement {sup.name!r} is not a top-level file under "
                    "its project's images/; cannot verify attribution/license provenance."
                )
            siblings_same_case = [
                p.name for p in other_images_dir.iterdir()
                if p.is_file() and not p.is_symlink() and p.name.casefold() == sup.name.casefold()
            ]
            if len(siblings_same_case) > 1:
                raise ValueError(
                    f"Cross-project image supplement {sup.name!r} has case-ambiguous siblings in its project."
                )
            other_prov_path = other_images_dir / "image_sources.json"
            if not other_prov_path.is_file() or other_prov_path.is_symlink():
                raise ValueError(
                    f"Cross-project image supplement {sup.name!r} lacks verifiable provenance in its project's "
                    "images/image_sources.json; cannot auto-register without license verification."
                )
            other_prov_raw = _read_bytes_nofollow(other_prov_path)
            other_prov, other_err = _parse_image_sources_bytes(other_prov_raw, "other/images/image_sources.json")
            if other_err:
                raise RuntimeError(
                    f"Cross-project image supplement {sup.name!r} has invalid provenance: {other_err}"
                )
            if sup.name.casefold() not in other_prov:
                raise ValueError(
                    f"Cross-project image supplement {sup.name!r} lacks verifiable provenance in its project's "
                    "images/image_sources.json; cannot auto-register without license verification."
                )
            inherited_meta = copy.deepcopy(other_prov[sup.name.casefold()])

        archive_stem = _allocate_unique_stem(sup.stem, used_source_stems)
        archive_dst = sources_dir / f"{archive_stem}{sup.suffix}"
        runtime_name = _allocate_unique_image_name(sup.name, reserved_image_names)
        if other_project is not None:
            per_project_renames.setdefault(other_project, {})[sup.name.casefold()] = runtime_name
        image_batch.append((sup, other_project, inherited_meta, other_prov, runtime_name, archive_dst, archive_stem))

    # Pass 2: Install image supplements with project-scoped lineage remapping, AI origin, and sanitization (H4/M3)
    for sup, other_project, inherited_meta, other_prov, runtime_name, archive_dst, _archive_stem in image_batch:
        raw_img = _read_bytes_nofollow(sup)
        archive_dst.write_bytes(raw_img)
        images_dir.mkdir(parents=True, exist_ok=True)
        runtime_dst = images_dir / runtime_name
        runtime_dst.write_bytes(raw_img)

        if inherited_meta is not None:
            # M3: Evaluate AI origin and derived_from cycles on original upstream metadata BEFORE remapping names
            is_ai_origin = _has_transitive_ai_origin(inherited_meta, other_prov)
            seen_chain = {sup.name.casefold()}
            cursor = inherited_meta
            while isinstance(cursor, dict):
                next_ref = _bare_lineage_filename(cursor.get("derived_from"))
                if not next_ref:
                    break
                next_key = next_ref.casefold()
                if next_key in seen_chain:
                    review.append({
                        "item": runtime_name,
                        "issue": "cyclic_derived_parent",
                        "derived_from": next_ref,
                        "disposition": "degraded_no_original",
                    })
                    break
                seen_chain.add(next_key)
                cursor = other_prov.get(next_key)

            inherited_meta["filename"] = runtime_name
            inherited_meta["source_path"] = f"sources/{archive_dst.name}"
            if is_ai_origin:
                inherited_meta["lineage_ai_origin"] = True
            rename_map = per_project_renames.get(other_project, {}) if other_project is not None else {}

            for ref_field, hist_field, missing_issue in (
                ("derived_from", "parent_derived_from", "missing_derived_parent"),
                ("source_sheet", "parent_source_sheet", "historical_source_sheet_ref"),
                ("reference_image", "parent_reference_image", "historical_reference_image_ref"),
            ):
                ref_val = inherited_meta.get(ref_field)
                if isinstance(ref_val, str) and ref_val.strip():
                    bare_ref = _bare_lineage_filename(ref_val)
                    safe_ref = bare_ref or _sanitize_untrusted_ref(ref_val)
                    if bare_ref and bare_ref.casefold() in rename_map:
                        inherited_meta[ref_field] = rename_map[bare_ref.casefold()]
                        inherited_meta[f"{ref_field}_local"] = True
                    else:
                        inherited_meta[f"{ref_field}_local"] = False
                        inherited_meta[hist_field] = safe_ref
                        if ref_field == "derived_from":
                            inherited_meta.pop("derived_from", None)
                        else:
                            inherited_meta[ref_field] = safe_ref
                        if bare_ref:
                            ref_meta = other_prov.get(bare_ref.casefold())
                            if ref_meta and ref_meta.get("provider"):
                                inherited_meta.setdefault(f"{ref_field}_provider", ref_meta["provider"])
                        review.append({
                            "item": runtime_name,
                            "issue": missing_issue,
                            ref_field: safe_ref,
                            "disposition": "cross_project_history_only",
                        })

            if _DOCUMENTARY_NAME_RE.match(runtime_name) and is_ai_origin:
                review.append({
                    "item": runtime_name,
                    "issue": "origin_conflict",
                    "disposition": "no_documentary_claim",
                })
            _append_provenance_item(images_dir, inherited_meta)
        else:
            _append_provenance_item(
                images_dir,
                {
                    "filename": runtime_name,
                    "source_path": f"sources/{archive_dst.name}",
                    "status": "Existing",
                    "provider": "provided",
                    "selection_method": "adapted-supplement",
                    "license_tier": "manual",
                    "attribution_required": False,
                    "attribution_text": "",
                },
            )

        records.append({
            "id": archive_dst.stem,
            "local": f"images/{runtime_name}",
            "archived": f"sources/{archive_dst.name}",
            "sha256": _sha256_bytes(raw_img),
        })

    for sup in supplements:
        if sup in consumed_sidecars:
            continue
        suffix = sup.suffix.lower()

        if suffix in _IMAGE_SUFFIXES:
            continue

        # H5: Copy Markdown supplements directly with unique stem + companions (no silent dedup dropping facts!)
        if suffix in {".md", ".markdown"}:
            new_stem = _allocate_unique_stem(sup.stem, used_source_stems)
            dst_md = sources_dir / f"{new_stem}{sup.suffix}"
            if dst_md.exists():
                raise RuntimeError(f"Refusing to overwrite existing source file: {dst_md.name}")
            md_text = _read_bytes_nofollow(sup).decode("utf-8", errors="replace")
            companions: list[str] = []

            asset_dir = sup.with_name(f"{sup.stem}_files")
            if asset_dir.is_dir():
                dst_assets = sources_dir / f"{new_stem}_files"
                if dst_assets.exists():
                    raise RuntimeError(f"Refusing to overwrite existing companion directory: {dst_assets.name}")
                _copy_regular_tree(sup.parent, asset_dir, dst_assets)
                if new_stem != sup.stem:
                    md_text = rewrite_local_asset_links(md_text, asset_dir.name, dst_assets.name)
                companions.append(f"sources/{dst_assets.name}/")
                # Propagate converter image_manifest.json if present without touching reserved lineage names
                if (dst_assets / "image_manifest.json").is_file():
                    pre_imgs = {p.name.casefold() for p in images_dir.iterdir() if p.is_file()} if images_dir.is_dir() else set()
                    images_dir.mkdir(parents=True, exist_ok=True)
                    occupied = {p.name.casefold() for p in images_dir.iterdir() if p.is_file()} | reserved_lineage
                    with redirect_stdout(sys.stderr):
                        rename_map = manager._propagate_image_assets(dst_assets, images_dir, occupied)
                    if rename_map:
                        from .imported_images import register_images

                        staged_map = {new_name: dst_assets / orig for orig, new_name in rename_map.items()}
                        register_images(child_path, staged_map)
                        _relocate_reserved_collisions(images_dir, pre_imgs, reserved_lineage)
                        reserved_image_names.update(
                            p.name.casefold() for p in images_dir.iterdir() if p.is_file()
                        )

            dst_md.write_text(md_text, encoding="utf-8")
            for sidecar_suffix in (".conversion_profile.json", ".facts.json"):
                sidecar = sup.with_name(f"{sup.stem}{sidecar_suffix}")
                if sidecar.is_file():
                    sidecar_dst = sources_dir / f"{new_stem}{sidecar_suffix}"
                    if sidecar_dst.exists():
                        raise RuntimeError(f"Refusing to overwrite existing sidecar: {sidecar_dst.name}")
                    sidecar_dst.write_bytes(_read_bytes_nofollow(sidecar))
                    companions.append(f"sources/{sidecar_dst.name}")

            rel = f"sources/{dst_md.name}"
            if _SPEAKER_NOTES_HEADING_RE.search(md_text):
                review.append({
                    "item": rel,
                    "issue": "source_contains_speaker_notes",
                    "disposition": "exclude_unauthorized_notes",
                })
            if _HIDDEN_SLIDE_MARKER_RE.search(md_text):
                review.append({
                    "item": rel,
                    "issue": "source_contains_hidden_slides",
                    "disposition": "exclude_hidden_slides",
                })
            records.append({
                "id": new_stem,
                "local": rel,
                "sha256": _sha256_file(dst_md),
                "companions": companions,
            })
            continue

        # H6: Reject non-convertible archive-only supplements (e.g. legacy .xls) upfront
        if suffix not in _CONSUMABLE_TEXT_SUFFIXES and suffix not in _CONVERTIBLE_DOC_SUFFIXES:
            hint = " Resave as .xlsx before adapting." if suffix == ".xls" else ""
            raise ValueError(
                f"Supplement {sup.name!r} ({suffix or 'no extension'}) is not directly consumable "
                f"or automatically convertible to Markdown.{hint}"
            )

        new_stem = _allocate_unique_stem(sup.stem, used_source_stems)
        prepared_file = prep_dir / f"{new_stem}{sup.suffix}"
        prepared_file.write_bytes(_read_bytes_nofollow(sup))
        convertible_batch.append((prepared_file, sup, suffix))

    if convertible_batch:
        from .cli import _has_usable_import

        pre_images = {p.name.casefold() for p in images_dir.iterdir() if p.is_file()} if images_dir.is_dir() else set()
        with _isolated_transcript_env(), redirect_stdout(sys.stderr):
            import_summary = manager.import_sources(
                str(child_path),
                [str(item[0]) for item in convertible_batch],
                copy=True,
                propagate_images=True,
            )

        conv_failures = import_summary.get("conversion_failures") or []
        skipped = import_summary.get("skipped") or []
        if conv_failures or skipped or not _has_usable_import(import_summary):
            failed_names = [Path(item).name for item in conv_failures] or [
                item.split(":", 1)[0].rsplit("/", 1)[-1] for item in skipped
            ]
            raise RuntimeError(
                "Supplement conversion/import failed for: "
                + (", ".join(failed_names) if failed_names else "requested supplement(s)")
            )

        # H6: Every convertible binary input MUST have produced a normalized Markdown file
        produced_md_stems = {Path(p).stem.casefold() for p in import_summary.get("markdown", [])}
        for prepared_file, orig_sup, suffix in convertible_batch:
            if suffix in _CONVERTIBLE_DOC_SUFFIXES and prepared_file.stem.casefold() not in produced_md_stems:
                raise RuntimeError(
                    f"Convertible supplement {orig_sup.name!r} produced no normalized Markdown output"
                )

        # H4: Relocate any converter-extracted images hitting reserved lineage names WITHOUT overwriting
        _relocate_reserved_collisions(images_dir, pre_images, reserved_lineage)

        # Flag hidden slides in PPTX supplements (M2) and track items to avoid duplicate review rows
        hidden_flagged_items: set[str] = set()
        for prepared_file, _orig_sup, suffix in convertible_batch:
            if suffix == ".pptx":
                hidden_slides = _detect_pptx_hidden_slides(prepared_file)
                if hidden_slides:
                    md_rel = f"sources/{prepared_file.stem}.md"
                    hidden_flagged_items.add(md_rel)
                    review.append({
                        "item": md_rel,
                        "issue": "source_contains_hidden_slides",
                        "hidden_slides": hidden_slides,
                        "disposition": "exclude_hidden_slides",
                    })

        seen_locals: set[str] = set()
        for key in ("markdown", "images"):
            for item_str in import_summary.get(key, []):
                item_path = Path(item_str)
                if item_path.is_file() and _is_within(item_path, child_path):
                    rel = item_path.resolve().relative_to(child_path.resolve()).as_posix()
                    if rel in seen_locals:
                        continue
                    seen_locals.add(rel)
                    if item_path.suffix.lower() in {".md", ".markdown"}:
                        md_text = item_path.read_text(encoding="utf-8", errors="replace")
                        if _SPEAKER_NOTES_HEADING_RE.search(md_text):
                            review.append({
                                "item": rel,
                                "issue": "source_contains_speaker_notes",
                                "disposition": "exclude_unauthorized_notes",
                            })
                        if rel not in hidden_flagged_items and _HIDDEN_SLIDE_MARKER_RE.search(md_text):
                            hidden_flagged_items.add(rel)
                            review.append({
                                "item": rel,
                                "issue": "source_contains_hidden_slides",
                                "disposition": "exclude_hidden_slides",
                            })
                    records.append({
                        "id": item_path.stem,
                        "local": rel,
                        "sha256": _sha256_file(item_path),
                    })
        for item_str in import_summary.get("archived", []):
            item_path = Path(item_str)
            if not item_path.is_file() or not _is_within(item_path, child_path):
                continue
            if item_path.name.endswith(".conversion_profile.json"):
                continue
            rel = item_path.resolve().relative_to(child_path.resolve()).as_posix()
            md_sibling = f"sources/{item_path.stem}.md"
            if rel in seen_locals or md_sibling in seen_locals:
                continue
            seen_locals.add(rel)
            records.append({
                "id": item_path.stem,
                "local": rel,
                "sha256": _sha256_file(item_path),
            })

    return records, review


def _rebase_staging_paths_in_analysis(staged_child: Path, projected_child: Path) -> None:
    """Replace temporary staging paths in PPTX intake analysis JSONs with final destination paths (#6)."""
    analysis_dir = staged_child / "analysis"
    if not analysis_dir.is_dir():
        return
    old_abs = str(staged_child.resolve())
    old_posix = staged_child.resolve().as_posix()
    new_abs = str(projected_child.resolve())
    new_posix = projected_child.resolve().as_posix()

    def replace_str(value: Any) -> Any:
        if isinstance(value, str):
            updated = value.replace(old_abs, new_abs).replace(old_posix, new_posix)
            return updated
        if isinstance(value, list):
            return [replace_str(item) for item in value]
        if isinstance(value, dict):
            return {k: replace_str(v) for k, v in value.items()}
        return value

    for json_file in sorted(analysis_dir.glob("*.json")):
        if json_file.name == "adaptation.json" or json_file.is_symlink() or not json_file.is_file():
            continue
        try:
            payload = json.loads(json_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        rebased = replace_str(payload)
        if rebased != payload:
            write_atomic_json(json_file, rebased, indent=2)


def _refresh_child_image_analysis(child_path: Path) -> None:
    """Run analyze_images ONCE after all assets, manifests, and supplements are staged (M4/M5)."""
    images_dir = child_path / "images"
    if not images_dir.is_dir():
        return
    has_images = any(
        p.is_file()
        and p.name.casefold() not in _RESERVED_IMAGE_METADATA_FILES
        and p.suffix.lower() in _IMAGE_SUFFIXES
        for p in images_dir.iterdir()
    )
    if not has_images:
        return

    import analyze_images  # lazy import (M5)

    with redirect_stdout(None):
        rows = analyze_images.analyze_images(str(images_dir))
    if not rows:
        return

    rows_by_name = {
        str(row["filename"]).casefold(): row
        for row in rows
        if isinstance(row.get("filename"), str)
    }
    prov_path = images_dir / "image_sources.json"
    if prov_path.is_file():
        with directory_write_lock(images_dir, lock_name=".image-sources.lock"):
            payload, err = read_image_sources_manifest(prov_path)
            if err:
                raise RuntimeError(err)
            changed = False
            for item in payload["items"]:
                row = rows_by_name.get(item["filename"].casefold())
                if (
                    row is not None
                    and row.get("ratio_source") == "native"
                    and ("width" not in item or "height" not in item)
                ):
                    item["width"] = row["width"]
                    item["height"] = row["height"]
                    changed = True
            if changed:
                write_atomic_json(prov_path, payload, indent=2)

    analysis_dir = child_path / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    with redirect_stdout(None):
        analyze_images.save_csv(
            sorted(rows, key=lambda item: str(item.get("filename", ""))),
            analysis_dir / "image_analysis.csv",
        )


def adapt_project(
    manager: ProjectManager,
    parent_path: Path,
    target_format: str,
    *,
    purpose: str | None = None,
    dry_run: bool = False,
    name: str | None = None,
    base_dir: Path | None = None,
    sources: list[str] | None = None,
    all_sources: bool = False,
    assets: list[str] | None = None,
    all_assets: bool = False,
    icons: list[str] | None = None,
    all_icons: bool = False,
    supplements: list[str] | None = None,
    expect_digest: str | None = None,
) -> dict[str, Any]:
    """Inspect a parent project or atomically create an isolated adapted child workspace."""
    if all_sources and sources:
        raise ValueError("--all-sources cannot be combined with --source")
    if all_assets and assets:
        raise ValueError("--all-assets cannot be combined with --asset")
    if all_icons and icons:
        raise ValueError("--all-icons cannot be combined with --icon")

    if dry_run:
        return inspect_parent_for_adaptation(parent_path, target_format, purpose=purpose)

    # H1: Require --expect on create and parse provenance strictly from the verified snapshot bytes
    if expect_digest is None or not expect_digest.strip():
        raise ValueError(
            "--expect <input_digest> is required when creating an adapted child project. "
            "Run adapt --dry-run --json first and pass its input_digest."
        )

    parent = _validate_parent_project(parent_path)
    normalized_format, target_info = _resolve_target_format(target_format)
    resolved_purpose = (purpose or "").strip() or _DEFAULT_PURPOSE_BY_FORMAT.get(
        normalized_format, "adapted"
    )

    expected_digest = expect_digest.strip().lower()
    snapshot_digest, snapshot_hashes, captured = _compute_input_digest(
        parent,
        capture_rels=frozenset({"images/image_sources.json", "images/image_manifest.json"}),
    )
    if expected_digest != snapshot_digest:
        raise ValueError(
            f"Parent project changed since dry-run inventory: expected {expected_digest}, "
            f"got {snapshot_digest}. Rerun adapt --dry-run to inspect the updated parent."
        )

    provenance_by_name, provenance_error, manifest_by_name = _load_parent_metadata_from_snapshot(
        parent, captured
    )
    if provenance_error:
        raise RuntimeError(
            f"Parent image provenance is invalid: {provenance_error}. "
            "Repair parent images/image_sources.json before adapting."
        )

    svg_obs = _observe_svgs(parent)
    parent_sources, _source_gaps = _scan_parent_sources(parent)
    parent_assets, _asset_gaps = _scan_parent_assets(
        parent, provenance_by_name, manifest_by_name, svg_obs["image_usage"]
    )
    parent_icons = _scan_parent_icons(parent)
    parent_format = _detect_parent_format(parent, svg_obs["viewbox"])
    has_design_spec = any(_is_eligible_regular_file(parent, parent / n) for n in _DESIGN_SPEC_NAMES)
    visual_basis = "svg_output" if svg_obs["page_count"] > 0 else ("design_spec" if has_design_spec else "none")

    effective_base_dir = (base_dir if base_dir is not None else manager.base_dir).resolve()
    child_name = (name or "").strip() or _default_child_name(
        parent, normalized_format, resolved_purpose
    )
    if (
        not child_name
        or child_name in {".", ".."}
        or Path(child_name).is_absolute()
        or "/" in child_name
        or "\\" in child_name
    ):
        raise ValueError("Child project --name must be a single, non-absolute directory name")

    projected_child = _project_child_path(effective_base_dir, child_name, normalized_format)
    if not _is_within(projected_child, effective_base_dir):
        raise ValueError(f"Child project path escapes destination base directory: {effective_base_dir}")
    if _paths_overlap(projected_child, parent) or _is_within(effective_base_dir, parent):
        raise ValueError(
            f"Child project ({projected_child}) and parent project ({parent}) must not overlap or nest"
        )
    if projected_child.exists() or projected_child.is_symlink():
        raise FileExistsError(
            f"Target child project already exists and will not be overwritten: {projected_child}"
        )

    ambiguous_asset_names = {
        item["filename"].casefold()
        for item in parent_assets
        if "case_ambiguous_asset" in item["flags"]
    }

    selected_source_paths: list[Path] = []
    if all_sources:
        selected_source_paths = [parent / entry["rel_path"] for entry in parent_sources]
    else:
        for raw in sources or []:
            selected_source_paths.append(
                _validate_parent_relative_file(parent, raw, "sources", "--source")
            )

    selected_asset_paths: list[Path] = []
    if all_assets:
        if ambiguous_asset_names:
            raise ValueError(
                "Parent images/ contains case-ambiguous filenames; resolve ambiguity before --all-assets"
            )
        selected_asset_paths = [parent / entry["rel_path"] for entry in parent_assets]
    else:
        for raw in assets or []:
            candidate = _validate_parent_relative_file(
                parent, raw, "images", "--asset", top_level_only=True
            )
            if candidate.name.casefold() in _RESERVED_IMAGE_METADATA_FILES:
                raise ValueError(f"Metadata file cannot be selected as --asset: {raw!r}")
            if candidate.suffix.lower() not in _IMAGE_SUFFIXES:
                raise ValueError(f"Unsupported image asset suffix for --asset: {raw!r}")
            if candidate.name.casefold() in ambiguous_asset_names:
                raise ValueError(
                    f"Selected --asset {raw!r} collides case-insensitively with another file in parent images/"
                )
            selected_asset_paths.append(candidate)

    selected_icon_paths: list[Path] = []
    if all_icons:
        selected_icon_paths = [parent / entry["rel_path"] for entry in parent_icons]
    else:
        for raw in icons or []:
            candidate = _validate_parent_relative_file(parent, raw, "icons", "--icon")
            if candidate.suffix.lower() != ".svg":
                raise ValueError(f"Icon selection must be an .svg file: {raw!r}")
            selected_icon_paths.append(candidate)

    validated_supplements = _validate_supplements(supplements or [], parent, projected_child)

    # B3: Stage completely in an exclusive sibling temp directory before shared-mutex atomic publish
    from .cli import _project_import_lock

    effective_base_dir.mkdir(parents=True, exist_ok=True)
    staging_parent = Path(
        tempfile.mkdtemp(prefix=f".{projected_child.name}.adapt-staging.", dir=str(effective_base_dir))
    )
    try:
        with _isolated_transcript_env(), redirect_stdout(sys.stderr):
            staged_path_str = manager.init_project(
                child_name,
                normalized_format,
                base_dir=str(staging_parent),
                quick_generate=True,
            )
        staged_child = Path(staged_path_str).resolve()
        if staged_child.name != projected_child.name:
            raise RuntimeError(
                f"Staged directory name {staged_child.name!r} mismatched expected {projected_child.name!r}"
            )

        copied_parent_hashes: dict[str, str] = {}
        copied_sources, source_review = _copy_selected_sources(
            parent, staged_child, selected_source_paths, copied_parent_hashes
        )
        copied_assets, asset_review, reserved_lineage = _copy_selected_assets_and_provenance(
            parent,
            staged_child,
            selected_asset_paths,
            provenance_by_name,
            manifest_by_name,
            ambiguous_asset_names,
            copied_parent_hashes,
            copied_parent_hashes,
        )
        copied_icons = _copy_selected_icons(
            parent, staged_child, selected_icon_paths, copied_parent_hashes
        )
        supplement_records, supplement_review = _import_supplements_cleanly(
            manager, staged_child, staging_parent, validated_supplements, reserved_lineage
        )

        # M4: Analyze images ONCE after all parent manifests, assets, and supplements are merged
        _refresh_child_image_analysis(staged_child)

        # H4: Re-verify final child image_sources.json integrity before publishing
        child_prov_path = staged_child / "images" / "image_sources.json"
        if child_prov_path.exists():
            _prov_doc, prov_err = read_image_sources_manifest(child_prov_path)
            if prov_err:
                raise RuntimeError(f"Final child image provenance validation failed: {prov_err}")

        # #6: Rebase any staging absolute paths written by PPTX intake before moving
        _rebase_staging_paths_in_analysis(staged_child, projected_child)

        # H1/H5: Re-verify parent digest AND verify final child files still match recorded hashes BEFORE publishing
        post_digest, _post_hashes, _post_cap = _compute_input_digest(parent)
        if post_digest != expected_digest:
            raise ValueError(
                f"Parent project drifted during staging (expected {expected_digest}, got {post_digest}); "
                "aborted without publishing child project."
            )
        for rel_path, copied_sha in copied_parent_hashes.items():
            if snapshot_hashes.get(rel_path) != copied_sha:
                raise ValueError(
                    f"Copied parent file {rel_path!r} hash drifted from verified snapshot; "
                    "aborted without publishing child project."
                )
            staged_target = staged_child / rel_path
            if not staged_target.is_file() or _sha256_file(staged_target) != copied_sha:
                raise RuntimeError(
                    f"Staged child file {rel_path!r} was modified or overwritten during merge; aborted."
                )

        review = [*source_review, *asset_review, *supplement_review]
        if not copied_sources and not supplement_records and parent_sources:
            review.append({
                "item": "sources/",
                "issue": "no_parent_sources_selected",
                "disposition": "explicit_selection_only",
            })

        adaptation_doc = {
            "schema": ADAPTATION_SCHEMA,
            "created_at": utc_timestamp(),
            "parent": {
                "kind": "project",
                "id": parent.name,
                "format": parent_format,
                "viewbox": svg_obs["viewbox"],
                "page_count": svg_obs["page_count"],
                "revision": expected_digest,
                "visual_basis": visual_basis,
            },
            "target": {
                "id": projected_child.name,
                "format": normalized_format,
                "dimensions": target_info["dimensions"],
                "viewbox": target_info["viewbox"],
                "purpose": resolved_purpose,
                "default_static": normalized_format not in _DYNAMIC_FORMATS,
            },
            "sources": copied_sources,
            "supplements": supplement_records,
            "observations": svg_obs["observations"],
            "assets": copied_assets,
            "icons": copied_icons,
            "uses": [],
            "review": review,
            "output": {
                "status": "prepared",
                "verified_revision": None,
            },
        }
        receipt_path = staged_child / "analysis" / "adaptation.json"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic_json(receipt_path, adaptation_doc, indent=2)

        try:
            append_note(
                str(staged_child),
                f"Project adapted: parent={parent.name}; "
                f"format={normalized_format}; purpose={resolved_purpose}; "
                f"digest={expected_digest[:12]}",
            )
        except OSError as exc:
            print(f"[WARN] Workflow audit unavailable: {exc}", file=sys.stderr)

        # Shared mutex with init_project + strict no-overwrite atomic rename (B3)
        with _project_import_lock(effective_base_dir):
            if projected_child.exists() or projected_child.is_symlink():
                raise FileExistsError(
                    f"Target child project already exists and will not be overwritten: {projected_child}"
                )
            os.rename(staged_child, projected_child)
    finally:
        shutil.rmtree(staging_parent, ignore_errors=True)

    final_child = projected_child.resolve()
    final_receipt = final_child / "analysis" / "adaptation.json"
    return {
        "schema": ADAPTATION_SCHEMA,
        "dry_run": False,
        "status": "prepared",
        "project_path": final_child.as_posix(),
        "adaptation_receipt": final_receipt.as_posix(),
        "input_digest": expected_digest,
        "parent": adaptation_doc["parent"],
        "target": adaptation_doc["target"],
        "copied": {
            "sources": len(copied_sources),
            "supplements": len(supplement_records),
            "assets": len(copied_assets),
            "icons": len(copied_icons),
        },
        "review": review,
        "next_commands": next_commands_hint(str(final_child), "author"),
    }


def _resolve_locator_digest(child: Path, source_rel: str, locator: str) -> str:
    """Validate locator inside child source file and compute deterministic span SHA-256."""
    source_path = child / source_rel
    if not _is_eligible_regular_file(child, source_path):
        raise ValueError(f"Referenced source file is missing or invalid: {source_rel!r}")

    if locator.startswith("fact:"):
        fact_id = locator[len("fact:"):].strip()
        if not fact_id:
            raise ValueError("fact: locator must specify a non-empty fact ID")
        facts_path = source_path.with_name(f"{source_path.stem}.facts.json")
        if not _is_eligible_regular_file(child, facts_path):
            raise ValueError(f"Companion facts file not found for {source_rel!r}: {facts_path.name}")
        facts_payload = json.loads(_read_bytes_nofollow(facts_path).decode("utf-8"))
        facts_list = facts_payload.get("facts") if isinstance(facts_payload, dict) else None
        if not isinstance(facts_list, list):
            raise ValueError(f"Invalid facts JSON structure in {facts_path.name}")
        for entry in facts_list:
            if isinstance(entry, dict) and str(entry.get("id") or entry.get("fact_id") or "") == fact_id:
                canonical = json.dumps(entry, ensure_ascii=False, sort_keys=True)
                return _sha256_bytes(canonical.encode("utf-8"))
        raise ValueError(f"Fact ID {fact_id!r} not found in {facts_path.name}")

    lines = _read_bytes_nofollow(source_path).decode("utf-8", errors="replace").splitlines()
    line_match = _LINE_LOCATOR_RE.fullmatch(locator.strip())
    if line_match:
        start = int(line_match.group(1))
        end = int(line_match.group(2)) if line_match.group(2) else start
        if end < start or start < 1 or end > len(lines):
            raise ValueError(
                f"Line locator {locator!r} out of range for {source_rel!r} (1..{len(lines)})"
            )
        span_text = "\n".join(lines[start - 1:end])
        return _sha256_bytes(span_text.encode("utf-8"))

    if locator.startswith("heading:"):
        heading = locator[len("heading:"):].strip()
        if not heading:
            raise ValueError("heading: locator must specify a non-empty heading")
        for line in lines:
            if re.match(r"^#{1,6}\s+", line) and heading in line:
                return _sha256_bytes(line.strip().encode("utf-8"))
        raise ValueError(f"Heading {heading!r} not found in {source_rel!r}")

    raise ValueError(
        f"Unsupported locator {locator!r}; use L<n>, L<n>-L<m>, fact:<id>, or heading:<text>"
    )


def verify_adaptation_contract_digest(project: Path) -> str:
    """Validate adaptation.json target canvas, slide pages, and live uses spans (H7/H8)."""
    project_resolved = project.resolve()
    # Strictly validates target.format and unlinked regular file
    adaptation_canvas(project_resolved, strict=True)
    receipt_path = project_resolved / "analysis" / "adaptation.json"
    doc = json.loads(_read_bytes_nofollow(receipt_path).decode("utf-8"))

    svg_dir = project_resolved / "svg_output"
    svgs = [
        p for p in discover_slide_svgs(svg_dir)
        if _is_eligible_regular_file(project_resolved, p)
    ] if svg_dir.is_dir() and not svg_dir.is_symlink() else []
    valid_pages = {f"P{i:02d}" for i in range(1, len(svgs) + 1)}

    uses = doc.get("uses", [])
    if not isinstance(uses, list):
        raise ValueError("analysis/adaptation.json uses must be an array")

    has_text_sources = any(
        isinstance(item, dict)
        and str(item.get("local") or "").startswith("sources/")
        and Path(str(item.get("local") or "")).suffix.lower() in _CONSUMABLE_TEXT_SUFFIXES
        for bucket in ("sources", "supplements")
        for item in doc.get(bucket, [])
    )
    if not has_text_sources:
        sources_dir = project_resolved / "sources"
        if sources_dir.is_dir() and not sources_dir.is_symlink():
            has_text_sources = any(
                _is_eligible_regular_file(project_resolved, p)
                and p.suffix.lower() in _CONSUMABLE_TEXT_SUFFIXES
                and not p.name.endswith((".facts.json", ".conversion_profile.json"))
                for p in sources_dir.rglob("*")
            )
    if has_text_sources and not uses:
        raise ValueError(
            "analysis/adaptation.json has text/Markdown sources but uses[] is empty; "
            "run project_manager.py adapt-uses before verification or publishing"
        )

    for idx, entry in enumerate(uses):
        if not isinstance(entry, dict):
            raise ValueError(f"analysis/adaptation.json uses[{idx}] must be an object")
        local = str(entry.get("local") or "").strip()
        locator = str(entry.get("locator") or "").strip()
        recorded_sha = str(entry.get("span_sha256") or "").strip().lower()
        pages = entry.get("pages")
        if not local or not locator or not recorded_sha:
            raise ValueError(f"analysis/adaptation.json uses[{idx}] is missing local/locator/span_sha256")
        if not isinstance(pages, list) or not pages:
            raise ValueError(f"analysis/adaptation.json uses[{idx}].pages must be non-empty")
        for page in pages:
            page_str = str(page).strip().upper()
            if page_str not in valid_pages:
                raise ValueError(
                    f"analysis/adaptation.json uses[{idx}] references deleted or missing slide {page_str!r} "
                    f"(current slides: {sorted(valid_pages)}); update adapt-uses and re-verify"
                )
        live_sha = _resolve_locator_digest(project_resolved, local, locator)
        if live_sha != recorded_sha:
            raise ValueError(
                f"Cited source span drifted since verification ({local}@{locator}): "
                "re-run adapt-uses and quick-verify before publishing"
            )

    # Hash everything except the mutable output lifecycle section
    contract_view = {k: v for k, v in doc.items() if k != "output"}
    canonical = json.dumps(contract_view, ensure_ascii=False, sort_keys=True)
    return _sha256_bytes(canonical.encode("utf-8"))


def record_adaptation_uses(
    child_path: Path,
    uses_entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """Validate and atomically record page-level source uses under analysis dir lock (H8)."""
    from .cli import _project_import_lock

    child = child_path.resolve()
    analysis_dir = child / "analysis"
    receipt_path = analysis_dir / "adaptation.json"
    if not _is_eligible_regular_file(child, receipt_path):
        raise FileNotFoundError(f"Adaptation receipt not found: {receipt_path}")
    if not isinstance(uses_entries, list) or not uses_entries:
        raise ValueError("uses payload must be a non-empty JSON array")

    with _project_import_lock(analysis_dir):
        doc = json.loads(_read_bytes_nofollow(receipt_path).decode("utf-8"))
        if not isinstance(doc, dict) or doc.get("schema") != ADAPTATION_SCHEMA:
            raise ValueError(f"Unsupported adaptation receipt schema in {receipt_path}")

        # Collect all known child sources: recorded sources/supplements PLUS any later-imported child/sources/*
        by_local: dict[str, str] = {}  # local_rel -> canonical_id
        by_id: dict[str, list[str]] = {}
        for bucket in ("sources", "supplements"):
            for item in doc.get(bucket, []):
                if not isinstance(item, dict):
                    continue
                local = str(item.get("local") or "").strip()
                if not local or not local.startswith("sources/"):
                    continue
                src_id = str(item.get("id") or Path(local).stem)
                if local not in by_local:
                    by_local[local] = src_id
                    by_id.setdefault(src_id, []).append(local)

        sources_dir = child / "sources"
        if sources_dir.is_dir() and not sources_dir.is_symlink():
            for path in sorted(sources_dir.rglob("*"), key=lambda p: p.relative_to(child).as_posix()):
                if not _is_eligible_regular_file(child, path):
                    continue
                if path.name.endswith((".facts.json", ".conversion_profile.json")):
                    continue
                local = path.relative_to(child).as_posix()
                if local not in by_local:
                    by_local[local] = path.stem
                    by_id.setdefault(path.stem, []).append(local)

        svg_dir = child / "svg_output"
        svgs = [
            p for p in discover_slide_svgs(svg_dir)
            if _is_eligible_regular_file(child, p)
        ] if svg_dir.is_dir() and not svg_dir.is_symlink() else []
        valid_pages = {f"P{i:02d}" for i in range(1, len(svgs) + 1)}

        validated: list[dict[str, Any]] = []
        pages_covered: set[str] = set()
        sources_covered: set[str] = set()

        for idx, entry in enumerate(uses_entries):
            if not isinstance(entry, dict):
                raise ValueError(f"uses[{idx}] must be an object")
            raw_source = str(entry.get("source") or "").strip().replace("\\", "/")
            if raw_source in by_local:
                source_rel = raw_source
                canonical_id = by_local[source_rel]
            elif raw_source in by_id:
                matches = by_id[raw_source]
                if len(matches) > 1:
                    raise ValueError(
                        f"uses[{idx}].source {raw_source!r} is ambiguous across {matches}; "
                        "specify the exact project-relative path (e.g. 'sources/tea.md')"
                    )
                source_rel = matches[0]
                canonical_id = raw_source
            else:
                raise ValueError(
                    f"uses[{idx}].source {raw_source!r} is not a known source in this child project"
                )

            locator = str(entry.get("locator") or "").strip()
            if not locator:
                raise ValueError(f"uses[{idx}].locator must be non-empty")
            computed_sha = _resolve_locator_digest(child, source_rel, locator)
            supplied_sha = entry.get("span_sha256")
            if supplied_sha is not None and str(supplied_sha).strip():
                if str(supplied_sha).strip().lower() != computed_sha:
                    raise ValueError(
                        f"uses[{idx}].span_sha256 mismatch for {source_rel}@{locator}: "
                        f"expected {computed_sha}, got {supplied_sha}"
                    )

            raw_pages = entry.get("pages")
            if not isinstance(raw_pages, list) or not raw_pages:
                raise ValueError(f"uses[{idx}].pages must be a non-empty list of page keys (e.g. ['P01'])")
            normalized_pages: list[str] = []
            for page in raw_pages:
                page_str = str(page).strip().upper()
                if not _PAGE_KEY_RE.fullmatch(page_str):
                    raise ValueError(f"uses[{idx}].pages contains malformed page key {page!r}")
                if page_str not in valid_pages:
                    raise ValueError(
                        f"uses[{idx}].pages references non-existent slide {page_str!r} "
                        f"(available: {sorted(valid_pages)})"
                    )
                if page_str not in normalized_pages:
                    normalized_pages.append(page_str)
                pages_covered.add(page_str)

            record: dict[str, Any] = {
                "source": canonical_id,
                "local": source_rel,
                "locator": locator,
                "span_sha256": computed_sha,
                "pages": normalized_pages,
            }
            aspect = str(entry.get("aspect") or "").strip()
            if aspect:
                record["aspect"] = aspect
            validated.append(record)
            sources_covered.add(source_rel)

        doc["uses"] = validated
        output = doc.get("output") if isinstance(doc.get("output"), dict) else {}
        if output.get("status") in {"verified", "published"}:
            output["status"] = "stale"
            output.pop("published_pptx", None)
            output["updated_at"] = utc_timestamp()
            doc["output"] = output
        write_atomic_json(receipt_path, doc, indent=2)

    return {
        "schema": ADAPTATION_SCHEMA,
        "adaptation_receipt": receipt_path.as_posix(),
        "recorded_count": len(validated),
        "pages_covered": sorted(pages_covered),
        "sources_covered": sorted(sources_covered),
    }


def update_adaptation_output_status(
    project: Path,
    *,
    status: str,
    verified_revision: str | None = None,
    published_pptx: str | None = None,
    locked: bool = False,
) -> bool:
    """Update output lifecycle status in analysis/adaptation.json under directory lock (H8/#5)."""
    from .cli import _project_import_lock

    project_resolved = project.resolve()
    analysis_dir = project_resolved / "analysis"
    receipt_path = analysis_dir / "adaptation.json"
    if not receipt_path.exists() and not receipt_path.is_symlink():
        return False
    if not _is_eligible_regular_file(project_resolved, receipt_path):
        raise RuntimeError(f"Adaptation receipt must be an unlinked regular file: {receipt_path}")

    def _apply() -> bool:
        try:
            doc = json.loads(_read_bytes_nofollow(receipt_path).decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Cannot read {receipt_path}: {exc}") from exc
        if not isinstance(doc, dict) or doc.get("schema") != ADAPTATION_SCHEMA:
            raise RuntimeError(f"Unsupported adaptation schema in {receipt_path}")
        output = doc.get("output") if isinstance(doc.get("output"), dict) else {}
        output["status"] = status
        if verified_revision is not None:
            output["verified_revision"] = verified_revision
        if status == "verified":
            output.pop("published_pptx", None)
        elif published_pptx is not None:
            output["published_pptx"] = published_pptx
        output["updated_at"] = utc_timestamp()
        doc["output"] = output
        write_atomic_json(receipt_path, doc, indent=2)
        return True

    if locked:
        return _apply()
    with _project_import_lock(analysis_dir):
        return _apply()


def format_adaptation_result(receipt: dict[str, Any]) -> str:
    """Render a compact human-readable summary for dry-run or child creation."""
    if receipt.get("dry_run"):
        parent = receipt["parent"]
        target = receipt["target"]
        lines = [
            f"[DRY-RUN] Adaptation inventory for {parent['id']} -> {target['format']} ({target['dimensions']})",
            f"  Purpose: {target['purpose']} | Default static: {'yes' if target['default_static'] else 'no'}",
            f"  Input digest: {receipt['input_digest']}",
            f"  Parent basis: {parent['visual_basis']} ({parent['page_count']} slides, format={parent['format']})",
            f"  Selectable sources: {len(receipt['sources'])} | Candidate assets: {len(receipt['assets'])} | Icons: {len(receipt['icons']['files'])}",
        ]
        if receipt["sources"]:
            lines.append("  Sources:")
            for src in receipt["sources"][:10]:
                comp = f" (+{len(src['companions'])} companion)" if src["companions"] else ""
                lines.append(f"    - {src['rel_path']}{comp}")
        if receipt["assets"]:
            lines.append("  Assets:")
            for asset in receipt["assets"][:15]:
                dims = f"{asset['width']}x{asset['height']}" if asset["width"] and asset["height"] else "unknown"
                flags = f" [{', '.join(asset['flags'])}]" if asset["flags"] else ""
                lines.append(
                    f"    - {asset['rel_path']} ({dims}, provider={asset['provider'] or 'untracked'}){flags}"
                )
        if receipt["gaps"]:
            lines.append("  Gaps / review flags:")
            for gap in receipt["gaps"][:10]:
                lines.append(f"    - {gap['code']}: {gap.get('message') or gap.get('item', '')}")
        return "\n".join(lines)

    copied = receipt["copied"]
    lines = [
        f"[OK] Adapted child project prepared: {receipt['project_path']}",
        f"  Target: {receipt['target']['format']} ({receipt['target']['dimensions']}, purpose={receipt['target']['purpose']})",
        f"  Receipt: {receipt['adaptation_receipt']}",
        f"  Copied: sources={copied['sources']}, supplements={copied['supplements']}, assets={copied['assets']}, icons={copied['icons']}",
    ]
    if receipt.get("review"):
        lines.append(f"  Review flags: {len(receipt['review'])} (inspect analysis/adaptation.json)")
    lines.append(f"  {receipt['next_commands']}")
    return "\n".join(lines)


if __name__ == "__main__" and any(arg in {"-h", "--help", "help"} for arg in sys.argv[1:]):
    print(__doc__)
    raise SystemExit(0)
