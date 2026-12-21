"""CLI entry point for svg_to_pptx."""

from __future__ import annotations

import argparse
import base64
import binascii
import copy
import hashlib
import io
import json
import math
import posixpath
import re
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from attribution_guard import require_skill_integrity  # noqa: E402
from authoring_roundtrip import (  # noqa: E402
    AuthoringRoundtripError,
    RoundtripPage,
    is_flat_authoring_bundle,
    materialize_flat_authoring_roundtrip,
    roundtrip_source_fingerprint,
)
from console_encoding import configure_utf8_stdio  # noqa: E402
from delivery_artifacts import file_sha256 as _path_sha256, write_atomic_json  # noqa: E402
from language_tags import (  # noqa: E402
    LanguageTagError,
    normalize_language_tag,
)
from pptx_embedded_fonts import (  # noqa: E402
    EmbeddedFontBundle,
    EmbeddedFontError,
    load_embedded_font_bundle,
)
from pptx_ooxml.ooxml import (  # noqa: E402
    C14_NS,
    C16_NS,
    C16R2_NS,
    CT_NS,
    MC_NS,
    NS,
    P14_NS,
)
from pptx_animations import (  # noqa: E402
    ANIMATIONS,
    after_effect_requires_click,
    animation_seconds_to_milliseconds,
    normalize_animation_effect,
    normalize_animation_trigger,
    read_slide_click_dependencies,
)
from pptx_transitions import (  # noqa: E402
    DEFAULT_TRANSITION_DURATION,
    LEGACY_TRANSITION_KEYS,
    NATIVE_TRANSITION_KEYS,
    normalize_transition_effect_request,
    validate_seconds,
)
from pptx_workspace import (  # noqa: E402
    AUTHORING_SVG_FLAT_DIR,
    ROUNDTRIP_MANIFEST_PATH,
    ROUNDTRIP_PAGE_PLAN_PATH,
    WorkspaceResourceSpec,
    conversion_report_path,
    load_roundtrip_manifest,
    native_structure_path,
    slide_animation_config_sha256,
    source_pptx_path,
    validate_roundtrip_output_path,
    workspace_resource_specs,
)
from project_management.spec_blocks import outline_mode  # noqa: E402
from slide_roster import discover_slide_svgs  # noqa: E402

configure_utf8_stdio()

if __package__ in {None, ''}:
    import types

    package = types.ModuleType('svg_to_pptx')
    package.__path__ = [str(Path(__file__).resolve().parent)]  # type: ignore[attr-defined]
    sys.modules.setdefault('svg_to_pptx', package)
    __package__ = 'svg_to_pptx'

from .dimensions import CANVAS_FORMATS, NAMESPACES, get_project_info
from .discovery import NotesFileReadError, find_notes_files, find_svg_files
from . import export_artifacts
from .export_artifacts import svg_source_fingerprint as _svg_source_fingerprint
from .builder import RoundtripSlidePatch, create_pptx_with_native_svg
from ..native_objects import (
    native_fallback_kind,
    native_object_projection_warnings,
    native_replacement_kind,
    native_replacement_status,
)
from ..native_objects.marker_attributes import native_json_is_authoritative
from ..native_objects.marker_common import (
    CHART_REL_TYPE,
    CHART_URI,
    CHARTEX_REL_TYPE,
    CHARTEX_URI,
    PACKAGE_REL_TYPE,
)
from ..native_objects.marker_status import (
    collect_active_native_markers,
    native_marker_release_block_reason,
    reconcile_design_spec_native_ready,
)
from ..drawingml.theme_colors import (
    ThemeColorError,
    ThemeColorSpec,
    resolve_project_colors,
)
from ..drawingml.context import (
    TEXT_FLOW_PRESERVE,
    TEXT_FLOW_REFLOW,
    TEXT_FLOW_SPLIT,
)
from ..drawingml.theme_fonts import (
    ThemeFontError,
    ThemeFontFace,
    ThemeFontSpec,
    infer_master_text_style_spec,
    load_theme_font_spec_from_pages,
    resolve_master_text_style,
    resolve_project_typography,
)
from ..drawingml.utils import unsafe_exported_font_faces
from .narration import (
    DEFAULT_NARRATION_START_FLOOR,
    NARRATION_EXTENSIONS,
    find_narration_files,
    probe_audio_duration,
)
from .template_structure import (
    PptxStructureLock,
    SOURCE_THEMES_FILENAME,
    TemplateStructureError,
    load_native_structure_contract,
    load_pptx_structure_lock,
    load_template_source_themes,
    parse_optional_layout_slides,
    parse_template_slides,
    structured_layout_definition_files,
    template_lock_errors,
    template_prototype_errors,
)
from ..animation_config import (
    load_animation_config,
    ordered_animation_effects,
    resolve_morph_pairs,
    resolve_slide_animation_config,
    scan_svg_targets,
    validate_animation_config,
    validate_animation_config_errors,
    validate_transition_config,
)
def _as_dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _project_name(project_path: Path) -> str:
    try:
        return get_project_info(str(project_path)).get('name', project_path.name)
    except Exception:
        return project_path.name


def _roundtrip_slide_parts(
    row: dict[str, object],
    *,
    include_structure: bool,
) -> set[str]:
    """Return package owners that make one semantic sidecar slide-relevant."""
    keys = ["sourcePart"]
    if include_structure:
        keys.extend(["layoutPart", "masterPart"])
    parts = {
        str(row[key])
        for key in keys
        if isinstance(row.get(key), str) and row.get(key)
    }
    note = row.get("notes")
    if isinstance(note, dict) and isinstance(note.get("sourcePart"), str):
        parts.add(str(note["sourcePart"]))
    return parts


def _resource_owner_parts(item: dict[str, object]) -> set[str]:
    raw = item.get("ownerParts")
    if not isinstance(raw, list):
        raw = item.get("sourceParts")
    return {
        str(value)
        for value in raw or []
        if isinstance(value, str) and value
    }


def _resource_slide_indices(
    item: dict[str, object],
    slide_rows: dict[int, dict[str, object]],
    *,
    include_structure: bool,
) -> set[int]:
    owners = _resource_owner_parts(item)
    return {
        index
        for index, row in slide_rows.items()
        if owners & _roundtrip_slide_parts(
            row,
            include_structure=include_structure,
        )
    }


def _changed_roundtrip_resource_pages(
    resources: tuple[WorkspaceResourceSpec, ...],
    manifest: dict[str, object],
    pages: tuple[RoundtripPage, ...],
) -> dict[int, frozenset[str]]:
    """Map changed materialized resources to every referencing output page."""
    raw_slides = manifest.get("slides")
    if not isinstance(raw_slides, list):
        raise RuntimeError("Round-trip manifest slides must be an array")
    slide_rows = {
        int(row["index"]): row
        for row in raw_slides
        if isinstance(row, dict) and isinstance(row.get("index"), int)
    }
    affected: dict[int, set[str]] = {}
    for resource in resources:
        if not resource.changed:
            continue
        source_slides = {
            index
            for index, row in slide_rows.items()
            if set(resource.owner_parts) & _roundtrip_slide_parts(
                row,
                include_structure=True,
            )
        }
        for page in pages:
            if page.source_slide in source_slides:
                affected.setdefault(page.output_index, set()).add(
                    resource.workspace_path.as_posix()
                )
    return {
        index: frozenset(paths)
        for index, paths in affected.items()
    }


def _roundtrip_animation_config_for_pages(
    config: dict[str, object],
    pages: tuple[RoundtripPage, ...],
) -> dict[str, object]:
    """Key per-slide motion by output SVG stem, inheriting source rows for copies."""
    expanded = copy.deepcopy(config)
    raw_slides = expanded.get("slides")
    if not isinstance(raw_slides, dict):
        raise RuntimeError("Round-trip animation sidecar slides must be an object")
    output_slides: dict[str, object] = {}
    for page_index, page in enumerate(pages):
        output_stem = page.svg_stem
        source_stem = Path(page.source_svg_name).stem
        if output_stem in raw_slides:
            selected = copy.deepcopy(raw_slides[output_stem])
            row_origin = "declares"
        elif source_stem in raw_slides:
            selected = copy.deepcopy(raw_slides[source_stem])
            row_origin = "inherits"
        else:
            continue
        if isinstance(selected, dict):
            morph = selected.get("morph")
            if isinstance(morph, dict):
                original_from = morph.get("from")
                previous_page = pages[page_index - 1] if page_index else None
                previous_source_stem = (
                    Path(previous_page.source_svg_name).stem
                    if previous_page is not None
                    else None
                )
                if (
                    isinstance(original_from, str)
                    and original_from.strip()
                    and previous_page is not None
                    and original_from == previous_page.svg_stem
                ):
                    pass
                elif (
                    isinstance(original_from, str)
                    and original_from.strip()
                    and previous_page is not None
                    and original_from == previous_source_stem
                ):
                    morph["from"] = previous_page.svg_stem
                elif isinstance(original_from, str) and original_from.strip():
                    previous_label = (
                        f'"{previous_page.svg_stem}" from '
                        f'"{previous_source_stem}"'
                        if previous_page is not None
                        else "no previous output page"
                    )
                    raise RuntimeError(
                        f'Round-trip output page "{output_stem}" {row_origin} '
                        f'Morph from "{original_from}", but it follows '
                        f'{previous_label}; add an explicit animations.json '
                        f'row for "{output_stem}" that overrides morph.from '
                        'for this output adjacency, or remove that Morph row'
                    )
        output_slides[output_stem] = selected
    expanded["slides"] = output_slides
    return expanded


def _roundtrip_note_changed(
    project_path: Path,
    row: dict[str, object],
    page: RoundtripPage,
) -> bool:
    """Return whether one output page changes its inherited source notes."""
    relative = Path("notes") / f"{page.svg_stem}.md"
    output_note = project_path / relative
    if page.svg_name != page.source_svg_name:
        return output_note.is_file()

    note = row.get("notes")
    if note is None:
        return output_note.is_file()
    if not isinstance(note, dict):
        raise RuntimeError(
            f"Round-trip manifest slide {page.source_slide} notes metadata "
            "must be an object"
        )
    note_file = note.get("file")
    if not isinstance(note_file, str) or not note_file:
        raise RuntimeError(
            f"Round-trip manifest slide {page.source_slide} notes metadata "
            "must declare notes.file"
        )
    expected_file = relative.as_posix()
    if note_file != expected_file:
        raise RuntimeError(
            f"Round-trip manifest slide {page.source_slide} notes.file must be "
            f"{expected_file!r} for {page.svg_name}; got {note_file!r}"
        )
    expected_sha = note.get("sha256")
    if not isinstance(expected_sha, str):
        raise RuntimeError(
            f"Round-trip manifest slide {page.source_slide} notes metadata "
            "must declare notes.sha256"
        )
    return not output_note.is_file() or _path_sha256(output_note) != expected_sha


def _roundtrip_passthrough_candidates(
    project_path: Path,
    native_files: list[Path],
    pages: tuple[RoundtripPage, ...],
    *,
    source_dir: str,
    authoring_report: dict[str, object] | None,
    changed_resource_pages: frozenset[int],
) -> set[int]:
    """Return source slides whose visual and editable sidecars are unchanged."""
    manifest = load_roundtrip_manifest(project_path)
    if manifest is None or manifest.get('schema') != 'ppt-master.roundtrip-workspace.v1':
        raise RuntimeError(
            "Round-trip export requires analysis/roundtrip_manifest.json "
            "with schema ppt-master.roundtrip-workspace.v1"
        )
    raw_slides = manifest.get('slides')
    if not isinstance(raw_slides, list):
        return set()
    slide_rows = {
        int(row['index']): row
        for row in raw_slides
        if isinstance(row, dict) and isinstance(row.get('index'), int)
    }
    if len(pages) != len(native_files):
        raise RuntimeError(
            "Round-trip output page roster differs from materialized SVG files"
        )

    candidates: set[int] = set()
    if authoring_report is not None:
        raw_documents = authoring_report.get('documents')
        if not isinstance(raw_documents, list):
            return set()
        reports = {
            str(row.get('file')): row
            for row in raw_documents
            if isinstance(row, dict) and isinstance(row.get('file'), str)
        }
        for page in pages:
            if page.source_slide not in slide_rows:
                raise RuntimeError(
                    f"Round-trip manifest has no source slide {page.source_slide}"
                )
            report = reports.get(page.svg_name)
            if not isinstance(report, dict):
                continue
            if (
                report.get('document_unchanged') is True
                and
                isinstance(report.get('source_ref_count'), int)
                and report.get('source_ref_count') == report.get('unchanged_refs')
                and int(report.get('edited_refs') or 0) == 0
                and int(report.get('deleted_refs') or 0) == 0
                and int(report.get('authored_unreferenced') or 0) == 0
                and report.get('defs_changed') is False
            ):
                candidates.add(page.output_index)
    elif source_dir == 'svg':
        files_by_name = {path.name: path for path in native_files}
        for page in pages:
            row = slide_rows[page.source_slide]
            relative = row.get('layeredSvg')
            expected = row.get('layeredSvgSha256')
            if not isinstance(relative, str) or not isinstance(expected, str):
                continue
            path = files_by_name.get(Path(relative).name)
            if path is not None and _path_sha256(path) == expected:
                candidates.add(page.output_index)
    else:
        return set()

    sidecars = manifest.get('sidecars')
    animation = sidecars.get('animations') if isinstance(sidecars, dict) else None
    if not isinstance(animation, dict):
        return set()
    animation_file = animation.get('file')
    if not isinstance(animation_file, str):
        raise RuntimeError(
            "Round-trip manifest must declare sidecars.animations.file"
        )
    current_animation = project_path / animation_file
    if not current_animation.is_file():
        return set()
    try:
        current_animation_config = json.loads(
            current_animation.read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Cannot read round-trip animation sidecar {current_animation}: {exc}"
        ) from exc
    if not isinstance(current_animation_config, dict):
        raise RuntimeError(
            f"Round-trip animation sidecar must be a JSON object: {current_animation}"
        )
    expanded_animation_config = _roundtrip_animation_config_for_pages(
        current_animation_config,
        pages,
    )
    # Explicit identity edits also touch the source endpoint, whose own motion
    # row may still match the import baseline. Classify both ends as patches.
    morph_slides = {
        stem
        for pair in resolve_morph_pairs(
            [page.svg_stem for page in pages], expanded_animation_config,
        )
        for stem in (pair.source_slide, pair.destination_slide)
    }
    candidates.difference_update(
        page.output_index for page in pages if page.svg_stem in morph_slides
    )
    pages_by_output = {page.output_index: page for page in pages}
    for index in tuple(candidates):
        page = pages_by_output[index]
        expected = slide_rows[page.source_slide].get("animationSha256")
        if not isinstance(expected, str):
            raise RuntimeError(
                f"Round-trip manifest slide {page.source_slide} lacks "
                "animationSha256"
            )
        actual = slide_animation_config_sha256(
            expanded_animation_config,
            page.svg_stem,
        )
        if actual != expected:
            candidates.discard(index)

    for index in tuple(candidates):
        page = pages_by_output[index]
        row = slide_rows[page.source_slide]
        if _roundtrip_note_changed(project_path, row, page):
            candidates.discard(index)
        derived = row.get("derivedResources")
        if not isinstance(derived, list):
            raise RuntimeError(
                f"Round-trip manifest slide {page.source_slide} lacks "
                "derivedResources"
            )
        for resource_index, raw in enumerate(derived):
            if not isinstance(raw, dict):
                raise RuntimeError(
                    f"Round-trip slide {index} derivedResources[{resource_index}] "
                    "must be an object"
                )
            relative = raw.get("file")
            expected_sha = raw.get("sha256")
            if not isinstance(relative, str) or not isinstance(expected_sha, str):
                raise RuntimeError(
                    f"Round-trip slide {index} derived resource is incomplete"
                )
            path = (project_path / relative).resolve()
            try:
                path.relative_to(project_path.resolve())
            except ValueError as exc:
                raise RuntimeError(
                    f"Round-trip derived resource escapes the project: {relative}"
                ) from exc
            if not path.is_file() or _path_sha256(path) != expected_sha:
                candidates.discard(index)
                break
    candidates.difference_update(changed_resource_pages)
    return candidates


def _roundtrip_slide_patches(
    project_path: Path,
    authoring_report: dict[str, object] | None,
    passthrough_slides: set[int],
    pages: tuple[RoundtripPage, ...],
    *,
    changed_resource_pages: frozenset[int],
    force_visual_changed: bool,
    force_motion_changed: bool,
    force_transition_changed: bool,
    force_transition_replaced: bool,
    force_animation_changed: bool,
    force_notes_changed: bool,
    force_advance_changed: bool = False,
) -> dict[int, RoundtripSlidePatch]:
    """Build strict source-overlay metadata for edited authoring slides."""
    if authoring_report is None:
        return {}
    manifest = load_roundtrip_manifest(project_path)
    if manifest is None:
        raise RuntimeError("Round-trip manifest is missing")
    raw_slides = manifest.get("slides")
    if not isinstance(raw_slides, list):
        raise RuntimeError("Round-trip manifest slides must be an array")
    slide_rows = {
        int(row["index"]): row
        for row in raw_slides
        if isinstance(row, dict) and isinstance(row.get("index"), int)
    }
    sidecars = manifest.get("sidecars")
    animation = sidecars.get("animations") if isinstance(sidecars, dict) else None
    animation_file = animation.get("file") if isinstance(animation, dict) else None
    if not isinstance(animation_file, str):
        raise RuntimeError(
            "Round-trip manifest must declare sidecars.animations.file"
        )
    try:
        animation_config = json.loads(
            (project_path / animation_file).read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Cannot read round-trip animation sidecar: {exc}"
        ) from exc
    if not isinstance(animation_config, dict):
        raise RuntimeError("Round-trip animation sidecar must be a JSON object")
    animation_config = _roundtrip_animation_config_for_pages(
        animation_config,
        pages,
    )
    baseline = animation.get("baseline")
    if not isinstance(baseline, dict):
        # Older workspaces stored only a combined hash. Recover their import
        # projection in memory from the immutable source, without publishing it.
        from pptx_to_svg.converter import ConvertOptions, convert_pptx_to_svg

        baseline = convert_pptx_to_svg(
            source_pptx_path(project_path),
            options=ConvertOptions(inheritance_mode="both", roundtrip=True),
        ).animation_config
    animation_defaults = _as_dict(_as_dict(animation_config.get("defaults")).get("animation"))
    baseline_defaults = _as_dict(_as_dict(baseline.get("defaults")).get("animation"))
    defaults_transition = _as_dict(_as_dict(animation_config.get("defaults")).get("transition"))
    baseline_defaults_transition = _as_dict(_as_dict(baseline.get("defaults")).get("transition"))

    documents = authoring_report.get("documents")
    if not isinstance(documents, list):
        raise RuntimeError("Authoring round-trip report documents must be an array")
    pages_by_file = {page.svg_name: page for page in pages}
    if len(documents) != len(pages):
        raise RuntimeError(
            "Authoring round-trip report differs from the output page plan"
        )
    patches: dict[int, RoundtripSlidePatch] = {}
    for raw in documents:
        if not isinstance(raw, dict) or not isinstance(raw.get("file"), str):
            raise RuntimeError("Authoring round-trip document report is incomplete")
        page = pages_by_file.get(str(raw["file"]))
        if page is None:
            raise RuntimeError(
                f"Unexpected authoring round-trip slide name: {raw['file']}"
            )
        if raw.get("source_slide") != page.source_slide:
            raise RuntimeError(
                f"Authoring round-trip source mapping changed for {page.svg_name}"
            )
        index = page.output_index
        if index in passthrough_slides:
            continue
        row = slide_rows.get(page.source_slide)
        if row is None:
            raise RuntimeError(
                f"Round-trip manifest has no source slide {page.source_slide} "
                "for authoring overlay"
            )
        slide_config = _as_dict(
            _as_dict(animation_config.get("slides")).get(page.svg_stem)
        )
        baseline_slide = _as_dict(
            _as_dict(baseline.get("slides")).get(Path(page.source_svg_name).stem)
        )
        slide_transition_config = _as_dict(slide_config.get("transition"))
        baseline_transition = _as_dict(baseline_slide.get("transition"))
        def _transition_key_changed(key: str) -> bool:
            # A slide row wins; otherwise a user-edited default (different from
            # the import baseline default) is a deck-wide request.
            if key in slide_transition_config:
                return slide_transition_config[key] != baseline_transition.get(key)
            return (
                key in defaults_transition
                and defaults_transition[key] != baseline_defaults_transition.get(key)
            )

        transition_replaced = force_transition_replaced or any(
            _transition_key_changed(key)
            for key in ("effect", "effect_options", "duration", "sound")
        )
        advance_changed = force_advance_changed or _transition_key_changed("auto_advance")
        transition_changed = force_transition_changed or transition_replaced or advance_changed
        animation_changed = force_animation_changed or (
            (
                ("animation" in slide_config or animation_defaults != baseline_defaults)
                and resolve_slide_animation_config(animation_defaults, _as_dict(slide_config.get("animation")))
                != resolve_slide_animation_config(baseline_defaults, _as_dict(baseline_slide.get("animation")))
            )
            or (
                "groups" in slide_config
                and _as_dict(slide_config.get("groups")) != _as_dict(baseline_slide.get("groups"))
            )
        )
        motion_changed = (
            force_motion_changed
            or transition_changed
            or animation_changed
        )

        def _ref_set(field: str) -> frozenset[str]:
            value = raw.get(field)
            if not isinstance(value, list) or not all(
                isinstance(item, str) for item in value
            ):
                raise RuntimeError(
                    f"Authoring round-trip slide {index} has invalid {field}"
                )
            return frozenset(value)

        authoring_visual_changed = (
            force_visual_changed
            or int(raw.get("edited_refs") or 0) > 0
            or int(raw.get("deleted_refs") or 0) > 0
            or int(raw.get("authored_unreferenced") or 0) > 0
            or raw.get("defs_changed") is True
        )
        patches[index] = RoundtripSlidePatch(
            warnings=raw.setdefault("warnings", []),
            source_ref_ids=_ref_set("source_ref_ids"),
            edited_ref_ids=_ref_set("edited_ref_ids"),
            deleted_ref_ids=_ref_set("deleted_ref_ids"),
            visual_changed=(
                authoring_visual_changed
                or index in changed_resource_pages
            ),
            authoring_visual_changed=authoring_visual_changed,
            motion_changed=motion_changed,
            transition_changed=transition_changed,
            transition_replaced=transition_replaced,
            animation_changed=animation_changed,
            advance_changed=advance_changed,
            notes_changed=(
                force_notes_changed
                or _roundtrip_note_changed(project_path, row, page)
            ),
        )
    return patches


def _report_roundtrip_omitted_opaque_payloads(
    project_path: Path,
    pages: tuple[RoundtripPage, ...],
) -> None:
    """Report omitted source slides whose private payloads drop with the page."""
    manifest = load_roundtrip_manifest(project_path)
    if manifest is None:
        return
    resources = manifest.get("resources")
    items = resources.get("items") if isinstance(resources, dict) else None
    raw_slides = manifest.get("slides")
    if not isinstance(items, list) or not isinstance(raw_slides, list):
        return
    slide_rows = {
        int(row["index"]): row
        for row in raw_slides
        if isinstance(row, dict) and isinstance(row.get("index"), int)
    }
    kept_source_slides = {page.source_slide for page in pages}
    omitted_payloads: dict[int, set[str]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        source_parts = item.get("sourceParts")
        chart_native_payload = (
            kind == "native-payload"
            and isinstance(source_parts, list)
            and bool(source_parts)
            and all(
                isinstance(source_part, str)
                and source_part.startswith("ppt/charts/")
                for source_part in source_parts
            )
        )
        if chart_native_payload:
            continue
        payload_kind = {
            "audio": "audio",
            "sound": "audio",
            "video": "video",
            "native-payload": "opaque native payload",
        }.get(kind)
        if payload_kind is None:
            continue
        for index in _resource_slide_indices(
            item,
            slide_rows,
            include_structure=False,
        ):
            if index not in kept_source_slides:
                omitted_payloads.setdefault(index, set()).add(payload_kind)
    if not omitted_payloads:
        return
    details = "; ".join(
        f"source slide {index}: {', '.join(sorted(kinds))}"
        for index, kinds in sorted(omitted_payloads.items())
    )
    print(
        "Note: page_plan.json omits source slide(s) whose private payloads "
        "are dropped with the page: " + details,
        file=sys.stderr,
    )


def _opaque_roundtrip_slide_dependencies(
    project_path: Path,
) -> dict[int, list[str]]:
    """Map source slides that own video/audio/opaque relationships."""
    manifest = load_roundtrip_manifest(project_path)
    if manifest is None:
        return {}
    resources = manifest.get('resources')
    items = resources.get('items') if isinstance(resources, dict) else None
    if not isinstance(items, list):
        return {}
    raw_slides = manifest.get("slides")
    if not isinstance(raw_slides, list):
        return {}
    slide_rows = {
        int(row["index"]): row
        for row in raw_slides
        if isinstance(row, dict) and isinstance(row.get("index"), int)
    }
    dependencies: dict[int, list[str]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        kind = item.get('kind')
        owners = _resource_owner_parts(item)
        notes_owned = any(
            owner.startswith("ppt/notesSlides/notesSlide")
            for owner in owners
        )
        source_parts = item.get('sourceParts')
        chart_native_payload = (
            kind == 'native-payload'
            and isinstance(source_parts, list)
            and bool(source_parts)
            and all(
                isinstance(source_part, str)
                and source_part.startswith('ppt/charts/')
                for source_part in source_parts
            )
        )
        if (
            not notes_owned
            and kind not in {'audio', 'native-payload', 'video'}
        ) or chart_native_payload:
            continue
        workspace_path = item.get('workspacePath')
        if not isinstance(workspace_path, str):
            continue
        for index in _resource_slide_indices(
            item,
            slide_rows,
            include_structure=False,
        ):
            dependencies.setdefault(index, []).append(workspace_path)
    return {
        index: sorted(set(paths))
        for index, paths in dependencies.items()
    }


def _opaque_roundtrip_dependency_owner_refs(
    project_path: Path,
    dependencies: dict[int, list[str]],
) -> dict[int, dict[str, frozenset[str]]]:
    """Map opaque resource paths to owning Slide-local source refs."""
    manifest = load_roundtrip_manifest(project_path)
    if manifest is None:
        return {}
    raw_slides = manifest.get("slides")
    resources = manifest.get("resources")
    items = resources.get("items") if isinstance(resources, dict) else None
    if not isinstance(raw_slides, list) or not isinstance(items, list):
        return {}
    slide_rows = {
        int(row["index"]): row
        for row in raw_slides
        if isinstance(row, dict) and isinstance(row.get("index"), int)
    }
    package_parts: dict[int, dict[str, str]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        workspace_path = item.get("workspacePath")
        package_part = item.get("packagePart")
        if not isinstance(workspace_path, str) or not isinstance(
            package_part,
            str,
        ):
            continue
        for index in _resource_slide_indices(
            item,
            slide_rows,
            include_structure=False,
        ):
            if workspace_path in dependencies.get(index, ()):
                package_parts.setdefault(index, {})[workspace_path] = (
                    package_part
                )

    relationship_namespace = (
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    )
    presentation_namespace = (
        "http://schemas.openxmlformats.org/presentationml/2006/main"
    )
    shape_tags = {
        f"{{{presentation_namespace}}}{name}"
        for name in ("cxnSp", "graphicFrame", "grpSp", "pic", "sp")
    }
    owner_paths: dict[int, dict[str, set[str]]] = {}
    source_path = source_pptx_path(project_path)
    try:
        with zipfile.ZipFile(source_path) as archive:
            names = set(archive.namelist())
            for index, paths_by_package_part in package_parts.items():
                row = slide_rows.get(index)
                source_part = row.get("sourcePart") if row else None
                if not isinstance(source_part, str):
                    continue
                rels_part = posixpath.join(
                    posixpath.dirname(source_part),
                    "_rels",
                    posixpath.basename(source_part) + ".rels",
                )
                if source_part not in names or rels_part not in names:
                    continue
                rels_root = ET.fromstring(archive.read(rels_part))
                paths_by_relationship: dict[str, set[str]] = {}
                for relationship in rels_root:
                    relationship_id = relationship.get("Id")
                    target = relationship.get("Target")
                    if (
                        not relationship_id
                        or not target
                        or relationship.get("TargetMode") == "External"
                    ):
                        continue
                    target_part = posixpath.normpath(posixpath.join(
                        posixpath.dirname(source_part),
                        unquote(target),
                    ))
                    for workspace_path, package_part in (
                        paths_by_package_part.items()
                    ):
                        if target_part == package_part:
                            paths_by_relationship.setdefault(
                                relationship_id,
                                set(),
                            ).add(workspace_path)
                if not paths_by_relationship:
                    continue
                slide_root = ET.fromstring(archive.read(source_part))
                parent_by_id = {
                    id(child): parent
                    for parent in slide_root.iter()
                    for child in list(parent)
                }
                for element in slide_root.iter():
                    relationship_ids = {
                        value
                        for name, value in element.attrib.items()
                        if name.startswith(f"{{{relationship_namespace}}}")
                        and value in paths_by_relationship
                    }
                    if not relationship_ids:
                        continue
                    current: ET.Element | None = element
                    while current is not None:
                        if current.tag in shape_tags:
                            non_visual = next(
                                (
                                    candidate
                                    for candidate in current.iter()
                                    if candidate.tag
                                    == f"{{{presentation_namespace}}}cNvPr"
                                ),
                                None,
                            )
                            shape_id = (
                                non_visual.get("id")
                                if non_visual is not None
                                else None
                            )
                            if shape_id:
                                source_ref = f"slide:{shape_id}"
                                for relationship_id in relationship_ids:
                                    owner_paths.setdefault(index, {}).setdefault(
                                        source_ref,
                                        set(),
                                    ).update(
                                        paths_by_relationship[relationship_id]
                                    )
                        current = parent_by_id.get(id(current))
    except (ET.ParseError, KeyError, OSError, zipfile.BadZipFile) as exc:
        raise RuntimeError(
            f"Cannot resolve opaque round-trip resource owners: {exc}"
        ) from exc
    return {
        index: {
            source_ref: frozenset(paths)
            for source_ref, paths in refs.items()
        }
        for index, refs in owner_paths.items()
    }


_PPTX_STRUCTURE_SECTION_RE = re.compile(
    r"(?ms)^##[ \t]+pptx_structure[ \t]*\r?\n(.*?)(?=^##[ \t]+|\Z)"
)
_PPTX_STRUCTURE_MODE_RE = re.compile(
    r"(?m)^-[ \t]+mode[ \t]*:[ \t]*([^#\r\n]*?)[ \t]*(?:#.*)?$"
)
_LEGACY_PPTX_STRUCTURE_MODES = frozenset({
    'baseline',
    'generated',
    'preserve',
    'template',
})
_RELEASE_PPTX_STRUCTURE_MODES = frozenset({'flat', 'structured'})
_CSS_GENERIC_FONT_FAMILIES = frozenset({
    'cursive',
    'emoji',
    'fangsong',
    'fantasy',
    'math',
    'monospace',
    'sans-serif',
    'serif',
    'system-ui',
    'ui-monospace',
    'ui-rounded',
    'ui-sans-serif',
    'ui-serif',
})


class PptxPostflightValidationError(RuntimeError):
    """Reject a generated PPTX that fails package postflight validation."""


def _load_diagnostic_import_source(
    project_path: Path,
) -> tuple[
    ThemeColorSpec | None,
    ThemeFontSpec | None,
    bytes | None,
    EmbeddedFontBundle | None,
]:
    """Load source-document evidence emitted for diagnostic round-trip."""
    report_path = conversion_report_path(project_path)
    if not report_path.is_file():
        return None, None, None, None
    try:
        report = json.loads(report_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ThemeColorError(
            f'Cannot read diagnostic import theme from {report_path}: {exc}'
        ) from exc
    if not isinstance(report, dict):
        raise ThemeColorError(
            f'Diagnostic import report must be a JSON object: {report_path}'
        )
    source_document = report.get('sourceDocument')
    if not isinstance(source_document, dict):
        return None, None, None, None
    theme = source_document.get('theme')
    if not isinstance(theme, dict):
        color_spec = None
        font_spec = None
        theme_xml = None
    else:
        color_spec = _diagnostic_theme_color_spec(theme.get('colors'))
        font_spec = _diagnostic_theme_font_spec(theme.get('fonts'))
        theme_xml = _diagnostic_theme_xml(theme.get('ooxml'))
    embedded_fonts = load_embedded_font_bundle(
        project_path,
        source_document.get('embeddedFonts'),
    )
    return color_spec, font_spec, theme_xml, embedded_fonts


def _diagnostic_theme_color_spec(value: object) -> ThemeColorSpec | None:
    """Build an exact source color scheme without semantic role promotion."""
    if not isinstance(value, dict):
        return None
    required_slots = {
        'dk1', 'lt1', 'dk2', 'lt2',
        'accent1', 'accent2', 'accent3',
        'accent4', 'accent5', 'accent6',
        'hlink', 'folHlink',
    }
    slots: dict[str, str] = {}
    for slot, raw_color in value.items():
        if slot not in required_slots or not isinstance(raw_color, str):
            continue
        color = raw_color.strip().lstrip('#').upper()
        if re.fullmatch(r'[0-9A-F]{6}', color):
            slots[slot] = color
    if not required_slots.issubset(slots):
        return None
    return ThemeColorSpec(
        slots=slots,
        roles={},
        role_slots={},
    )


def _diagnostic_theme_font_spec(value: object) -> ThemeFontSpec | None:
    """Build exact major/minor theme faces from importer evidence."""
    if not isinstance(value, dict):
        return None

    def face(prefix: str) -> ThemeFontFace | None:
        latin = value.get(f'{prefix}Latin')
        east_asian = (
            value.get(f'{prefix}EastAsia')
            or value.get(f'{prefix}ScriptHans')
            or latin
        )
        complex_script = value.get(f'{prefix}ComplexScript') or latin
        if not all(
            isinstance(item, str) and item.strip()
            for item in (latin, east_asian, complex_script)
        ):
            return None
        return ThemeFontFace(
            latin=latin.strip(),
            ea=east_asian.strip(),
            cs=complex_script.strip(),
        )

    major = face('major')
    minor = face('minor')
    if major is None or minor is None:
        return None
    return ThemeFontSpec(
        major=major,
        minor=minor,
        major_family=major.ea,
        minor_family=minor.ea,
    )


def _diagnostic_theme_xml(value: object) -> bytes | None:
    """Validate the complete source theme part stored by pptx_to_svg."""
    if not isinstance(value, dict):
        return None
    if value.get('encoding') != 'base64':
        raise ThemeColorError('Diagnostic source theme OOXML must use base64')
    payload = value.get('payload')
    expected_sha256 = value.get('sha256')
    if not isinstance(payload, str) or not isinstance(expected_sha256, str):
        raise ThemeColorError(
            'Diagnostic source theme OOXML requires payload and sha256'
        )
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ThemeColorError(
            'Diagnostic source theme OOXML payload is not canonical base64'
        ) from exc
    if hashlib.sha256(raw).hexdigest() != expected_sha256.strip().lower():
        raise ThemeColorError(
            'Diagnostic source theme OOXML sha256 does not match its payload'
        )
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ThemeColorError(
            f'Diagnostic source theme OOXML is malformed: {exc}'
        ) from exc
    dml_namespace = 'http://schemas.openxmlformats.org/drawingml/2006/main'
    if root.tag != f'{{{dml_namespace}}}theme':
        raise ThemeColorError(
            'Diagnostic source theme OOXML root must be a:theme'
        )
    return raw


@dataclass
class _PostflightReceipt:
    """Carry the compact export result printed after the audit is written."""

    output_path: Path
    report_path: Path
    status: str
    quality_gate: str
    slide_count: int
    warnings: tuple[str, ...]
    native_charts: int = 0
    native_tables: int = 0
    native_workbooks: int = 0
    native_objects_requested: bool = False


def _font_stack_is_generic_only(stack: str) -> bool:
    """Return whether a CSS font stack contains no concrete family name."""
    families = [
        family.strip().strip('"\'').strip().lower()
        for family in stack.split(',')
        if family.strip().strip('"\'').strip()
    ]
    return bool(families) and all(
        family in _CSS_GENERIC_FONT_FAMILIES
        for family in families
    )


_POSTFLIGHT_NAMESPACES = frozenset({
    *NS.values(), *NAMESPACES.values(), CHARTEX_URI, C14_NS, C16_NS, C16R2_NS, P14_NS,
    'http://schemas.microsoft.com/office/drawing/2012/chart',
    'http://schemas.microsoft.com/office/drawing/2010/main',
    'http://schemas.microsoft.com/office/powerpoint/2012/main',
})


def _active_ooxml_root(raw: bytes) -> ET.Element:
    """Resolve Choice prefixes in their lexical scope before ElementTree drops them."""
    bindings: list[tuple[str, str]] = []
    supported: set[ET.Element] = set()
    parser = ET.iterparse(io.BytesIO(raw), events=('start-ns', 'end-ns', 'end'))
    for event, item in parser:
        if event == 'start-ns':
            bindings.append(item)
        elif event == 'end-ns':
            bindings.pop()
        elif item.tag == f'{{{MC_NS}}}Choice':
            prefixes = item.get('Requires', '').split()
            scope = dict(bindings)
            if prefixes and all(scope.get(prefix) in _POSTFLIGHT_NAMESPACES for prefix in prefixes):
                supported.add(item)
        elif item.tag == f'{{{MC_NS}}}AlternateContent':
            selected = next((child for child in item if child in supported), None)
            if selected is None:
                selected = item.find(f'{{{MC_NS}}}Fallback')
            item[:] = [selected] if selected is not None else []
    return parser.root


def _is_embedded_workbook(archive: zipfile.ZipFile, target: str) -> bool:
    """Follow the XLSX package root to a workbook with a reachable worksheet."""
    if not target.lower().endswith('.xlsx'):
        return False
    sheet_ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    main_type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
    try:
        with zipfile.ZipFile(io.BytesIO(archive.read(target))) as book:
            names = set(book.namelist())
            roots = _resolve_ooxml_rels(book, '', names)
            parts = [part for part, rel in roots.values() if rel == f"{NS['r']}/officeDocument"]
            if len(parts) != 1:
                return False
            part = parts[0]
            content_types = ET.fromstring(book.read('[Content_Types].xml'))
            if not any(
                item.get('PartName') == '/' + part and item.get('ContentType') == main_type
                for item in content_types.findall(f'{{{CT_NS}}}Override')
            ):
                return False
            root = ET.fromstring(book.read(part))
            if root.tag != f'{{{sheet_ns}}}workbook':
                return False
            rels = _resolve_ooxml_rels(book, part, names)
            for sheet in root.findall(f'{{{sheet_ns}}}sheets/{{{sheet_ns}}}sheet'):
                rid = sheet.get(f"{{{NS['r']}}}id")
                if rid in rels:
                    path, rel = rels[rid]
                    if path in names and rel == f"{NS['r']}/worksheet":
                        return True
            return False
    except (KeyError, ET.ParseError, zipfile.BadZipFile, RuntimeError, OSError):
        return False


def _resolve_ooxml_rels(
    archive: zipfile.ZipFile,
    part_path: str,
    name_set: set[str],
) -> dict[str, tuple[str, str]]:
    """Map relationship Ids on ``part_path`` to ``(target_part, rel_type)``."""
    base_dir = posixpath.dirname(part_path)
    rels_path = posixpath.join(
        base_dir, '_rels', f'{posixpath.basename(part_path)}.rels'
    )
    if rels_path not in name_set:
        return {}
    try:
        rels_root = ET.fromstring(archive.read(rels_path))
    except (ET.ParseError, KeyError):
        return {}
    rels_tag = '{http://schemas.openxmlformats.org/package/2006/relationships}Relationship'
    resolved: dict[str, tuple[str, str]] = {}
    for rel in rels_root.iter(rels_tag):
        if (rel.get('TargetMode') or '').lower() == 'external':
            continue
        rel_id = rel.get('Id')
        target = rel.get('Target')
        rel_type = rel.get('Type') or ''
        if not rel_id or not target:
            continue
        if target.startswith('/'):
            target_part = posixpath.normpath(target.lstrip('/'))
        else:
            target_part = posixpath.normpath(posixpath.join(base_dir, target))
        resolved[rel_id] = (target_part, rel_type)
    return resolved


def _package_part_counts(pptx_path: Path | io.BytesIO) -> dict[str, object]:
    """Count public and structural OOXML parts in a completed PPTX package."""
    slide_re = re.compile(r'ppt/slides/slide\d+\.xml')
    dml_tbl_tag = f"{{{NS['a']}}}tbl"
    expected_chart_spec = {
        f'{{{ns}}}chart': (rel, f'{{{ns}}}chartSpace', f'{{{ns}}}externalData')
        for ns, rel in ((CHART_URI, CHART_REL_TYPE), (CHARTEX_URI, CHARTEX_REL_TYPE))
    }
    rel_id_attr = f"{{{NS['r']}}}id"
    table_count = 0
    chart_count = 0
    referenced_chart_parts: dict[str, tuple[str, ET.Element]] = {}
    referenced_workbooks: set[str] = set()
    with zipfile.ZipFile(pptx_path) as archive:
        bad_member = archive.testzip()
        names = archive.namelist()
        name_set = set(names)
        if bad_member is None:
            for name in names:
                if not slide_re.fullmatch(name):
                    continue
                try:
                    slide_root = _active_ooxml_root(archive.read(name))
                except (ET.ParseError, KeyError):
                    continue
                slide_rels = _resolve_ooxml_rels(archive, name, name_set)
                for node in slide_root.iter():
                    if node.tag == dml_tbl_tag:
                        table_count += 1
                    elif node.tag in expected_chart_spec:
                        rel_id = node.get(rel_id_attr)
                        if not rel_id or rel_id not in slide_rels:
                            continue
                        target_part, rel_type = slide_rels[rel_id]
                        want_rel_type, want_root_tag, ext_data_tag = expected_chart_spec[node.tag]
                        if rel_type != want_rel_type or target_part not in name_set:
                            continue
                        chart_entry = referenced_chart_parts.get(target_part)
                        if chart_entry is None:
                            try:
                                chart_root = _active_ooxml_root(archive.read(target_part))
                            except (ET.ParseError, KeyError):
                                continue
                        else:
                            _, chart_root = chart_entry
                        if chart_root.tag != want_root_tag:
                            continue
                        referenced_chart_parts[target_part] = (ext_data_tag, chart_root)
                        chart_count += 1
            for chart_part, (ext_data_tag, chart_root) in referenced_chart_parts.items():
                chart_rels = _resolve_ooxml_rels(archive, chart_part, name_set)
                for ext_node in chart_root.iter(ext_data_tag):
                    ext_rid = ext_node.get(rel_id_attr)
                    if not ext_rid or ext_rid not in chart_rels:
                        continue
                    target_part, rel_type = chart_rels[ext_rid]
                    if (
                        rel_type == PACKAGE_REL_TYPE
                        and target_part in name_set
                        and target_part not in referenced_workbooks
                        and _is_embedded_workbook(archive, target_part)
                    ):
                        referenced_workbooks.add(target_part)

    def count(pattern: str) -> int:
        matcher = re.compile(pattern)
        return sum(bool(matcher.fullmatch(name)) for name in names)

    return {
        'zip_integrity': 'passed' if bad_member is None else 'failed',
        'corrupt_member': bad_member,
        'slides': count(r'ppt/slides/slide\d+\.xml'),
        'notes': count(r'ppt/notesSlides/notesSlide[^/]+\.xml'),
        'masters': count(r'ppt/slideMasters/slideMaster\d+\.xml'),
        'layouts': count(r'ppt/slideLayouts/slideLayout\d+\.xml'),
        'charts': chart_count,
        'tables': table_count,
        'workbooks': len(referenced_workbooks),
    }


def _source_resource_audit(svg_files: list[Path]) -> dict[str, object]:
    """Collect unresolved tokens and portability-oriented source inventories."""
    placeholder_re = re.compile(r'\{\{[^{}]+\}\}')
    placeholders: list[dict[str, str]] = []
    font_stacks: set[str] = set()
    image_counts = {
        'data_uri': 0,
        'local': 0,
        'external': 0,
    }
    external_images: list[dict[str, str]] = []
    for svg_path in svg_files:
        try:
            content = svg_path.read_text(encoding='utf-8')
            root = ET.fromstring(content)
        except (OSError, ET.ParseError):
            continue
        for token in sorted(set(placeholder_re.findall(content))):
            placeholders.append({'file': svg_path.name, 'token': token})
        for element in root.iter():
            font_family = element.get('font-family')
            if font_family:
                font_stacks.add(font_family.strip())
            style = element.get('style') or ''
            for declaration in style.split(';'):
                if ':' not in declaration:
                    continue
                name, value = declaration.split(':', 1)
                if name.strip().lower() == 'font-family' and value.strip():
                    font_stacks.add(value.strip())
            if element.tag.rsplit('}', 1)[-1] != 'image':
                continue
            href = (
                element.get('href')
                or element.get('{http://www.w3.org/1999/xlink}href')
                or ''
            ).strip()
            if href.startswith('data:'):
                image_counts['data_uri'] += 1
            elif re.match(r'^[a-z][a-z0-9+.-]*://', href, re.IGNORECASE):
                image_counts['external'] += 1
                external_images.append({
                    'file': svg_path.name,
                    'href': href,
                })
            elif href:
                image_counts['local'] += 1
    generic_only_font_stacks = sorted({
        stack
        for stack in font_stacks
        if _font_stack_is_generic_only(stack)
    })
    unsafe_font_faces = [
        {
            'stack': stack,
            'role': role,
            'typeface': typeface,
        }
        for stack in sorted(font_stacks)
        for role, typeface in unsafe_exported_font_faces(stack).items()
    ]
    return {
        'unresolved_template_tokens': placeholders,
        'fonts': {
            'stacks': sorted(font_stacks),
            'generic_only_stacks': generic_only_font_stacks,
            'unsafe_exported_faces': unsafe_font_faces,
        },
        'images': {
            **image_counts,
            'external_references': external_images,
        },
    }


def _quality_report_context(
    project_path: Path,
    source_fingerprint: dict[str, object],
) -> dict[str, object]:
    """Load the final SVG quality report when the preceding gate wrote one."""
    quality_path = project_path / 'validation' / 'svg_quality_report.json'
    try:
        quality = json.loads(quality_path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {'status': 'not-provided', 'path': str(quality_path)}
    except (OSError, json.JSONDecodeError) as exc:
        return {
            'status': 'unreadable',
            'path': str(quality_path),
            'error': str(exc),
        }
    schema = quality.get('schema')
    if schema != 'ppt-master.svg-quality-report.v1':
        return {
            'status': 'unsupported-schema',
            'path': str(quality_path),
            'schema': schema,
        }
    categories = quality.get('categories')
    quality_fingerprint = quality.get('source_fingerprint')
    if not isinstance(quality_fingerprint, dict):
        source_match = 'unavailable'
    elif (
        quality_fingerprint.get('algorithm') == 'sha256'
        and quality_fingerprint.get('digest') == source_fingerprint.get('digest')
        and quality_fingerprint.get('file_count')
        == source_fingerprint.get('file_count')
    ):
        source_match = 'passed'
    else:
        source_match = 'mismatch'
    return {
        'status': 'loaded',
        'path': str(quality_path),
        'schema': schema,
        'stage': quality.get('stage'),
        'canonical_authoring': quality.get('canonical_authoring'),
        'source_match': source_match,
        'source_fingerprint': quality_fingerprint,
        'summary': quality.get('summary'),
        'categories': categories if isinstance(categories, dict) else {},
    }


def _quality_gate_status(
    quality: dict[str, object],
    *,
    require_canonical: bool,
) -> tuple[str, int]:
    """Return final-gate status and introduced-warning count."""
    categories = quality.get('categories')
    blocking_count = None
    introduced_warning_count = 0
    if isinstance(categories, dict):
        blocking = categories.get('blocking')
        if isinstance(blocking, dict):
            blocking_count = blocking.get('count')
        introduced = categories.get('introduced')
        if (
            isinstance(introduced, dict)
            and isinstance(introduced.get('count'), int)
        ):
            introduced_warning_count = int(introduced['count'])
    if quality.get('status') != 'loaded':
        return str(quality.get('status') or 'not-provided'), introduced_warning_count
    if quality.get('stage') != 'final':
        return 'non-final', introduced_warning_count
    if require_canonical and quality.get('canonical_authoring') is not True:
        return 'non-canonical', introduced_warning_count
    if not isinstance(blocking_count, int):
        return 'unverified', introduced_warning_count
    if blocking_count > 0:
        return 'failed', introduced_warning_count
    if quality.get('source_match') == 'mismatch':
        return 'stale', introduced_warning_count
    if quality.get('source_match') != 'passed':
        return 'unverified', introduced_warning_count
    return 'passed', introduced_warning_count


def _postflight_warning_summaries(
    *,
    quality_gate: str,
    introduced_warning_count: int,
    unresolved_token_count: int,
    external_image_count: int,
    generic_font_stack_count: int,
    unsafe_font_face_count: int,
    dangerous_nonconforming_export: bool,
    dangerous_normalization_count: int,
) -> tuple[str, ...]:
    """Return stable warning summaries for the terminal receipt."""
    warnings: list[str] = []
    if quality_gate != 'passed':
        warnings.append(f'quality_gate={quality_gate}')
    if introduced_warning_count:
        warnings.append(f'quality_introduced_warnings={introduced_warning_count}')
    if unresolved_token_count:
        warnings.append(f'unresolved_template_tokens={unresolved_token_count}')
    if external_image_count:
        warnings.append(f'external_images={external_image_count}')
    if generic_font_stack_count:
        warnings.append(f'generic_only_font_stacks={generic_font_stack_count}')
    if unsafe_font_face_count:
        warnings.append(f'unsafe_exported_font_faces={unsafe_font_face_count}')
    if dangerous_nonconforming_export:
        warnings.append('dangerous_nonconforming_svg_export=enabled')
    if dangerous_normalization_count:
        warnings.append(
            f'dangerous_compatibility_normalizations={dangerous_normalization_count}'
        )
    return tuple(warnings)


def _conversion_trace_dangerous_normalization_count(
    conversion_trace_path: Path | None,
) -> int:
    """Count compatibility normalizations retained in a conversion trace."""
    if conversion_trace_path is None or not conversion_trace_path.is_file():
        return 0
    try:
        payload = json.loads(conversion_trace_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return 0
    if not isinstance(payload, dict):
        return 0
    count = 0
    slides = payload.get('slides')
    if isinstance(slides, list):
        for slide in slides:
            if not isinstance(slide, dict):
                continue
            normalizations = slide.get('dangerous_normalizations')
            if not isinstance(normalizations, list):
                continue
            count += sum(
                1 for normalization in normalizations
                if isinstance(normalization, dict)
            )
    return count


def _write_postflight_report(
    *,
    output_path: Path,
    project_path: Path,
    svg_files: list[Path],
    layout_definition_files: list[Path],
    pptx_structure: str,
    backup_path: Path | None,
    conversion_trace_path: Path | None,
    deck_motion: dict[str, object],
    dangerous_nonconforming_export: bool,
    authoring_roundtrip: dict[str, object] | None,
    native_objects_requested: bool = False,
    require_canonical: bool = False,
    draft: bool = False,
) -> _PostflightReceipt:
    """Write the unified package/resource audit for a successful PPTX."""
    try:
        package = _package_part_counts(output_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise PptxPostflightValidationError(
            f"generated PPTX is not a readable ZIP package: {exc}"
        ) from exc
    if package['zip_integrity'] != 'passed':
        raise PptxPostflightValidationError(
            f"PPTX ZIP integrity failed at {package['corrupt_member']}"
        )
    if package['slides'] != len(svg_files):
        raise PptxPostflightValidationError(
            "Published Slide count does not match authored SVG count: "
            f"{package['slides']} != {len(svg_files)}"
        )
    if (
        native_objects_requested
        and authoring_roundtrip is None
        and int(package['charts']) + int(package['tables']) == 0
    ):
        raise PptxPostflightValidationError(
            "--native-charts-and-tables produced 0 native charts and 0 native "
            "tables in the exported PPTX"
        )
    source_audit = _source_resource_audit(svg_files)
    source_fingerprint = (
        roundtrip_source_fingerprint(project_path)
        if authoring_roundtrip is not None
        else _svg_source_fingerprint(svg_files)
    )
    quality = _quality_report_context(project_path, source_fingerprint)
    quality_gate, introduced_warning_count = _quality_gate_status(
        quality, require_canonical=require_canonical,
    )
    unresolved_tokens = source_audit['unresolved_template_tokens']
    external_image_count = source_audit['images']['external']
    generic_only_font_stacks = source_audit['fonts']['generic_only_stacks']
    unsafe_font_faces = source_audit['fonts']['unsafe_exported_faces']
    dangerous_normalization_count = (
        _conversion_trace_dangerous_normalization_count(
            conversion_trace_path
        )
    )
    if quality_gate == 'failed':
        report_status = 'failed'
    elif (
        not unresolved_tokens
        and not external_image_count
        and not generic_only_font_stacks
        and not unsafe_font_faces
        and not introduced_warning_count
        and quality_gate == 'passed'
        and not dangerous_nonconforming_export
    ):
        report_status = 'passed'
    else:
        report_status = 'passed-with-warnings'
    report_path = (
        project_path / export_artifacts.REPORT if draft
        else project_path / 'validation' / f'{output_path.stem}.report.json'
    )
    report = {
        'schema': 'ppt-master.pptx-postflight-report.v1',
        'status': report_status,
        'output': {
            'path': str(output_path.resolve()),
            'bytes': output_path.stat().st_size,
        },
        'source': {
            'svg_slide_count': len(svg_files),
            'layout_definition_count': len(layout_definition_files),
            'fingerprint': source_fingerprint,
            'authoring_roundtrip': authoring_roundtrip,
        },
        'package': package,
        'checks': {
            'zip_integrity': 'passed',
            'slide_count': 'passed',
            'internal_relationships': 'enforced-at-build',
            'structured_package': (
                'enforced-at-build'
                if pptx_structure == 'structured'
                else 'not-applicable'
            ),
            'transitions': 'enforced-at-build',
            'animations': 'enforced-at-build',
            'project_svg_contract': 'enforced-at-build',
            'compatibility_normalization': (
                'warning'
                if dangerous_nonconforming_export
                else 'not-applicable'
            ),
            'authoring_roundtrip': (
                'materialized-from-flat-authoring'
                if authoring_roundtrip is not None
                else 'not-applicable'
            ),
            'quality_gate': quality_gate,
            'quality_warnings': (
                'passed' if not introduced_warning_count else 'warning'
            ),
            'template_tokens': (
                'passed' if not unresolved_tokens else 'warning'
            ),
            'external_images': (
                'passed' if not external_image_count else 'warning'
            ),
            'font_portability': (
                'passed'
                if not generic_only_font_stacks and not unsafe_font_faces
                else 'warning'
            ),
        },
        'quality': quality,
        'resources': source_audit,
        'export_policy': {
            'project_svg_contract': (
                'strict-after-dangerous-normalization'
                if dangerous_nonconforming_export
                else 'strict'
            ),
            'dangerous_normalization_count': dangerous_normalization_count,
        },
        'deck_motion': deck_motion,
        'backup_path': str(backup_path.resolve()) if backup_path else None,
        'conversion_trace_path': (
            str(conversion_trace_path.resolve())
            if conversion_trace_path and conversion_trace_path.is_file()
            else None
        ),
    }
    if draft:
        write_atomic_json(report_path, report, indent=2)
    else:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
    warnings = _postflight_warning_summaries(
        quality_gate=quality_gate,
        introduced_warning_count=introduced_warning_count,
        unresolved_token_count=len(unresolved_tokens),
        external_image_count=external_image_count,
        generic_font_stack_count=len(generic_only_font_stacks),
        unsafe_font_face_count=len(unsafe_font_faces),
        dangerous_nonconforming_export=dangerous_nonconforming_export,
        dangerous_normalization_count=dangerous_normalization_count,
    )
    return _PostflightReceipt(
        output_path=output_path,
        report_path=report_path,
        status=report_status,
        quality_gate=quality_gate,
        slide_count=int(package['slides']),
        warnings=warnings,
        native_charts=int(package['charts']),
        native_tables=int(package['tables']),
        native_workbooks=int(package['workbooks']),
        native_objects_requested=native_objects_requested,
    )


def _load_deck_motion_handoff(
    project_path: Path,
    report_arg: str,
    svg_files: list[Path],
) -> dict[str, object]:
    """Load source-bound deck motion from a successful base export report."""
    report_path = Path(report_arg).expanduser()
    if not report_path.is_absolute() and not report_path.is_file():
        report_path = project_path / report_path
    try:
        report = json.loads(report_path.read_text(encoding='utf-8'))
    except FileNotFoundError as exc:
        raise ValueError(
            f'deck-motion handoff report does not exist: {report_path}'
        ) from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(
            f'deck-motion handoff report is unreadable: {report_path}: {exc}'
        ) from exc
    if not isinstance(report, dict):
        raise ValueError('deck-motion handoff report must be a JSON object')
    if report.get('schema') != 'ppt-master.pptx-postflight-report.v1':
        raise ValueError(
            'deck-motion handoff requires a ppt-master postflight report'
        )
    if report.get('status') not in {'passed', 'passed-with-warnings'}:
        raise ValueError('deck-motion handoff report is not a successful export')
    source = _as_dict(report.get('source'))
    current_fingerprint = (
        roundtrip_source_fingerprint(project_path)
        if source.get('authoring_roundtrip') is not None
        else _svg_source_fingerprint(svg_files)
    )
    if source.get('fingerprint') != current_fingerprint:
        raise ValueError(
            'deck-motion handoff does not match the current source inputs; '
            'run the base export again'
        )
    motion = report.get('deck_motion')
    if not isinstance(motion, dict):
        raise ValueError(
            'deck-motion handoff is missing from the base export report; '
            'run the base export again'
        )
    if motion.get('narration_timings') is True:
        raise ValueError(
            'deck-motion handoff must reference a base non-narrated export report'
        )
    if not isinstance(motion.get('transition'), dict):
        raise ValueError('deck-motion handoff transition must be an object')
    if not isinstance(motion.get('animation'), dict):
        raise ValueError('deck-motion handoff animation must be an object')
    if not isinstance(motion.get('cli_overrides'), dict):
        raise ValueError('deck-motion handoff cli_overrides must be an object')
    return motion


def _print_postflight_receipt(receipt: _PostflightReceipt) -> None:
    """Print the compact completion evidence; keep the full JSON on disk."""
    print(
        '  [POSTFLIGHT] '
        f'status={receipt.status} '
        f'quality_gate={receipt.quality_gate} '
        f'slides={receipt.slide_count} '
        f'warning_categories={len(receipt.warnings)}'
    )
    if (
        receipt.native_objects_requested
        or receipt.native_charts
        or receipt.native_tables
        or receipt.native_workbooks
    ):
        print(
            '  [NATIVE] '
            f'charts={receipt.native_charts} '
            f'tables={receipt.native_tables} '
            f'workbooks={receipt.native_workbooks}'
        )
    for warning in receipt.warnings:
        print(f'  [POSTFLIGHT][WARNING] {warning}')
    print(f'  [PPTX] {receipt.output_path}')
    print(f'  [REPORT] {receipt.report_path}')


def _declared_pptx_structure_mode(project_path: Path) -> str | None:
    """Return the explicitly locked SVG export mode, if the lock declares one."""
    lock_path = project_path / 'spec_lock.md'
    try:
        content = lock_path.read_text(encoding='utf-8')
    except OSError:
        return None
    section_match = _PPTX_STRUCTURE_SECTION_RE.search(content)
    if section_match is None:
        return None
    mode_match = _PPTX_STRUCTURE_MODE_RE.search(section_match.group(1))
    return mode_match.group(1).strip().lower() if mode_match else None


def _declared_canvas_viewbox(project_path: Path) -> str | None:
    """Return the project-lock root canvas without inferring from its name."""
    lock_path = project_path / 'spec_lock.md'
    try:
        from update_spec import parse_lock

        lock = parse_lock(lock_path)
    except (OSError, ValueError):
        return None
    canvas = lock.get('canvas', {})
    value = canvas.get('viewBox')
    return value.strip() if isinstance(value, str) and value.strip() else None


_XML_LANG_ATTR = '{http://www.w3.org/XML/1998/namespace}lang'


def _svg_root_language(project_path: Path) -> str | None:
    """Return the ``lang`` / ``xml:lang`` the first svg_output page declares.

    Quick Mode pages carry the deck language on the root ``<svg lang="...">``.
    """
    pages = discover_slide_svgs(project_path / 'svg_output')
    for page in pages[:1]:
        try:
            with open(str(page), 'rb') as page_file:
                for _event, elem in ET.iterparse(page_file, events=('start',)):
                    value = elem.get('lang') or elem.get(_XML_LANG_ATTR)
                    if isinstance(value, str) and value.strip():
                        try:
                            return normalize_language_tag(value)
                        except LanguageTagError as exc:
                            raise LanguageTagError(
                                f'{page.name} root lang is invalid: {exc}'
                            ) from exc
                    return None
        except ET.ParseError:
            return None
    return None


def _declared_primary_language(project_path: Path) -> str | None:
    """Return the canonical content language: the lock's, else the first page's root lang."""
    lock_path = project_path / 'spec_lock.md'
    try:
        from update_spec import parse_lock

        lock = parse_lock(lock_path)
    except (OSError, ValueError):
        lock = {}
    communication = lock.get('communication', {})
    value = communication.get('primary_language')
    if isinstance(value, str) and value.strip():
        try:
            return normalize_language_tag(value)
        except LanguageTagError as exc:
            raise LanguageTagError(
                'spec_lock.md communication.primary_language '
                f'is invalid: {exc}'
            ) from exc
    return _svg_root_language(project_path)


def _print_structure_contract_error(
    mode: str | None,
    *,
    requested_mode: str | None = None,
) -> None:
    """Explain an unsupported mode or a structured-export lock mismatch."""
    label = repr(mode) if mode is not None else 'missing'
    if requested_mode == 'structured':
        print(
            "Error: --pptx-structure structured requires an explicit "
            "spec_lock.md pptx_structure.mode: structured contract; found "
            + label + ".",
            file=sys.stderr,
        )
        print(
            "  A legacy lock without pptx_structure.mode defaults only to flat. "
            "Mirror/layout reuse must first create a current template workspace "
            "through skills/ppt-master/workflows/create-template.md, then generate "
            "new structured SVG pages.",
            file=sys.stderr,
        )
        return
    print(
        "Error: unsupported spec_lock.md pptx_structure.mode " + label + ". "
        "Current release modes are flat (style reference / free design / "
        "brand-only) and structured (mirror/layout reuse).",
        file=sys.stderr,
    )
    print(
        "  A legacy lock with no pptx_structure.mode defaults to flat. "
        "Explicit legacy or unknown values are not inferred. Mirror/layout reuse "
        "must first create a current template workspace "
        "through skills/ppt-master/workflows/create-template.md, then generate "
        "new structured SVG pages.",
        file=sys.stderr,
    )


def _native_object_fallbacks(svg_files: list[Path]) -> list[tuple[str, str, str]]:
    """Return fallback-only chart/table replacement statuses from SVG inputs."""
    fallbacks: list[tuple[str, str, str]] = []
    for svg_path in svg_files:
        try:
            root = ET.parse(svg_path).getroot()
        except (OSError, ET.ParseError):
            continue
        for elem in root.iter():
            status = native_replacement_status(elem)
            if not status or elem.tag.rsplit('}', 1)[-1] == 'metadata':
                continue
            marker_id = elem.get('id') or elem.get('data-name') or '<unnamed>'
            fallbacks.append((svg_path.name, marker_id, status))
    return fallbacks


def _native_object_preflight_findings(
    svg_files: list[Path],
) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    """Separate JSON-first payload failures from SVG-first projection findings."""
    payload_findings: list[tuple[str, str, str]] = []
    projection_findings: list[tuple[str, str, str]] = []
    for svg_path in svg_files:
        try:
            root = ET.parse(svg_path).getroot()
        except (OSError, ET.ParseError):
            continue
        parent_map = {
            child: parent
            for parent in root.iter()
            for child in parent
        }
        for elem in root.iter():
            if elem.tag.rsplit('}', 1)[-1] == 'metadata':
                continue
            if native_replacement_kind(elem) not in {'chart', 'table'}:
                continue
            marker_id = elem.get('id') or elem.get('data-name') or '<unnamed>'
            ancestors: list[ET.Element] = []
            parent = parent_map.get(elem)
            while parent is not None and parent is not root:
                if parent.tag.rsplit('}', 1)[-1] == 'g':
                    ancestors.append(parent)
                parent = parent_map.get(parent)
            try:
                warnings = native_object_projection_warnings(
                    elem,
                    ancestors=tuple(reversed(ancestors)),
                    document_root=root,
                )
            except RuntimeError as exc:
                if native_json_is_authoritative(elem):
                    payload_findings.append((svg_path.name, marker_id, str(exc)))
                    continue
                warnings = [f"projection validation failed: {exc}"]
            projection_findings.extend(
                (svg_path.name, marker_id, warning)
                for warning in warnings
            )
    return payload_findings, projection_findings


def _native_marker_status(
    svg_files: list[Path],
    *,
    native_objects: bool,
) -> tuple[bool, list[tuple[str, str, str]]]:
    """Find requested replacements, including unreachable ones, and invalid statuses."""
    has_markers = False
    blocked: list[tuple[str, str, str]] = []
    for svg_path in svg_files:
        try:
            root = ET.parse(svg_path).getroot()
        except (OSError, ET.ParseError) as exc:
            if native_objects:
                blocked.append((svg_path.name, '<svg>', f'cannot inspect markers: {exc}'))
            continue
        for elem in root.iter():
            if not native_objects and elem.tag.rsplit('}', 1)[-1] == 'metadata':
                continue
            reason = native_marker_release_block_reason(elem)
            if reason is None:
                if native_objects and native_replacement_kind(elem) in {'chart', 'table'}:
                    has_markers = True
                continue
            marker_id = elem.get('id') or elem.get('data-name') or '<unnamed>'
            blocked.append((svg_path.name, marker_id, reason))
    return has_markers, blocked


def _reconstruction_only_graphics(
    svg_files: list[Path],
) -> list[tuple[str, str, bool]]:
    """Return valid placeholder routes for non-blocking diagnostics."""
    diagnostics: list[tuple[str, str, bool]] = []
    for svg_path in svg_files:
        try:
            root = ET.parse(svg_path).getroot()
        except (OSError, ET.ParseError):
            continue
        for elem in root.iter():
            if elem.tag.rsplit('}', 1)[-1] == 'metadata':
                continue
            if native_fallback_kind(elem) != 'placeholder':
                continue
            if native_marker_release_block_reason(elem) is not None:
                continue
            marker_id = elem.get('id') or elem.get('data-name') or '<unnamed>'
            active_native = bool(native_replacement_kind(elem))
            diagnostics.append((svg_path.name, marker_id, active_native))
    return diagnostics


def _advance_only_config(config: dict) -> dict:
    """Keep inherited and per-slide dwell times when visual motion is off."""
    def advance(scope: object) -> dict:
        transition = _as_dict(_as_dict(scope).get('transition'))
        if 'auto_advance' in transition:
            return {'transition': {'auto_advance': transition['auto_advance']}}
        return {}

    return {
        'defaults': advance(config.get('defaults')),
        'slides': {
            name: timing for name, slide in _as_dict(config.get('slides')).items()
            if (timing := advance(slide))
        },
    }


def _recorded_narration_on_click_slides(
    ref_files: list[Path],
    animation_config: dict | None,
    animation: str | None,
    animation_trigger: str,
    animation_cli_overrides: dict[str, bool],
    *,
    roundtrip_source: Path | None = None,
    roundtrip_pages: tuple[RoundtripPage, ...] = (),
    roundtrip_patches: dict[int, RoundtripSlidePatch] | None = None,
) -> list[str]:
    """Return slides whose effective recorded-video animation trigger is on-click."""
    if animation_cli_overrides.get('animation') and animation is None:
        return []
    slides_cfg = _as_dict(_as_dict(animation_config).get('slides'))
    defaults = _as_dict(_as_dict(_as_dict(animation_config).get('defaults')).get('animation'))
    blocked: list[str] = []
    preserved: dict[str, tuple[int, tuple[int, ...]]] = {}
    if roundtrip_source is not None:
        from pptx_to_svg.ooxml_loader import OoxmlPackage

        with OoxmlPackage(roundtrip_source) as package:
            for page in roundtrip_pages:
                slide_patch = (roundtrip_patches or {}).get(page.output_index)
                if slide_patch is not None and slide_patch.animation_changed:
                    continue
                source = package.get_slide(page.source_slide)
                source_xml = ET.tostring(source.part.xml)
                dependencies = read_slide_click_dependencies(source_xml, include_after_effects=False)
                if not dependencies and read_slide_click_dependencies(source_xml):
                    print(
                        f"[ROUNDTRIP][WARNING] {page.svg_stem}: preserved next-click "
                        "after-effects require a click during unattended playback.",
                        file=sys.stderr,
                    )
                preserved[page.svg_stem] = (page.source_slide, dependencies)
    for svg_path in ref_files:
        if svg_path.stem in preserved:
            source_index, shape_ids = preserved[svg_path.stem]
            if shape_ids:
                blocked.append(
                    f"{svg_path.stem} (source slide {source_index}; shape id(s): "
                    + ', '.join(str(shape_id) for shape_id in shape_ids) + ')'
                )
            continue
        slide_cfg = _as_dict(slides_cfg.get(svg_path.stem))
        anim_cfg = _as_dict(slide_cfg.get('animation'))

        slide_animation = animation
        if not animation_cli_overrides.get('animation') and 'effect' in anim_cfg:
            slide_animation = normalize_animation_effect(anim_cfg.get('effect'))
        slide_trigger = animation_trigger
        if (
            not animation_cli_overrides.get('animation_trigger')
            and anim_cfg.get('trigger')
        ):
            slide_trigger = normalize_animation_trigger(anim_cfg.get('trigger'))

        groups_cfg = _as_dict(slide_cfg.get('groups'))
        after_effect = anim_cfg.get('after_effect', defaults.get('after_effect'))
        group_ids = list(groups_cfg)
        if slide_animation is not None and (
            slide_trigger == 'on-click' or after_effect_requires_click(after_effect)
        ):
            targets, _ = scan_svg_targets(svg_path, for_playback=True)
            # Only conversion knows which root primitives will become builds.
            # The builder checks those rows after reading back the slide.
            group_ids.extend(
                target.group_id for target in targets
                if not target.chrome and target.group_id not in groups_cfg
            )
        rows = ordered_animation_effects(group_ids, svg_path.stem, groups_cfg, slide_animation)
        if any(
            row.config.get('trigger_shape') is not None
            or row.config.get('trigger', slide_trigger) == 'on-click'
            or after_effect_requires_click(row.config.get('after_effect', after_effect))
            for row in rows
        ):
            blocked.append(svg_path.stem)
    return blocked


def _resolve_animation_config_source(
    project_path: Path,
    requested_config: str | None,
    *,
    recorded_narration: bool,
    no_animations: bool,
    roundtrip: bool,
) -> str | None:
    """Resolve the animation sidecar selected for this export."""
    if requested_config is not None or not recorded_narration or no_animations:
        return requested_config

    if roundtrip:
        return (
            'animations.json'
            if (project_path / 'animations.json').is_file()
            else None
        )

    canonical_exists = (project_path / 'animations.json').is_file()
    narration_exists = (project_path / 'narration_animations.json').is_file()
    if canonical_exists or narration_exists:
        return 'narration_animations.json'
    return None


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for the SVG to PPTX conversion tool."""
    require_skill_integrity()
    roundtrip_summary_line: str | None = None
    transition_choices = [
        'none',
        *NATIVE_TRANSITION_KEYS,
        *LEGACY_TRANSITION_KEYS,
    ]

    animation_choices = ['none', *ANIMATIONS, 'auto', 'mixed', 'random']

    parser = argparse.ArgumentParser(
        description='PPT Master - SVG to native DrawingML PPTX Tool',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f'''
Examples:
    %(prog)s projects/ppt169_demo                         # Default: native pptx -> exports/, svg_output -> backup/<ts>/
    %(prog)s projects/ppt169_demo -o out.pptx            # Explicit path (no backup/)
    %(prog)s projects/quick_generate_demo --quick-generate # Lockless inferred structure + postflight
    %(prog)s <import_workspace> --roundtrip               # authoring-svg-flat/ with source restoration

    # Disable transition / change transition effect
    %(prog)s projects/ppt169_demo -t none
    %(prog)s projects/ppt169_demo -t push --transition-duration 1.0

SVG source directory (-s):
    output   - svg_output (hand-authored source; native default)
    final    - svg_final (post-processed preview; diagnostic native input only)
    <any>    - Specify a subdirectory name directly
    Omit -s to use the default: native export reads svg_output.

Transition effects (-t/--transition):
    New selections use the 48 PowerPoint-native gallery keys. The 8 old
    names remain accepted only as compatibility inputs. Run
    scripts/pptx_animations.py --list for the categorized registry and
    --describe-transition <effect> for its Effect Options.

Per-element object animation (-a/--animation, native shapes mode):
    Use PowerPoint-native entrance_*, emphasis_*, path_*, and exit_* keys for
    new animation choices. The 29 old short names remain accepted only as
    compatibility inputs. Run scripts/pptx_animations.py --list for the
    complete categorized 232-key input registry.
    Notes: applied to top-level <g id="..."> SVG groups in z-order. Default is
           "none" (no auto element builds; page transitions still apply). Use
           "-a auto" to map effects from group id: chart→entrance_wipe,
           card-/step-/pillar-→entrance_fly,
           title/takeaway→entrance_fade; image-like ids
           hero/figure-/image/img-/kpi cycle canonical entrance presets;
           unmatched ids cycle entrance_fade/entrance_wipe/entrance_fly/
           entrance_zoom. Start mode set by --animation-trigger, matching
           PowerPoint's Start dropdown:
             on-click              one presenter click per group
             with-previous         all groups start together on slide entry
             after-previous (default)  cascade on slide entry;
                                       gap = --animation-stagger seconds
           mixed (compatible mode name) cycles a larger 16-preset canonical
           PowerPoint entrance pool by group order; random samples from the
           same entrance pool. Use explicit canonical keys for emphasis,
           motion-path, or exit duties. Use "-a none" to disable element
           builds explicitly.

Speaker notes:
    - Automatically reads Markdown notes files from the notes/ directory
    - Supports two naming conventions:
      1. Match by filename (recommended): 01_cover.md corresponds to 01_cover.svg
      2. Match by index: slide01.md corresponds to the 1st SVG (backward compatible)
    - Quick Mode and Guided Mode embed notes/ files by default. Use --no-notes to disable embedding.
    - --with-notes remains accepted as an explicit opt-in flag

Recorded narration:
    %(prog)s projects/ppt169_demo --recorded-narration audio \\
      --inherit-motion-from validation/<base>.report.json
    - Keeps speaker notes when enabled
    - Prepares PowerPoint recorded timings and narrations
    - Requires one m4a/mp3/wav file per slide
    - Unless --no-animations is set, recorded narration without an explicit
      config selects narration_animations.json when either sidecar exists
    - With no sidecar, --inherit-motion-from may restore base-report deck motion
    - Use --animation-config animations.json for narration-independent custom motion
    - Use --no-animations for narration and timings without animation motion
    - Embeds per-slide audio matched by SVG filename / slide number
    - Sets slide auto-advance from audio duration so video export can use
      "recorded timings and narrations"
    - Rejects on-click object animations; use after-previous or with-previous
    %(prog)s projects/ppt169_demo --narration-audio-dir audio
    - Lower-level audio embedding: embeds matched files but allows partial matches
    - Use only when you do not need a complete recorded-timings export
''',
    )

    parser.add_argument('project_path', type=str, help='Project directory path')
    parser.add_argument('-o', '--output', type=str, default=None, help='Output file path')
    parser.add_argument('--draft', action='store_true',
                        help='Stage draft.pptx and its report under validation/preview/ without a backup.')
    parser.add_argument('--publish-draft', action='store_true',
                        help='Publish the checked draft bytes and snapshot the authored SVGs.')
    parser.add_argument('--also-pdf', action='store_true',
                        help='Include validation/preview/draft.pdf with --publish-draft.')
    parser.add_argument('-s', '--source', type=str, default=None,
                        help='Project-relative SVG source directory. Default: '
                             'svg_output/. Pass another directory explicitly.')
    parser.add_argument('-f', '--format', type=str,
                        choices=list(CANVAS_FORMATS.keys()), default=None,
                        help='Require SVG canvases to match this registered format')
    parser.add_argument('-q', '--quiet', action='store_true', help='Quiet mode')
    parser.add_argument(
        '--quick-generate',
        action='store_true',
        help=(
            'Export a Quick Mode SVG roster from svg_output/ without '
            'spec_lock.md. Require a matching final quality report, infer one '
            'consistent canvas, infer flat versus structured output from the '
            'complete SVG roster, and support normal export capabilities.'
        ),
    )
    parser.add_argument(
        '--primary-language',
        type=str,
        default=None,
        metavar='TAG',
        help=(
            'Deck language as a BCP-47 tag (vi-VN, he-IL). Overrides '
            'spec_lock.md communication.primary_language and the root '
            '<svg lang="..."> of the first page; sets run proofing language, '
            'right-to-left defaults, theme script slots, and docProps.'
        ),
    )
    parser.add_argument(
        '--roundtrip',
        action='store_true',
        help=(
            'Source-preserving import export from authoring-svg-flat/ against '
            'the validated sources/source.pptx and analysis contracts emitted '
            'by pptx_to_svg.py --roundtrip. Unchanged authoring objects recover '
            'their source semantics; edited inline objects remain authored SVG, '
            'while atomic source-proxy edits fail closed. No '
            'other -s/--source directory is accepted in round-trip mode.'
        ),
    )
    parser.add_argument(
        '--enable-dangerous-nonconforming-svg-export',
        action='store_true',
        help=(
            'Apply supported compatibility normalizations to svg_output/ or an '
            'explicit -s/--source, then run the ordinary strict converter. '
            'Cannot be combined with --roundtrip or --quick-generate. '
            'Unnormalized contract, resource, conversion, relationship, and '
            'package failures remain blocking.'
        ),
    )

    text_flow_group = parser.add_mutually_exclusive_group()
    text_flow_group.add_argument(
        '--reflow-text',
        action='store_const',
        const=TEXT_FLOW_REFLOW,
        dest='text_flow',
        help=(
            'Let PowerPoint automatically reflow conservative dy-stacked text '
            'inside one editable text frame.'
        ),
    )
    text_flow_group.add_argument(
        '--merge-paragraphs',
        action='store_const',
        const=TEXT_FLOW_REFLOW,
        dest='text_flow',
        help='Compatibility alias for --reflow-text.',
    )
    text_flow_group.add_argument(
        '--no-merge',
        action='store_const',
        const=TEXT_FLOW_SPLIT,
        dest='text_flow',
        help=(
            'Emit every positioned visual line as its own text frame for '
            'strict per-line SVG positioning.'
        ),
    )
    parser.set_defaults(text_flow=TEXT_FLOW_PRESERVE)
    parser.add_argument(
        '--conversion-trace',
        nargs='?',
        const='',
        default=None,
        metavar='PATH',
        help='Write per-slide SVG conversion diagnostics. Without PATH, write '
             '<project>/validation/<output_stem>.trace.json; relative PATHs '
             'are resolved from the project root.',
    )
    parser.add_argument(
        '--native-charts-and-tables',
        dest='native_objects',
        action='store_true',
        default=False,
        help=(
            'Replace opt-in data-pptx-replace-with chart/table groups with '
            'PowerPoint native Chart/Table objects. This data-object route may '
            'normalize styling or omit fallback-only visuals. Default-off markers '
            'export as editable SVG-derived DrawingML shapes. With no chart/table '
            'markers this flag is a no-op. Only enabled replacements add '
            '_native_charts_tables before any _narrated or _kiosk suffix. '
            'An explicit -o name is always used unchanged.'
        ),
    )
    parser.add_argument(
        '--native-objects',
        dest='native_objects',
        action='store_true',
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        '--pptx-structure',
        choices=[
            'structured',
            'flat',
            'baseline',
            'template',
            'preserve',
            'generated',
        ],
        default=None,
        help=(
            'PPTX structure strategy for native export. Omitting this flag reads '
            'spec_lock.md; a legacy lock without pptx_structure.mode defaults to '
            'flat. Quick Mode requires this flag to be omitted and infers flat/structured '
            'from the complete SVG roster. Flat is the style-reference/free-design/'
            'brand-only release mode and '
            'builds one clean project-owned Master plus Blank Layout while keeping '
            'all SVG objects slide-local; structured is the mirror/layout reuse '
            'mode and requires complete explicit metadata. baseline, template, '
            'preserve, and generated are accepted only to report a migration error.'
        ),
    )
    parser.add_argument('--no-image-optimize', action='store_true',
                        help='Disable native PPTX raster image optimization and always embed '
                             'the original image bytes.')
    parser.add_argument('--image-max-dimension', type=int, default=2560,
                        help='Preferred raster cap in pixels. Cap mode re-encodes only images '
                             'that require resizing or EXIF geometry normalization, and may '
                             'retain more pixels for cropped/stretched visible resolution '
                             '(default: 2560).')
    parser.add_argument('--image-sizing', choices=['cap', 'display'], default='cap',
                        help='Raster sizing mode: cap preserves original bytes unless resizing '
                             'or EXIF geometry normalization is required; display targets the '
                             'SVG rendered box for explicit compaction (default: cap).')
    parser.add_argument('--image-scale', type=float, default=2.0,
                        help='Target optimized image pixels per SVG display pixel '
                             'when --image-sizing=display (default: 2.0).')
    parser.add_argument('--image-quality', type=int, default=85,
                        help='JPEG quality for raster images re-encoded during optimization, '
                             '1-100 (default: 85).')

    def non_negative_float(value: str) -> float:
        try:
            number = float(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"must be a number: {value}") from exc
        if not math.isfinite(number):
            raise argparse.ArgumentTypeError("must be finite")
        if number < 0:
            raise argparse.ArgumentTypeError("must be non-negative")
        return number

    def positive_float(value: str) -> float:
        number = non_negative_float(value)
        if number <= 0:
            raise argparse.ArgumentTypeError("must be greater than zero")
        return number

    parser.add_argument('-t', '--transition', type=str, choices=transition_choices, default=None,
                        help='Page transition effect (default: fade; "none" removes visual motion)')
    parser.add_argument('--transition-duration', type=non_negative_float, default=None,
                        help='Transition duration in seconds (default: 0.4)')
    parser.add_argument('--auto-advance', type=non_negative_float, default=None,
                        help='Auto-advance interval in seconds (default: manual advance)')
    parser.add_argument('--kiosk', action='store_true',
                        help='Export as a looping kiosk show: PowerPoint ignores click and '
                             'keyboard advance, so only --auto-advance timings and hyperlinks '
                             'move between slides')

    parser.add_argument('-a', '--animation', type=str, choices=animation_choices,
                        default=None,
                        help='Per-element object animation (native shapes mode '
                             'only). Default "none" (no auto element builds; page '
                             'transitions still apply). Pick a native entrance_*/'
                             'emphasis_*/path_*/exit_* key or "auto" '
                             '(map effect from group id — image-like ids cycle a '
                             'richer canonical pool for visual variation, fallback '
                             'cycles entrance_fade/entrance_wipe/entrance_fly/'
                             'entrance_zoom), "mixed" (canonical 16-preset entrance '
                             'pool), or "random" (the same entrance pool). Use '
                             'explicit keys for emphasis/path/exit. Legacy short '
                             'names remain accepted only for compatibility.')
    parser.add_argument('--animation-duration', type=positive_float, default=None,
                        help='Per-element object-animation duration in seconds '
                             '(default: 0.4; instantaneous native presets keep their '
                             'PowerPoint-authored duration)')
    parser.add_argument('--animation-trigger', type=str,
                        choices=['on-click', 'with-previous', 'after-previous'],
                        default=None,
                        help='Per-element Start mode (matches PowerPoint Start dropdown): '
                             '"on-click" (one click per element), '
                             '"with-previous" (all start together on slide entry), '
                             '"after-previous" (default, cascade after the previous element).')
    parser.add_argument('--animation-stagger', type=non_negative_float, default=None,
                        help='Delay between elements in --animation-trigger=after-previous '
                             '(seconds, default 0.2). Ignored in other modes.')
    animation_source = parser.add_mutually_exclusive_group()
    animation_source.add_argument(
        '--animation-config',
        type=str,
        default=None,
        help=(
            'Per-slide/per-object animation config. While motion remains enabled, '
            'recorded narration without an explicit config selects '
            '<project>/narration_animations.json when either animation sidecar '
            'exists, or may inherit base postflight motion with '
            '--inherit-motion-from when neither exists. '
            'Other exports default to <project>/animations.json when present.'
        ),
    )
    animation_source.add_argument(
        '--no-animations',
        action='store_true',
        help=(
            'Export without object animations or page-transition motion. '
            'Narration audio and slide advance timings are preserved.'
        ),
    )

    notes_mode = parser.add_mutually_exclusive_group()
    notes_mode.add_argument(
        '--with-notes',
        action='store_true',
        help='Explicitly enable speaker notes embedding (enabled by default whenever notes/ files exist)',
    )
    notes_mode.add_argument(
        '--no-notes',
        action='store_true',
        help='Disable speaker notes embedding (enabled by default whenever notes/ files exist)',
    )
    parser.add_argument('--narration-audio-dir', type=str, default=None,
                        help='Low-level audio embedding from this directory; allows partial matches. '
                             'The default export filename includes the _narrated suffix.')
    parser.add_argument('--use-narration-timings', action='store_true',
                        help='Set slide auto-advance timings from narration audio durations')
    parser.add_argument('--recorded-narration', type=str, default=None,
                        help='Prepare PowerPoint recorded timings and narrations from a complete audio '
                             'directory. The default export filename includes the _narrated suffix '
                             '(<project>_<ts>_narrated.pptx) to tell them apart from silent exports.')
    parser.add_argument('--narration-padding', type=non_negative_float, default=0.5,
                        help='Seconds to add after each narration before auto-advance (default: 0.5)')
    parser.add_argument(
        '--narration-start-floor',
        type=non_negative_float,
        default=DEFAULT_NARRATION_START_FLOOR,
        help=(
            'Minimum seconds from slide-transition start to narration start; '
            'set 0 to start immediately after the transition '
            f'(default: {DEFAULT_NARRATION_START_FLOOR})'
        ),
    )
    parser.add_argument(
        '--inherit-motion-from',
        type=str,
        default=None,
        metavar='BASE_POSTFLIGHT_REPORT',
        help=(
            'For recorded narration, inherit source-bound deck-wide transition, '
            'animation, and advance settings from a successful base export report'
        ),
    )

    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    legacy_native_objects = '--native-objects' in raw_argv
    args = parser.parse_args(raw_argv)
    if args.draft and args.publish_draft:
        print("Error: --draft and --publish-draft are mutually exclusive.", file=sys.stderr)
        return 1
    if (args.draft or args.publish_draft) and (args.output is not None or args.roundtrip):
        mode = "--draft" if args.draft else "--publish-draft"
        print(f"Error: {mode} cannot be combined with -o/--output or --roundtrip.", file=sys.stderr)
        return 1
    if args.also_pdf and not args.publish_draft:
        print("Error: --also-pdf requires --publish-draft.", file=sys.stderr)
        return 1
    if args.publish_draft:
        project = Path(args.project_path)
        try:
            export_artifacts.publish_draft(
                project, _project_name(project), now=datetime.now(), also_pdf=args.also_pdf,
            )
        except (OSError, ValueError) as exc:
            print(f"Error: cannot publish draft: {exc}", file=sys.stderr)
            return 1
        return 0

    compatibility_export = args.enable_dangerous_nonconforming_svg_export
    if legacy_native_objects:
        print(
            'Warning: --native-objects is deprecated; use '
            '--native-charts-and-tables.',
            file=sys.stderr,
        )
    if args.animation_config is not None and not args.animation_config.strip():
        print(
            'Error: --animation-config must be a non-empty file path',
            file=sys.stderr,
        )
        return 1
    if args.inherit_motion_from and not args.recorded_narration:
        print(
            'Error: --inherit-motion-from requires --recorded-narration',
            file=sys.stderr,
        )
        return 1
    if args.inherit_motion_from and args.no_animations:
        print(
            'Error: --inherit-motion-from cannot be combined with --no-animations',
            file=sys.stderr,
        )
        return 1

    if compatibility_export:
        conflicts: list[str] = []
        if args.roundtrip:
            conflicts.append('--roundtrip')
        if args.quick_generate:
            conflicts.append('--quick-generate')
        if args.pptx_structure not in {None, 'flat'}:
            conflicts.append('--pptx-structure must be omitted or flat')
        if conflicts:
            print(
                'Error: --enable-dangerous-nonconforming-svg-export cannot '
                'be used because ' + ', '.join(conflicts),
                file=sys.stderr,
            )
            return 1
        print(
            'Warning: dangerous nonconforming SVG export is enabled. Supported '
            'compatibility rewrites will run before strict conversion; visual '
            'fidelity must be reviewed.',
            file=sys.stderr,
        )

    if args.roundtrip:
        conflicts: list[str] = []
        if args.quick_generate:
            conflicts.append('--quick-generate')
        if args.source not in {None, AUTHORING_SVG_FLAT_DIR.as_posix()}:
            conflicts.append(
                '-s/--source must be omitted or authoring-svg-flat'
            )
        if args.pptx_structure is not None:
            conflicts.append('--pptx-structure must be omitted')
        if conflicts:
            print(
                "Error: --roundtrip cannot be used because "
                + ", ".join(conflicts),
                file=sys.stderr,
            )
            return 1
        args.source = AUTHORING_SVG_FLAT_DIR.as_posix()
        args.pptx_structure = 'preserve'

    diagnostic_source = args.source not in {None, 'output'}

    if args.quick_generate:
        conflicts: list[str] = []
        if args.source not in {None, 'output'}:
            conflicts.append('--source must be omitted or output')
        if args.pptx_structure is not None:
            conflicts.append(
                '--pptx-structure must be omitted in Quick Mode (inferred from svg_output/)'
            )
        if conflicts:
            print(
                "Error: --quick-generate cannot be combined with: "
                + ", ".join(conflicts),
                file=sys.stderr,
            )
            return 1
    elif (diagnostic_source or compatibility_export) and not args.roundtrip:
        if args.pptx_structure not in {None, 'flat'}:
            print(
                "Error: a diagnostic or dangerous compatibility source "
                "supports only --pptx-structure flat",
                file=sys.stderr,
            )
            return 1
        args.pptx_structure = 'flat'

    project_path = Path(args.project_path)
    if not project_path.exists():
        print(f"Error: Path does not exist: {project_path}")
        return 1
    page_plan_path = project_path / ROUNDTRIP_PAGE_PLAN_PATH
    if page_plan_path.exists() and not args.roundtrip:
        print(
            "Error: page_plan.json is valid only for --roundtrip export from "
            "a pptx_to_svg.py --roundtrip workspace",
            file=sys.stderr,
        )
        return 1
    if page_plan_path.exists() and args.roundtrip:
        required_roundtrip_paths = (
            ROUNDTRIP_MANIFEST_PATH,
            native_structure_path(project_path).relative_to(project_path),
            source_pptx_path(project_path).relative_to(project_path),
        )
        missing_roundtrip_paths = [
            relative.as_posix()
            for relative in required_roundtrip_paths
            if not (project_path / relative).is_file()
        ]
        if missing_roundtrip_paths:
            print(
                "Error: page_plan.json requires a pptx_to_svg.py --roundtrip "
                "workspace; missing: "
                + ", ".join(missing_roundtrip_paths),
                file=sys.stderr,
            )
            return 1

    structure_lock = None
    native_structure_contract = None
    roundtrip_manifest: dict[str, object] | None = None
    roundtrip_resources: tuple[WorkspaceResourceSpec, ...] = ()
    pptx_structure = args.pptx_structure
    lock_path = project_path / 'spec_lock.md'
    lockless_export = (
        args.quick_generate
        or diagnostic_source
        or compatibility_export
    )
    if not lockless_export and not lock_path.is_file():
        print(
            "Error: spec_lock.md is required for release SVG export",
            file=sys.stderr,
        )
        return 1
    declared_structure_mode = (
        None
        if lockless_export
        else _declared_pptx_structure_mode(project_path)
    )
    primary_language = None
    try:
        primary_language = (
            normalize_language_tag(args.primary_language)
            if args.primary_language
            else _declared_primary_language(project_path)
        )
    except LanguageTagError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if primary_language is None:
        print(
            "Warning: no deck language declared ("
            + (
                "root <svg lang=\"...\"> on the first page, or --primary-language"
                if lockless_export
                else "spec_lock.md communication.primary_language"
            )
            + "); using legacy per-run language detection.",
            file=sys.stderr,
        )
    if (
        pptx_structure in _LEGACY_PPTX_STRUCTURE_MODES
        and not (args.roundtrip and pptx_structure == 'preserve')
    ):
        _print_structure_contract_error(pptx_structure)
        return 1
    if (
        declared_structure_mode is not None
        and declared_structure_mode not in _RELEASE_PPTX_STRUCTURE_MODES
    ):
        _print_structure_contract_error(declared_structure_mode)
        return 1
    if pptx_structure is None:
        if args.quick_generate:
            pass
        elif declared_structure_mode is None:
            pptx_structure = 'flat'
            print(
                "Warning: spec_lock.md has no pptx_structure.mode; using flat "
                "compatibility mode.",
                file=sys.stderr,
            )
        else:
            pptx_structure = declared_structure_mode
    elif pptx_structure == 'structured' and declared_structure_mode != 'structured':
        _print_structure_contract_error(
            declared_structure_mode,
            requested_mode='structured',
        )
        return 1

    if args.roundtrip:
        structure_lock = PptxStructureLock(
            mode='preserve',
            source_template=source_pptx_path(project_path),
            native_structure=native_structure_path(project_path),
        )
        try:
            native_structure_contract = load_native_structure_contract(
                structure_lock,
            )
        except TemplateStructureError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        try:
            roundtrip_manifest = load_roundtrip_manifest(project_path)
            if roundtrip_manifest is None:
                raise RuntimeError(
                    "Round-trip export requires analysis/roundtrip_manifest.json"
                )
            roundtrip_resources = workspace_resource_specs(
                project_path,
                roundtrip_manifest,
            )
            if args.output:
                # Reject explicit source collisions before materializing any pages.
                validate_roundtrip_output_path(project_path, Path(args.output), roundtrip_manifest)
        except (OSError, RuntimeError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if (
        pptx_structure in _RELEASE_PPTX_STRUCTURE_MODES
        and declared_structure_mode == pptx_structure
    ):
        try:
            structure_lock = load_pptx_structure_lock(project_path)
        except TemplateStructureError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if structure_lock is None or structure_lock.mode != pptx_structure:
            print(
                "Error: spec_lock.md must contain one complete "
                f"pptx_structure.mode: {pptx_structure} contract",
                file=sys.stderr,
            )
            return 1

    theme_font_spec = None
    master_text_style_spec = None
    theme_color_spec = None
    source_theme_xml = None
    source_theme_xml_by_master = None
    source_embedded_fonts = None
    mirror_source_themes = (
        structure_lock is not None
        and structure_lock.mode == "structured"
        and structure_lock.template_reuse_scope == "mirror"
    )
    if (
        pptx_structure in {'flat', 'structured'}
        and not lockless_export
    ):
        try:
            if pptx_structure == "structured" and not mirror_source_themes:
                # Resolve authored themes in the builder once Layout prototypes are known.
                master_text_style_spec = resolve_master_text_style(project_path)
            else:
                theme_font_spec, master_text_style_spec = resolve_project_typography(
                    project_path, primary_language,
                )
                theme_color_spec = resolve_project_colors(project_path)
        except (ThemeFontError, ThemeColorError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    elif (
        pptx_structure in {'flat', 'preserve'}
        and (diagnostic_source or compatibility_export)
    ):
        try:
            (
                theme_color_spec,
                theme_font_spec,
                source_theme_xml,
                source_embedded_fonts,
            ) = _load_diagnostic_import_source(project_path)
        except (EmbeddedFontError, ThemeFontError, ThemeColorError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    template_dir = project_path / "templates"
    source_themes_path = template_dir / SOURCE_THEMES_FILENAME
    if (
        source_themes_path.exists()
        and not mirror_source_themes
        and not args.quick_generate
    ):
        print(
            "Error: templates/source_themes.json is allowed only for a "
            "structured mirror contract",
            file=sys.stderr,
        )
        return 1
    if mirror_source_themes:
        try:
            source_theme_xml_by_master = load_template_source_themes(template_dir)
        except TemplateStructureError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    if args.image_max_dimension < 1:
        print("Error: --image-max-dimension must be >= 1", file=sys.stderr)
        return 1
    if args.image_scale < 1:
        print("Error: --image-scale must be >= 1", file=sys.stderr)
        return 1
    if not 1 <= args.image_quality <= 100:
        print("Error: --image-quality must be between 1 and 100", file=sys.stderr)
        return 1

    project_name = project_path.resolve().name if args.roundtrip else _project_name(project_path)

    canvas_format = args.format
    expected_viewbox = (
        None
        if lockless_export
        else _declared_canvas_viewbox(project_path)
    )
    if expected_viewbox is None and not lockless_export:
        print(
            "Error: spec_lock.md must contain canvas.viewBox for release export",
            file=sys.stderr,
        )
        return 1

    # Native DrawingML is the only PPTX product. ``svg_output/`` is the default;
    # ``-s`` selects another project-relative SVG directory.
    native_source = args.source or 'output'
    if native_source in {'final', 'svg_final'}:
        print(
            'Warning: finalize_svg.py normally flattens multi-line <tspan> paragraphs '
            'in svg_final into separate single-line shapes. Use svg_output for '
            'editable paragraphs and text reflow.',
            file=sys.stderr,
        )
    native_files, native_source_dir = find_svg_files(
        project_path,
        native_source,
        allow_fallback=False,
    )
    effective_animation_config = _resolve_animation_config_source(
        project_path,
        args.animation_config,
        recorded_narration=bool(args.recorded_narration),
        no_animations=args.no_animations,
        roundtrip=args.roundtrip,
    )
    draft_meta = None
    if args.draft:
        try:
            draft_meta = export_artifacts.prepare_draft(
                project_path, project_name=project_name, svg_dir=native_source_dir,
                diagnostic_source=diagnostic_source, include_notes=not args.no_notes,
                animation_config=effective_animation_config,
            )
        except (OSError, ValueError) as exc:
            print(f"Error: cannot prepare draft: {exc}", file=sys.stderr)
            return 1
    if args.roundtrip:
        native_files = [
            path
            for path in native_files
            if re.fullmatch(r'slide_\d+\.svg', path.name)
        ]
    if not native_files:
        if args.quick_generate:
            print(
                "Error: No SVG files found for --quick-generate in: "
                f"{project_path / 'svg_output'}",
                file=sys.stderr,
            )
        elif compatibility_export and args.source is None:
            print(
                "Error: No SVG files found for dangerous compatibility export in: "
                f"{project_path / 'svg_output'}",
                file=sys.stderr,
            )
        elif args.source is not None:
            requested_dir = project_path / native_source_dir
            print(
                "Error: No SVG files found in explicitly requested source: "
                f"{requested_dir}",
                file=sys.stderr,
            )
        else:
            print("Error: No SVG files found", file=sys.stderr)
        return 1

    quick_template_specs = None
    if args.quick_generate:
        try:
            quick_template_specs = parse_optional_layout_slides(native_files)
        except TemplateStructureError as exc:
            print(
                "Error: Quick Mode SVG structure inference failed: "
                f"{exc}",
                file=sys.stderr,
            )
            return 1
        pptx_structure = (
            'structured' if quick_template_specs is not None else 'flat'
        )
        print(
            "  Quick Mode PPTX structure: "
            f"{pptx_structure} (inferred from {len(native_files)} SVG page(s))"
        )
        # Brand and Style templates may also produce flat slides. Leave their
        # existing theme handling and structured placeholder sizing intact.
        infer_flat_theme = (
            quick_template_specs is None
            and not lock_path.is_file()
            and not source_themes_path.exists()
            and not (template_dir / "design_spec.md").is_file()
            and not any(template_dir.glob("design_spec.*.*.md"))
        )
        try:
            if infer_flat_theme or (
                primary_language is not None
                and (quick_template_specs is None or source_themes_path.exists())
            ):
                theme_font_spec = load_theme_font_spec_from_pages(
                    project_path, primary_language, exclude_shifted=infer_flat_theme,
                )
            if infer_flat_theme:
                theme_color_spec = resolve_project_colors(project_path, exclude_shifted=True)
            if infer_flat_theme or quick_template_specs is not None:
                (
                    master_text_style_spec,
                    quick_title_px,
                    quick_body_px,
                ) = infer_master_text_style_spec(
                    native_files, include_visible_text=infer_flat_theme, exclude_shifted=infer_flat_theme,
                )
                print(
                    "  Quick Mode Master text defaults: "
                    f"title {quick_title_px:g}px, body {quick_body_px:g}px "
                    f"(inferred from {pptx_structure} SVG pages)"
                )
        except (ThemeFontError, ThemeColorError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if source_themes_path.exists():
            if quick_template_specs is None:
                print(
                    "Warning: templates/source_themes.json is ignored because "
                    "Quick Mode SVG pages declare no structured Master/Layout contract.",
                    file=sys.stderr,
                )
            else:
                try:
                    available_source_themes = load_template_source_themes(template_dir) or {}
                except TemplateStructureError as exc:
                    print(f"Error: {exc}", file=sys.stderr)
                    return 1
                used_master_keys = {
                    spec.master_key for spec in quick_template_specs
                }
                missing_source_themes = sorted(
                    used_master_keys - set(available_source_themes)
                )
                if missing_source_themes:
                    print(
                        "Error: Quick Mode structured SVG pages reference Master(s) "
                        "missing from templates/source_themes.json: "
                        + ", ".join(missing_source_themes),
                        file=sys.stderr,
                    )
                    return 1
                source_theme_xml_by_master = {
                    master_key: available_source_themes[master_key]
                    for master_key in used_master_keys
                }

    ref_files = native_files
    authoring_roundtrip_temporary: tempfile.TemporaryDirectory[str] | None = None
    authoring_roundtrip_report: dict[str, object] | None = None
    roundtrip_pages: tuple[RoundtripPage, ...] = ()
    roundtrip_page_plan_present = False
    roundtrip_page_sources: tuple[int, ...] | None = None
    if args.roundtrip:
        authoring_source_dir = project_path / native_source_dir
        if not is_flat_authoring_bundle(authoring_source_dir):
            print(
                "Error: --roundtrip requires authoring-svg-flat/ with "
                "authoring_manifest.json: "
                f"{authoring_source_dir}",
                file=sys.stderr,
            )
            return 1
        authoring_roundtrip_temporary = tempfile.TemporaryDirectory(
            prefix='.authoring-roundtrip-',
            dir=project_path.resolve(),
        )
        try:
            materialized = materialize_flat_authoring_roundtrip(
                project_path.resolve(),
                authoring_source_dir.resolve(),
                Path(authoring_roundtrip_temporary.name),
            )
        except (AuthoringRoundtripError, OSError) as exc:
            authoring_roundtrip_temporary.cleanup()
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        native_files = list(materialized.svg_files)
        ref_files = list(materialized.authoring_files)
        roundtrip_pages = materialized.pages
        roundtrip_page_plan_present = materialized.page_plan_present
        if roundtrip_page_plan_present:
            roundtrip_page_sources = tuple(
                page.source_slide
                for page in roundtrip_pages
            )
        authoring_roundtrip_report = materialized.report
        totals = materialized.report.get('totals')
        if isinstance(totals, dict):
            print(
                "  Authoring round-trip materialized: "
                f"{len(native_files)} slide(s), "
                f"{totals.get('unchanged_refs', 0)} unchanged ref(s), "
                f"{totals.get('edited_refs', 0)} edited ref(s), "
                f"{totals.get('deleted_refs', 0)} deleted ref(s)"
            )
        if roundtrip_page_plan_present:
            print(
                "  Round-trip page plan: "
                f"{len(roundtrip_pages)} output page(s) from "
                f"{len(set(roundtrip_page_sources or ()))} source slide(s)"
            )

    changed_resources_by_page: dict[int, frozenset[str]] = {}
    if args.roundtrip:
        if roundtrip_manifest is None:
            print("Error: Round-trip manifest is missing", file=sys.stderr)
            return 1
        try:
            changed_resources_by_page = _changed_roundtrip_resource_pages(
                roundtrip_resources,
                roundtrip_manifest,
                roundtrip_pages,
            )
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    changed_resource_pages = frozenset(changed_resources_by_page)

    roundtrip_passthrough_slides: set[int] = set()
    roundtrip_slide_patches: dict[int, RoundtripSlidePatch] = {}
    roundtrip_passthrough_overridden = any((
        args.no_notes,
        args.no_animations,
        args.transition is not None,
        args.transition_duration is not None,
        args.auto_advance is not None,
        args.animation is not None,
        args.animation_duration is not None,
        args.animation_stagger is not None,
        args.animation_trigger is not None,
        args.animation_config is not None,
        args.recorded_narration is not None,
        args.narration_audio_dir is not None,
        args.use_narration_timings,
        args.inherit_motion_from is not None,
        args.image_sizing == 'display',
        args.text_flow != TEXT_FLOW_PRESERVE,
    ))
    if args.roundtrip and not roundtrip_passthrough_overridden:
        try:
            roundtrip_passthrough_slides = _roundtrip_passthrough_candidates(
                project_path.resolve(),
                native_files,
                roundtrip_pages,
                source_dir=args.source or native_source_dir,
                authoring_report=authoring_roundtrip_report,
                changed_resource_pages=changed_resource_pages,
            )
        except (RuntimeError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if roundtrip_passthrough_slides:
            print(
                "  Source slide passthrough: "
                f"{len(roundtrip_passthrough_slides)}/{len(native_files)} "
                "slide(s) retain original XML and relationships"
            )
        if authoring_roundtrip_report is not None:
            authoring_roundtrip_report['source_slide_passthrough'] = {
                'count': len(roundtrip_passthrough_slides),
                'slides': sorted(roundtrip_passthrough_slides),
            }
    if args.roundtrip:
        roundtrip_external_animation_config = False
        if args.animation_config is not None:
            requested_animation_config = Path(args.animation_config)
            if not requested_animation_config.is_absolute():
                requested_animation_config = (
                    project_path / requested_animation_config
                )
            roundtrip_external_animation_config = (
                requested_animation_config.resolve()
                != (project_path / 'animations.json').resolve()
            )
        roundtrip_motion_overridden = any((
            args.no_animations,
            args.transition is not None,
            args.transition_duration is not None,
            args.auto_advance is not None,
            args.animation is not None,
            args.animation_duration is not None,
            args.animation_stagger is not None,
            args.animation_trigger is not None,
            args.animation_config is not None,
            args.recorded_narration is not None,
            args.narration_audio_dir is not None,
            args.use_narration_timings,
            args.inherit_motion_from is not None,
        ))
        roundtrip_transition_overridden = any((
            args.no_animations,
            args.transition is not None,
            args.transition_duration is not None,
            args.auto_advance is not None,
            args.recorded_narration is not None,
            args.narration_audio_dir is not None,
            args.use_narration_timings,
            args.inherit_motion_from is not None,
        ))
        roundtrip_transition_replaced = any((
            args.no_animations,
            args.transition is not None,
            args.transition_duration is not None,
            args.inherit_motion_from is not None,
        ))
        roundtrip_animation_overridden = any((
            args.no_animations,
            args.animation is not None,
            args.animation_duration is not None,
            args.animation_stagger is not None,
            args.animation_trigger is not None,
            roundtrip_external_animation_config,
            args.inherit_motion_from is not None,
        ))
        try:
            roundtrip_slide_patches = _roundtrip_slide_patches(
                project_path.resolve(),
                authoring_roundtrip_report,
                roundtrip_passthrough_slides,
                roundtrip_pages,
                changed_resource_pages=changed_resource_pages,
                force_visual_changed=(
                    args.image_sizing == 'display'
                    or args.text_flow != TEXT_FLOW_PRESERVE
                ),
                force_motion_changed=roundtrip_motion_overridden,
                force_transition_changed=roundtrip_transition_overridden,
                force_transition_replaced=roundtrip_transition_replaced,
                force_animation_changed=roundtrip_animation_overridden,
                force_notes_changed=args.no_notes,
                force_advance_changed=any((
                    args.auto_advance is not None,
                    args.recorded_narration is not None,
                    args.use_narration_timings,
                    args.inherit_motion_from is not None,
                )),
            )
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        try:
            if roundtrip_page_plan_present:
                _report_roundtrip_omitted_opaque_payloads(
                    project_path.resolve(),
                    roundtrip_pages,
                )
            opaque_dependencies = _opaque_roundtrip_slide_dependencies(
                project_path.resolve()
            )
            opaque_dependency_refs = (
                _opaque_roundtrip_dependency_owner_refs(
                    project_path.resolve(),
                    opaque_dependencies,
                )
            )
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        blocked_dependencies: dict[int, tuple[int, list[str]]] = {}
        for page in roundtrip_pages:
            dependencies = opaque_dependencies.get(page.source_slide)
            if (
                not dependencies
                or page.output_index in roundtrip_passthrough_slides
            ):
                continue
            patch = roundtrip_slide_patches.get(page.output_index)
            if patch is None:
                blocked_dependencies[page.output_index] = (
                    page.source_slide,
                    dependencies,
                )
                continue
            owner_refs = opaque_dependency_refs.get(page.source_slide, {})
            affected_refs = patch.edited_ref_ids | patch.deleted_ref_ids
            affected_paths = {
                path
                for source_ref in affected_refs
                for path in owner_refs.get(source_ref, ())
            }
            mapped_paths = {
                path
                for paths in owner_refs.values()
                for path in paths
            }
            if patch.authoring_visual_changed:
                affected_paths.update(set(dependencies) - mapped_paths)
            if affected_paths:
                blocked_dependencies[page.output_index] = (
                    page.source_slide,
                    sorted(affected_paths),
                )
        if blocked_dependencies:
            print(
                "Error: round-trip page export would drop source video, audio, "
                "or opaque native payload relationships:",
                file=sys.stderr,
            )
            for index, (source_slide, paths) in sorted(
                blocked_dependencies.items()
            ):
                print(
                    f"  output page {index} (source slide {source_slide}): "
                    + ", ".join(paths),
                    file=sys.stderr,
                )
            print(
                "Keep each listed source slide in page_plan.json, or remove the "
                "opaque relationship from the source deck before importing.",
                file=sys.stderr,
            )
            return 1

        direct_passthrough_count = (
            0
            if roundtrip_page_plan_present
            else len(roundtrip_passthrough_slides)
        )
        cloned_passthrough_count = (
            len(roundtrip_passthrough_slides)
            if roundtrip_page_plan_present
            else 0
        )
        patched_count = sum(
            not patch.visual_changed
            for patch in roundtrip_slide_patches.values()
        )
        rebuilt_count = sum(
            patch.visual_changed
            for patch in roundtrip_slide_patches.values()
        )
        classified_pages = (
            direct_passthrough_count
            + cloned_passthrough_count
            + patched_count
            + rebuilt_count
        )
        if classified_pages != len(roundtrip_pages):
            print(
                "Error: round-trip export summary could not classify every "
                "output page",
                file=sys.stderr,
            )
            return 1
        # Printed only after the package is written: a failed export must not
        # leave a receipt that reads like a delivery.
        roundtrip_summary_line = (
            "  Round-trip export summary: "
            f"output_pages={len(roundtrip_pages)} "
            f"passthrough={direct_passthrough_count} "
            f"cloned_passthrough={cloned_passthrough_count} "
            f"patched={patched_count} "
            f"rebuilt={rebuilt_count}"
        )
        if authoring_roundtrip_report is not None:
            authoring_roundtrip_report["export_summary"] = {
                "output_pages": len(roundtrip_pages),
                "passthrough": direct_passthrough_count,
                "cloned_passthrough": cloned_passthrough_count,
                "patched": patched_count,
                "rebuilt": rebuilt_count,
            }

    release_quality_gate = (
        args.quick_generate
        or args.source in {None, 'output'}
    ) and not compatibility_export
    if release_quality_gate:
        source_fingerprint = _svg_source_fingerprint(native_files)
        quality = _quality_report_context(project_path, source_fingerprint)
        quality_gate, _ = _quality_gate_status(quality, require_canonical=True)
        if quality_gate != 'passed':
            export_mode = (
                '--quick-generate'
                if args.quick_generate
                else 'default release export'
            )
            print(
                f"Error: {export_mode} requires a passing final SVG quality "
                f"report for the current {native_source_dir}/; found "
                f"{quality_gate}.",
                file=sys.stderr,
            )
            quick_flag = ' --quick-generate' if args.quick_generate else ''
            print(
                "Run: python3 skills/ppt-master/scripts/svg_quality_checker.py "
                f'"{project_path}"{quick_flag} --canonical-authoring --stage final --receipt json',
                file=sys.stderr,
            )
            return 1

    # Compatibility kwargs remain until the builder's old baseline-specific
    # parameters are removed. Structured export never activates either path.
    structured_baseline = False
    baseline_layout_specs = None
    layout_definition_files: list[Path] = []
    if pptx_structure == 'structured':
        if quick_template_specs is not None:
            template_specs = quick_template_specs
        else:
            try:
                template_specs = parse_template_slides(native_files)
            except TemplateStructureError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
    if pptx_structure == 'structured' and structure_lock is not None:
        lock_errors = template_lock_errors(template_specs, structure_lock)
        if lock_errors:
            print("Error: PPTX structure does not match spec_lock.md:", file=sys.stderr)
            for message in lock_errors:
                print(f"  {message}", file=sys.stderr)
            return 1
        try:
            layout_definition_files = structured_layout_definition_files(
                template_specs,
                structure_lock,
            )
        except TemplateStructureError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        prototype_errors = template_prototype_errors(
            template_specs,
            structure_lock,
        )
        if prototype_errors:
            print(
                "Error: structured template output does not match page_layouts "
                "prototypes:",
                file=sys.stderr,
            )
            for message in prototype_errors:
                print(f"  {message}", file=sys.stderr)
            return 1

    use_native_objects, release_blocked = _native_marker_status(
        native_files, native_objects=args.native_objects,
    )
    if release_blocked:
        print(
            "Error: invalid PPTX graphic status metadata cannot enter an export. "
            "Correct the reported replacement/fallback/import-source attributes first.",
            file=sys.stderr,
        )
        for filename, marker_id, status in release_blocked[:20]:
            print(f"  {filename}: {marker_id} ({status})", file=sys.stderr)
        if len(release_blocked) > 20:
            print(
                f"  ... and {len(release_blocked) - 20} more",
                file=sys.stderr,
            )
        return 1

    reconstruction_only = _reconstruction_only_graphics(native_files)
    if reconstruction_only:
        print(
            "Warning: reconstruction-only PPTX chart placeholder(s) have no baked "
            "preview. Default export keeps the placeholder; "
            "--native-charts-and-tables "
            "reconstructs entries that carry a valid active replacement marker.",
            file=sys.stderr,
        )
        for filename, marker_id, active_native in reconstruction_only[:20]:
            route = (
                "active native Chart/Table replacement"
                if active_native else "placeholder fallback"
            )
            print(f"  {filename}: {marker_id} ({route})", file=sys.stderr)
        if len(reconstruction_only) > 20:
            print(
                f"  ... and {len(reconstruction_only) - 20} more",
                file=sys.stderr,
            )

    spec_text = ""
    spec_path = project_path / "design_spec.md"
    if not args.roundtrip and (args.native_objects or not lockless_export) and spec_path.is_file():
        try:
            spec_text = spec_path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Error: cannot check native markers against {spec_path}: {exc}", file=sys.stderr)
            return 1
    unrestricted = outline_mode(spec_text) == "unrestricted"
    if use_native_objects and not unrestricted:
        payload_findings, projection_findings = _native_object_preflight_findings(native_files)
        if payload_findings:
            print(
                "Error: --native-charts-and-tables stopped because JSON-first "
                "native payload validation failed:",
                file=sys.stderr,
            )
            for filename, marker_id, finding in payload_findings:
                print(f"  {filename}: {marker_id}: {finding}", file=sys.stderr)
            print(
                "Correct the reported JSON payload fields in the object's "
                "metadata and retry the native export.",
                file=sys.stderr,
            )
        if projection_findings:
            print(
                "Error: --native-charts-and-tables stopped because visible "
                "SVG-first fallback details are not projected by marker metadata:",
                file=sys.stderr,
            )
            for filename, marker_id, finding in projection_findings:
                print(
                    f"  {filename}: {marker_id}: {finding}",
                    file=sys.stderr,
                )
            print(
                "Project every listed detail into the closed native payload, or "
                "remove the active replacement marker and keep the object "
                "Native-ready=no.",
                file=sys.stderr,
            )
        if payload_findings or projection_findings:
            return 1

    # Runtime markers have no §IX counterpart. Validate their metadata and
    # projection even when exporting their fallback shapes.
    if spec_text and (unrestricted or args.native_objects):
        spec_errors = reconcile_design_spec_native_ready(spec_text, native_files)
        if spec_errors:
            print(
                "Error: invalid runtime chart/table markers:"
                if unrestricted else
                "Error: --native-charts-and-tables stopped because design_spec.md §IX "
                "Native-ready declarations disagree with visible active markers:",
                file=sys.stderr,
            )
            for message in spec_errors:
                print(f"  {message}", file=sys.stderr)
            return 1
    if args.native_objects:
        if not args.roundtrip:
            if use_native_objects and not collect_active_native_markers(native_files)[0]:
                print(
                    "Error: --native-charts-and-tables found 0 visible active "
                    'data-pptx-replace-with="chart|table" markers across the '
                    "selected SVG slides. Add data-pptx-replace-with=\"chart|table\" "
                    'with a child <metadata type="application/json"> payload to '
                    "eligible objects, or omit --native-charts-and-tables for "
                    "shape-based export.",
                    file=sys.stderr,
                )
                return 1
        if not use_native_objects:
            print(
                "Info: --native-charts-and-tables found 0 chart/table markers. "
                "Continuing with the default export (no-op).",
                file=sys.stderr,
            )

    if use_native_objects:
        fallbacks = _native_object_fallbacks(native_files)
        print(
            "Warning: --native-charts-and-tables replaces shape-based SVG fallbacks "
            "with PowerPoint Chart/Table objects. The native objects may normalize "
            "styling or omit SVG details that are not represented by marker metadata; "
            "use the default shape-based export when exact fallback artwork is required.",
            file=sys.stderr,
        )
        if fallbacks:
            print(
                "Warning: --native-charts-and-tables found fallback-only PPTX objects; "
                "they will export through their SVG-derived DrawingML shapes instead "
                "of native Chart/Table objects.",
                file=sys.stderr,
            )
            for filename, marker_id, status in fallbacks[:20]:
                print(f"  {filename}: {marker_id} ({status})", file=sys.stderr)
            if len(fallbacks) > 20:
                print(f"  ... and {len(fallbacks) - 20} more", file=sys.stderr)

    # Name the effective export after preflight. A marker-free request must
    # share the default name, trace and report conventions.
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir: Path | None = None
    narration_audio_dir_arg = args.recorded_narration or args.narration_audio_dir
    if args.draft:
        native_path = project_path / export_artifacts.DRAFT
    elif args.output:
        native_path = Path(args.output)
    else:
        tags = export_artifacts.export_tags(
            native_objects=use_native_objects, narrated=bool(narration_audio_dir_arg), kiosk=args.kiosk,
        )
        stem = export_artifacts.export_stem(project_name, timestamp, tags)
        native_path = project_path / "exports" / f"{stem}.pptx"
        # Preserve svg_output/ only when it is the actual source. A custom -s
        # directory remains the caller-owned source and is not copied under a
        # misleading svg_output backup name.
        if not diagnostic_source:
            backup_dir = project_path / "backup" / timestamp

    if args.roundtrip and not args.output:
        try:
            validate_roundtrip_output_path(project_path, native_path, roundtrip_manifest)
        except (OSError, RuntimeError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    native_path.parent.mkdir(parents=True, exist_ok=True)

    verbose = not args.quiet

    enable_notes = not args.no_notes
    notes: dict[str, str] = {}
    if enable_notes:
        try:
            notes = find_notes_files(project_path, ref_files)
        except NotesFileReadError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    narration_audio: dict[str, Path] = {}
    use_narration_timings = args.use_narration_timings or bool(args.recorded_narration)
    if narration_audio_dir_arg:
        narration_audio_dir = Path(narration_audio_dir_arg)
        if not narration_audio_dir.is_absolute():
            narration_audio_dir = project_path / narration_audio_dir
        if args.recorded_narration and not narration_audio_dir.is_dir():
            print(
                f"Error: Recorded narration directory does not exist: {narration_audio_dir}",
                file=sys.stderr,
            )
            return 1
        try:
            narration_audio = find_narration_files(
                narration_audio_dir,
                ref_files,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if verbose:
            print(f"  Narration audio directory: {narration_audio_dir}")
            print(f"  Narration audio matched: {len(narration_audio)}/{len(ref_files)} slide(s)")
        if args.recorded_narration:
            missing = [path.stem for path in ref_files if path.stem not in narration_audio]
            if missing:
                print(
                    "Error: Recorded narration requires one supported audio file per slide. "
                    f"Matched {len(narration_audio)}/{len(ref_files)} slide(s). "
                    f"Supported extensions: {', '.join(NARRATION_EXTENSIONS)}",
                    file=sys.stderr,
                )
                for stem in missing[:20]:
                    print(f"  Missing audio for: {stem}", file=sys.stderr)
                if len(missing) > 20:
                    print(f"  ... and {len(missing) - 20} more", file=sys.stderr)
                return 1
            unreadable = [
                f"{stem}: {audio_path}"
                for stem, audio_path in sorted(narration_audio.items())
                if probe_audio_duration(audio_path) is None
            ]
            if unreadable:
                print(
                    "Error: Recorded narration requires readable audio durations. "
                    "Install ffprobe/ffmpeg or replace the listed audio files.",
                    file=sys.stderr,
                )
                for item in unreadable[:20]:
                    print(f"  {item}", file=sys.stderr)
                if len(unreadable) > 20:
                    print(f"  ... and {len(unreadable) - 20} more", file=sys.stderr)
                return 1
        elif narration_audio_dir_arg and verbose:
            missing = [path.stem for path in ref_files if path.stem not in narration_audio]
            if missing:
                print(
                    f"  [warn] Narration audio matched {len(narration_audio)}/{len(ref_files)} slide(s); "
                    "unmatched slides will export without audio."
                )

    if args.no_animations and any(
        value is not None
        for value in (
            args.transition,
            args.transition_duration,
            args.animation,
            args.animation_duration,
            args.animation_trigger,
            args.animation_stagger,
        )
    ):
        print(
            "Error: --no-animations cannot be combined with transition or "
            "object-animation overrides.",
            file=sys.stderr,
        )
        return 1

    if effective_animation_config:
        config_path = Path(effective_animation_config)
        if not config_path.is_absolute():
            config_path = project_path / config_path
        if not config_path.exists():
            print(
                f"Error: Animation config does not exist: {config_path}",
                file=sys.stderr,
            )
            if (
                args.recorded_narration
                and args.animation_config is None
                and config_path.name == 'narration_animations.json'
            ):
                print(
                    "Generate it with narration_sync.py animations, select the "
                    "canonical config with --animation-config animations.json, "
                    "or disable animations with --no-animations.",
                    file=sys.stderr,
                )
            return 1

    try:
        animation_config = (
            None if args.roundtrip and args.no_animations
            else load_animation_config(project_path, effective_animation_config)
        )
        if args.no_animations and animation_config:
            animation_config = _advance_only_config(animation_config)
    except Exception as exc:
        print(f"Error: Failed to load animation config: {exc}", file=sys.stderr)
        return 1
    if animation_config and roundtrip_page_plan_present:
        try:
            animation_config = _roundtrip_animation_config_for_pages(
                animation_config,
                roundtrip_pages,
            )
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    config_errors: list[str] = []
    if animation_config:
        config_errors.extend(validate_transition_config(animation_config))
        config_errors.extend(validate_animation_config_errors(animation_config))
    config_errors = list(dict.fromkeys(config_errors))
    if config_errors:
        for error in config_errors:
            print(f"Error: {error}", file=sys.stderr)
        return 1

    config_warnings: list[str] = []
    if animation_config:
        reference_messages = validate_animation_config(
            project_path,
            animation_config,
            svg_files=native_files,
        )
        config_warnings = [
            message for message in reference_messages
            if ' has no id and cannot be customized in animations.json' in message
        ]
        reference_errors = [
            message for message in reference_messages
            if message not in config_warnings
        ]
        if reference_errors:
            for error in reference_errors:
                print(f"Error: {error}", file=sys.stderr)
            return 1

    if animation_config and verbose:
        config_label = (
            effective_animation_config
            or str(project_path / 'animations.json')
        )
        print(f"  Animation config: {config_label}")
        for warning in config_warnings:
            print(f"  [warn] {warning}")
    elif args.no_animations and verbose:
        print("  Animations: disabled")

    inherited_motion: dict[str, object] = {}
    if args.inherit_motion_from:
        try:
            inherited_motion = _load_deck_motion_handoff(
                project_path,
                args.inherit_motion_from,
                native_files,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if verbose:
            print(f"  Deck motion handoff: {args.inherit_motion_from}")

    defaults = animation_config.get('defaults', {}) if animation_config else {}
    transition_defaults = _as_dict(defaults.get('transition')) if isinstance(defaults, dict) else {}
    animation_defaults = _as_dict(defaults.get('animation')) if isinstance(defaults, dict) else {}
    inherited_transition = _as_dict(inherited_motion.get('transition'))
    inherited_animation = _as_dict(inherited_motion.get('animation'))
    inherited_overrides = _as_dict(inherited_motion.get('cli_overrides'))

    transition_arg = args.transition
    transition_effect = (
        'none'
        if args.no_animations
        else (
            transition_arg
            if transition_arg is not None
            else (
                inherited_transition['effect']
                if 'effect' in inherited_transition
                else transition_defaults.get('effect', 'fade')
            )
        )
    )
    try:
        transition, transition_effect_options = (
            normalize_transition_effect_request(
                transition_effect,
                (
                    None
                    if transition_arg is not None or args.no_animations
                    else (
                        inherited_transition.get('effect_options')
                        if 'effect' in inherited_transition
                        else transition_defaults.get('effect_options')
                    )
                ),
            )
        )
        explicit_transition_uses_default_duration = (
            args.roundtrip
            and args.transition is not None
            and args.transition_duration is None
            and transition is not None
        )
        transition_duration = validate_seconds(
            (
                args.transition_duration
                if args.transition_duration is not None
                else (
                    inherited_transition['duration']
                    if 'duration' in inherited_transition
                    else transition_defaults.get('duration', 0.4)
                )
            ),
            "transition duration",
            allow_zero=(
                transition is None
                or explicit_transition_uses_default_duration
            ),
        )
        if explicit_transition_uses_default_duration and transition_duration == 0:
            transition_duration = DEFAULT_TRANSITION_DURATION
        auto_advance = (
            args.auto_advance
            if args.auto_advance is not None
            else (
                inherited_transition['auto_advance']
                if 'auto_advance' in inherited_transition
                else transition_defaults.get('auto_advance')
            )
        )
        if auto_advance is not None:
            auto_advance = validate_seconds(
                auto_advance,
                "transition auto_advance",
                allow_zero=True,
            )
        transition_sound = (
            None
            if args.no_animations
            else (
                inherited_transition['sound']
                if 'sound' in inherited_transition
                else transition_defaults.get('sound')
            )
        )
        if transition_sound is not None and not isinstance(
            transition_sound,
            str,
        ):
            raise ValueError(
                'transition sound must be a project-relative .wav path or null'
            )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    try:
        animation_effect = (
            'none'
            if args.no_animations
            else (
                args.animation
                if args.animation is not None
                # Per-element object motion is opt-in by default: unsolicited
                # auto-firing builds read as the "AI deck" tell. Page transitions
                # stay on; enable objects with -a or animations.json.
                else (
                    inherited_animation['effect_request']
                    if 'effect_request' in inherited_animation
                    else animation_defaults.get('effect', 'none')
                )
            )
        )
        normalized_animation = normalize_animation_effect(animation_effect)
        # Keep the raw request for the builder so legacy directional aliases
        # can desugar into canonical effect_options instead of losing their
        # direction during early CLI normalization.
        animation = (
            None
            if normalized_animation is None
            else str(animation_effect)
        )
        animation_duration = validate_seconds(
            (
                args.animation_duration
                if args.animation_duration is not None
                else (
                    inherited_animation['duration']
                    if 'duration' in inherited_animation
                    else animation_defaults.get('duration', 0.4)
                )
            ),
            "animation duration",
            allow_zero=False,
        )
        animation_seconds_to_milliseconds(
            animation_duration,
            "animation duration",
            allow_zero=False,
        )
        animation_stagger = validate_seconds(
            (
                args.animation_stagger
                if args.animation_stagger is not None
                else (
                    inherited_animation['stagger']
                    if 'stagger' in inherited_animation
                    else animation_defaults.get('stagger', 0.2)
                )
            ),
            "animation stagger",
            allow_zero=True,
        )
        animation_seconds_to_milliseconds(
            animation_stagger,
            "animation stagger",
            allow_zero=True,
        )
        animation_trigger = normalize_animation_trigger(
            args.animation_trigger
            if args.animation_trigger is not None
            else (
                inherited_animation['trigger']
                if 'trigger' in inherited_animation
                else animation_defaults.get('trigger', 'after-previous')
            )
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    animation_cli_overrides = {
        'transition': (
            args.transition is not None
            or inherited_overrides.get('transition') is True
        ),
        'transition_duration': (
            args.transition_duration is not None
            or explicit_transition_uses_default_duration
            or inherited_overrides.get('transition_duration') is True
        ),
        'auto_advance': (
            args.auto_advance is not None
            or inherited_overrides.get('auto_advance') is True
        ),
        'transition_sound': 'sound' in inherited_transition,
        'animation': (
            args.animation is not None
            or inherited_overrides.get('animation') is True
        ),
        'animation_duration': (
            args.animation_duration is not None
            or inherited_overrides.get('animation_duration') is True
        ),
        'animation_stagger': (
            args.animation_stagger is not None
            or inherited_overrides.get('animation_stagger') is True
        ),
        'animation_trigger': (
            args.animation_trigger is not None
            or inherited_overrides.get('animation_trigger') is True
        ),
    }

    kiosk = args.kiosk or inherited_motion.get('kiosk') is True
    deck_motion: dict[str, object] = {
        'kiosk': kiosk,
        'transition': {
            'effect': transition,
            'effect_options': transition_effect_options,
            'duration': transition_duration,
            'auto_advance': auto_advance,
            'sound': transition_sound,
        },
        'animation': {
            'effect': normalized_animation or 'none',
            'effect_request': animation,
            'duration': animation_duration,
            'stagger': animation_stagger,
            'trigger': animation_trigger,
        },
        'cli_overrides': animation_cli_overrides,
        'narration_timings': use_narration_timings,
    }

    if args.recorded_narration:
        on_click_slides = _recorded_narration_on_click_slides(
            ref_files,
            animation_config,
            animation,
            animation_trigger,
            animation_cli_overrides,
            roundtrip_source=source_pptx_path(project_path) if args.roundtrip else None,
            roundtrip_pages=roundtrip_pages,
            roundtrip_patches=roundtrip_slide_patches,
        )
        if on_click_slides:
            print(
                "Error: --recorded-narration cannot be used with on-click object animations "
                "or next-click after-effects (dim, hide-on-next-click). "
                "Explicitly replace or clear the reported source animations, or use "
                "after-previous / with-previous for authored animation rows.",
                file=sys.stderr,
            )
            for slide in on_click_slides[:20]:
                print(f"  on-click trigger: {slide}", file=sys.stderr)
            if len(on_click_slides) > 20:
                print(f"  ... and {len(on_click_slides) - 20} more", file=sys.stderr)
            return 1

    # Optional per-project document properties. Absent file → factual fields
    # are still stamped at export; only the authored fields stay blank.
    doc_metadata = None
    metadata_path = project_path / 'metadata.json'
    if metadata_path.is_file():
        try:
            loaded = json.loads(metadata_path.read_text(encoding='utf-8'))
        except (json.JSONDecodeError, OSError) as exc:
            print(f"  [warn] metadata.json ignored ({exc})", file=sys.stderr)
        else:
            if isinstance(loaded, dict):
                doc_metadata = loaded
                if verbose:
                    print(f"  Document properties: metadata.json ({len(loaded)} field(s))")
            else:
                print("  [warn] metadata.json ignored (top level is not an object)", file=sys.stderr)

    structure_name = project_name
    if isinstance(doc_metadata, dict):
        metadata_title = doc_metadata.get('title')
        if isinstance(metadata_title, str) and metadata_title.strip():
            structure_name = metadata_title

    shared_kwargs = dict(
        canvas_format=canvas_format,
        expected_viewbox=expected_viewbox,
        doc_metadata=doc_metadata,
        structure_name=structure_name,
        verbose=verbose,
        transition=transition,
        transition_effect_options=transition_effect_options,
        transition_sound=transition_sound,
        transition_duration=transition_duration,
        auto_advance=auto_advance,
        kiosk=kiosk,
        notes=notes,
        enable_notes=enable_notes,
        animation=animation,
        animation_duration=animation_duration,
        animation_stagger=animation_stagger,
        animation_trigger=animation_trigger,
        animation_config=animation_config,
        animation_resource_root=project_path,
        animation_cli_overrides=animation_cli_overrides,
        narration_audio=narration_audio,
        use_narration_timings=use_narration_timings,
        narration_padding=args.narration_padding,
        narration_start_floor=args.narration_start_floor,
        text_flow=args.text_flow,
        image_optimize=not args.no_image_optimize,
        image_max_dimension=args.image_max_dimension,
        image_sizing=args.image_sizing,
        image_scale=args.image_scale,
        image_quality=args.image_quality,
        native_objects=use_native_objects,
        pptx_structure=pptx_structure,
        structured_baseline=structured_baseline,
        baseline_layout_specs=baseline_layout_specs,
        layout_definition_files=layout_definition_files,
        native_structure_contract=native_structure_contract,
        roundtrip_passthrough_slides=roundtrip_passthrough_slides,
        roundtrip_slide_patches=roundtrip_slide_patches,
        roundtrip_resources=roundtrip_resources,
        roundtrip_page_sources=roundtrip_page_sources,
        theme_font_spec=theme_font_spec,
        master_text_style_spec=master_text_style_spec,
        theme_color_spec=theme_color_spec,
        source_theme_xml=source_theme_xml,
        source_theme_xml_by_master=source_theme_xml_by_master,
        source_embedded_fonts=source_embedded_fonts,
        primary_language=primary_language,
        dangerous_nonconforming_export=(
            compatibility_export
        ),
        resource_root=project_path.resolve(),
    )

    if verbose:
        print("PPT Master - SVG to native DrawingML PPTX Tool")
        print("=" * 50)
        print(f"  Project path: {project_path}")
        print(f"  SVG directory: {native_source_dir}")
        print(f"  Output file: {native_path}")
        print()

    conversion_trace_path: Path | None = None
    if args.conversion_trace:
        conversion_trace_path = project_path / Path(args.conversion_trace).expanduser()
    elif args.conversion_trace is not None or compatibility_export:
        trace_dir = native_path.parent if args.draft else project_path / 'validation'
        conversion_trace_path = trace_dir / f'{native_path.stem}.trace.json'
    if args.draft and conversion_trace_path is not None:
        try:
            export_artifacts.check_draft_trace(project_path, conversion_trace_path)
        except (OSError, ValueError) as exc:
            print(f"Error: invalid draft --conversion-trace: {exc}", file=sys.stderr)
            return 1
    try:
        success = create_pptx_with_native_svg(
            output_path=native_path,
            use_native_shapes=True,
            svg_files=native_files,
            conversion_trace_path=conversion_trace_path,
            **shared_kwargs,
        )
    except (TemplateStructureError, ThemeColorError, ThemeFontError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if success and roundtrip_summary_line is not None:
        print(roundtrip_summary_line)

    # Archive svg_output/ once per default-flow export. This preserves the
    # authored SVG sources under backup/<ts>/svg_output/ for inspection and
    # deterministic re-export.
    backup_path: Path | None = None
    if success and backup_dir is not None:
        backup_path = export_artifacts.backup_sources(project_path, backup_dir, verbose=verbose)

    if success:
        try:
            receipt = _write_postflight_report(
                output_path=native_path,
                project_path=project_path,
                svg_files=native_files,
                layout_definition_files=layout_definition_files,
                pptx_structure=pptx_structure,
                backup_path=backup_path,
                conversion_trace_path=conversion_trace_path,
                deck_motion=deck_motion,
                dangerous_nonconforming_export=(
                    compatibility_export
                ),
                authoring_roundtrip=authoring_roundtrip_report,
                native_objects_requested=use_native_objects,
                require_canonical=release_quality_gate,
                draft=args.draft,
            )
        except PptxPostflightValidationError as exc:
            print(
                "Error: generated PPTX failed postflight validation and must "
                f"not be used: {exc}",
                file=sys.stderr,
            )
            print(
                f"  Invalid output remains at: {native_path}",
                file=sys.stderr,
            )
            return 1
        except OSError as exc:
            print(
                "Error: PPTX generation succeeded, but its postflight report "
                f"could not be written: {exc}",
                file=sys.stderr,
            )
            print(f"  PPTX output remains at: {native_path}", file=sys.stderr)
            return 1
        if draft_meta is not None:
            tags = export_artifacts.export_tags(
                native_objects=use_native_objects, narrated=bool(narration_audio_dir_arg), kiosk=kiosk,
            )
            try:
                export_artifacts.finish_draft(project_path, draft_meta, tags)
            except (OSError, ValueError) as exc:
                print(f"Error: cannot finish draft: {exc}", file=sys.stderr)
                return 1
        if verbose:
            _print_postflight_receipt(receipt)

    return 0 if success else 1


if __name__ == '__main__':
    raise SystemExit(main())
