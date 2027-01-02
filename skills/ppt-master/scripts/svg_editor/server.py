#!/usr/bin/env python3
"""
PPT Master - SVG Editor Server

Flask backend for the SVG annotation editor.
Serves the web UI and provides API endpoints for reading/writing SVG annotations.

Usage:
    python3 scripts/svg_editor/server.py <project_dir>

Examples:
    python3 scripts/svg_editor/server.py projects/my-project
    python3 scripts/svg_editor/server.py projects/my-project --port 8080
    python3 scripts/svg_editor/server.py projects/my-project --live

Dependencies:
    flask>=3.0.0
"""

import argparse
import atexit
import functools
import hashlib
import html
import json
import logging
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable, Optional

from flask import Flask, abort, jsonify, make_response, request, send_from_directory

logger = logging.getLogger('svg_editor')

# Per-project runtime files live under <project_path>/live_preview/.
LIVE_PREVIEW_DIR_NAME = 'live_preview'
LOCK_FILE_NAME = 'lock.json'
LEGACY_LOCK_FILE_NAME = '.live_preview.lock'
# Unapplied staged work, rewritten after every staging change (issue #319).
DRAFT_FILE_NAME = 'draft.json'
DRAFT_VERSION = 1

# Local — sys.path injection for sibling module (code-style.md §3)
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

_FINALIZE_DIR = _SCRIPTS_DIR.parent / 'svg_finalize'
if str(_FINALIZE_DIR) not in sys.path:
    sys.path.insert(0, str(_FINALIZE_DIR))

# scripts/ root for cross-server shared helpers
_ROOT_SCRIPTS_DIR = _SCRIPTS_DIR.parent
if str(_ROOT_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from font_assets import ensure_fonts_for_faces, font_cache_dir, read_verified_font  # noqa: E402
from font_resolver import ResolvedFontFace, load_font_catalog, resolve_font_face  # noqa: E402
from pptx_to_svg.preset_shorthand import (  # noqa: E402
    is_preset_shorthand,
    prepare_preview_presets,
)
from resource_paths import icon_dir_for_project  # noqa: E402
from slide_roster import discover_slide_svgs  # noqa: E402
from server_common import (  # noqa: E402
    claim_lock as _claim_lock,
    clear_lock as _clear_lock,
    find_free_port as _find_free_port,
    lock_pid as _lock_pid,
    open_preview_browser,
    plain_request_log,
    popen_detached as _popen_detached,
    process_alive as _process_alive,
    read_lock as _read_lock,
    release_lock as _release_lock,
    urlopen_local as _urlopen_local,
    validate_port as _validate_port,
)
from svg_write_guard import SvgWriteConflict, guarded_svg_replace, reject_svg_symlinks  # noqa: E402
from svg_xml import reject_fragment_stubs, svg_element_spans  # noqa: E402

configure_utf8_stdio()

from svg_editor import scope  # noqa: E402
from svg_editor.annotations import (  # noqa: E402
    SVG_NS,
    TEMP_ID_VERSION,
    XLINK_NS,
    assign_temp_ids,
    generated_preset_layers,
    is_atomic_preset,
    is_editable_attr,
    legacy_temp_ids_ambiguous,
    parse_annotations,
    plain_text,
    promote_tspan_to_text,
    set_annotation,
    set_attributes,
    set_text,
    strip_unused_temp_ids,
)
from embed_icons import (  # noqa: E402
    collect_svg_ids,
    icon_placeholders,
    parse_use_element,
    resolve_icon_path,
    extract_paths_from_icon,
    generate_icon_group,
)
from svg_to_pptx.drawingml.text_properties import (  # noqa: E402
    iter_visible_text_styles,
    parse_project_font_weight,
    quote_invalid_font_families,
)
from svg_to_pptx.drawingml.utils import _font_stack_faces  # noqa: E402
from svg_to_pptx.geometry_properties import (  # noqa: E402
    GeometryStyleError,
    INLINE_GEOMETRY_PROPERTIES,
    materialize_inline_geometry_properties,
)

_XLINK_HREF = '{http://www.w3.org/1999/xlink}href'

# Unlike the list cache, rendered content must also match the exact source
# digest even when a rewrite preserved mtime.
_SLIDE_CACHE_LOCK = threading.Lock()
_SLIDE_CACHE: dict = {}  # path -> ((mtime, digest), (content, warnings, annotations, id_to_tag, faces))

_LIST_CACHE_LOCK = threading.Lock()
_LIST_CACHE: dict = {}  # path -> (mtime, (annotation_count_on_disk, ok, error))

# Keep live preview on a separate range from Confirm UI so a stale preview tab
# cannot send ``/api/shutdown`` to a later Confirm UI process.
DEFAULT_PORT = 6060
PUBLIC_HOST = '127.0.0.1'
STARTUP_TIMEOUT = 15


def _server_url(port: int, path: str = '') -> str:
    """Return the loopback URL shown to users and used by readiness probes."""
    suffix = path if path.startswith('/') or not path else f'/{path}'
    return f'http://{PUBLIC_HOST}:{port}{suffix}'


def _xml_attr(value: object) -> str:
    """Escape a value for safe insertion into generated preview SVG markup."""
    return html.escape(str(value), quote=True)


def _cache_get(cache: dict, lock: threading.Lock, path: str, version):
    with lock:
        entry = cache.get(path)
        if entry is None or entry[0] != version:
            return None
        return entry[1]


def _cache_put(cache: dict, lock: threading.Lock, path: str, version, value) -> None:
    with lock:
        cache[path] = (version, value)


def _normalize_preview_hrefs(root: ET.Element) -> None:
    """Normalize legacy XLink references in the browser-only SVG copy.

    ElementTree otherwise serializes an unregistered/legacy namespace with an
    arbitrary prefix. The HTML SVG parser only gives special namespace handling
    to ``xlink:href``; an arbitrary prefix can therefore render as an inert
    attribute after ``innerHTML`` insertion. SVG 2 ``href`` works for both
    images and local ``use`` references and avoids that parser boundary.
    """
    for elem in root.iter():
        legacy_href = elem.get(_XLINK_HREF)
        if legacy_href is None:
            continue
        if elem.get('href') is None:
            elem.set('href', legacy_href)
        elem.attrib.pop(_XLINK_HREF, None)


def _normalize_preview_font_families(root: ET.Element) -> None:
    """Repair legacy font lists only in the SVG served to the browser."""
    def quote_inline(match: re.Match[str]) -> str:
        return match[1] + quote_invalid_font_families(match[2])

    for elem in root.iter():
        family = elem.get('font-family')
        if family:
            elem.set('font-family', quote_invalid_font_families(family))
        style = elem.get('style')
        if style:
            elem.set('style', re.sub(
                r'((?:^|;)\s*font-family\s*:)([^;]*)', quote_inline, style, flags=re.IGNORECASE,
            ))


def _preview_faces(root: ET.Element) -> set[ResolvedFontFace]:
    """Collect only catalog faces from painted runs, including inherited styles."""
    faces = set()
    for _, _, style in iter_visible_text_styles(root):
        try:
            bold = parse_project_font_weight(style.get('font-weight', 'normal')).value
        except ValueError:
            bold = False  # Keep unsupported SVG declarations previewable.
        italic = style.get('font-style') == 'italic'
        for name, *_ in _font_stack_faces(style.get('font-family', '')):
            face = resolve_font_face(name, 700 if bold else 400, italic=italic)
            if face.availability == 'curated-ofl':
                faces.add(face)
    return faces


def _inline_fonts(content: str, faces: set[ResolvedFontFace]) -> str:
    """Mount available files in the browser response only, outside the slide cache."""
    if not faces or not content.endswith('</svg>'):
        return content
    paths = ensure_fonts_for_faces(faces, allow_download=False)
    rules = set()
    for face in faces:
        path = paths.get(face.catalog_id)
        if path is None:
            continue
        entry = load_font_catalog()[face.catalog_id]
        axis = entry['axes'].get('wght')
        if face.family != face.base_family:
            weight = f'{face.weight}; font-variation-settings:"wght" {face.weight}'
        elif axis:
            weight = f'{axis[0]:g} {axis[2]:g}'
        else:
            weight = entry['weight_class']
        family = json.dumps(face.requested_family, ensure_ascii=False)
        url = '/fonts/' + urllib.parse.quote(path.name)
        style = ';font-style:italic' if face.italic else ''
        rules.add(f'@font-face{{font-family:{family};src:url("{url}");font-weight:{weight}{style}}}')
    if not rules:
        return content
    css = html.escape(''.join(sorted(rules)), quote=False)
    return content.removesuffix('</svg>') + f'<style>{css}</style></svg>'


# Lock / liveness helpers are shared with confirm_ui via server_common.


def _inline_icons(
    content: str,
    icons_dir: Path,
    target_dir: Path,
) -> tuple[str, list[dict]]:
    """Replace <use data-icon="..."/> with rendered <g> for browser preview.

    Resolve icons only from the prepared project directory.
    Returns (rewritten_content, warnings). Each warning is
    ``{"icon": <name>, "reason": <str>}`` so the frontend can surface
    "icon X not found" to the user instead of silently dropping it.
    """
    warnings: list[dict] = []
    if 'data-icon' not in content:
        return content, warnings
    source = content.encode('utf-8')
    root = ET.fromstring(source)
    spans = svg_element_spans(source, root, icon_placeholders(root), 'Icon placeholders')
    used_ids = collect_svg_ids(root)
    for elem, span in reversed(spans.items()):
        icon_name: str = ''
        try:
            attrs = parse_use_element(elem)
            icon_name = str(attrs.get('icon') or '')
            if not icon_name:
                warnings.append({'icon': '', 'reason': 'missing data-icon attribute'})
                continue
            icon_path, _ = resolve_icon_path(icon_name, icons_dir)
            elements, style, base_size = extract_paths_from_icon(
                icon_path,
                target_dir=target_dir,
                use_element=elem,
            )
            if elements:
                replacement = generate_icon_group(attrs, elements, style, base_size, used_ids=used_ids)
        except Exception as exc:
            warnings.append({'icon': icon_name, 'reason': f'{type(exc).__name__}: {exc}'})
            logger.warning('icon inline failed: name=%r reason=%s', icon_name, exc)
            continue
        if not elements:
            warnings.append({'icon': icon_name, 'reason': 'no renderable paths in icon'})
            continue
        if attrs.get('id'):
            preview_attrs = [
                f'data-icon="{_xml_attr(icon_name)}"',
            ]
            for key in ('x', 'y', 'width', 'height'):
                if key in attrs:
                    preview_attrs.append(f'data-use-{key}="{_xml_attr(attrs[key])}"')
            if 'transform' in attrs:
                preview_attrs.append('data-use-has-transform="1"')
            replacement = replacement.replace(
                '<g ', f'<g {" ".join(preview_attrs)} ', 1,
            )
        if span.namespace is not None:
            replacement = replacement.replace('<g ', f'<g xmlns="{span.namespace}" ', 1)
        source = source[:span.start] + replacement.encode('utf-8') + source[span.end:]
    return source.decode('utf-8'), warnings


def _strip_edited_inline_geometry(
    elem: ET.Element,
    attr_names: Iterable[str],
) -> None:
    """Remove style declarations superseded by edited geometry attributes."""
    style = elem.get('style')
    if not style:
        return
    tag = elem.tag.rsplit('}', 1)[-1] if '}' in elem.tag else elem.tag
    supported = INLINE_GEOMETRY_PROPERTIES.get(tag, frozenset())
    edited = {
        str(name).lower()
        for name in attr_names
        if str(name).lower() in supported
    }
    if not edited:
        return

    retained = []
    changed = False
    for raw_declaration in style.split(';'):
        declaration = raw_declaration.strip()
        if not declaration:
            continue
        if ':' not in declaration:
            retained.append(declaration)
            continue
        raw_name, _raw_value = declaration.split(':', 1)
        if raw_name.strip().lower() in edited:
            changed = True
            continue
        retained.append(declaration)

    if not changed:
        return
    if retained:
        elem.set('style', '; '.join(retained))
    else:
        elem.attrib.pop('style', None)


# ---------------------------------------------------------------------------
# Staged-edit value validation (POST /api/slide/<name>/edit).
# The browser may expose raw element attributes, so validation protects only
# invariants and dangerous value forms rather than a tiny style whitelist.
# ---------------------------------------------------------------------------

# Reject CSS-injection vectors in color-like values; mirrors frontend checks.
_UNSAFE_COLOR_RE = re.compile(r'[;:@\\]|url\s*\(', re.IGNORECASE)
# Generic SVG attribute names: namespaces, hyphenated attrs, and data-* attrs.
_SAFE_ATTR_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_.:-]*$')
_INVALID_XML_CHAR_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
_MAX_ATTR_VALUE_LEN = 256
_MAX_EDIT_TEXT_LEN = 5000
_ADDABLE_BATCH_ATTRS = frozenset({
    'fill', 'stroke', 'opacity',
    'font-size', 'font-family', 'font-weight', 'text-anchor',
    'x', 'y',
})


def _is_safe_color(value: str) -> bool:
    return len(value) < _MAX_ATTR_VALUE_LEN and not _UNSAFE_COLOR_RE.search(value)


def _is_xml_string(value: object) -> bool:
    """Accept XML 1.0 characters, including tab, LF and CR."""
    return isinstance(value, str) and not _INVALID_XML_CHAR_RE.search(value)


def _validate_edit_attrs(attrs: dict, existing_attrs: set[str]) -> Optional[str]:
    """Return an error string if any attr/value is disallowed, else None."""
    for key, value in attrs.items():
        if not isinstance(key, str) or not _SAFE_ATTR_NAME_RE.match(key):
            return f'invalid attribute name: {key}'
        if not is_editable_attr(key):
            return f'attribute not editable: {key}'
        if key not in existing_attrs and key != 'transform' and key not in _ADDABLE_BATCH_ATTRS:
            return f'attribute does not exist on element: {key}'
        if value is None:
            if key not in existing_attrs:
                return f'attribute does not exist on element: {key}'
            continue
        if not _is_xml_string(value):
            return f'value must be a valid XML 1.0 string: {key}'
        if len(value) > _MAX_ATTR_VALUE_LEN:
            return f'value too long: {key}'
        if key in ('fill', 'stroke', 'color', 'stop-color', 'flood-color', 'lighting-color'):
            if not _is_safe_color(value):
                return f'unsafe color value: {key}'
        if key == 'transform' and re.search(r'nan|inf', value, re.IGNORECASE):
            return f'invalid transform value: {key}'
        if any(c in value for c in '<>"'):
            return f'invalid value: {key}'
        if re.search(r'javascript\s*:|data\s*:|url\s*\(', value, re.IGNORECASE):
            return f'unsafe value: {key}'
    return None


EDIT_LOG_NAME = 'edits.jsonl'
ANNOTATION_LOG_NAME = 'annotations.jsonl'


def _append_live_preview_log(project_path: Path, filename: str, record: dict) -> None:
    """Append one live-preview history record under ``live_preview/``."""
    try:
        log_dir = _runtime_dir(project_path)
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / filename, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + '\n')
    except OSError as exc:
        logger.warning('live preview log append failed: %s', exc)


def _append_edit_log(project_path: Path, record: dict) -> None:
    """Append one applied direct-edit record to the preview history."""
    _append_live_preview_log(project_path, EDIT_LOG_NAME, record)


def _append_annotation_log(project_path: Path, record: dict) -> None:
    """Append one annotation lifecycle record to the preview history."""
    _append_live_preview_log(project_path, ANNOTATION_LOG_NAME, record)


def _parse_svg(source: bytes, name: str = "Live Preview") -> ET.Element:
    """Require materialized geometry before assigning or replaying editor IDs."""
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
    root = ET.fromstring(source, parser=parser)
    reject_fragment_stubs(root, source=name)
    return root


def _abort_json(status: int, message: str) -> None:
    abort(make_response(jsonify({'error': message}), status))


def _verified_root(path: Path, expected_digest: str) -> ET.Element:
    """Validate the exact bytes used for draft replay or publication."""
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != expected_digest:
        raise SvgWriteConflict('SVG changed on disk after staging. Reload the slide and redo the changes.')
    return _parse_svg(source, path.name)


def _register_svg_namespaces() -> None:
    """Bind the SVG namespace to the default prefix right before serializing.

    The ElementTree prefix map is process-global and ``pptx_ooxml.ooxml``
    (imported via ``svg_to_pptx``) claims the default prefix for its own
    namespace at import, so without this the slide comes out as ``<ns0:svg>``.
    Call it under ``state_lock``: registration briefly removes the mapping, so
    a concurrent serialization could otherwise still emit ``ns0:``.
    """
    ET.register_namespace('', SVG_NS)
    ET.register_namespace('xlink', XLINK_NS)


def _atomic_replace(path: Path, write) -> None:
    """Write through ``write(tmp_path)`` and swap the result into ``path``.

    A crash mid-write leaves the original file intact instead of a truncated
    SVG or draft.
    """
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    try:
        write(tmp)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _find_by_id(root: ET.Element, element_id: str) -> Optional[ET.Element]:
    for elem in root.iter():
        if elem.get('id') == element_id:
            return elem
    return None


def _apply_edit_record(
    root: ET.Element, record: dict, *, replay: bool = False,
) -> tuple[bool, Optional[str]]:
    element_id = record.get('element_id')
    if not isinstance(element_id, str):
        return False, 'invalid-record'
    target = _find_by_id(root, element_id)
    if target is None:
        return False, 'not-found'
    if is_preset_shorthand(target, root=root):
        return False, 'Use annotations for a preset shorthand. Run preset_shape_svg.py expand before export.'
    if is_atomic_preset(target) or target in generated_preset_layers(root):
        return False, 'An atomic preset and its generated layers are read-only. Annotate the preset group.'
    attrs = record.get('attrs')
    if attrs:
        if not isinstance(attrs, dict):
            return False, 'invalid-attributes'
        # On save, validate against the same effective attributes shown in
        # preview without materializing untouched styles into the saved SVG.
        effective = ET.Element(target.tag, target.attrib)
        try:
            materialize_inline_geometry_properties(effective)
        except GeometryStyleError as exc:
            return False, str(exc)
        if replay:
            # Coalescing an addition and removal yields a no-op on the source.
            attrs = {k: v for k, v in attrs.items() if v is not None or k in effective.attrib}
        error = _validate_edit_attrs(attrs, set(effective.attrib))
        if error:
            return False, error
    promote = record.get('promote_tspan')
    if promote:
        if not isinstance(promote, dict) or not all(_is_xml_string(promote.get(key)) for key in ('x', 'y')):
            return False, 'invalid-promote'
        ok, reason = promote_tspan_to_text(
            root,
            element_id,
            promote['x'],
            promote['y'],
        )
        if not ok:
            return ok, reason
    if 'text' in record:
        if not _is_xml_string(record['text']):
            return False, 'Text must be a valid XML 1.0 string.'
        ok, reason = set_text(root, element_id, record['text'])
        if not ok:
            return ok, reason
    if attrs:
        if promote:
            target = _find_by_id(root, element_id)
        _strip_edited_inline_geometry(target, attrs.keys())
        ok, reason = set_attributes(root, element_id, attrs)
        if not ok:
            return ok, reason
    return True, None


def _apply_edit_records(root: ET.Element, records: list[dict]) -> tuple[bool, Optional[str]]:
    for record in records:
        ok, reason = _apply_edit_record(root, record, replay=True)
        if not ok:
            return ok, reason
    return True, None


def _edit_signature(record: dict) -> tuple:
    """Identity used to coalesce consecutive staged edits.

    Two edits fold together only when they touch the exact same element and the
    exact same field set (text flag + sorted attr keys). 'Nudge fill 5×'
    collapses to one undo step; 'change fill then font-size' stays two.
    """
    attr_keys = tuple(sorted((record.get('attrs') or {}).keys()))
    promote_keys = tuple(sorted((record.get('promote_tspan') or {}).keys()))
    return (record.get('element_id'), 'text' in record, attr_keys, promote_keys)


def _coalesce_into(prev: dict, cur: dict) -> None:
    """Fold cur's new values into prev, keeping prev's original old values.

    Callers guarantee matching signatures, so prev and cur carry the same
    (kind, key) change set; only the 'new' side advances. prev's 'old' is the
    value from before the first edit in the run, which is what undo and the
    edit log should report.
    """
    if 'text' in cur:
        prev['text'] = cur['text']
    if cur.get('attrs'):
        merged = dict(prev.get('attrs') or {})
        merged.update(cur['attrs'])
        prev['attrs'] = merged
    if cur.get('promote_tspan'):
        prev['promote_tspan'] = cur['promote_tspan']
    old_by_field = {(c['kind'], c['key']): c['old'] for c in prev['changes']}
    prev['changes'] = [
        {
            'kind': c['kind'], 'key': c['key'],
            'old': old_by_field.get((c['kind'], c['key']), c['old']),
            'new': c['new'],
        }
        for c in cur['changes']
    ]


def create_app(
    project_dir: str,
    idle_timeout: int = 900,
    live: bool = False,
    lock_file: Optional[Path] = None,
) -> Flask:
    """Create and configure the Flask app for a given project directory."""
    project_path = Path(project_dir).resolve()
    svg_dir = project_path / 'svg_output'
    images_dir = project_path / 'images'
    icons_dir = icon_dir_for_project(project_path)

    app = Flask(__name__, static_folder='static', static_url_path='/static')
    app.config['PROJECT_PATH'] = project_path
    app.config['SVG_DIR'] = svg_dir
    app.config['LIVE_MODE'] = live
    app.config['LOCK_FILE'] = lock_file

    # In-memory annotation store: {filename: {element_id: annotation_text}}
    app.config['ANNOTATIONS'] = {}

    # Per-file staged direct edits. They affect the browser preview immediately,
    # but are written to svg_output/ only by /api/save-all.
    app.config['PENDING_EDITS'] = {}

    # Per-file staging baseline: {filename: {'digest': sha256 of the SVG the
    # staged work was built on, 'annotations': its on-disk annotation map}}.
    # The digest keeps a restored draft from replaying onto a changed SVG,
    # where renumbered _edit_N ids would point at different elements.
    app.config['DRAFT_BASES'] = {}

    # Serializes every read-modify-write of the staged state and its draft.
    state_lock = threading.RLock()

    def _with_state_lock(view):
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            with state_lock:
                return view(*args, **kwargs)
        return wrapper

    def _note_base(name: str, digest: str, disk_annotations: Optional[dict] = None) -> None:
        base = app.config['DRAFT_BASES'].setdefault(name, {'digest': digest, 'annotations': None})
        if disk_annotations is not None and base['annotations'] is None:
            base['annotations'] = dict(disk_annotations)

    def _advance_undo_version(name: str) -> Optional[str]:
        # A coalesced edit can replace the stack head without changing depth
        # or disk digest. A restored draft must also invalidate old tabs.
        version = secrets.token_hex(16) if app.config['PENDING_EDITS'].get(name) else None
        app.config['DRAFT_BASES'][name]['staging_version'] = version
        return version

    def _draft_pages() -> dict:
        """Pages whose staged state differs from what is on disk."""
        annotations = app.config['ANNOTATIONS']
        pending_edits = app.config['PENDING_EDITS']
        pages = {}
        for name in sorted(set(annotations) | set(pending_edits)):
            base = app.config['DRAFT_BASES'].get(name) or {}
            entry: dict = {}
            if name in annotations and annotations[name] != base.get('annotations'):
                entry['annotations'] = annotations[name]
            if pending_edits.get(name):
                entry['edits'] = pending_edits[name]
            if entry:
                entry['digest'] = base.get('digest')
                entry['temp_id_version'] = TEMP_ID_VERSION
                pages[name] = entry
        return pages

    def _persist_draft() -> bool:
        """Mirror the staged state to live_preview/draft.json; False on failure."""
        draft_file = _draft_file(project_path)
        pages = _draft_pages()
        # Undoing the last change releases the baseline for the next render.
        for name in app.config['DRAFT_BASES'].keys() - pages.keys():
            app.config['DRAFT_BASES'].pop(name)
            app.config['PENDING_EDITS'].pop(name, None)
            app.config['ANNOTATIONS'].pop(name, None)
        try:
            if not pages:
                draft_file.unlink(missing_ok=True)
                return True
            payload = json.dumps(
                {'version': DRAFT_VERSION, 'pages': pages},
                ensure_ascii=False, indent=2,
            ).encode('utf-8')
            draft_file.parent.mkdir(parents=True, exist_ok=True)
            _atomic_replace(draft_file, lambda tmp: tmp.write_bytes(payload))
        except OSError as exc:
            logger.warning('draft save failed: %s', exc)
            return False
        return True

    def _restore_page(name: str, entry) -> Optional[dict]:
        """Load one draft page into memory; None when it no longer applies."""
        if not isinstance(entry, dict) or not isinstance(entry.get('digest'), str):
            return None
        anns = entry.get('annotations')
        edits = entry.get('edits') or []
        if anns is not None and not (
            isinstance(anns, dict)
            and all(_is_xml_string(k) and _is_xml_string(v) for k, v in anns.items())
        ):
            return None
        if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
            return None
        svg_file = _safe_svg_path(name)
        if svg_file is None or not svg_file.exists():
            return None
        try:
            root = _verified_root(svg_file, entry['digest'])
            materialize_inline_geometry_properties(root)
        except (OSError, ET.ParseError, ValueError):
            return None
        # A digest identifies the source bytes, not the temporary id algorithm.
        version = entry.get('temp_id_version', 1)
        if version != TEMP_ID_VERSION:
            targets = list(anns or {}) + [str(e.get('element_id')) for e in edits]
            if legacy_temp_ids_ambiguous(root, targets, version):
                return None
        assign_temp_ids(root)
        if anns and any(layer.get('id') in anns for layer in generated_preset_layers(root)):
            return None
        disk_annotations = {
            item['element_id']: item['annotation']
            for item in parse_annotations(root)
        }
        ok, _reason = _apply_edit_records(root, edits)
        if not ok:
            return None
        app.config['DRAFT_BASES'][name] = {
            'digest': entry['digest'],
            'annotations': disk_annotations,
        }
        if anns is not None:
            app.config['ANNOTATIONS'][name] = dict(anns)
        if edits:
            app.config['PENDING_EDITS'][name] = edits
            _advance_undo_version(name)
        return {'annotations': anns is not None, 'edits': len(edits)}

    def _restore_draft() -> dict:
        """Reload a draft left by a previous server; set aside what no longer fits."""
        status = {'restored': {}, 'conflicts': [], 'conflict_file': None, 'unreadable': False}
        draft_file = _draft_file(project_path)
        if not draft_file.exists():
            return status
        aside = draft_file.with_name(f'draft_conflict_{time.strftime("%Y%m%d-%H%M%S")}.json')
        try:
            data = json.loads(draft_file.read_text(encoding='utf-8'))
            pages = data.get('pages') if isinstance(data, dict) else None
            if data.get('version') != DRAFT_VERSION or not isinstance(pages, dict):
                raise ValueError('unrecognized draft format')
        except (OSError, ValueError, AttributeError) as exc:
            logger.warning('draft unreadable, set aside as %s: %s', aside.name, exc)
            try:
                os.replace(draft_file, aside)
                status['conflict_file'] = aside.name
            except OSError as move_exc:
                logger.warning('draft set-aside failed: %s', move_exc)
            status['unreadable'] = True
            return status

        conflicts = {}
        for name, entry in pages.items():
            restored = _restore_page(name, entry) if isinstance(name, str) else None
            if restored is None:
                conflicts[name] = entry
            else:
                status['restored'][name] = restored
        if conflicts:
            status['conflicts'] = sorted(str(name) for name in conflicts)
            try:
                payload = json.dumps(
                    {'version': DRAFT_VERSION, 'pages': conflicts},
                    ensure_ascii=False, indent=2,
                ).encode('utf-8', errors='backslashreplace')
                _atomic_replace(aside, lambda tmp: tmp.write_bytes(payload))
                status['conflict_file'] = aside.name
            except OSError as exc:
                # Leave draft.json untouched so the conflicting pages survive.
                logger.warning('draft conflict set-aside failed: %s', exc)
                return status
        if status['restored'] or conflicts:
            logger.info(
                'draft: restored %d page(s), set aside %d',
                len(status['restored']), len(conflicts),
            )
        _persist_draft()
        return status

    # Idle timeout: auto-shutdown if no one connects within idle_timeout seconds.
    # Monotonic time keeps a wall-clock jump (resume from sleep, NTP step) from
    # counting as idleness on platforms whose monotonic clock pauses in suspend.
    app.config['LAST_REQUEST_TIME'] = time.monotonic()

    @app.before_request
    def _update_activity():
        allowed_hosts = {PUBLIC_HOST, 'localhost', '::1', '[::1]'}
        host = request.headers.get('Host', '').lower()
        if host.startswith('[') or host.count(':') == 1:
            host = re.sub(r':\d+$', '', host)
        if host not in allowed_hosts:
            return jsonify({'error': 'Forbidden Host header'}), 403
        origin = request.headers.get('Origin')
        if origin is not None:
            try:
                origin_host = urllib.parse.urlsplit(origin).hostname
            except ValueError:
                origin_host = None
            if origin_host not in allowed_hosts:
                return jsonify({'error': 'Forbidden Origin header'}), 403
        app.config['LAST_REQUEST_TIME'] = time.monotonic()

    def _exit_with_lock_release(code: int = 0) -> None:
        lf = app.config.get('LOCK_FILE')
        if lf is not None:
            _release_lock(lf)
        # os._exit: atexit handlers do not run; we just released the lock
        # manually above so a clean restart still finds the slot free.
        os._exit(code)

    def _idle_watchdog():
        if idle_timeout <= 0:
            return
        while True:
            time.sleep(10)
            elapsed = time.monotonic() - app.config['LAST_REQUEST_TIME']
            if elapsed > idle_timeout:
                logger.info('idle for %ds, shutting down', idle_timeout)
                # Flask dev server has no clean shutdown. Every acknowledged
                # staging change is already mirrored to draft.json, so the next
                # start restores it.
                _exit_with_lock_release(0)

    watchdog = threading.Thread(target=_idle_watchdog, daemon=True)
    watchdog.start()

    @app.route('/api/shutdown', methods=['POST'])
    def shutdown():
        data = request.get_json(silent=True) or {}
        reason = data.get('reason') or 'shutdown'

        def _stop():
            time.sleep(0.5)  # Let HTTP response flush before killing the process
            logger.info('shutting down (%s)', reason)
            # os._exit: unapplied work stays in draft.json for the next start;
            # the 0.5s delay ensures the response is sent.
            _exit_with_lock_release(0)
        threading.Thread(target=_stop, daemon=True).start()
        return jsonify({'status': 'ok'})

    @app.route('/')
    def index():
        return send_from_directory(app.static_folder, 'index.html')

    @app.route('/api/config')
    def get_config():
        with state_lock:
            pending = {
                name: {'annotations': 'annotations' in entry, 'edits': len(entry.get('edits') or [])}
                for name, entry in _draft_pages().items()
            }
            # The startup restore report is shown once, not on every reload.
            startup = app.config.pop('DRAFT_STARTUP', None)
        return jsonify({
            'live': app.config['LIVE_MODE'],
            'draft': {'pending': pending, 'startup': startup},
        })

    @app.route('/api/health')
    def health():
        """Expose a cheap readiness probe for the daemon launcher."""
        try:
            slide_count = len(list(svg_dir.glob('*.svg'))) if svg_dir.exists() else 0
        except OSError:
            slide_count = 0
        resp = jsonify({
            'status': 'ok',
            'service': 'live_preview',
            'pid': os.getpid(),
            'project': str(project_path),
            'live': app.config['LIVE_MODE'],
            'svg_output': str(svg_dir),
            'slides': slide_count,
        })
        resp.headers['Cache-Control'] = 'no-store'
        return resp

    @app.route('/images/<path:filename>')
    def serve_image(filename: str):
        """Serve images referenced by SVGs as `../images/*.png`.

        Resolution against an absolute images_dir + relative_to() check is the
        authoritative path-traversal guard.
        """
        if not images_dir.exists():
            return jsonify({'error': 'images directory not found'}), 404
        target = (images_dir / filename).resolve()
        try:
            target.relative_to(images_dir.resolve())
        except ValueError:
            return jsonify({'error': 'invalid path'}), 400
        if not target.exists() or not target.is_file():
            return jsonify({'error': 'not found'}), 404
        return send_from_directory(str(images_dir), filename)

    @app.get('/fonts/<filename>')
    def serve_font(filename: str):
        """Serve exactly the verified bytes of an external, cataloged OFL source."""
        entry = next((
            font for font in load_font_catalog().values()
            if font.get('filename') == filename and font['availability'] == 'curated-ofl'
            and font.get('license') == 'OFL-1.1'
        ), None)
        if entry is None or '\\' in filename or Path(filename).name != filename:
            abort(404)
        try:
            payload = read_verified_font(font_cache_dir() / filename, entry)
        except (OSError, ValueError):
            abort(404)
        if payload is None:
            abort(404)
        response = make_response(payload)
        response.mimetype = 'font/ttf'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.set_etag(entry['sha256'])
        return response.make_conditional(request)

    @app.route('/api/slides')
    def get_slides():
        svg_dir = app.config['SVG_DIR']
        if not svg_dir.exists():
            return jsonify({'slides': []})

        annotations = app.config['ANNOTATIONS']
        slides = []
        for svg_file in discover_slide_svgs(svg_dir):
            path_str = str(svg_file)
            try:
                mtime = svg_file.stat().st_mtime
            except OSError as exc:
                logger.warning('stat failed: %s: %s', path_str, exc)
                continue

            ok = True
            error_msg: Optional[str] = None
            cached = _cache_get(_LIST_CACHE, _LIST_CACHE_LOCK, path_str, mtime)
            if cached is None:
                try:
                    tree = ET.parse(path_str)
                    reject_fragment_stubs(tree.getroot(), source=svg_file.name)
                    disk_count = len(parse_annotations(tree.getroot()))
                except ValueError as exc:
                    ok, error_msg, disk_count = False, str(exc), 0
                except (ET.ParseError, LookupError) as exc:
                    ok = False
                    error_msg = f'XML parse error: {exc}'
                    disk_count = 0
                    logger.warning('slide parse failed: %s: %s', svg_file.name, exc)
                _cache_put(_LIST_CACHE, _LIST_CACHE_LOCK, path_str, mtime, (disk_count, ok, error_msg))
            else:
                disk_count, ok, error_msg = cached

            if svg_file.name in annotations:
                annotation_count = len(annotations[svg_file.name])
            else:
                annotation_count = disk_count

            slides.append({
                'name': svg_file.name,
                'annotated': annotation_count > 0,
                'annotation_count': annotation_count,
                'ok': ok,
                'error': error_msg,
                'mtime': mtime,
            })

        return jsonify({'slides': slides})

    def _safe_svg_path(name: str):
        """Validate slide name and return safe path. Returns None if invalid.

        The early string checks reject obvious bad inputs; the resolve()+relative_to()
        check is the authoritative path traversal guard.
        """
        if '/' in name or '\\' in name or '..' in name:
            return None
        svg_file = svg_dir / name
        try:
            reject_svg_symlinks(svg_file)
            svg_file.resolve().relative_to(svg_dir.resolve())
        except (OSError, ValueError):
            return None
        return svg_file

    def _request_source(name: str, data: Optional[dict] = None):
        """Bind a render or mutation to a single read, before replaying any ids."""
        svg_file = _safe_svg_path(name)
        if svg_file is None:
            _abort_json(400, 'Invalid slide name or symlink')
        try:
            with svg_file.open('rb') as stream:
                source = stream.read()
                mtime = os.fstat(stream.fileno()).st_mtime
        except FileNotFoundError:
            _abort_json(404, 'Slide not found')
        except OSError as exc:
            _abort_json(500, f'Failed to read SVG: {exc}')

        digest = hashlib.sha256(source).hexdigest()
        if data is not None and (not isinstance(data, dict) or data.get('source_digest') != digest):
            _abort_json(409, 'Missing or stale preview digest. Reload the slide before editing.')
        if name in app.config['ANNOTATIONS'] or app.config['PENDING_EDITS'].get(name):
            base = app.config['DRAFT_BASES'].get(name) or {}
            if base.get('digest') != digest:
                _abort_json(409, 'SVG changed on disk. Restart Live Preview to set aside the conflicting draft.')
        return svg_file, source, digest, mtime

    def _get_annotation_snapshot(name: str, element_id: str, data: dict):
        """Return the staged annotation state after verifying its source version."""
        _, source, digest, _ = _request_source(name, data)
        try:
            root = _parse_svg(source, name)
        except ValueError as exc:
            _abort_json(400, str(exc))
        except ET.ParseError as exc:
            _abort_json(500, f'Failed to parse SVG: {exc}')
        assign_temp_ids(root)
        if any(layer.get('id') == element_id for layer in generated_preset_layers(root)):
            _abort_json(400, 'Annotate the atomic preset group instead of a generated layer.')
        annotations = app.config['ANNOTATIONS']
        if name not in annotations:
            annotations[name] = {
                item['element_id']: item['annotation']
                for item in parse_annotations(root)
            }
            _note_base(name, digest, annotations[name])
        return annotations[name]

    @app.route('/api/slide/<name>')
    def get_slide(name: str):
        with state_lock:
            svg_file, source, digest, mtime = _request_source(name)
            pending_edits = [dict(r) for r in app.config['PENDING_EDITS'].get(name) or []]
            staging_version = app.config['DRAFT_BASES'].get(name, {}).get('staging_version')
            staged_annotations = app.config['ANNOTATIONS'].get(name)
            if staged_annotations is not None:
                staged_annotations = dict(staged_annotations)
        path_str = str(svg_file)
        cached = None if pending_edits else _cache_get(
            _SLIDE_CACHE, _SLIDE_CACHE_LOCK, path_str, (mtime, digest),
        )
        if cached is not None:
            content, preset_warnings, disk_annotations, id_to_tag, faces = cached
        else:
            try:
                root = _parse_svg(source, name)
            except ValueError as exc:
                return jsonify({'error': str(exc)}), 400
            except ET.ParseError as exc:
                logger.warning('slide parse failed: %s: %s', name, exc)
                return jsonify({'error': f'Failed to parse SVG: {exc}'}), 500

            presets, preset_warnings = prepare_preview_presets(root)
            try:
                materialize_inline_geometry_properties(root)
            except GeometryStyleError as exc:
                logger.warning('slide geometry materialization failed: %s: %s', name, exc)
                return jsonify({'error': f'Invalid inline geometry: {exc}'}), 400

            assign_temp_ids(root)
            if pending_edits:
                ok, reason = _apply_edit_records(root, pending_edits)
                if not ok:
                    return jsonify({'error': f'Failed to apply pending edits: {reason}'}), 409
            # Keep the exact source address used for annotations on anonymous
            # rectangles. Generated layers never participate in id allocation.
            for elem, replacement in presets.items():
                if 'id' in elem.attrib:
                    replacement.set('id', elem.attrib['id'])
                elem.tag = replacement.tag
                elem.attrib = replacement.attrib
                elem.text = replacement.text
                elem[:] = replacement
            disk_annotations = parse_annotations(root)
            id_to_tag: dict[str, str] = {}
            for elem in root.iter():
                eid = elem.get('id')
                if eid:
                    tag = elem.tag
                    if '}' in tag:
                        tag = tag.split('}', 1)[1]
                    id_to_tag[eid] = tag
            _normalize_preview_hrefs(root)
            _normalize_preview_font_families(root)
            faces = _preview_faces(root)
            with state_lock:
                _register_svg_namespaces()
                content = ET.tostring(root, encoding='unicode', xml_declaration=False)
            if not pending_edits:
                _cache_put(
                    _SLIDE_CACHE, _SLIDE_CACHE_LOCK, path_str, (mtime, digest),
                    (content, preset_warnings, disk_annotations, id_to_tag, faces),
                )

        # Icon files and cached fonts can change independently of the slide source.
        content, warnings = _inline_icons(content, icons_dir, svg_file.parent)
        content = _inline_fonts(content, faces)
        warnings.extend(preset_warnings)

        if staged_annotations is not None:
            merged = staged_annotations
        else:
            merged = {
                ann['element_id']: ann['annotation']
                for ann in disk_annotations
            }

        annotations_list = [
            {
                'element_id': eid,
                'tag': id_to_tag.get(eid, ''),
                'annotation': ann_text,
            }
            for eid, ann_text in merged.items()
        ]

        return jsonify({
            'name': name,
            'content': content,
            'annotations': annotations_list,
            'warnings': warnings,
            'source_digest': digest,
            'staging_version': staging_version,
            'mtime': mtime,
            'undo_depth': len(pending_edits),
        })

    @app.route('/api/slide/<name>/annotate', methods=['POST'])
    @_with_state_lock
    def post_annotate(name: str):
        data = request.get_json()
        if not data or 'element_id' not in data or 'annotation' not in data:
            return jsonify({'error': 'Missing element_id or annotation'}), 400

        element_id = data['element_id']
        annotation = data['annotation']

        if not _is_xml_string(element_id) or not _is_xml_string(annotation):
            return jsonify({'error': 'element_id and annotation must be valid XML 1.0 strings'}), 400

        if len(element_id) > 200:
            return jsonify({'error': 'element_id too long (max 200 chars)'}), 400

        if len(annotation) > 10000:
            return jsonify({'error': 'Annotation too long (max 10000 chars)'}), 400

        annotations = _get_annotation_snapshot(name, element_id, data)
        annotations[element_id] = annotation

        return jsonify({
            'status': 'ok',
            'annotations_count': len(annotations),
            'draft_saved': _persist_draft(),
        })

    @app.route('/api/slide/<name>/annotate/<element_id>', methods=['DELETE'])
    @_with_state_lock
    def delete_annotate(name: str, element_id: str):
        annotations = _get_annotation_snapshot(name, element_id, request.get_json(silent=True) or {})
        if element_id in annotations:
            del annotations[element_id]

        return jsonify({
            'status': 'ok',
            'annotations_count': len(annotations),
            'draft_saved': _persist_draft(),
        })

    @app.route('/api/slide/<name>/edit', methods=['POST'])
    @_with_state_lock
    def post_edit(name: str):
        """Stage a direct (AI-free) edit to one element.

        Body: ``{element_id, source_digest, text?: str, attrs?: {fill, font-size, ...}}``.
        The edit is visible in preview, but disk writes happen only in
        /api/save-all alongside annotation persistence.
        """
        data = request.get_json(silent=True) or {}
        _, source, digest, _ = _request_source(name, data)
        element_id = data.get('element_id')
        if not _is_xml_string(element_id) or not element_id or len(element_id) > 200:
            return jsonify({'error': 'Missing or invalid element_id'}), 400

        new_text = data.get('text')
        attrs = data.get('attrs')
        promote = data.get('promote_tspan')
        if new_text is None and not attrs and not promote:
            return jsonify({'error': 'Nothing to edit (no text or attrs)'}), 400

        if new_text is not None:
            if not isinstance(new_text, str) or len(new_text) > _MAX_EDIT_TEXT_LEN:
                return jsonify({'error': 'Invalid or too-long text'}), 400
        if attrs is not None:
            if not isinstance(attrs, dict):
                return jsonify({'error': 'attrs must be an object'}), 400
        if promote is not None:
            if not isinstance(promote, dict):
                return jsonify({'error': 'promote_tspan must be an object'}), 400
            for key in ('x', 'y'):
                value = promote.get(key)
                if not isinstance(value, str) or not re.fullmatch(r'-?\d+(?:\.\d+)?', value):
                    return jsonify({'error': f'invalid promote_tspan.{key}'}), 400

        try:
            root = _parse_svg(source, name)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        except ET.ParseError as exc:
            return jsonify({'error': f'Failed to parse SVG: {exc}'}), 500

        try:
            materialize_inline_geometry_properties(root)
        except GeometryStyleError as exc:
            return jsonify({'error': f'Invalid inline geometry: {exc}'}), 400

        assign_temp_ids(root)
        pending = app.config['PENDING_EDITS'].get(name) or []
        ok, reason = _apply_edit_records(root, pending)
        if not ok:
            return jsonify({'error': f'Failed to replay pending edits: {reason}'}), 409

        # Locate the target up front to capture old values before mutating —
        # these feed the staged record and eventual edit log.
        target = _find_by_id(root, element_id)
        if target is None:
            return jsonify({'error': 'Element not found'}), 404
        changes = []
        staged: dict = {'element_id': element_id}
        if new_text is not None:
            old_text = plain_text(target)
            changes.append({'kind': 'text', 'key': None, 'old': old_text, 'new': new_text})
            staged['text'] = new_text
        if attrs:
            for k, v in attrs.items():
                changes.append({'kind': 'attr', 'key': k, 'old': target.get(k), 'new': v})
            staged['attrs'] = attrs
        if promote:
            tag = target.tag.split('}', 1)[1] if '}' in target.tag else target.tag
            old_state = {
                'tag': tag,
                'x': target.get('x'),
                'y': target.get('y'),
                'dy': target.get('dy'),
                'transform': target.get('transform'),
            }
            changes.append({
                'kind': 'structure',
                'key': 'promote-tspan',
                'old': old_state,
                'new': {'tag': 'text', 'x': promote['x'], 'y': promote['y']},
            })
            staged['promote_tspan'] = promote

        staged['changes'] = changes
        ok, reason = _apply_edit_record(root, staged)
        if not ok:
            return jsonify({'error': f'Edit failed: {reason}'}), 400
        _note_base(name, digest)
        pending = app.config['PENDING_EDITS'].setdefault(name, [])
        # Coalesce a run of edits to the same element+fields into one undo step
        # so repeated nudges/color tries don't pile up replay work or log noise.
        # Minimal legacy records can be replayed but lack the original values
        # needed for coalescing. Keep the first new edit separately undoable.
        if pending and pending[-1].get('changes') and _edit_signature(pending[-1]) == _edit_signature(staged):
            _coalesce_into(pending[-1], staged)
        else:
            pending.append(staged)
        return jsonify({
            'status': 'ok',
            'undo_depth': len(pending),
            'staging_version': _advance_undo_version(name),
            'draft_saved': _persist_draft(),
        })

    @app.route('/api/slide/<name>/undo', methods=['POST'])
    @_with_state_lock
    def post_undo(name: str):
        """Drop the most recent staged direct edit on this slide (LIFO)."""
        data = request.get_json(silent=True) or {}
        _request_source(name, data)
        version = app.config['DRAFT_BASES'].get(name, {}).get('staging_version')
        stack = app.config['PENDING_EDITS'].get(name) or []
        if data.get('staging_version') != version or (stack and not version):
            return jsonify({'error': 'Staged edits changed. Reload the slide before undoing.'}), 409
        if not stack:
            return jsonify({'status': 'empty', 'undo_depth': 0})
        stack.pop()
        return jsonify({
            'status': 'ok',
            'undo_depth': len(stack),
            'staging_version': _advance_undo_version(name),
            'draft_saved': _persist_draft(),
        })

    @app.route('/api/save-all', methods=['POST'])
    @_with_state_lock
    def save_all():
        annotations = app.config['ANNOTATIONS']
        pending_edits = app.config['PENDING_EDITS']
        modified = []
        failures = []
        conflict = False
        refresh_snapshot = False

        filenames = sorted(set(annotations.keys()) | set(pending_edits.keys()))
        for filename in filenames:
            has_staged_annotations = filename in annotations
            anns = annotations.get(filename, {})
            edits = pending_edits.get(filename, [])
            # anns may be empty when the user deleted all annotations — still
            # need to write so the on-disk data-edit-* attributes are cleared.

            svg_file = _safe_svg_path(filename)
            if svg_file is None:
                failures.append(f'{filename}: Invalid slide path')
                continue
            if not svg_file.exists():
                failures.append(f'{filename}: Slide not found')
                continue
            # Staged edits and annotations address positional _edit_N ids; if
            # the SVG changed since staging they would land on other elements.
            staged_digest = (app.config['DRAFT_BASES'].get(filename) or {}).get('digest')
            try:
                root = _verified_root(svg_file, staged_digest)
            except SvgWriteConflict as exc:
                conflict = True
                failures.append(f'{filename}: {exc}')
                continue
            except ValueError as exc:
                failures.append(str(exc))
                continue
            except ET.ParseError as exc:
                failures.append(f'{filename}: Failed to parse SVG: {exc}')
                continue
            except OSError as exc:
                failures.append(f'{filename}: Failed to read SVG: {exc}')
                continue

            assign_temp_ids(root)

            ok, reason = _apply_edit_records(root, edits)
            if not ok:
                conflict = True
                failures.append(f'{filename}: Failed to apply edits: {reason}')
                continue
            if has_staged_annotations and any(
                layer.get('id') in anns for layer in generated_preset_layers(root)
            ):
                conflict = True
                failures.append(f'{filename}: Annotate the preset group, not a generated layer.')
                continue

            old_annotations = {
                item['element_id']: item['annotation']
                for item in parse_annotations(root)
            }
            if not has_staged_annotations:
                anns = old_annotations

            # Clear all existing annotations from the file before writing current state
            for elem in root.iter():
                elem.attrib.pop('data-edit-target', None)
                elem.attrib.pop('data-edit-annotation', None)

            missing = [
                element_id
                for element_id, annotation_text in anns.items()
                if not set_annotation(root, element_id, annotation_text)
            ]
            if missing:
                # Keep the page staged (and in the draft) instead of dropping
                # annotations whose target element no longer exists.
                failures.append(
                    f'{filename}: Annotation target not found: {", ".join(missing)}'
                )
                continue

            # Strip transient _edit_N ids from elements that are NOT user-annotated.
            # Only annotated elements need to keep their id so the AI can locate them
            # via check_annotations.py; the rest are pollution.
            annotated_ids = set(anns.keys())
            strip_unused_temp_ids(root, annotated_ids)

            _register_svg_namespaces()
            try:
                payload = ET.tostring(root, encoding='UTF-8', xml_declaration=True)
                _parse_svg(payload, filename)
                guarded_svg_replace(svg_file, staged_digest, payload)
            except ET.ParseError as exc:
                failures.append(f'{filename}: Invalid serialized SVG, file not written: {exc}')
                continue
            except SvgWriteConflict as exc:
                conflict = True
                failures.append(f'{filename}: {exc}')
                continue
            except ValueError as exc:
                failures.append(str(exc))
                continue
            except OSError as exc:
                failures.append(f'{filename}: Failed to write SVG: {exc}')
                continue
            ts = time.time()
            for element_id, annotation_text in anns.items():
                old_text = old_annotations.get(element_id)
                action = 'annotation_saved' if old_text is None else 'annotation_updated'
                if old_text == annotation_text:
                    action = 'annotation_saved'
                _append_annotation_log(project_path, {
                    'ts': ts, 'file': filename, 'element_id': element_id,
                    'action': action, 'old': old_text, 'new': annotation_text,
                })
            for element_id, old_text in old_annotations.items():
                if element_id not in anns:
                    _append_annotation_log(project_path, {
                        'ts': ts, 'file': filename, 'element_id': element_id,
                        'action': 'annotation_removed', 'old': old_text, 'new': None,
                    })
            for edit in edits:
                for chg in edit.get('changes', []):
                    _append_edit_log(project_path, {
                        'ts': ts, 'file': filename, 'element_id': edit.get('element_id'),
                        'action': 'edit', 'kind': chg.get('kind'), 'key': chg.get('key'),
                        'old': chg.get('old'), 'new': chg.get('new'),
                    })
            modified.append(filename)
            refresh_snapshot |= bool(anns)
            annotations.pop(filename, None)
            pending_edits.pop(filename, None)
            app.config['DRAFT_BASES'].pop(filename, None)

        draft_saved = _persist_draft()
        if refresh_snapshot:
            try:
                scope.capture_scope_snapshot(project_path)
            except (OSError, ValueError, ET.ParseError, RecursionError) as exc:
                logger.warning('Scope snapshot refresh failed after save: %s', exc)
        if failures:
            return jsonify({
                'error': 'Failed to save: ' + '; '.join(failures),
                'files_modified': modified,
                'draft_saved': draft_saved,
            }), 409 if conflict else 500

        return jsonify({'status': 'ok', 'files_modified': modified, 'draft_saved': draft_saved})

    def _scope_request(operation) -> dict:
        data = request.args.to_dict()
        if request.method == 'POST' and request.get_data():
            body = request.get_json(silent=True)
            if not isinstance(body, dict) or body.keys() & data.keys():
                _abort_json(400, 'Expected a JSON object without duplicate query options')
            data.update(body)
        allowed = {'slide'}
        if operation is scope.verify_project_scope:
            allowed.add('allow_additions')
        if data.keys() - allowed or len(request.args.getlist('slide')) > 1:
            _abort_json(400, 'Expected an object with valid scope options')
        if 'slide' in data:
            name = data['slide']
            if not isinstance(name, str) or not name.endswith('.svg') or _safe_svg_path(name) is None:
                _abort_json(400, 'Invalid slide name or symlink')
        if not isinstance(data.get('allow_additions', False), bool):
            _abort_json(400, 'allow_additions must be a boolean')
        try:
            return operation(project_path, **data)
        except FileNotFoundError as exc:
            _abort_json(404, str(exc))
        except SvgWriteConflict as exc:
            _abort_json(409, str(exc))
        except (ValueError, ET.ParseError, RecursionError) as exc:
            _abort_json(400, str(exc))
        except OSError as exc:
            _abort_json(500, str(exc))

    @app.route('/api/scope/context')
    @_with_state_lock
    def scope_context():
        _register_svg_namespaces()
        return jsonify(_scope_request(scope.extract_project_scope_context))

    @app.route('/api/scope/verify', methods=['POST'])
    @_with_state_lock
    def scope_verify():
        return jsonify(_scope_request(scope.verify_project_scope))

    @app.route('/api/scope/rollback', methods=['POST'])
    @_with_state_lock
    def scope_rollback():
        report = _scope_request(scope.rollback_project_scope)
        for page in report['slides']:
            name = page['slide']
            for key in ('ANNOTATIONS', 'PENDING_EDITS', 'DRAFT_BASES'):
                app.config[key].pop(name, None)
            if app.config.get('DRAFT_STARTUP'):
                app.config['DRAFT_STARTUP']['restored'].pop(name, None)
            path = str(svg_dir / name)
            with _SLIDE_CACHE_LOCK:
                _SLIDE_CACHE.pop(path, None)
            with _LIST_CACHE_LOCK:
                _LIST_CACHE.pop(path, None)
        report['draft_saved'] = _persist_draft()
        return jsonify(report)

    # Route helpers above (_safe_svg_path) must exist before the restore runs.
    app.config['DRAFT_STARTUP'] = _restore_draft()

    return app


def _runtime_dir(project_path: Path) -> Path:
    return project_path / LIVE_PREVIEW_DIR_NAME


def _lock_file(project_path: Path) -> Path:
    return _runtime_dir(project_path) / LOCK_FILE_NAME


def _draft_file(project_path: Path) -> Path:
    return _runtime_dir(project_path) / DRAFT_FILE_NAME


def _legacy_live_lock(project_path: Path) -> Optional[dict]:
    """Return a live legacy root lock, if one exists."""
    legacy_lock = project_path / LEGACY_LOCK_FILE_NAME
    existing = _read_lock(legacy_lock)
    existing_pid = _lock_pid(existing)
    if existing and existing_pid != os.getpid() and _process_alive(existing_pid):
        return existing
    return None


def _shutdown_existing(project_path: Path) -> int:
    """Stop a live-preview server for this project (idempotent)."""
    primary_lock = _lock_file(project_path)
    legacy_lock = project_path / LEGACY_LOCK_FILE_NAME
    candidates: list[tuple[Path, dict]] = []
    for lock_path in (primary_lock, legacy_lock):
        data = _read_lock(lock_path)
        if data is not None:
            candidates.append((lock_path, data))
    if not candidates:
        logger.info('no live preview server running — nothing to stop')
        return 0

    live_candidates: list[tuple[Path, dict, int]] = []
    cleared_stale = False
    for lock_path, data in candidates:
        pid = _lock_pid(data)
        if pid == os.getpid() or not _process_alive(pid):
            _clear_lock(lock_path)
            cleared_stale = True
        else:
            live_candidates.append((lock_path, data, pid))
    if not live_candidates:
        if cleared_stale:
            logger.info('live preview already stopped; cleared stale lock')
        return 0

    verified: Optional[tuple[Path, int, int]] = None
    last_error: Optional[Exception] = None
    for lock_path, data, pid in live_candidates:
        try:
            port = int(data.get('port', 0) or 0)
        except (TypeError, ValueError):
            port = 0
        try:
            _require_server_identity(project_path, port, pid)
            verified = (lock_path, port, pid)
            break
        except (OSError, ValueError) as exc:
            last_error = exc

    if verified is None:
        logger.error(
            'cannot verify live preview ownership for %s: %s. No service was reused or stopped; '
            'check this project\'s live_preview/lock.json (or legacy .live_preview.lock), '
            'remove it only after confirming it is stale or copied, then retry',
            project_path, last_error,
        )
        return 1

    lock_file, port, pid = verified
    if port:
        try:
            req = urllib.request.Request(
                _server_url(port, '/api/shutdown'),
                data=b'{"reason": "cli-shutdown"}',
                headers={'Content-Type': 'application/json'},
                method='POST',
            )
            _urlopen_local(req, timeout=3)
        except OSError:
            pass

    for _ in range(20):
        if not _process_alive(pid):
            break
        time.sleep(0.1)
    if _process_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    _clear_lock(lock_file)
    logger.info('live preview server stopped (pid=%s)', pid)
    return 0


def _require_server_identity(project_path: Path, port: int, pid: int) -> dict:
    """Require the live endpoint to agree with the project and lock pid."""
    _validate_port(port)
    with _urlopen_local(_server_url(port, '/api/health'), timeout=1) as response:
        data = json.load(response)
        if (
            response.status != 200
            or not isinstance(data, dict)
            or data.get('service') != 'live_preview'
            or data.get('project') != str(project_path)
            or data.get('pid') != pid
            or pid <= 0
        ):
            raise ValueError('health response does not match the project, service, or lock pid')
        return data


def _verify_running_server(project_path: Path, port: int, pid: int) -> Optional[dict]:
    """Refuse reuse or shutdown when ownership cannot be established."""
    try:
        return _require_server_identity(project_path, port, pid)
    except (OSError, ValueError) as exc:
        logger.error(
            'cannot verify live preview ownership for %s: %s. No service was reused or stopped; '
            'check this project\'s live_preview/lock.json (or legacy .live_preview.lock), '
            'remove it only after confirming it is stale or copied, then retry',
            project_path, exc,
        )
        return None


def _wait_for_ready(
    port: int,
    proc: subprocess.Popen,
    project_path: Path,
    timeout: int = STARTUP_TIMEOUT,
    *,
    require_live: bool = False,
) -> int:
    """Wait until this project's detached live-preview server responds.

    Returns the server pid recorded in the project lock, or 0 on timeout.
    ``proc.pid`` is not used for identity: on Windows a venv ``python.exe``
    may be a launcher whose child is the real interpreter.
    """
    deadline = time.time() + timeout
    health_url = _server_url(port, '/api/health')
    last_error = ''
    while time.time() < deadline:
        if proc.poll() is not None:
            logger.error('live preview exited during startup (code=%s)', proc.returncode)
            return 0
        try:
            lock = _read_lock(_lock_file(project_path))
            server_pid = _lock_pid(lock)
            health = _require_server_identity(project_path, port, server_pid)
            if require_live and health.get('live') is not True:
                last_error = 'server health did not report live=true'
            elif lock is not None and lock.get('port') == port:
                return server_pid
            else:
                last_error = 'health response belongs to another service or project'
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_error = str(exc)
        time.sleep(0.25)
    logger.error(
        'live preview did not become ready at %s within %ss%s',
        health_url,
        timeout,
        f' (last error: {last_error})' if last_error else '',
    )
    return 0


def _open_browser(url: str) -> bool:
    return open_preview_browser(url, logger=logger)


def _reuse_running_server(
    existing: dict,
    *,
    project_path: Path,
    open_browser: bool,
    requested_port: Optional[int] = None,
    require_live: bool = False,
) -> int:
    """Idempotent relaunch: point at the already-running preview instead of failing.

    A relaunch while the server is alive is the normal second-preview flow
    (the first server keeps serving after the browser tab is closed), so it
    must re-open the browser and exit 0 — not error out.
    """
    pid = existing.get('pid', '?')
    try:
        port = int(existing.get('port', 0) or 0)
    except (TypeError, ValueError):
        port = 0
    health = _verify_running_server(project_path, port, _lock_pid(existing))
    if not health:
        return 1
    if requested_port is not None and port != requested_port:
        logger.error(
            'live preview is already running for this project on port %s; '
            'explicit --port %s cannot reuse it. Run --shutdown, then start again',
            port,
            requested_port,
        )
        return 1
    if require_live and health.get('live') is not True:
        logger.error(
            'live preview is already running for this project in plain mode (live=false) '
            'on port %s; --live cannot reuse it because automatic slide polling is disabled. '
            'Run --shutdown, then start again with --live',
            port,
        )
        return 1
    url = _server_url(port)
    logger.info(
        'live preview already running for this project (pid=%s), reusing: %s',
        pid, url,
    )
    if not open_browser:
        logger.info('browser auto-open skipped (--no-browser); open %s manually', url)
    elif _open_browser(url):
        logger.info('browser launch requested for %s', url)
    else:
        logger.info('browser did not auto-open; open %s manually', url)
    return 0


def _open_browser_async(
    url: str,
    delay: float = 0.4,
    *,
    project_path: Optional[Path] = None,
    port: Optional[int] = None,
) -> None:
    """Open the browser once Flask answers /api/health (or after delay fallback)."""
    def _open() -> None:
        if project_path is not None and port is not None:
            deadline = time.time() + 3.0
            my_pid = os.getpid()
            while time.time() < deadline:
                try:
                    _require_server_identity(project_path, port, my_pid)
                    break
                except (OSError, ValueError):
                    time.sleep(0.1)
        else:
            time.sleep(delay)
        _open_browser(url)

    threading.Thread(target=_open, daemon=True).start()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='PPT Master SVG Editor',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('project_dir', help='Path to project directory (contains svg_output/)')
    parser.add_argument(
        '--port',
        type=int,
        default=None,
        help=f'Exact port to listen on (default: first free port from {DEFAULT_PORT})',
    )
    parser.add_argument('--no-browser', action='store_true', help='Do not auto-open browser')
    parser.add_argument(
        '--daemon',
        action='store_true',
        help='Start the server in the background and return after it is reachable',
    )
    parser.add_argument(
        '--live',
        action='store_true',
        help='Run as Executor live preview: allow empty svg_output/ and keep serving after annotation submit',
    )
    parser.add_argument(
        '--timeout',
        type=int,
        default=None,
        help='Idle timeout in seconds (default: 900; live mode default: 7200; 0 = disabled)',
    )
    parser.add_argument(
        '--shutdown',
        action='store_true',
        help='Stop a live-preview server left running for this project, then exit (idempotent).',
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format='[%(asctime)s] [%(levelname)s] svg_editor: %(message)s',
        datefmt='%H:%M:%S',
    )
    plain_request_log()

    if args.port is not None:
        try:
            args.port = _validate_port(args.port)
        except ValueError as exc:
            logger.error('%s', exc)
            return 2

    project_path = Path(args.project_dir).resolve()
    if args.shutdown:
        return _shutdown_existing(project_path)

    svg_output = project_path / 'svg_output'
    if not svg_output.exists():
        if args.live:
            svg_output.mkdir(parents=True, exist_ok=True)
        else:
            logger.error('%s does not exist', svg_output)
            return 1
    elif not svg_output.is_dir():
        logger.error('%s is not a directory', svg_output)
        return 1

    legacy_existing = _legacy_live_lock(project_path)
    if legacy_existing:
        return _reuse_running_server(
            legacy_existing,
            project_path=project_path,
            open_browser=not args.no_browser,
            requested_port=args.port,
            require_live=args.live,
        )

    runtime_dir = _runtime_dir(project_path)
    lock_file = _lock_file(project_path)

    if args.daemon:
        existing = _read_lock(lock_file)
        existing_pid = _lock_pid(existing)
        if existing:
            if existing_pid != os.getpid() and _process_alive(existing_pid):
                return _reuse_running_server(
                    existing,
                    project_path=project_path,
                    open_browser=not args.no_browser,
                    requested_port=args.port,
                    require_live=args.live,
                )
            _clear_lock(lock_file)

        try:
            runtime_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.error('cannot create live preview runtime directory: %s (%s)', runtime_dir, exc)
            return 1
        log_path = runtime_dir / 'server.log'
        try:
            port = args.port if args.port is not None else _find_free_port(DEFAULT_PORT)
        except RuntimeError as exc:
            logger.error('%s', exc)
            return 1
        idle_timeout = args.timeout
        if idle_timeout is None:
            idle_timeout = 7200 if args.live else 900
        cmd = [
            sys.executable,
            str(Path(__file__).resolve()),
            str(project_path),
            '--port',
            str(port),
            '--timeout',
            str(idle_timeout),
            '--no-browser',
        ]
        if args.live:
            cmd.append('--live')
        try:
            log = log_path.open('a', encoding='utf-8')
        except OSError as exc:
            logger.error('cannot write live preview log: %s (%s)', log_path, exc)
            return 1
        with log:
            try:
                proc = _popen_detached(
                    cmd,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    logger=logger,
                )
            except OSError as exc:
                logger.error('failed to start live preview process: %s', exc)
                return 1
        url = _server_url(port)
        server_pid = _wait_for_ready(port, proc, project_path, require_live=args.live)
        if not server_pid:
            if proc.poll() is None:
                proc.terminate()
            logger.error('live preview failed to become reachable: %s (log: %s)', url, log_path)
            return 1
        logger.info('started live preview in background: %s (pid=%s)', url, server_pid)
        logger.info('log: %s', log_path)
        if args.no_browser:
            logger.info('browser auto-open skipped (--no-browser); open %s manually', url)
        elif _open_browser(url):
            logger.info('browser launch requested for %s', url)
        else:
            logger.info('browser did not auto-open; open %s manually', url)
        return 0

    # Pick a free port: another project's preview/confirm server may already
    # hold the default, so bind the next free one instead of crashing — each
    # project then serves its own data on its own port (no cross-project mix-up).
    try:
        port = args.port if args.port is not None else _find_free_port(DEFAULT_PORT)
    except RuntimeError as exc:
        logger.error('%s', exc)
        return 1

    # Per-project mutual exclusion. The major driver of orphaned servers is
    # --live mode (which used to disable idle timeout entirely) combined with
    # silent restarts; reusing the running server on duplicate launches catches
    # the accumulation at its source. Stale locks (dead pid) are overwritten
    # by _claim_lock.
    try:
        runtime_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error('cannot create live preview runtime directory: %s (%s)', runtime_dir, exc)
        return 1
    existing = _claim_lock(lock_file, port)
    if existing:
        return _reuse_running_server(
            existing,
            project_path=project_path,
            open_browser=not args.no_browser,
            requested_port=args.port,
            require_live=args.live,
        )
    # atexit covers normal interpreter shutdown (Ctrl+C / SystemExit);
    # /api/shutdown and idle timeout call _release_lock directly before
    # os._exit since atexit handlers do not run on os._exit.
    atexit.register(_release_lock, lock_file)

    # SIGTERM would otherwise terminate without running atexit, leaving a
    # stale lock that future launches have to recover from. Translate it
    # into SystemExit so the atexit handler above runs. SIGINT (Ctrl+C) is
    # already handled by werkzeug's reloader-free shutdown path.
    def _on_sigterm(signum: int, _frame) -> None:
        logger.info('received signal %s, exiting', signum)
        sys.exit(0)
    try:
        signal.signal(signal.SIGTERM, _on_sigterm)
    except (ValueError, OSError):
        # ValueError: not in main thread; OSError: unsupported on platform.
        pass

    idle_timeout = args.timeout
    if idle_timeout is None:
        # Long but finite default for --live so a forgotten preview eventually
        # dies. Set --timeout 0 to keep the historical never-expire behavior.
        idle_timeout = 7200 if args.live else 900

    app = create_app(
        str(project_path),
        idle_timeout=idle_timeout,
        live=args.live,
        lock_file=lock_file,
    )

    url = _server_url(port)
    if args.no_browser:
        logger.info('browser auto-open skipped (--no-browser); open %s manually', url)
    else:
        _open_browser_async(url, project_path=project_path, port=port)

    mode = "live preview (auto-startup)" if args.live else "live preview"
    svg_count = len(list(svg_output.glob('*.svg')))
    logger.info('running at %s (%s)', url, mode)
    logger.info('project: %s', project_path)
    logger.info('svg_output: %s (%d slides)', svg_output, svg_count)
    logger.info('idle timeout: %ds (0 = disabled)', idle_timeout)
    app.run(host=PUBLIC_HOST, port=port, debug=False)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
