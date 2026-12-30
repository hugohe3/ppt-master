#!/usr/bin/env python3
"""PPT Master - Read-only SVG image references.

Identify rendered images, including static local uses and text picture fills,
without changing the source tree or downloading external resources.

Usage:
    Import from the SVG checker or project analysis tools.

Examples:
    from svg_quality.image_references import visible_image_references

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import copy
import html
import json
import os
import re
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from svg_xml import is_svg_element

from .xml_support import SVG_NS, XLINK_NS, local_name

try:
    from resource_paths import resolve_external_image_reference
except ImportError:
    resolve_external_image_reference = None

try:
    from svg_to_pptx.drawingml.utils import (
        parse_inline_style as _parse_inline_style,
        project_definition_index as _project_definition_index,
        svg_hidden_reason as _svg_hidden_reason,
    )
except ImportError:
    _parse_inline_style = _project_definition_index = _svg_hidden_reason = None

try:
    from svg_to_pptx.drawingml.elements import empty_clip_path_reason as _empty_clip_path_reason
except ImportError:
    _empty_clip_path_reason = None

try:
    from svg_to_pptx.use_expander import UseExpansionError, expand_local_use_references
except ImportError:
    UseExpansionError = expand_local_use_references = None

NON_VISUAL_SVG_TAGS = frozenset({'defs', 'desc', 'metadata', 'style', 'title'})


def is_hidden_element(
    element: ET.Element,
    parent_by_id: dict[int, ET.Element],
) -> bool:
    """Resolve ordinary suppression and empty clips before measuring visuals."""
    if _svg_hidden_reason is not None and _svg_hidden_reason(element, parent_by_id) is not None:
        return True
    if _empty_clip_path_reason is None or _project_definition_index is None:
        return False
    clipped = []
    root = element
    current = element
    while current is not None:
        if current.get('clip-path') is not None:
            clipped.append(current)
        root = current
        current = parent_by_id.get(id(current))
    if not clipped:
        return False
    definitions, _duplicates = _project_definition_index(root)
    return any(_empty_clip_path_reason(item, definitions, parent_by_id) for item in clipped)


def has_zero_opacity(
    element: ET.Element,
    parent_by_id: dict[int, ET.Element],
) -> bool:
    """Return whether an element or ancestor has zero effective opacity."""
    current: ET.Element | None = element
    while current is not None:
        style_values = (
            _parse_inline_style(current.get('style'))
            if _parse_inline_style is not None
            else {}
        )
        raw = style_values.get('opacity')
        if raw is None:
            raw = current.get('opacity')
        if raw is not None:
            value = raw.strip()
            try:
                opacity = (
                    float(value[:-1]) / 100
                    if value.endswith('%')
                    else float(value)
                )
            except ValueError:
                pass
            else:
                if opacity <= 0:
                    return True
        current = parent_by_id.get(id(current))
    return False


def expanded_svg_tree(root: ET.Element) -> tuple[ET.Element, dict[int, ET.Element]]:
    """Expand static local uses on a copy and index the resulting parents."""
    working_root = copy.deepcopy(root)
    if expand_local_use_references is not None:
        try:
            expand_local_use_references(working_root)
        except UseExpansionError:
            # The local-reference validator owns the actionable failure.
            working_root = copy.deepcopy(root)

    parent_by_id = {
        id(child): parent
        for parent in working_root.iter()
        for child in list(parent)
    }
    return working_root, parent_by_id


def visible_image_elements(
    root: ET.Element,
) -> tuple[ET.Element, dict[int, ET.Element], list[ET.Element]]:
    """Return rendered image instances after expanding static local uses."""
    working_root, parent_by_id = expanded_svg_tree(root)
    images = [
        element
        for element in working_root.iter()
        if is_svg_element(element, 'image', root=working_root)
        and not is_hidden_element(element, parent_by_id)
        and not has_non_visual_ancestor(element, working_root, parent_by_id)
        and not has_zero_opacity(element, parent_by_id)
    ]
    return working_root, parent_by_id, images


def has_non_visual_ancestor(
    element: ET.Element,
    module: ET.Element,
    parent_by_id: dict[int, ET.Element],
) -> bool:
    """Return whether an element lives in a non-rendered module subtree."""
    current: ET.Element | None = element
    while current is not None and current is not module:
        if local_name(current) in NON_VISUAL_SVG_TAGS:
            return True
        current = parent_by_id.get(id(current))
    return False


def external_image_reference_basename(href: str) -> str | None:
    """Return a decoded basename for one local external image href."""
    if not href or href.startswith('data:'):
        return None
    decoded_href = html.unescape(href)
    parsed = urlsplit(decoded_href)
    if parsed.scheme and parsed.scheme != 'file':
        return None
    path_part = (
        parsed.path
        if parsed.scheme
        else decoded_href.split('?', 1)[0].split('#', 1)[0]
    )
    return Path(unquote(path_part)).name or None


def text_image_fill_images(root: ET.Element) -> list[ET.Element]:
    """Return <image> children of text picture-fill patterns in use."""
    patterns = {
        pattern.get('id'): pattern
        for pattern in root.iter(f'{{{SVG_NS}}}pattern')
        if pattern.get('data-pptx-text-image-fill') and pattern.get('id')
    }
    if not patterns:
        return []
    used: set[str] = set()
    for element in root.iter():
        if local_name(element) not in {'text', 'tspan'}:
            continue
        style_values = (
            _parse_inline_style(element.get('style'))
            if _parse_inline_style is not None
            else {}
        )
        fill = style_values.get('fill') or element.get('fill') or ''
        match = re.match(r'\s*url\(\s*[\'"]?#([^)\'"\s]+)', fill)
        if match and match.group(1) in patterns:
            used.add(match.group(1))
    return [
        image
        for pattern_id in used
        for image in patterns[pattern_id].iter(f'{{{SVG_NS}}}image')
    ]


@dataclass(frozen=True)
class ImageReference:
    """One image instance with the expanded tree needed for crop checks."""

    href: str
    filename: str | None
    resolved: Path | None
    inline: bool
    text_fill: bool
    element: ET.Element
    root: ET.Element
    parent_by_id: dict[int, ET.Element]


def visible_image_references(
    root: ET.Element, svg_path: Path, *, project_root: Path | None = None,
) -> Iterator[ImageReference]:
    """Yield one reference per placement, keeping unresolved paths distinct from valid ones."""
    working_root, parents, images = visible_image_elements(root)
    text_fills = text_image_fill_images(working_root)
    for element in (*images, *text_fills):
        href = element.get('href') or element.get(f'{{{XLINK_NS}}}href') or ''
        inline = href.lstrip().lower().startswith('data:')
        filename = None if inline else external_image_reference_basename(href)
        resolved = None
        if filename and resolve_external_image_reference is not None:
            resolved = resolve_external_image_reference(svg_path.parent, href, project_root=project_root)
        yield ImageReference(
            href, filename, resolved, inline, element in text_fills, element, working_root, parents,
        )


def is_regular_image_manifest(path: Path) -> bool:
    """Require an unlinked manifest file and images directory."""
    return not path.parent.is_symlink() and not path.is_symlink() and path.is_file()


def read_image_sources_manifest(manifest_path: Path) -> tuple[dict, str | None]:
    """Read an image provenance manifest and reject incomplete or ambiguous entries."""
    if not is_regular_image_manifest(manifest_path):
        return {}, f"{manifest_path} must be a regular file in an unlinked images directory"
    try:
        payload = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        payload = {}
        error = f"cannot read {manifest_path}: {exc}"
    else:
        if not isinstance(payload, dict):
            error = f"{manifest_path} must contain a JSON object"
            payload = {}
        elif not isinstance(payload.get('items'), list):
            error = f"{manifest_path} must contain an items array"
            payload = {}
        elif any(not isinstance(item, dict) for item in payload['items']):
            error = f"{manifest_path} items must contain JSON objects"
            payload = {}
        else:
            seen_filenames: set[str] = set()
            error = None
            for index, item in enumerate(payload['items']):
                filename = item.get('filename')
                if (
                    not isinstance(filename, str)
                    or not filename.strip()
                    or filename in {'.', '..'}
                    or '/' in filename
                    or '\\' in filename
                    or ':' in filename
                    or Path(filename).is_absolute()
                ):
                    error = (
                        f"{manifest_path} items[{index}].filename must be "
                        "a non-empty bare filename"
                    )
                    break
                if filename.casefold() in seen_filenames:
                    error = (
                        f"{manifest_path} contains duplicate filename "
                        f"{filename!r}"
                    )
                    break
                seen_filenames.add(filename.casefold())
            if error:
                payload = {}
    return payload, error


def _is_bare_filename(filename: object) -> bool:
    return (
        isinstance(filename, str)
        and bool(filename.strip())
        and filename not in {'.', '..'}
        and '/' not in filename
        and '\\' not in filename
        and ':' not in filename
        and not Path(filename).is_absolute()
    )


def record_project_image_sources(images_dir: Path, entries: Sequence[dict]) -> bool:
    """Atomically upsert provenance entries into a project's ``images/image_sources.json``.

    No-ops outside a project ``images/`` directory or when symlinks or an unreadable
    manifest are present.
    """
    valid_entries = [
        dict(entry) for entry in entries
        if isinstance(entry, dict) and _is_bare_filename(entry.get('filename'))
    ]
    if not valid_entries:
        return False
    images_dir = Path(images_dir)
    if images_dir.name != 'images' or images_dir.is_symlink() or not images_dir.is_dir():
        return False
    project_root = images_dir.parent
    manifest_path = images_dir / 'image_sources.json'
    if manifest_path.is_symlink():
        return False
    if not (
        (project_root / 'svg_output').is_dir()
        or (project_root / 'validation').is_dir()
        or (project_root / 'design_spec.md').is_file()
        or manifest_path.is_file()
    ):
        return False

    from svg_write_guard import directory_write_lock

    with directory_write_lock(images_dir, lock_name='.image-sources.lock'):
        payload: dict = {'items': []}
        if manifest_path.is_file():
            loaded, error = read_image_sources_manifest(manifest_path)
            if error is not None:
                return False
            payload = loaded
        replaced = {entry['filename'].casefold() for entry in valid_entries}
        items = [
            item for item in payload['items']
            if not (isinstance(item, dict) and str(item.get('filename', '')).casefold() in replaced)
        ]
        deduped: dict[str, dict] = {}
        for entry in valid_entries:
            deduped[entry['filename'].casefold()] = entry
        items.extend(deduped.values())
        payload['items'] = items
        text = json.dumps(payload, indent=2, ensure_ascii=False) + '\n'
        fd, tmp_name = tempfile.mkstemp(prefix='.image_sources.', suffix='.tmp', dir=str(images_dir))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as fh:
                fh.write(text)
            os.replace(tmp_name, manifest_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    return True
