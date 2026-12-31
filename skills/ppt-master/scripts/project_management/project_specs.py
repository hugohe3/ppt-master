#!/usr/bin/env python3
"""
PPT Master - Project Specification Helpers

Scaffold and validate the Markdown planning artifacts used by project_manager.py.
The module keeps schema parsing and deterministic scaffold rendering independent
from the broader project-management command surface.

Usage:
    Import validate_project_artifacts() or scaffold_project_artifact().

Examples:
    from project_management.project_specs import validate_markdown_schema

Dependencies:
    None (only uses the standard library and local project modules)
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Mapping

from .image_policy import design_image_sources
from .paths import (
    SCAFFOLD_DIR,
    SCHEMA_DIR,
    SCRIPTS_DIR,
    SKILL_DIR,
)
from .spec_blocks import (
    REFERENCE_ALLOWED_SECTIONS,
    ROMAN_SECTION_RE,
    field_rows,
    heading_title,
    is_reference_heading,
    markdown_headings,
    markdown_lines,
    page_count_bounds,
    project_information,
    split_spec_blocks,
    strip_closing_hashes,
)

try:
    from project_utils import (
        CANVAS_FORMATS,
        canvas_format_id,
        get_project_info as get_project_info_common,
        initialized_canvas,
        is_compiled_lock,
        missing_design_error,
        validate_communication_trace,
    )
except ImportError:
    import sys

    tools_dir = SCRIPTS_DIR
    if str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    from project_utils import (  # type: ignore
        CANVAS_FORMATS,
        canvas_format_id,
        get_project_info as get_project_info_common,
        initialized_canvas,
        is_compiled_lock,
        missing_design_error,
        validate_communication_trace,
    )

try:
    from visualization_catalog import (
        VisualizationCatalogError,
        resolve_visualization_reference,
    )
except ImportError:
    import sys

    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    from visualization_catalog import (  # type: ignore
        VisualizationCatalogError,
        resolve_visualization_reference,
    )


TOOLS_DIR = SCRIPTS_DIR

_SELECTOR_CATALOGS = {
    "mode": ("mode", SKILL_DIR / "references" / "modes"),
    "visual_style": ("visual_style", SKILL_DIR / "references" / "visual-styles"),
    "image_rendering": ("colors", SKILL_DIR / "references" / "image-renderings"),
}

_MARKDOWN_DATA_LINE_RE = re.compile(
    r"^[ \t]*-[ \t]+(?:\*\*)?([^:\n*]+?)(?:\*\*)?[ \t]*:[ \t]*(.*)$",
    re.MULTILINE,
)
_MARKDOWN_LIST_ITEM_RE = re.compile(r"^[ \t]*-[ \t]+(.*)$")
_IMAGE_PATH_SUFFIXES = frozenset(
    {
        ".bmp",
        ".emf",
        ".gif",
        ".jpeg",
        ".jpg",
        ".png",
        ".svg",
        ".tif",
        ".tiff",
        ".webp",
        ".wmf",
    }
)
# The lock projects the acquisition key. Only the final checker requires a
# terminal status, since planned images can still be Pending at lock time.
IMAGE_TERMINAL_STATUSES = {
    "ai": ("generated", "needs-manual"),
    "web": ("sourced", "needs-manual"),
    "user": ("existing", "needs-manual"),
    "formula": ("rendered", "needs-manual"),
    "script": ("rendered", "needs-manual"),
    "placeholder": ("placeholder",),
    "slice": ("generated", "needs-manual"),
}
_IMAGE_CROP_POLICIES = frozenset({"adaptive", "no-crop"})
_LEGACY_IMAGE_METADATA_KEYS = frozenset(
    {
        "image_rendering",
        "image_rendering_behavior",
        "image_rendering_references",
    }
)
_LEGACY_SPEC_LOCK_FORBIDDEN = frozenset({"Mixing icon libraries"})
_LEGACY_SPEC_LOCK_FORBIDDEN_ANCHORS = (
    "<style>",
    "<foreignObject>",
    "HTML named entities",
    "Mixing icon libraries",
    "rgba()",
    "<g opacity",
)
_SCAFFOLD_TOKEN_RE = re.compile(r"\{\{[A-Z_]+\}\}")
_SCHEMA_MARKER_RE = re.compile(
    r"^<!--[ \t]+ppt-master-schema:[ \t]*([a-z0-9-]+/v[1-9][0-9]*)[ \t]+-->$",
    re.IGNORECASE,
)


def selector_preset_ids(selector: str) -> set[str]:
    """Return the leaf IDs shared by Confirm UI and execution lock validation."""
    _, directory = _SELECTOR_CATALOGS[selector]
    return {
        path.stem for path in directory.glob("*.md")
        if not path.name.startswith("_") and path.is_file()
    }


def _normalize_schema_value(value: str) -> str:
    """Normalize a Markdown scalar before enum, pattern, and catalog checks."""
    normalized = value.strip()
    if (
        len(normalized) >= 2
        and normalized[0] == normalized[-1]
        and normalized[0] in "'\"`"
    ):
        return normalized[1:-1].strip()
    return normalized


def _extract_schema_marker(text: str) -> tuple[str | None, str | None]:
    """Read the optional version marker from the first non-empty line."""
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if not first_line.startswith("<!--") or "ppt-master-schema:" not in first_line:
        return None, None
    match = _SCHEMA_MARKER_RE.fullmatch(first_line)
    if match is None:
        return None, "has a malformed ppt-master-schema marker"
    return match.group(1).casefold(), None


def versioned_design(text: str) -> bool:
    """Treat malformed markers as versioned so validation can report them."""
    marker, error = _extract_schema_marker(text)
    return bool(marker or error)


def uses_compiled_lock(project: Path, design: str) -> bool:
    """Distinguish compiled v1 projects from earlier independently authored v1 artifacts."""
    if not versioned_design(design):
        return False
    lock = project / "spec_lock.md"
    return (
        "Outline Mode" in project_information(design) or not lock.is_file()
        or is_compiled_lock(lock.read_text(encoding="utf-8-sig"))
    )


def _parse_markdown_sections(
    text: str,
    *,
    report_duplicate_fields: bool,
) -> tuple[list[dict[str, object]], list[str]]:
    """Parse H2 sections, data lines, and nested headings from Markdown."""
    headings = [(offset, line) for offset, level, line in markdown_headings(text) if level == 2]
    sections: list[dict[str, object]] = []
    errors: list[str] = []

    for index, (offset, heading) in enumerate(headings):
        heading_text = heading_title(heading)
        body_start = offset + len(heading)
        body_end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
        body = text[body_start:body_end]
        fields: dict[str, str] = {}
        field_names: dict[str, str] = {}

        for _, line in markdown_lines(body):
            field_match = _MARKDOWN_DATA_LINE_RE.fullmatch(line)
            if not field_match:
                continue
            field_name = field_match.group(1).strip()
            field_key = field_name
            if field_key in fields and report_duplicate_fields and heading_text != "forbidden":
                errors.append(
                    f"section '{heading_text}' repeats data key "
                    f"'{field_name}'"
                )
                continue
            fields[field_key] = field_match.group(2).strip()
            field_names[field_key] = field_name

        sections.append(
            {
                "heading": heading_text,
                "offset": offset,
                "end": body_end,
                "body": body,
                "fields": fields,
                "field_names": field_names,
                "subheadings": [
                    heading_title(line) for _, level, line in markdown_headings(body) if level >= 3
                ],
            }
        )

    return sections, errors


def parse_markdown_artifact(
    markdown_path: Path,
    *,
    report_duplicate_fields: bool = False,
) -> list[dict[str, object]]:
    """Parse one Markdown planning artifact without changing it.

    This is the public read-only entry point for consumers that need the same
    heading/data-line grammar as schema validation.  Keeping the parser here
    prevents runtime projections from drifting into their own lock grammar.
    """
    text = markdown_path.read_text(encoding="utf-8")
    sections, errors = _parse_markdown_sections(
        text,
        report_duplicate_fields=report_duplicate_fields,
    )
    if errors:
        raise ValueError("; ".join(errors))
    return sections


def _looks_like_image_path(raw: str) -> bool:
    """Return whether one lock token looks like a project image path."""
    token = raw.strip().strip("`'\"").replace("\\", "/")
    return bool(token) and Path(token).suffix.casefold() in _IMAGE_PATH_SUFFIXES


def parse_spec_lock_image_value(key: str, value: str) -> dict[str, str]:
    """Parse one image-lock row while preserving supported legacy rows.

    Current rows use ``<path> | source=... | crop=...`` and may retain the
    legacy ``pattern=...`` projection. Legacy rows remain readable, but any row
    that starts using named metadata must provide source and crop.
    """
    normalized_key = str(key).strip()
    normalized_value = str(value).strip()
    parts = [part.strip() for part in normalized_value.split("|")]
    path_part = parts[0] if parts else ""

    if _looks_like_image_path(normalized_key) and not _looks_like_image_path(path_part):
        parts.insert(0, normalized_key)
        path_part = normalized_key
    elif (
        len(parts) >= 2
        and parts[0].casefold() in IMAGE_TERMINAL_STATUSES
        and _looks_like_image_path(parts[1])
    ):
        path_part = parts[1]

    metadata_parts = [part for part in parts[1:] if "=" in part]
    if not metadata_parts:
        legacy_crop = (
            "no-crop"
            if any(
                re.search(r"(?<![a-z])no-crop(?![a-z])", part, re.IGNORECASE)
                for part in parts[1:]
            )
            else ""
        )
        return {
            "path": path_part,
            "source": "",
            "pattern": "",
            "crop": legacy_crop,
            "legacy": "true",
        }

    metadata: dict[str, str] = {}
    unsupported_parts: list[str] = []
    for part in parts[1:]:
        field, separator, raw = part.partition("=")
        if not separator:
            unsupported_parts.append(part)
            continue
        field = field.strip().casefold()
        if field in metadata:
            raise ValueError(f"repeats metadata field {field!r}")
        metadata[field] = raw.strip()

    allowed_fields = {"source", "pattern", "crop"}
    required_fields = {"source", "crop"}
    unknown_fields = sorted(set(metadata) - allowed_fields)
    missing_fields = sorted(required_fields - set(metadata))
    if unsupported_parts:
        shown = ", ".join(repr(part) for part in unsupported_parts)
        raise ValueError(f"has unsupported metadata token(s) {shown}")
    if unknown_fields:
        raise ValueError(
            f"has unknown metadata field(s) {', '.join(unknown_fields)}"
        )
    if missing_fields:
        raise ValueError(
            f"misses metadata field(s) {', '.join(missing_fields)}"
        )
    if not _looks_like_image_path(path_part):
        raise ValueError(f"has invalid image path {path_part!r}")

    normalized_path = path_part.replace("\\", "/")
    path = Path(normalized_path)
    if (
        path.is_absolute()
        or len(path.parts) != 2
        or path.parts[0] != "images"
        or path.name in {"", ".", ".."}
        or ":" in path.name
        or normalized_path != f"images/{path.name}"
    ):
        raise ValueError(
            f"must use canonical project path images/<filename>, got {path_part!r}"
        )

    source = metadata["source"].casefold()
    if source not in IMAGE_TERMINAL_STATUSES:
        allowed = ", ".join(sorted(IMAGE_TERMINAL_STATUSES))
        raise ValueError(f"source must be one of {allowed}, got {metadata['source']!r}")
    if "pattern" in metadata and not metadata["pattern"]:
        raise ValueError("pattern must be non-empty")
    crop = metadata["crop"].casefold()
    if crop not in _IMAGE_CROP_POLICIES:
        allowed = ", ".join(sorted(_IMAGE_CROP_POLICIES))
        raise ValueError(f"crop must be one of {allowed}, got {metadata['crop']!r}")

    return {
        "path": normalized_path,
        "source": source,
        "pattern": metadata.get("pattern", ""),
        "crop": crop,
        "legacy": "false",
    }


def parse_spec_lock_artifact(
    lock_path: Path,
    *,
    report_duplicate_fields: bool = False,
    compatibility_warnings: list[str] | None = None,
) -> list[dict[str, object]]:
    """Parse one execution lock and normalize supported legacy image rows.

    Current locks use ``- <key>: <path> | source=... | crop=...`` and may retain
    the legacy ``pattern=...`` projection. Some versioned projects instead
    placed the image path before the colon.
    Preserve those projects by projecting the key path back into the value so
    every consumer sees the same path-first image value.
    """
    sections = parse_markdown_artifact(
        lock_path,
        report_duplicate_fields=report_duplicate_fields,
    )
    normalized_sections: list[dict[str, object]] = []
    compatibility_keys: list[str] = []

    for section in sections:
        if str(section.get("heading", "")).strip().casefold() != "images":
            normalized_sections.append(section)
            continue
        raw_fields = section.get("fields")
        if not isinstance(raw_fields, dict):
            normalized_sections.append(section)
            continue

        fields: dict[str, str] = {}
        for raw_key, raw_value in raw_fields.items():
            key = str(raw_key)
            value = str(raw_value).strip()
            value_path = value.split("|", 1)[0].strip()
            if _looks_like_image_path(key) and not _looks_like_image_path(value_path):
                value = f"{key} | {value}" if value else key
                compatibility_keys.append(key)
            fields[key] = value

        normalized_section = dict(section)
        normalized_section["fields"] = fields
        normalized_sections.append(normalized_section)

    if compatibility_warnings is not None and compatibility_keys:
        sample = ", ".join(compatibility_keys[:3])
        suffix = "" if len(compatibility_keys) <= 3 else ", ..."
        compatibility_warnings.append(
            f"{lock_path.name} images: normalized {len(compatibility_keys)} legacy "
            "path-as-key row(s); new locks should use '- <key>: <path> | "
            "source=... | crop=...' "
            f"(found: {sample}{suffix})"
        )
    return normalized_sections


def parse_spec_lock(
    lock_path: Path,
    *,
    report_duplicate_fields: bool = False,
    compatibility_warnings: list[str] | None = None,
) -> dict[str, dict[str, str]]:
    """Return one execution lock as ``{section: {key: value}}`."""
    sections = parse_spec_lock_artifact(
        lock_path,
        report_duplicate_fields=report_duplicate_fields,
        compatibility_warnings=compatibility_warnings,
    )
    parsed: dict[str, dict[str, str]] = {}
    for section in sections:
        raw_fields = section.get("fields")
        if not isinstance(raw_fields, dict):
            continue
        parsed[str(section.get("heading", "")).strip()] = {
            str(key): str(value) for key, value in raw_fields.items()
        }
    return parsed


def current_spec_lock_forbidden() -> tuple[str, ...]:
    """Read the current technical baseline in scaffold order."""
    sections = parse_markdown_artifact(SCAFFOLD_DIR / "spec_lock.md")
    section = next(
        (
            item
            for item in sections
            if str(item.get("heading", "")).strip().casefold() == "forbidden"
        ),
        None,
    )
    if section is None:
        raise ValueError("spec-lock scaffold has no forbidden section")
    return tuple(
        re.sub(r"^-[ \t]+", "", line.strip())
        for line in str(section.get("body", "")).splitlines()
        if line.strip()
    )


def default_spec_lock_forbidden() -> frozenset[str]:
    """Recognize both current and historical baseline rules."""
    return frozenset(current_spec_lock_forbidden()) | _LEGACY_SPEC_LOCK_FORBIDDEN


def _normalize_forbidden_row(row: str) -> str:
    """Collapse whitespace for baseline comparison and diagnostics."""
    return " ".join(row.split())


def _validate_spec_lock_forbidden(
    section: Mapping[str, object] | None,
) -> list[str]:
    """Require provenance tags on non-baseline rows in a versioned lock."""
    if section is None:
        return []

    baseline = {
        _normalize_forbidden_row(row)
        for row in default_spec_lock_forbidden()
    }
    errors: list[str] = []
    row_number = 0
    for line in str(section.get("body", "")).splitlines():
        match = _MARKDOWN_LIST_ITEM_RE.match(line)
        if match is None:
            continue
        row = _normalize_forbidden_row(match.group(1))
        if not row:
            continue
        row_number += 1
        if (
            row in baseline
            or any(
                anchor in row for anchor in _LEGACY_SPEC_LOCK_FORBIDDEN_ANCHORS
            )
            or row.endswith("(user)")
        ):
            continue
        errors.append(
            f"spec_lock.md forbidden: row {row_number} is not a baseline rule "
            f"and lacks the (user) tag: {row[:60]}"
        )
    return errors


def _load_markdown_schema(schema_path: Path) -> dict[str, object]:
    """Load and sanity-check one versioned Markdown schema."""
    with schema_path.open("r", encoding="utf-8") as stream:
        schema = json.load(stream)
    contract = schema.get("x-markdown")
    if not isinstance(contract, dict):
        raise ValueError(f"Schema is missing x-markdown: {schema_path}")
    if contract.get("version") != 1:
        raise ValueError(f"Unsupported Markdown schema version: {schema_path}")
    return schema


def _catalog_values(
    schema_path: Path,
    value_catalog: Mapping[str, object],
) -> tuple[Path, dict[str, object]]:
    """Resolve a schema-declared JSON catalog and object pointer."""
    relative_path = value_catalog.get("path")
    pointer = value_catalog.get("pointer", [])
    if not isinstance(relative_path, str) or not isinstance(pointer, list):
        raise ValueError("value_catalog requires string path and list pointer")

    catalog_path = (schema_path.parent / relative_path).resolve()
    with catalog_path.open("r", encoding="utf-8") as stream:
        node: object = json.load(stream)
    for pointer_part in pointer:
        if not isinstance(node, dict):
            raise ValueError(f"pointer enters a non-object at '{pointer_part}'")
        node = node[str(pointer_part)]
    if not isinstance(node, dict):
        raise ValueError("catalog pointer does not resolve to an object")
    return catalog_path, node


def _validate_catalog_values(
    *,
    markdown_name: str,
    section_id: str,
    fields: Mapping[str, object],
    schema_path: Path,
    value_catalog: Mapping[str, object],
) -> list[str]:
    """Validate catalog membership and any schema-declared asset path."""
    errors: list[str] = []
    relative_path = value_catalog.get("path")
    try:
        catalog_path, catalog = _catalog_values(schema_path, value_catalog)
    except (OSError, KeyError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        return [
            f"{markdown_name} schema: cannot read value catalog "
            f"'{relative_path}': {exc}"
        ]

    asset_pattern = value_catalog.get("asset_path_pattern")
    for field_value in fields.values():
        value = _normalize_schema_value(str(field_value))
        if value not in catalog:
            errors.append(
                f"{markdown_name} schema: section '{section_id}' value '{value}' "
                f"is absent from {catalog_path.name}"
            )
            continue
        if not isinstance(asset_pattern, str):
            continue
        try:
            relative_asset_path = asset_pattern.format(key=value, value=value)
        except (KeyError, ValueError) as exc:
            errors.append(
                f"{markdown_name} schema: invalid asset_path_pattern "
                f"'{asset_pattern}': {exc}"
            )
            break
        asset_path = (schema_path.parent / relative_asset_path).resolve()
        if asset_path.suffix.casefold() != ".svg" or not asset_path.is_file():
            errors.append(
                f"{markdown_name} schema: section '{section_id}' value '{value}' "
                f"does not resolve to an SVG asset at {asset_path}"
            )
    return errors


def _validate_section(
    *,
    markdown_name: str,
    section_id: str,
    section: Mapping[str, object],
    definition: Mapping[str, object],
    schema_path: Path,
) -> list[str]:
    """Apply one section definition to one matched Markdown section."""
    errors: list[str] = []
    fields = section["fields"]
    assert isinstance(fields, dict)

    required_fields = definition.get("required_fields", [])
    allow_empty = {
        str(field_name)
        for field_name in definition.get("allow_empty_fields", [])
    }
    if isinstance(required_fields, list):
        for field_name in required_fields:
            field_key = str(field_name)
            if field_key not in fields:
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' is missing field "
                    f"'{field_name}'"
                )
            elif (
                field_key not in allow_empty
                and not _normalize_schema_value(str(fields[field_key]))
            ):
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' field "
                    f"'{field_name}' must not be empty"
                )

    allowed_fields = definition.get("allowed_fields")
    if isinstance(allowed_fields, list):
        allowed = {str(field_name) for field_name in allowed_fields}
        for field_name in fields:
            if field_name not in allowed:
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' has unknown "
                    f"field '{field_name}'"
                )

    field_enums = definition.get("field_enums", {})
    if isinstance(field_enums, dict):
        for field_name, allowed in field_enums.items():
            field_key = str(field_name)
            if field_key not in fields or not isinstance(allowed, list):
                continue
            value = _normalize_schema_value(str(fields[field_key]))
            if value not in [str(item) for item in allowed]:
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' field "
                    f"'{field_name}' has illegal value '{value}'"
                )

    field_patterns = definition.get("field_patterns", {})
    if isinstance(field_patterns, dict):
        for field_name, pattern in field_patterns.items():
            field_key = str(field_name)
            if field_key not in fields:
                continue
            value = _normalize_schema_value(str(fields[field_key]))
            if re.fullmatch(str(pattern), value) is None:
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' field "
                    f"'{field_name}' does not match '{pattern}'"
                )

    field_value_rules = definition.get("field_value_rules", [])
    if isinstance(field_value_rules, list):
        for rule in field_value_rules:
            if not isinstance(rule, dict):
                continue
            key_pattern = rule.get("key_pattern")
            value_pattern = rule.get("value_pattern")
            if not isinstance(key_pattern, str) or not isinstance(
                value_pattern, str
            ):
                continue
            requirement = str(rule.get("requirement", "match its value grammar"))
            for field_name, raw_value in fields.items():
                if re.fullmatch(key_pattern, str(field_name)) is None:
                    continue
                value = str(raw_value).strip()
                if bool(rule.get("normalize", True)):
                    value = _normalize_schema_value(value)
                value_matches = re.fullmatch(value_pattern, value) is not None
                if value_matches and rule.get("numeric") == "positive_finite":
                    try:
                        number = float(value)
                    except ValueError:
                        value_matches = False
                    else:
                        value_matches = math.isfinite(number) and number > 0
                if not value_matches:
                    errors.append(
                        f"{markdown_name} schema: section '{section_id}' field "
                        f"'{field_name}' must {requirement}; found '{value}'"
                    )

    minimum = definition.get("min_entries")
    if isinstance(minimum, int) and len(fields) < minimum:
        errors.append(
            f"{markdown_name} schema: section '{section_id}' needs at least "
            f"{minimum} data line(s)"
        )

    min_body_chars = definition.get("min_body_chars")
    if isinstance(min_body_chars, int) and len(str(section["body"]).strip()) < min_body_chars:
        errors.append(
            f"{markdown_name} schema: section '{section_id}' must contain content"
        )

    entry_key_pattern = definition.get("entry_key_pattern")
    if isinstance(entry_key_pattern, str):
        field_names = section["field_names"]
        assert isinstance(field_names, dict)
        for field_name in field_names.values():
            if re.fullmatch(entry_key_pattern, str(field_name)) is None:
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' has malformed "
                    f"entry key '{field_name}'"
                )

    value_enum = definition.get("value_enum")
    if isinstance(value_enum, list):
        allowed_values = [str(item) for item in value_enum]
        for field_value in fields.values():
            value = _normalize_schema_value(str(field_value))
            if value not in allowed_values:
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' has illegal "
                    f"value '{value}'"
                )

    value_pattern = definition.get("value_pattern")
    if isinstance(value_pattern, str):
        for field_value in fields.values():
            value = _normalize_schema_value(str(field_value))
            if re.fullmatch(value_pattern, value) is None:
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' has malformed "
                    f"value '{value}'"
                )

    value_catalog = definition.get("value_catalog")
    if isinstance(value_catalog, dict):
        errors.extend(
            _validate_catalog_values(
                markdown_name=markdown_name,
                section_id=section_id,
                fields=fields,
                schema_path=schema_path,
                value_catalog=value_catalog,
            )
        )
    return errors


def _condition_applies(
    when: Mapping[str, object],
    matched: Mapping[str, dict[str, object] | None],
) -> bool:
    """Return whether a schema condition applies to the matched document."""
    section = matched.get(str(when.get("section", "")))
    if section is None:
        return False
    applies = True
    field_name = when.get("field")
    if field_name is not None:
        fields = section["fields"]
        assert isinstance(fields, dict)
        field_value = fields.get(str(field_name))
        applies = field_value is not None
        if applies and "equals" in when:
            applies = _normalize_schema_value(str(field_value)) == str(when["equals"])
    body_regex = when.get("body_regex")
    if applies and isinstance(body_regex, str):
        applies = re.search(body_regex, str(section["body"])) is not None
    return applies


def _validate_condition(
    *,
    markdown_name: str,
    condition_id: str,
    then: Mapping[str, object],
    matched: Mapping[str, dict[str, object] | None],
) -> list[str]:
    """Apply one active cross-section condition."""
    errors: list[str] = []

    required_sections = then.get("required_sections", [])
    if isinstance(required_sections, list):
        for section_id in required_sections:
            if matched.get(str(section_id)) is None:
                errors.append(
                    f"{markdown_name} schema: condition '{condition_id}' requires "
                    f"section '{section_id}'"
                )

    forbidden_sections = then.get("forbidden_sections", [])
    if isinstance(forbidden_sections, list):
        for section_id in forbidden_sections:
            if matched.get(str(section_id)) is not None:
                errors.append(
                    f"{markdown_name} schema: condition '{condition_id}' forbids "
                    f"section '{section_id}'"
                )

    field_groups = then.get("required_fields", [])
    if isinstance(field_groups, list):
        for group in field_groups:
            if not isinstance(group, dict):
                continue
            target_id = str(group.get("section", ""))
            target = matched.get(target_id)
            if target is None:
                continue
            target_fields = target["fields"]
            assert isinstance(target_fields, dict)
            for field_name in group.get("fields", []):
                field_key = str(field_name)
                if field_key not in target_fields:
                    errors.append(
                        f"{markdown_name} schema: condition '{condition_id}' requires "
                        f"field '{field_name}' in section '{target_id}'"
                    )
                elif not _normalize_schema_value(str(target_fields[field_key])):
                    errors.append(
                        f"{markdown_name} schema: condition '{condition_id}' requires "
                        f"non-empty field '{field_name}' in section '{target_id}'"
                    )

    field_values = then.get("field_values", [])
    if isinstance(field_values, list):
        for value_rule in field_values:
            if not isinstance(value_rule, dict):
                continue
            target_id = str(value_rule.get("section", ""))
            target = matched.get(target_id)
            if target is None:
                continue
            target_fields = target["fields"]
            assert isinstance(target_fields, dict)
            target_field = str(value_rule.get("field", ""))
            value = target_fields.get(target_field)
            allowed = value_rule.get("enum", [])
            if value is None or not isinstance(allowed, list):
                continue
            normalized = _normalize_schema_value(str(value))
            if normalized not in [str(item) for item in allowed]:
                errors.append(
                    f"{markdown_name} schema: condition '{condition_id}' requires "
                    f"'{target_id}.{target_field}' to be one of {allowed}"
                )

    subheading_rules = then.get("required_subheadings", [])
    if isinstance(subheading_rules, list):
        for rule in subheading_rules:
            if not isinstance(rule, dict):
                continue
            target_id = str(rule.get("section", ""))
            target = matched.get(target_id)
            if target is None:
                continue
            heading = str(rule.get("heading", ""))
            subheadings = target["subheadings"]
            assert isinstance(subheadings, list)
            if not any(
                str(item).startswith(heading)
                for item in subheadings
            ):
                errors.append(
                    f"{markdown_name} schema: condition '{condition_id}' requires "
                    f"subheading '{heading}' in section '{target_id}'"
                )
    return errors


def _validate_page_count(value: str, mode: str) -> int | None:
    """Check the count contract and return its inclusive upper bound."""
    if mode == "planned" and not re.fullmatch(r"[1-9][0-9]*", value):
        raise ValueError("planned outlines require an exact positive integer Page Count")
    return page_count_bounds(value)[1]


_RESERVED_NAMED_HEADING_RE = re.compile(
    r"^(Forbidden|pptx_structure|pptx_masters|pptx_layouts|page_pptx_layouts|page_layouts|page_rhythm)\b",
    re.IGNORECASE,
)
_BINDING_IMAGE_LINE_RE = re.compile(
    r"^[ \t]*[-*+][ \t]+(?:\*\*|__)?Images?[ \t]*\(binding\)(?:\*\*|__)?[ \t]*[:：]",
    re.IGNORECASE | re.MULTILINE,
)


def _validate_design_spec_headings(
    markdown_name: str,
    sections: list[dict[str, object]],
) -> list[str]:
    """Reject duplicate reserved sections and illegal Reference headings at any depth."""
    errors: list[str] = []
    seen_reserved: dict[str, str] = {}
    for section in sections:
        heading = str(section["heading"]).strip()
        if re.match(r"^Forbidden\b", heading, re.IGNORECASE) and heading != "Forbidden":
            errors.append(
                f"{markdown_name} schema: section '{heading}' is invalid; "
                "use '## Forbidden' and place '(user)' at the end of each prohibition line"
            )
            continue
        roman = ROMAN_SECTION_RE.match(heading)
        named = _RESERVED_NAMED_HEADING_RE.match(heading)
        if not roman and not named:
            continue
        sec_key = roman[1].upper() if roman else named[1].casefold()
        if sec_key in seen_reserved:
            label = f"§{sec_key}" if roman else sec_key
            errors.append(
                f"{markdown_name} schema: section '{label}' appears more than once "
                f"('{seen_reserved[sec_key]}' and '{heading}')"
            )
        else:
            seen_reserved[sec_key] = heading
        is_ref = is_reference_heading(heading)
        if sec_key in REFERENCE_ALLOWED_SECTIONS and (sec_key != "IX" or is_ref):
            continue
        if is_ref:
            errors.append(f"{markdown_name} schema: section '{heading}' cannot use (Reference)")
        subheadings = section["subheadings"]
        assert isinstance(subheadings, list)
        for title in subheadings:
            if is_reference_heading(title):
                errors.append(
                    f"{markdown_name} schema: subheading '{title}' in section '{heading}' cannot use (Reference)"
                )
    return errors


def _unrestricted_conflicts(
    fields: dict[str, str],
    text: str,
    *,
    reference_outline_span: tuple[int, int] | None = None,
) -> list[str]:
    """Identify planning decisions which require an explicit page roster."""
    conflicts = []
    for key, value in fields.items():
        name = key.lower().replace("_", " ")
        setting = value.lower().split(" ", 1)[0]
        if name == "generation mode" and setting == "split":
            conflicts.append(key)
        if name in ("spec refinement", "refine spec") and setting in ("enabled", "true", "yes"):
            conflicts.append(key)
        if any(word in name for word in ("template", "structure", "replication")) and re.search(
            r"\b(structured|mirror)\b", value, re.I
        ):
            conflicts.append(key)
    has_structured_map = False
    has_structured_field = False
    for _, raw_line in markdown_lines(text):
        stripped = raw_line.strip()
        if re.fullmatch(
            r"##[ \t]+(?:pptx_masters|pptx_layouts|page_pptx_layouts|page_layouts)",
            strip_closing_hashes(stripped),
            re.I,
        ):
            has_structured_map = True
        if re.fullmatch(r"-[ \t]+(?:mode:[ \t]+structured|template_reuse_scope:[ \t]+mirror)", stripped, re.I):
            has_structured_field = True
    if has_structured_map:
        conflicts.append("structured mappings")
    if has_structured_field:
        conflicts.append("structured template")
    for offset, _, line in markdown_headings(text):
        if re.match(r"^#{3,6}\s+Slide\s+(?:\d+|NN)\b", line.strip(), re.I):
            if reference_outline_span is not None and reference_outline_span[0] <= offset < reference_outline_span[1]:
                continue
            conflicts.append("Slide blocks")
            break
    return conflicts


_ABBREV_DOT_RE = re.compile(
    # References need a following identifier, e.g. Fig. S1, Eq. (2), Tab. IV.
    r"\b(?i:figs?|tabs?|eqs?|secs?|chs?|nos?|vols?|pp?)\."
    r"(?=\s+[(\[]?(?:[A-Z]?\d|[IVXLCDM]+\b|[A-Z](?=[.,;:)\]\-]|$)))"
    r"|\b(?i:vs|e\.g|i\.e|dr|prof|mr|mrs)\.(?=\s+\S)"
    r"|\bMs\.(?=\s+[A-Z])"
    # Units and suffixes can end sentences. Require evidence of continuation.
    r"|\b(?i:et\s+al|etc|inc|ltd|corp|approx|est|ms|min|max)\.(?=\s+[a-z0-9])"
)


def _count_sentences(text: str) -> int:
    """Count sentences while ignoring standard English abbreviations like Fig. or vs."""
    cleaned = _ABBREV_DOT_RE.sub(lambda match: match.group(0)[:-1], text)
    return len(re.findall(r"[。！？!?]+|\.(?=\s|$)|[^。！？!?.\s]$", cleaned))


def _validate_slides(
    *,
    markdown_name: str,
    text: str,
    slide_contract: Mapping[str, object],
    matched: Mapping[str, dict[str, object] | None],
) -> list[str]:
    """Validate outline policy, then check each planned slide in source order."""
    prefix = f"{markdown_name} schema: "
    errors: list[str] = []
    info = (matched.get("project_information") or {}).get("fields", {})
    mode = info.get("Outline Mode", slide_contract["default_mode"])
    declared = None
    # Older v1 prose-only §I sections did not have a project field table.
    if info:
        try:
            declared = _validate_page_count(info.get("Page Count", ""), mode)
        except ValueError as exc:
            errors.append(f"{prefix}§I {exc}")
    coverage = info.get("Required Coverage", "")
    if _count_sentences(coverage) > 3:
        errors.append(f"{prefix}Required Coverage must contain at most three sentences")

    outline = matched.get(str(slide_contract["section"]))
    outline_is_reference = outline is not None and is_reference_heading(str(outline["heading"]))
    body = str(outline["body"]) if outline else ""
    if mode == "unrestricted":
        span = (int(outline["offset"]), int(outline["end"])) if outline_is_reference and outline is not None else None
        conflicts = _unrestricted_conflicts(info, text, reference_outline_span=span)
        if conflicts:
            errors.append(f"{prefix}Outline Mode unrestricted conflicts with {', '.join(conflicts)}; use planned")
        if outline_is_reference and any(_BINDING_IMAGE_LINE_RE.match(line) for _, line in markdown_lines(body)):
            errors.append(
                f"{prefix}Images (binding) is not allowed inside '## IX. Content Outline (Reference)'; "
                "use Outline Mode: planned or remove (binding)"
            )
        if (
            not outline_is_reference
            and body.strip()
            and not re.fullmatch(r"-[ \t]+(?:\*\*)?Outline Mode(?:\*\*)?[ \t]*:[ \t]*unrestricted", body.strip())
        ):
            errors.append(
                f"{prefix}leave §IX empty, mark it '## IX. Content Outline (Reference)', "
                "or declare only Outline Mode: unrestricted"
            )
        return errors

    if outline is None:
        return errors + [f"{prefix}missing section 'content_outline' (§IX is required for planned)"]
    if outline_is_reference:
        errors.append(
            f"{prefix}§IX cannot use (Reference) when Outline Mode is planned; "
            "remove (Reference) or set Outline Mode: unrestricted"
        )
    if dict(field_rows(body)).get("Outline Mode") == "unrestricted":
        errors.append(f"{prefix}§IX Outline Mode conflicts with planned §I")
    slides = [block for block in split_spec_blocks(text).blocks if block.kind == "slide"]
    if not slides:
        return errors + [f"{prefix}content outline has no Slide blocks"]
    if declared is not None and declared != len(slides):
        errors.append(
            f"{prefix}§I Page Count is {declared} but the content outline has "
            f"{len(slides)} Slide block(s); the two must match"
        )
    for index, slide in enumerate(slides, 1):
        if slide.key != f"slide:{index:02d}":
            errors.append(
                f"{prefix}expected Slide {index:02d}, found '{slide.title}'; "
                "Slide numbers must be unique and consecutive from 01"
            )
        slide_body = text[slide.start:slide.end]
        fields = {
            m[1]: m[2] for _, line in markdown_lines(slide_body)
            if (m := _MARKDOWN_DATA_LINE_RE.fullmatch(line))
        }
        for name in slide_contract["required_fields"]:
            if not _normalize_schema_value(fields.get(name, "")):
                errors.append(f"{prefix}'{slide.title}' is missing non-empty field '{name}'")
    return errors


def _validate_references(
    *,
    markdown_path: Path,
    markdown_name: str,
    rules: object,
    matched: Mapping[str, dict[str, object] | None],
) -> list[str]:
    """Validate schema-declared cross-section keys and project assets."""
    if not isinstance(rules, list):
        return []
    errors: list[str] = []
    project_root = markdown_path.parent.resolve()

    for rule in rules:
        if not isinstance(rule, dict):
            continue
        rule_id = str(rule.get("id", "reference"))
        source_id = str(rule.get("from_section", ""))
        source = matched.get(source_id)
        if source is None:
            continue
        source_fields = source["fields"]
        assert isinstance(source_fields, dict)

        target_id = rule.get("target_section")
        target_fields: Mapping[str, object] | None = None
        if isinstance(target_id, str):
            target = matched.get(target_id)
            if target is None:
                continue
            raw_target_fields = target["fields"]
            assert isinstance(raw_target_fields, dict)
            target_fields = raw_target_fields

        component = rule.get("value_component")
        asset_pattern = rule.get("asset_path_pattern")
        for source_key, raw_value in source_fields.items():
            value = _normalize_schema_value(str(raw_value))
            reference_value = value
            if isinstance(component, dict):
                separator = str(component.get("separator", "|"))
                index = component.get("index", 0)
                parts = [part.strip() for part in value.split(separator)]
                if not isinstance(index, int) or index >= len(parts):
                    errors.append(
                        f"{markdown_name} schema: reference '{rule_id}' cannot "
                        f"parse value '{value}' from section '{source_id}'"
                    )
                    continue
                reference_value = _normalize_schema_value(parts[index])

            if target_fields is not None:
                if reference_value not in target_fields:
                    errors.append(
                        f"{markdown_name} schema: reference '{rule_id}' value "
                        f"'{reference_value}' from '{source_id}.{source_key}' is not "
                        f"declared in section '{target_id}'"
                    )

            if isinstance(asset_pattern, str):
                asset_value = reference_value
                suffix_match = re.search(r"\{value\}(\.[A-Za-z0-9]+)$", asset_pattern)
                if (
                    suffix_match is not None
                    and asset_value.casefold().endswith(
                        suffix_match.group(1).casefold()
                    )
                ):
                    asset_value = asset_value[: -len(suffix_match.group(1))]
                try:
                    relative_asset = asset_pattern.format(value=asset_value)
                except (KeyError, ValueError) as exc:
                    errors.append(
                        f"{markdown_name} schema: reference '{rule_id}' has invalid "
                        f"asset_path_pattern '{asset_pattern}': {exc}"
                    )
                    continue
                asset_path = (project_root / relative_asset).resolve()
                try:
                    asset_path.relative_to(project_root)
                except ValueError:
                    errors.append(
                        f"{markdown_name} schema: reference '{rule_id}' escapes the "
                        f"project root for value '{reference_value}'"
                    )
                    continue
                if asset_path.suffix.casefold() != ".svg" or not asset_path.is_file():
                    errors.append(
                        f"{markdown_name} schema: reference '{rule_id}' value "
                        f"'{reference_value}' does not resolve to {asset_path}"
                    )
    return errors


def _validate_strict_data_surface(
    markdown_name: str,
    text: str,
    sections: list[dict[str, object]],
    matched: Mapping[str, dict[str, object] | None],
) -> list[str]:
    """Reject unknown lock sections and prose outside the data-line grammar."""
    errors: list[str] = []
    section_ids = {
        int(section["offset"]): section_id
        for section_id, section in matched.items()
        if section is not None
    }
    first_offset = min((int(section["offset"]) for section in sections), default=len(text))
    for line in text[:first_offset].splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("<!--") or stripped.startswith("# "):
            continue
        errors.append(f"{markdown_name} schema: unsupported preamble line '{stripped}'")

    for section in sections:
        heading = str(section["heading"])
        section_id = section_ids.get(int(section["offset"]))
        if section_id is None:
            errors.append(f"{markdown_name} schema: unknown section '{heading}'")
            continue
        for line in str(section["body"]).splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if section_id == "forbidden" and stripped.startswith("- "):
                continue
            if _MARKDOWN_DATA_LINE_RE.fullmatch(line) is not None:
                continue
            errors.append(
                f"{markdown_name} schema: section '{section_id}' has unsupported "
                f"line '{stripped}'"
            )
    return errors


def _validate_spec_lock_relations(
    markdown_path: Path,
    matched: Mapping[str, dict[str, object] | None],
) -> list[str]:
    """Validate cross-section references that JSON field rules cannot express."""
    markdown_name = markdown_path.name
    errors: list[str] = []

    errors.extend(_validate_spec_lock_forbidden(matched.get("forbidden")))

    def fields(section_id: str) -> dict[str, str]:
        section = matched.get(section_id)
        if section is None:
            return {}
        raw_fields = section["fields"]
        assert isinstance(raw_fields, dict)
        return {str(key): str(value) for key, value in raw_fields.items()}

    for selector_field, (section_id, _) in _SELECTOR_CATALOGS.items():
        references_field = f"{selector_field}_references"
        section_fields = fields(section_id)
        selector = _normalize_schema_value(section_fields.get(selector_field, ""))
        if not selector and references_field not in section_fields:
            continue
        catalog = selector_preset_ids(selector_field)
        raw_references = _normalize_schema_value(
            section_fields.get(references_field, "")
        )
        if selector != "custom":
            if selector and selector not in catalog:
                errors.append(
                    f"{markdown_name} schema: field '{selector_field}' has unknown catalog id '{selector}'"
                )
            if raw_references:
                errors.append(
                    f"{markdown_name} schema: field '{references_field}' is valid "
                    f"only when '{selector_field}' is custom"
                )
            continue
        if not raw_references:
            continue
        references = [item.strip() for item in raw_references.split(",")]
        duplicates = sorted(
            reference
            for reference in set(references)
            if references.count(reference) > 1
        )
        if duplicates:
            errors.append(
                f"{markdown_name} schema: field '{references_field}' repeats "
                f"catalog id(s) {', '.join(duplicates)}"
            )
        for reference in references:
            if reference not in catalog:
                errors.append(
                    f"{markdown_name} schema: field '{references_field}' references "
                    f"unknown catalog id '{reference}'"
                )

    for key, value in fields("images").items():
        if key.strip().casefold() in _LEGACY_IMAGE_METADATA_KEYS:
            continue
        try:
            parse_spec_lock_image_value(key, value)
        except ValueError as exc:
            errors.append(
                f"{markdown_name} schema: images row {key!r} {exc}"
            )

    rhythm = fields("page_rhythm")
    layouts = fields("pptx_layouts")
    page_pptx_layouts = fields("page_pptx_layouts")
    page_layouts = fields("page_layouts")
    page_visualizations = fields("page_visualizations")
    legacy_page_charts = fields("page_charts")
    structure = fields("pptx_structure")
    project = fields("project")
    upper = None
    if project:
        try:
            upper = _validate_page_count(project.get("page_count", ""), project.get("outline_mode", ""))
        except ValueError as exc:
            errors.append(f"{markdown_name} schema: project.page_count: {exc}")
        icons = fields("icons")
        if matched.get("icons") and not {"library", "inventory"}.intersection(icons):
            errors.append(f"{markdown_name} schema: icons requires a library or inventory")
        if "stroke_width" in icons and icons.get("library") != "tabler-outline":
            errors.append(f"{markdown_name} schema: icons.stroke_width requires tabler-outline")
        for key, value in fields("colors").items():
            if key not in _LEGACY_IMAGE_METADATA_KEYS and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                errors.append(f"{markdown_name} schema: colors.{key} must be a #RRGGBB color")
    else:
        for section_id, required in (("typography", ("font_family", "body", "title")),
                                     ("icons", ("library", "inventory"))):
            if matched.get(section_id):
                for key in required:
                    if not fields(section_id).get(key):
                        errors.append(f"{markdown_name} schema: section '{section_id}' is missing field '{key}'")

    def valid_page(key: str) -> bool:
        if not project and rhythm:
            return key in rhythm
        if not re.fullmatch(r"P[0-9]{2,}", key):
            return False
        number = int(key[1:])
        return number >= 1 and key == f"P{number:02d}" and (upper is None or number <= upper)

    if project:
        for page in rhythm:
            if not valid_page(page):
                errors.append(f"{markdown_name} schema: page_rhythm has unknown page {page}")

    for layout_key, raw_value in layouts.items():
        parts = [part.strip() for part in raw_value.split("|")]
        if len(parts) != 3:
            continue
        _, _, source = parts
        if source.startswith("template:"):
            basename = source.removeprefix("template:").strip()
            if basename.casefold().endswith(".svg"):
                basename = basename[:-4]
            template_path = markdown_path.parent / "templates" / f"{basename}.svg"
            if not template_path.is_file():
                errors.append(
                    f"{markdown_name} schema: layout '{layout_key}' references "
                    f"missing template SVG '{basename}.svg'"
                )
        elif not valid_page(source):
            errors.append(
                f"{markdown_name} schema: layout '{layout_key}' has unknown "
                f"prototype source '{source}'"
            )

    if structure.get("mode") == "structured":
        expected_pages = set(rhythm) if rhythm and not project else set(page_pptx_layouts)
        for section_id, mapping in (
            ("page_pptx_layouts", page_pptx_layouts),
            ("page_layouts", page_layouts),
        ):
            if project and len(mapping) != upper:
                errors.append(f"{markdown_name} schema: {section_id} must map all {upper} planned pages")
            missing = sorted(expected_pages - set(mapping))
            extra = sorted(page for page in mapping if page not in expected_pages or not valid_page(page))
            if missing:
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' misses pages "
                    f"{', '.join(missing)}"
                )
            if extra:
                errors.append(
                    f"{markdown_name} schema: section '{section_id}' has unknown "
                    f"pages {', '.join(extra)}"
                )

    overlapping_visualization_pages = sorted(
        set(page_visualizations) & set(legacy_page_charts)
    )
    if overlapping_visualization_pages:
        errors.append(
            f"{markdown_name} schema: pages "
            f"{', '.join(overlapping_visualization_pages)} are declared in both "
            "page_visualizations and legacy page_charts; keep only "
            "page_visualizations"
        )

    for section_id, mapping, allow_legacy_bare in (
        ("page_visualizations", page_visualizations, False),
        ("page_charts", legacy_page_charts, True),
    ):
        unknown_pages = sorted(page for page in mapping if not valid_page(page))
        if unknown_pages:
            errors.append(
                f"{markdown_name} schema: {section_id} has unknown pages "
                f"{', '.join(unknown_pages)}"
            )
        for page_key, raw_reference in mapping.items():
            reference = _normalize_schema_value(raw_reference)
            try:
                resolve_visualization_reference(
                    reference,
                    allow_legacy_bare=allow_legacy_bare,
                )
            except VisualizationCatalogError as exc:
                errors.append(
                    f"{markdown_name} schema: {section_id}.{page_key} "
                    f"cannot resolve visualization {reference!r}: {exc}"
                )

    # Validate the candidate itself, even before it is saved. Only a pinned
    # initialization can constrain it independently of its own canvas fields.
    canvas_fields = fields("canvas")
    declared = canvas_format_id(_normalize_schema_value(canvas_fields.get("format", "")))
    format_key = initialized_canvas(markdown_path.parent) or declared
    canvas = CANVAS_FORMATS.get(format_key)
    if canvas is not None:
        expected_format = str(canvas["name"])
        expected_viewbox = str(canvas["viewbox"])
        if "format" in canvas_fields and declared != format_key:
            errors.append(
                f"{markdown_name} schema: canvas.format must be '{expected_format}'"
            )
        if (
            "viewBox" in canvas_fields
            and _normalize_schema_value(canvas_fields["viewBox"]) != expected_viewbox
        ):
            errors.append(
                f"{markdown_name} schema: canvas.viewBox must be '{expected_viewbox}'"
            )
    return errors


def validate_markdown_schema(markdown_path: Path, schema_path: Path) -> list[str]:
    """Validate one existing Markdown artifact against a versioned schema."""
    try:
        # Candidate validation removes exactly one BOM, as utf-8-sig did here.
        text = markdown_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        return [f"Schema validation could not read {markdown_path.name}: {exc}"]

    return validate_markdown_text(text, schema_path, markdown_path=markdown_path)


def validate_markdown_text(
    text: str,
    schema_path: Path,
    *,
    markdown_path: Path = Path("design_spec.md"),
    check_projection: bool = True,
) -> list[str]:
    """Validate a candidate without reading or writing its Markdown file.

    The path supplies diagnostic names and a base for schema-declared asset
    references. A design-spec schema never loads the execution lock. Callers
    about to render or compare a lock can defer projection to that step.
    """
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    try:
        schema = _load_markdown_schema(schema_path)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        return [f"Schema validation could not read {markdown_path.name}: {exc}"]

    contract = schema["x-markdown"]
    assert isinstance(contract, dict)
    marker, marker_error = _extract_schema_marker(text)
    if marker_error is not None:
        return [f"{markdown_path.name} schema: {marker_error}"]
    expected_marker = contract.get("marker")
    if isinstance(expected_marker, str):
        if marker is None:
            return [
                f"{markdown_path.name} schema: missing ppt-master-schema marker "
                f"'{expected_marker}'"
            ]
        if marker != expected_marker.casefold():
            return [
                f"{markdown_path.name} schema: marker '{marker}' does not match "
                f"'{expected_marker}'"
            ]
    sections, parse_errors = _parse_markdown_sections(
        text,
        report_duplicate_fields=contract.get("parser") == "heading-data-lines-v1",
    )
    definitions = contract.get("sections", [])
    if not isinstance(definitions, list):
        return [f"Schema validation could not read {schema_path.name}: sections must be a list"]

    markdown_name = markdown_path.name
    errors = [f"{markdown_name} schema: {message}" for message in parse_errors]
    unresolved_patterns = contract.get("unresolved_patterns", [])
    if isinstance(unresolved_patterns, list):
        for pattern in unresolved_patterns:
            if not isinstance(pattern, str):
                continue
            matches = list(re.finditer(pattern, text))
            if matches:
                errors.append(
                    f"{markdown_name} schema: contains {len(matches)} unresolved "
                    f"placeholder(s) matching '{pattern}'"
                )

    if schema.get("$id") == "ppt-master://schemas/design-spec/v1":
        errors.extend(_validate_design_spec_headings(markdown_name, sections))

    matched: dict[str, dict[str, object] | None] = {}
    for definition in definitions:
        if not isinstance(definition, dict):
            continue
        section_id = str(definition.get("id", ""))
        pattern = str(definition.get("pattern", ""))
        if not section_id or not pattern:
            continue
        candidates = [
            section
            for section in sections
            if re.fullmatch(pattern, str(section["heading"]))
        ]
        if len(candidates) > 1:
            errors.append(
                f"{markdown_name} schema: section '{section_id}' appears more than once"
            )
        section = candidates[0] if candidates else None
        matched[section_id] = section
        if definition.get("required") is True and section is None:
            errors.append(f"{markdown_name} schema: missing section '{section_id}'")
            continue
        if section is not None:
            if section_id == "project_information":
                section["fields"] = project_information(text)
                try:
                    design_image_sources(section["fields"])
                except ValueError as exc:
                    errors.append(str(exc))
                seen = set()
                for key, _ in field_rows(str(section["body"])):
                    if key in seen and key and key[0].isalpha():
                        errors.append(f"{markdown_name} schema: §I repeats field '{key}'")
                    seen.add(key)
            errors.extend(
                _validate_section(
                    markdown_name=markdown_name,
                    section_id=section_id,
                    section=section,
                    definition=definition,
                    schema_path=schema_path,
                )
            )

    section_order = contract.get("section_order", [])
    if isinstance(section_order, list):
        ordered_sections = [
            (str(section_id), matched.get(str(section_id)))
            for section_id in section_order
            if matched.get(str(section_id)) is not None
        ]
        offsets = [int(section["offset"]) for _, section in ordered_sections if section]
        if offsets != sorted(offsets):
            expected = " -> ".join(str(section_id) for section_id in section_order)
            errors.append(
                f"{markdown_name} schema: sections are out of order; expected {expected}"
            )

    conditions = contract.get("conditions", [])
    if isinstance(conditions, list):
        for condition in conditions:
            if not isinstance(condition, dict):
                continue
            when = condition.get("when", {})
            then = condition.get("then", {})
            if not isinstance(when, dict) or not isinstance(then, dict):
                continue
            if _condition_applies(when, matched):
                errors.extend(
                    _validate_condition(
                        markdown_name=markdown_name,
                        condition_id=str(condition.get("id", "conditional rule")),
                        then=then,
                        matched=matched,
                    )
                )

    errors.extend(
        _validate_references(
            markdown_path=markdown_path,
            markdown_name=markdown_name,
            rules=contract.get("references"),
            matched=matched,
        )
    )

    slide_contract = contract.get("slides")
    if isinstance(slide_contract, dict):
        errors.extend(
            _validate_slides(
                markdown_name=markdown_name,
                text=text,
                slide_contract=slide_contract,
                matched=matched,
            )
        )
        from svg_to_pptx.native_objects.marker_status import parse_design_spec_native_ready_by_slide

        parse_design_spec_native_ready_by_slide(text, preflight_errors=errors)
        if check_projection and not errors:
            errors.extend(_validate_projection(markdown_path.parent, text, None))
    if contract.get("strict_lines") is True:
        errors.extend(
            _validate_strict_data_surface(markdown_name, text, sections, matched)
        )
    if schema.get("$id") == "ppt-master://schemas/spec-lock/v1":
        errors.extend(_validate_spec_lock_relations(markdown_path, matched))
    return errors


def _projection_fields(section: dict) -> dict:
    """Compare older locks retaining aliases with current canonical canvas IDs."""
    rows = section["fields"]
    if section["heading"] == "canvas" and "format" in rows:
        key = canvas_format_id(_normalize_schema_value(rows["format"]))
        if key in CANVAS_FORMATS:
            return {**rows, "format": key}
    return rows


def _validate_projection(project: Path, design: str, lock: str | None) -> list[str]:
    """Compare compiled fields without treating Markdown spacing as drift."""
    from .compile_lock import render_lock

    info = project_information(design)
    actual = {}
    if lock is not None:
        sections, _ = _parse_markdown_sections(lock, report_duplicate_fields=False)
        actual = {section["heading"]: section for section in sections}
    if "Outline Mode" not in info and "project" not in actual:
        # Historical v1 locks were written independently of the design brief.
        errors = []
        if "communication" in actual:
            communication = actual["communication"]["fields"]
            for name, key in (("Primary Language", "primary_language"), ("Reading Mode", "consumption_mode")):
                if info.get(name) and key in communication and info[name] != communication[key]:
                    errors.append(f"spec_lock.md communication.{key} conflicts with design_spec.md {name}")
        if "page_rhythm" in actual and "Page Count" in info:
            rhythm = actual["page_rhythm"]["fields"]
            if len(rhythm) != int(info["Page Count"]) or any(
                f"P{i:02d}" not in rhythm for i in range(1, len(rhythm) + 1)
            ):
                errors.append("spec_lock.md page_rhythm conflicts with design_spec.md Page Count")
        return errors
    try:
        expected = render_lock(design, project)
    except (OSError, ValueError) as exc:
        return [f"design_spec.md: {exc}"]
    if lock is None:
        return []
    sections, _ = _parse_markdown_sections(expected, report_duplicate_fields=False)
    changes = set(actual).symmetric_difference(section["heading"] for section in sections)
    for section in sections:
        name = section["heading"]
        if name not in actual:
            continue
        if name == "forbidden":
            if section["body"].strip() != actual[name]["body"].strip():
                changes.add(name)
        elif _projection_fields(section) != _projection_fields(actual[name]):
            changes.add(name)
    if not changes:
        return []
    return [
        f"spec_lock.md conflicts with design_spec.md in {', '.join(sorted(changes))}; "
        "run project_manager.py compile-lock again"
    ]


def validate_project_artifacts(
    project_path: Path,
    project_info: Mapping[str, object] | None = None,
    *,
    include_design: bool = True,
) -> tuple[list[str], list[str]]:
    """Validate the lock and, when requested, the human-facing design brief."""
    info = project_info or get_project_info_common(str(project_path))
    errors: list[str] = []
    warnings: list[str] = []
    artifacts: list[tuple[Path, Path, str]] = []
    spec_name = info.get("spec_file")
    if include_design and isinstance(spec_name, str):
        artifacts.append(
            (
                project_path / spec_name,
                SCHEMA_DIR / "design_spec.schema.json",
                "design",
            )
        )
    lock_path = project_path / "spec_lock.md"
    if lock_path.is_file():
        artifacts.append((lock_path, SCHEMA_DIR / "spec_lock.schema.json", "lock"))
    elif not include_design and isinstance(spec_name, str):
        errors.append(
            "Communication trace: missing spec_lock.md with a "
            "## communication section."
        )

    legacy_design = False
    legacy_lock = False
    versioned_lock_valid = False
    versioned = {}
    for artifact_path, schema_path, artifact_kind in artifacts:
        try:
            text = artifact_path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            errors.append(f"Schema validation could not read {artifact_path.name}: {exc}")
            continue
        if artifact_kind == "lock" and (error := missing_design_error(project_path, text)):
            errors.append(error)
        marker, marker_error = _extract_schema_marker(text)
        if marker_error is not None:
            errors.append(f"{artifact_path.name} schema: {marker_error}")
            continue
        if marker is None:
            if artifact_kind == "design":
                from svg_to_pptx.native_objects.marker_status import parse_design_spec_native_ready_by_slide

                parse_design_spec_native_ready_by_slide(text, preflight_errors=errors)
            warnings.append(
                f"{artifact_path.name}: legacy artifact has no ppt-master-schema "
                "marker; skipped versioned schema validation"
            )
            legacy_design = legacy_design or artifact_kind == "design"
            legacy_lock = legacy_lock or artifact_kind == "lock"
            continue
        artifact_errors = validate_markdown_text(
            text, schema_path, markdown_path=artifact_path, check_projection=False,
        )
        errors.extend(artifact_errors)
        versioned[artifact_kind] = text
        if artifact_kind == "lock" and not artifact_errors:
            try:
                parse_spec_lock_artifact(
                    artifact_path,
                    compatibility_warnings=warnings,
                )
            except (OSError, UnicodeError, ValueError) as exc:
                errors.append(f"spec_lock.md compatibility parse failed: {exc}")
                continue
            versioned_lock_valid = True
    if not errors and "design" in versioned:
        if not lock_path.is_file():
            errors.append("Missing spec_lock.md for design_spec.md. Run project_manager.py compile-lock first.")
        elif legacy_lock and "Outline Mode" in project_information(versioned["design"]):
            errors.append("Missing spec-lock/v1 marker for this design; rerun project_manager.py compile-lock")
        elif not legacy_lock:
            errors.extend(_validate_projection(project_path, versioned["design"], versioned.get("lock")))
    if versioned_lock_valid:
        try:
            from svg_to_pptx.pptx_package.template_structure import (
                TemplateStructureError,
                load_pptx_structure_lock,
                template_prototype_lock_errors,
            )

            structure_lock = load_pptx_structure_lock(project_path)
            if structure_lock is not None:
                errors.extend(template_prototype_lock_errors(structure_lock))
        except (ImportError, TemplateStructureError) as exc:
            errors.append(f"spec_lock.md structure preflight failed: {exc}")
    if legacy_design or legacy_lock:
        errors.extend(
            validate_communication_trace(
                project_path,
                check_lock=legacy_lock,
                check_design=legacy_design,
            )
        )
    return errors, warnings


def scaffold_project_artifact(project_path: Path, artifact: str) -> str:
    """Render one versioned Markdown scaffold without overwriting user work."""
    assets = {
        "design_spec": (SCAFFOLD_DIR / "design_spec.md", "design_spec.md"),
        "spec_lock": (SCAFFOLD_DIR / "spec_lock.md", "spec_lock.md"),
    }
    if artifact not in assets:
        raise ValueError(f"Unsupported scaffold artifact: {artifact}")
    if not project_path.exists() or not project_path.is_dir():
        raise FileNotFoundError(f"Project directory does not exist: {project_path}")

    info = get_project_info_common(str(project_path))
    format_key = str(info.get("format", "unknown"))
    if format_key not in CANVAS_FORMATS:
        raise ValueError(
            "Cannot derive a registered canvas format. Specify the canvas in "
            "README.md, the design spec or the first SVG."
        )
    canvas = CANVAS_FORMATS[format_key]
    created_date = str(info.get("date_formatted", "Unknown date"))
    if created_date == "Unknown date":
        created_date = "[fill]"
    context = {
        "PROJECT_NAME": str(info.get("name", project_path.name)),
        "CANVAS_NAME": str(canvas["name"]),
        "CANVAS_DIMENSIONS": str(canvas["dimensions"]),
        "VIEWBOX": str(canvas["viewbox"]),
        "CREATED_DATE": created_date,
    }

    scaffold_path, target_name = assets[artifact]
    target_path = project_path / target_name
    existing_spec = info.get("spec_file") if artifact == "design_spec" else None
    if isinstance(existing_spec, str):
        existing_path = project_path / existing_spec
        raise FileExistsError(
            f"Refusing to shadow existing design spec: {existing_path}"
        )
    if target_path.exists() or target_path.is_symlink():
        raise FileExistsError(f"Refusing to overwrite existing artifact: {target_path}")
    rendered = scaffold_path.read_text(encoding="utf-8")
    for key, value in context.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", value)
    unresolved = sorted(set(_SCAFFOLD_TOKEN_RE.findall(rendered)))
    if unresolved:
        raise ValueError(
            f"Unresolved scaffold token(s) in {scaffold_path}: {', '.join(unresolved)}"
        )
    with target_path.open("x", encoding="utf-8") as stream:
        stream.write(rendered)
    return str(target_path)
