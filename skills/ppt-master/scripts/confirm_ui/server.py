#!/usr/bin/env python3
"""
PPT Master - Template and Strategist confirmation UI Server (Steps 3-4)

Lightweight Flask backend for template selection and interactive Strategist
confirmation in Guided Mode. Stage 1 combines template selection with the
communication contract; its submit writes ``template_selection.json`` and the
stage1-confirmed ``result.json`` in one request. After the agent applies the
choice, the server verifies ``template_install.json``. Stage 2 records explicit
constraints and production settings.

This is the default confirmation surface. The chat fallback is used only when
the user explicitly requests chat-only confirmation or the browser launch
fails; it preserves the same staged semantics.

See scripts/docs/confirm_ui.md for the round-trip data contract and schema.

Usage:
    python3 scripts/confirm_ui/server.py <project_dir>

Examples:
    python3 scripts/confirm_ui/server.py projects/my-project
    python3 scripts/confirm_ui/server.py projects/my-project --port 5051
    python3 scripts/confirm_ui/server.py projects/my-project --no-browser
    python3 scripts/confirm_ui/server.py projects/my-project --daemon
    python3 scripts/confirm_ui/server.py projects/my-project --wait-only --wait-stage stage1

Dependencies:
    flask>=3.0.0
"""

import argparse
import atexit
import hashlib
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from flask import Flask, jsonify, request, send_from_directory

# Local — sys.path injection for sibling module (code-style.md §3)
_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from language_tags import (  # noqa: E402
    LanguageTagError,
    language_base,
    normalize_language_tag,
)
from project_management.image_policy import image_sources as _image_sources, validate_ai_path  # noqa: E402
from project_management.project_specs import selector_preset_ids  # noqa: E402
from project_management.spec_blocks import (  # noqa: E402
    TEMPLATE_SPEC_NAME_RE as _TEMPLATE_SPEC_NAME_RE,
    page_count_bounds,
    template_spec_paths,
)
from project_utils import CANVAS_FORMAT_ALIASES, CANVAS_FORMATS, normalize_canvas_format  # noqa: E402
from register_template import is_safe_template_id  # noqa: E402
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

configure_utf8_stdio()

logger = logging.getLogger('confirm_ui')

# Per-project lock file. Lives at <project_path>/.confirm_ui.lock and matches
# the *.lock entry already in the repo .gitignore. Independent of the live
# preview lock so the two surfaces never collide.
LOCK_FILE_NAME = '.confirm_ui.lock'

# Round-trip/session files, all under <project_path>/confirm_ui/.
CONFIRM_DIR_NAME = 'confirm_ui'
RECOMMENDATION_STAGE_NAMES = {
    1: 'recommendations.stage1.json',
    2: 'recommendations.stage2.json',
}
RESULT_NAME = 'result.json'
SESSION_NAME = 'session.json'
TEMPLATE_OPTIONS_LABEL = 'recommendations.stage1.json template_options'
TEMPLATE_SELECTION_NAME = 'template_selection.json'
TEMPLATE_SCHEMA_VERSION = 1

_PALETTE_ROLES = (
    'background',
    'secondary_bg',
    'primary',
    'accent',
    'secondary_accent',
    'body_text',
)
_TYPOGRAPHY_SIZE_ROLES = ('title', 'subtitle', 'annotation')
_DESIGN_SPEC_DEPTH_VALUES = {'brief', 'complete'}
_STAGE2_PRODUCTION_KEYS = ('page_count', 'outline_mode', 'design_spec_depth', 'generation_mode', 'refine_spec')
_VISUAL_FIELDS = ('mode', 'visual_style', 'color', 'typography', 'icons', 'image_strategy')
_COMMON_FIELDS = ('page_count', 'image_usage', 'delivery_purpose')
_PRESET_FIELDS = ('mode', 'visual_style', 'image_strategy')
_BEHAVIOR_FIELDS = ('mode_behavior', 'visual_style_behavior')
_VISUAL_LOCK_KEYS = _VISUAL_FIELDS + _BEHAVIOR_FIELDS
_DIRECTION_METADATA = ('design_direction_mode', 'restricted_fields', 'unrestricted_fields')
_HEX_COLOR_RE = re.compile(r'#?(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})\Z')

# Static option universe served at /api/catalogs (canvas synced live from config).
_SKILL_DIR = Path(__file__).resolve().parents[2]
_TEMPLATES_DIR = _SKILL_DIR / 'templates'
_CATALOGS_PATH = Path(__file__).resolve().parent / 'static' / 'catalogs.json'
_ICON_LIBRARY_DIR = _TEMPLATES_DIR / 'icons'
_TEMPLATE_LIBRARY_CONFIG = {
    'brand': ('brands', 'brands_index.json'),
    'style': ('styles', 'styles_index.json'),
    'layout': ('layouts', 'layouts_index.json'),
    'deck': ('decks', 'decks_index.json'),
}
_TEMPLATE_KIND_LINE_RE = re.compile(
    r'''kind\s*:\s*(?:'([^']*)'|"([^"]*)"|([A-Za-z][A-Za-z0-9_-]*))'''
    r'''\s*(?:#.*)?\Z'''
)
_ICON_PREVIEW_SAMPLES = {
    'chunk-filled': ('home', 'chart-line', 'users', 'target'),
    'tabler-filled': ('home', 'chart-dots', 'user', 'bulb'),
    'tabler-outline': ('home', 'chart-line', 'users', 'bulb'),
    'phosphor-duotone': ('house', 'chart-line', 'users', 'target'),
}

# Keep the long-standing Confirm UI entry port. Live preview uses a separate
# base range so stale preview tabs cannot address a later Confirm UI process.
# Concurrent Confirm UI sessions advance while explicit ``--port`` remains exact.
DEFAULT_PORT = 5050
PUBLIC_HOST = '127.0.0.1'
STARTUP_TIMEOUT = 10

# Default --wait budget, kept just under the 600s Bash-tool ceiling so the
# parent (waiting) command returns before the calling harness kills it. The
# detached child server keeps running on its own --timeout idle budget, so a
# slow user can still confirm after the wait returns; the caller re-checks
# result.json before falling back to chat.
WAIT_TIMEOUT_DEFAULT = 590

def _read_json_object(path: Path, retries: int = 2, delay: float = 0.08) -> dict:
    """Read a JSON object, retrying briefly around non-atomic external writes."""
    last_error: Exception = ValueError('unknown JSON read error')
    for attempt in range(retries + 1):
        try:
            data = json.loads(path.read_text(encoding='utf-8-sig'))
            if isinstance(data, dict):
                return data
            raise ValueError(f'{path} top-level JSON value must be an object')
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(delay)
                continue
            raise last_error
    raise last_error


def _read_result_object(path: Path, retries: int = 2, delay: float = 0.08) -> dict:
    """Read result.json with the outline and depth defaults of earlier sessions."""
    data = _read_json_object(path, retries=retries, delay=delay)
    data.setdefault('outline_mode', 'planned')
    data.setdefault('design_spec_depth', 'complete')
    return data


def _write_json_atomic(path: Path, data: dict) -> None:
    """Write a JSON object with replace semantics so waiters never see a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    try:
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _json_sha256(data: object) -> str:
    """Return a stable SHA-256 over one JSON-compatible value."""
    canonical = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        separators=(',', ':'),
    )
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def _template_design_specs(workspace_root: Path) -> list[Path]:
    """Return every Design Spec one template workspace root exposes.

    A single-kind workspace keeps the exact ``templates/design_spec.md``. A
    multi-kind workspace keeps one ``templates/design_spec.<kind>.<id>.md`` per
    kind — the same shape the apply stage installs into a consuming project.
    Order is stable so candidate keys and the options digest do not depend on
    directory listing order.
    """
    templates_dir = workspace_root / 'templates'
    current = templates_dir / 'design_spec.md'
    multi = [path for path in template_spec_paths(templates_dir) if path != current]
    if current.is_file() and multi:
        raise ValueError(
            'template workspace mixes design_spec.md with kind-qualified specs '
            f'({", ".join(path.name for path in multi)}): {workspace_root}; '
            'rename the bare spec to design_spec.<kind>.<id>.md'
        )
    if current.is_file():
        return [current]
    if multi:
        return multi
    raise ValueError(
        'template workspace is missing templates/design_spec.md, '
        'or templates/design_spec.<kind>.<id>.md: '
        f'{workspace_root}'
    )


def _template_kind_from_spec(spec_path: Path) -> str:
    """Read one supported top-level ``kind`` from Design Spec frontmatter.

    Frontmatter stays the single truth. When the filename also carries a kind,
    both its kind and id must agree; a mismatch is a corrupt workspace rather
    than a precedence question.
    """
    name_match = _TEMPLATE_SPEC_NAME_RE.fullmatch(spec_path.name)
    if name_match is not None:
        try:
            from register_template import (
                SpecParseError,
                validate_qualified_spec_identity,
            )
            declared_kind, _filename_id, _frontmatter, _body = (
                validate_qualified_spec_identity(spec_path)
            )
        except ImportError as exc:
            raise ValueError(
                f'Qualified Design Spec validator could not be imported: {exc}'
            ) from exc
        except (OSError, SpecParseError) as exc:
            raise ValueError(str(exc)) from exc
        return declared_kind

    try:
        lines = spec_path.read_text(encoding='utf-8-sig').splitlines()
    except OSError as exc:
        raise ValueError(f'cannot read template Design Spec {spec_path}: {exc}') from exc
    if not lines or lines[0] != '---':
        raise ValueError(f'{spec_path} must start with YAML frontmatter')
    try:
        frontmatter_end = lines.index('---', 1)
    except ValueError as exc:
        raise ValueError(f'{spec_path} has unterminated YAML frontmatter') from exc

    declared_kind = None
    for line_number, line in enumerate(lines[1:frontmatter_end], start=2):
        if re.match(r'^\s*kind\s*:', line) is None:
            continue
        if line != line.lstrip():
            raise ValueError(
                f'{spec_path}:{line_number} kind must be a top-level frontmatter field'
            )
        match = _TEMPLATE_KIND_LINE_RE.fullmatch(line)
        if match is None:
            raise ValueError(
                f'{spec_path}:{line_number} has an invalid kind declaration'
            )
        if declared_kind is not None:
            raise ValueError(f'{spec_path} frontmatter declares kind more than once')
        declared_kind = next(value for value in match.groups() if value is not None)

    if declared_kind is None:
        raise ValueError(f'{spec_path} frontmatter must declare kind')
    if declared_kind not in _TEMPLATE_LIBRARY_CONFIG:
        supported = ', '.join(_TEMPLATE_LIBRARY_CONFIG)
        raise ValueError(
            f'{spec_path} frontmatter kind must be one of {supported}; '
            f'got {declared_kind!r}'
        )
    return declared_kind


def _read_template_options_input(
    confirm_dir: Path, recommendation: dict | None = None,
) -> tuple[dict, list[Path]]:
    """Read and validate the agent-authored Step-3 template input."""
    if recommendation is None:
        recommendation = _read_json_object(confirm_dir / RECOMMENDATION_STAGE_NAMES[1])
    data = recommendation.get('template_options')
    if not isinstance(data, dict):
        raise ValueError(f'{TEMPLATE_OPTIONS_LABEL} must be an object')
    if type(data.get('schema_version')) is not int or data['schema_version'] != TEMPLATE_SCHEMA_VERSION:
        raise ValueError(
            f'{TEMPLATE_OPTIONS_LABEL} schema_version must be {TEMPLATE_SCHEMA_VERSION}'
        )
    if data.get('phase') != 'template':
        raise ValueError(f'{TEMPLATE_OPTIONS_LABEL} phase must be template')
    if data.get('default_mode') not in {'free_design', 'templates'}:
        raise ValueError(
            f'{TEMPLATE_OPTIONS_LABEL} default_mode must be free_design or templates'
        )
    if 'lang' in data and (
        not isinstance(data['lang'], str) or not data['lang'].strip()
    ):
        raise ValueError(f'{TEMPLATE_OPTIONS_LABEL} lang must be a non-empty string')
    if 'explicit_workspace_roots' not in data:
        raise ValueError(
            f'{TEMPLATE_OPTIONS_LABEL} must include explicit_workspace_roots'
        )
    raw_roots = data['explicit_workspace_roots']
    if not isinstance(raw_roots, list):
        raise ValueError(
            f'{TEMPLATE_OPTIONS_LABEL} explicit_workspace_roots must be an array'
        )
    if raw_roots and data['default_mode'] != 'templates':
        raise ValueError(
            f'{TEMPLATE_OPTIONS_LABEL} default_mode must be templates when '
            'explicit_workspace_roots is non-empty'
        )

    roots = []
    seen = set()
    for index, raw_root in enumerate(raw_roots):
        if not isinstance(raw_root, str) or not raw_root.strip():
            raise ValueError(
                f'{TEMPLATE_OPTIONS_LABEL} explicit_workspace_roots[{index}] '
                'must be a non-empty string'
            )
        candidate = Path(raw_root)
        if not candidate.is_absolute():
            raise ValueError(
                f'{TEMPLATE_OPTIONS_LABEL} explicit_workspace_roots[{index}] '
                'must be an absolute path'
            )
        try:
            root = candidate.resolve()
        except (OSError, RuntimeError) as exc:
            raise ValueError(
                f'cannot resolve explicit workspace root {raw_root}: {exc}'
            ) from exc
        canonical = str(root)
        if canonical in seen:
            raise ValueError(
                f'{TEMPLATE_OPTIONS_LABEL} contains duplicate workspace root: {canonical}'
            )
        if not root.is_dir():
            raise ValueError(f'explicit workspace root is not a directory: {canonical}')
        _template_design_specs(root)
        seen.add(canonical)
        roots.append(root)
    return data, roots


def _build_template_library() -> tuple[dict, dict[str, dict], dict[str, dict], dict]:
    """Build indexed library groups without scanning template directories."""
    from register_template import get_library_paths

    library = {}
    candidates = {}
    registered_roots = {}
    index_contracts = {}
    for kind in _TEMPLATE_LIBRARY_CONFIG:
        indexes = {}
        for scope in ('builtin', 'local'):
            kind_dir, index_path = get_library_paths(kind, scope, templates_dir=_TEMPLATES_DIR)
            index_data = (
                {} if scope == 'local' and not index_path.exists()
                else _read_json_object(index_path)
            )
            indexes[scope] = (kind_dir.resolve(), index_path, index_data)
            if scope == 'builtin':
                index_contracts[kind] = index_data
            elif index_data:
                index_contracts[f'local:{kind}'] = index_data
        collisions = indexes['builtin'][2].keys() & indexes['local'][2].keys()
        group = []
        for scope, (kind_dir, index_path, index_data) in indexes.items():
            for template_id, metadata in index_data.items():
                if not is_safe_template_id(template_id):
                    raise ValueError(
                        f'{index_path} contains unsafe template id: {template_id!r}'
                    )
                if not isinstance(metadata, dict):
                    raise ValueError(
                        f'{index_path} entry {template_id!r} must be an object'
                    )
                workspace_root = (kind_dir / template_id).resolve()
                if workspace_root.parent != kind_dir:
                    raise ValueError(
                        f'{index_path} entry {template_id!r} does not resolve to a '
                        f'direct child of {kind_dir}'
                    )
                if not workspace_root.is_dir():
                    raise ValueError(
                        f'{index_path} entry {template_id!r} workspace does not exist: '
                        f'{workspace_root}'
                    )
                spec_path = workspace_root / 'templates' / 'design_spec.md'
                if not spec_path.is_file():
                    raise ValueError(
                        f'{index_path} entry {template_id!r} is missing {spec_path}'
                    )
                declared_kind = _template_kind_from_spec(spec_path)
                if declared_kind != kind:
                    raise ValueError(
                        f'{index_path} entry {template_id!r} declares kind '
                        f'{declared_kind!r}, expected {kind!r}'
                    )
                summary = metadata.get('summary', '')
                if not isinstance(summary, str):
                    raise ValueError(
                        f'{index_path} entry {template_id!r} summary must be a string'
                    )
                prefix = 'library' if scope == 'builtin' else 'library:local'
                key = f'{prefix}:{kind}:{template_id}'
                if key in candidates:
                    raise ValueError(f'duplicate template candidate key: {key}')
                label = template_id
                if template_id in collisions:
                    label = f'{template_id} ({"built-in" if scope == "builtin" else "local"})'
                candidate = {
                    'key': key,
                    'source': 'library',
                    'kind': kind,
                    'id': template_id,
                    'label': label,
                    'summary': summary,
                    'workspace_root': str(workspace_root),
                }
                canonical_root = candidate['workspace_root']
                if canonical_root in registered_roots:
                    raise ValueError(
                        f'duplicate registered workspace root: {canonical_root}'
                    )
                group.append(candidate)
                candidates[key] = candidate
                registered_roots[canonical_root] = candidate
        library[kind] = group
    return library, candidates, registered_roots, index_contracts


def _build_template_options(
    confirm_dir: Path, root_snapshots: list[dict] | None = None,
    *, recommendation: dict | None = None,
) -> tuple[dict, dict[str, dict]]:
    """Return the browser contract and its server-owned candidate whitelist."""
    if recommendation is None:
        recommendation = _read_json_object(confirm_dir / RECOMMENDATION_STAGE_NAMES[1])
    source, explicit_roots = _read_template_options_input(confirm_dir, recommendation)
    library, candidates, registered_roots, index_contracts = _build_template_library()
    explicit = []
    suggested_keys = []
    snapshots = {item['workspace_root']: item for item in root_snapshots or []}
    for root in explicit_roots:
        canonical_root = str(root)
        registered = registered_roots.get(canonical_root)
        if registered is not None:
            suggested_keys.append(registered['key'])
            continue
        digest = hashlib.sha256(canonical_root.encode('utf-8')).hexdigest()
        snapshot = snapshots.get(canonical_root)
        root_specs = [
            (root / spec['path'], spec['kind']) for spec in snapshot['specs']
        ] if snapshot is not None else [
            (spec, _template_kind_from_spec(spec))
            for spec in _template_design_specs(root)
        ]
        root_kinds = [kind for _spec, kind in root_specs]
        duplicate_kinds = sorted({
            kind for kind in root_kinds if root_kinds.count(kind) > 1
        })
        if duplicate_kinds:
            raise ValueError(
                'workspace root exposes the same kind more than once '
                f'({", ".join(duplicate_kinds)}): {canonical_root}'
            )
        for spec, kind in root_specs:
            key = f'explicit:{digest}:{kind}'
            if key in candidates:
                raise ValueError(f'duplicate template candidate key: {key}')
            candidate = {
                'key': key,
                'source': 'explicit',
                'kind': kind,
                'label': root.name or canonical_root,
                'workspace_root': canonical_root,
            }
            explicit.append(candidate)
            candidates[key] = candidate
            suggested_keys.append(key)

    # One supplied exact root is an unambiguous convenience default, including
    # a multi-kind root whose kinds compose rather than compete. Several roots
    # remain unselected candidates until the user chooses a combination.
    preselected_keys = suggested_keys if len(explicit_roots) == 1 else []

    response = {
        'schema_version': TEMPLATE_SCHEMA_VERSION,
        'phase': 'template',
        'default_mode': source['default_mode'],
        'library': library,
        'explicit': explicit,
        'preselected_keys': preselected_keys,
    }
    if 'lang' in source:
        response['lang'] = source['lang'].strip()
    response['options_sha256'] = _json_sha256({
        'schema_version': TEMPLATE_SCHEMA_VERSION,
        'phase': 'template',
        'default_mode': response['default_mode'],
        'lang': response.get('lang'),
        'explicit_workspace_roots': [str(root) for root in explicit_roots],
        'stage1_sha256': _json_sha256(recommendation),
        'library_indexes': index_contracts,
        'library': library,
        'explicit': explicit,
        'preselected_keys': preselected_keys,
    })
    return response, candidates


def _template_selection_from_candidate(candidate: dict) -> dict:
    """Project one trusted browser candidate into the persisted selection."""
    selection = {
        'source': candidate['source'],
        'kind': candidate['kind'],
    }
    if candidate['source'] == 'library':
        selection['id'] = candidate['id']
    selection['workspace_root'] = candidate['workspace_root']
    return selection


def _template_selection_sha256(
    mode: str,
    selections: list[dict],
    options_sha256: str,
    root_snapshots: list[dict],
) -> str:
    """Bind one resolved choice to the candidate/options contract it used."""
    return _json_sha256({
        'mode': mode,
        'selections': selections,
        'options_sha256': options_sha256,
        'root_snapshots': root_snapshots,
    })


def _validate_template_selection(data: dict) -> None:
    """Validate the server-owned template-selection receipt shape."""
    expected_fields = {
        'schema_version',
        'phase',
        'status',
        'mode',
        'selections',
        'options_sha256',
        'selection_sha256',
        'confirmed_at',
        'root_snapshots',
    }
    if set(data) != expected_fields:
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} has invalid fields')
    if type(data.get('schema_version')) is not int or data['schema_version'] != TEMPLATE_SCHEMA_VERSION:
        raise ValueError(
            f'{TEMPLATE_SELECTION_NAME} schema_version must be {TEMPLATE_SCHEMA_VERSION}'
        )
    if data.get('phase') != 'template':
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} phase must be template')
    if data.get('status') != 'confirmed':
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} status must be confirmed')
    mode = data.get('mode')
    if mode not in {'free_design', 'templates'}:
        raise ValueError(
            f'{TEMPLATE_SELECTION_NAME} mode must be free_design or templates'
        )
    selections = data.get('selections')
    if not isinstance(selections, list):
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} selections must be an array')
    if mode == 'free_design' and selections:
        raise ValueError('free_design cannot carry template selections')
    if mode == 'templates' and not selections:
        raise ValueError('templates mode requires at least one selection')

    options_sha256 = data.get('options_sha256')
    selection_sha256 = data.get('selection_sha256')
    if not isinstance(options_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', options_sha256):
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} options_sha256 is invalid')
    if not isinstance(selection_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', selection_sha256):
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} selection_sha256 is invalid')

    seen_root_kinds = set()
    seen_kinds: set[str] = set()
    for index, selection in enumerate(selections):
        if not isinstance(selection, dict):
            raise ValueError(
                f'{TEMPLATE_SELECTION_NAME} selections[{index}] must be an object'
            )
        source = selection.get('source')
        if source not in {'library', 'explicit'}:
            raise ValueError(
                f'{TEMPLATE_SELECTION_NAME} selections[{index}] has invalid source'
            )
        kind = selection.get('kind')
        if kind not in _TEMPLATE_LIBRARY_CONFIG:
            raise ValueError(
                f'{TEMPLATE_SELECTION_NAME} selections[{index}] has invalid kind'
            )
        expected_keys = {'source', 'kind', 'workspace_root'}
        if source == 'library':
            expected_keys.add('id')
            if not is_safe_template_id(selection.get('id')):
                raise ValueError(
                    f'{TEMPLATE_SELECTION_NAME} selections[{index}] has invalid id'
                )
        if kind in seen_kinds:
            raise ValueError(
                'template selection allows at most one workspace for kind '
                f'{kind!r}'
            )
        seen_kinds.add(kind)
        if set(selection) != expected_keys:
            raise ValueError(
                f'{TEMPLATE_SELECTION_NAME} selections[{index}] has invalid fields'
            )
        workspace_root = selection.get('workspace_root')
        if not isinstance(workspace_root, str) or not workspace_root:
            raise ValueError(
                f'{TEMPLATE_SELECTION_NAME} selections[{index}] '
                'workspace_root must be a non-empty string'
            )
        root = Path(workspace_root)
        if not root.is_absolute() or str(root.resolve()) != workspace_root:
            raise ValueError(
                f'{TEMPLATE_SELECTION_NAME} selections[{index}] '
                'workspace_root must be a canonical absolute path'
            )
        if (workspace_root, kind) in seen_root_kinds:
            raise ValueError(
                f'{TEMPLATE_SELECTION_NAME} contains duplicate workspace root '
                f'for kind {kind!r}: {workspace_root}'
            )
        seen_root_kinds.add((workspace_root, kind))
    snapshots = data.get('root_snapshots')
    if not isinstance(snapshots, list):
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} requires root_snapshots; confirm Stage 1 again')
    snapshot_selections = []
    try:
        for root in snapshots:
            if sorted(spec['kind'] for spec in root['specs']) != root['kinds']:
                raise ValueError('snapshot kinds do not match specs')
            if not isinstance(root['files'], dict) or any(spec['path'] not in root['files'] for spec in root['specs']):
                raise ValueError('snapshot is missing spec fingerprints')
            for spec in root['specs']:
                item = {'source': root['source'], 'kind': spec['kind'], 'workspace_root': root['workspace_root']}
                if root['source'] == 'library':
                    item['id'] = spec['id']
                snapshot_selections.append(item)
    except (KeyError, TypeError) as exc:
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} has invalid root_snapshots') from exc
    if sorted(map(_json_sha256, snapshot_selections)) != sorted(map(_json_sha256, selections)):
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} root_snapshots do not match selections')
    if not isinstance(data.get('confirmed_at'), str) or not data['confirmed_at']:
        raise ValueError(
            f'{TEMPLATE_SELECTION_NAME} confirmed_at must be a non-empty string'
        )
    expected_selection_sha256 = _template_selection_sha256(
        mode,
        selections,
        options_sha256,
        snapshots,
    )
    if selection_sha256 != expected_selection_sha256:
        raise ValueError(f'{TEMPLATE_SELECTION_NAME} selection_sha256 does not match')


def _validate_explicit_root_closure(
    selections: list[dict],
    candidates: dict[str, dict],
) -> None:
    """Require every selected explicit root to contribute all exposed kinds."""
    exposed: dict[str, set[str]] = {}
    for candidate in candidates.values():
        if candidate['source'] == 'explicit':
            exposed.setdefault(candidate['workspace_root'], set()).add(
                candidate['kind']
            )
    chosen: dict[str, set[str]] = {}
    for selection in selections:
        if selection['source'] == 'explicit':
            chosen.setdefault(selection['workspace_root'], set()).add(
                selection['kind']
            )
    for root, kinds in chosen.items():
        missing = sorted(exposed.get(root, set()) - kinds)
        if missing:
            raise ValueError(
                f'{TEMPLATE_SELECTION_NAME} selects workspace root {root} '
                f'without every kind it exposes; missing: {", ".join(missing)}'
            )


def _read_template_selection(selection_file: Path) -> dict:
    """Check the frozen choice, source bytes, and still-current options/indexes."""
    from apply_template import validate_template_snapshot_sources

    data = _read_json_object(selection_file)
    _validate_template_selection(data)
    validate_template_snapshot_sources(
        selection_file.parent.parent, data['root_snapshots'], data['selection_sha256'],
    )
    options, candidates = _build_template_options(selection_file.parent, data['root_snapshots'])
    if data['options_sha256'] != options['options_sha256']:
        raise ValueError(
            f'{TEMPLATE_SELECTION_NAME} options_sha256 no longer matches current options'
        )
    available_selections = {
        _json_sha256(_template_selection_from_candidate(candidate))
        for candidate in candidates.values()
    }
    for selection in data['selections']:
        if _json_sha256(selection) not in available_selections:
            raise ValueError(
                f'{TEMPLATE_SELECTION_NAME} references an unavailable candidate'
            )

    _validate_explicit_root_closure(data['selections'], candidates)
    return data


def _read_template_installation(project_path: Path) -> dict:
    """Verify the current selection and the installer's actual output."""
    from apply_template import read_template_install

    selection = _read_template_selection(
        project_path / CONFIRM_DIR_NAME / TEMPLATE_SELECTION_NAME,
    )
    if selection['mode'] == 'templates':
        read_template_install(project_path, selection['root_snapshots'], selection['selection_sha256'])
    return selection


def _stage1_ready_error(confirm_dir: Path) -> Optional[str]:
    """Return why the combined template/Stage-1 page cannot be exposed."""
    try:
        data = _read_json_object(confirm_dir / RECOMMENDATION_STAGE_NAMES[1])
        if _recommendation_stage(data) != 1:
            return 'recommendations.stage1.json must declare stage1'
        _canvas_recommendations(data)
        _build_template_options(confirm_dir)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return f'invalid Stage 1 recommendations: {exc}'
    return None


def _stage2_ready_error(
    project_path: Path,
    confirm_dir: Path,
    recommendations_file: Optional[Path] = None,
) -> Optional[str]:
    """Bind Stage 2 to the confirmed choice and verified installation."""
    try:
        selection = _read_template_installation(project_path)
        result_file = confirm_dir / RESULT_NAME
        if _fresh_template_restart(confirm_dir) or _result_stage(result_file) != 'stage1':
            return f'{RESULT_NAME} does not contain the current stage1-confirmed result'
        result = _read_result_object(result_file)
        if result.get('selection_sha256') != selection['selection_sha256']:
            return f'{RESULT_NAME} selection_sha256 does not match the current selection'
        if recommendations_file is not None:
            recommendations = _read_json_object(recommendations_file)
            if recommendations.get('selection_sha256') != selection['selection_sha256']:
                return f'{recommendations_file.name} selection_sha256 must match template_selection.json'
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return f'template selection or installation is not ready: {exc}'
    return None


def _resolve_template_confirmation(
    payload: dict,
    candidates: dict[str, dict],
    options_sha256: str,
    project_path: Path,
) -> dict:
    """Resolve browser keys against the current server-owned candidate set."""
    required_fields = {'mode', 'selection_keys'}
    if set(payload) != required_fields:
        raise ValueError('template confirmation accepts only mode and selection_keys')
    mode = payload.get('mode')
    if mode not in {'free_design', 'templates'}:
        raise ValueError('mode must be free_design or templates')
    selection_keys = payload.get('selection_keys')
    if not isinstance(selection_keys, list):
        raise ValueError('selection_keys must be an array')
    if any(not isinstance(key, str) or not key for key in selection_keys):
        raise ValueError('selection_keys must contain non-empty strings')
    if len(selection_keys) != len(set(selection_keys)):
        raise ValueError('selection_keys must not contain duplicates')
    if mode == 'free_design' and selection_keys:
        raise ValueError('free_design cannot carry selection_keys')
    if mode == 'templates' and not selection_keys:
        raise ValueError('templates mode requires at least one selection key')

    unknown_keys = [key for key in selection_keys if key not in candidates]
    if unknown_keys:
        raise ValueError(
            'selection_keys contains unavailable candidate keys: '
            + ', '.join(unknown_keys)
        )
    selections = sorted([
        _template_selection_from_candidate(candidates[key])
        for key in selection_keys
    ], key=lambda item: (
        item['source'],
        item.get('kind', ''),
        item.get('id', ''),
        item['workspace_root'],
    ))
    from apply_template import snapshot_template_roots

    _validate_explicit_root_closure(selections, candidates)
    root_snapshots = snapshot_template_roots(
        project_path, sorted({item['workspace_root'] for item in selections}),
    )
    selection_sha256 = _template_selection_sha256(
        mode,
        selections,
        options_sha256,
        root_snapshots,
    )
    receipt = {
        'schema_version': TEMPLATE_SCHEMA_VERSION,
        'phase': 'template',
        'status': 'confirmed',
        'mode': mode,
        'selections': selections,
        'options_sha256': options_sha256,
        'selection_sha256': selection_sha256,
        'confirmed_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'root_snapshots': root_snapshots,
    }
    _validate_template_selection(receipt)
    return receipt


def _confirmation_launch_error(confirm_dir: Path) -> Optional[str]:
    """Allow a new recommendation revision or resume its existing selection."""
    error = _stage1_ready_error(confirm_dir)
    if error:
        return error
    result_file = confirm_dir / RESULT_NAME
    if _fresh_template_restart(confirm_dir) or not result_file.exists():
        return None
    if _result_stage(result_file) == 'final':
        return 'the previous run is complete; revise recommendations.stage1.json (revision for a new round)'
    try:
        _read_template_selection(confirm_dir / TEMPLATE_SELECTION_NAME)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return f'invalid template selection: {exc}'
    return None


def _server_url(port: int, path: str = '') -> str:
    """Return the loopback URL shown to users and used by readiness probes."""
    suffix = path if path.startswith('/') or not path else f'/{path}'
    return f'http://{PUBLIC_HOST}:{port}{suffix}'


def _wait_for_server_ready(
    port: int,
    proc: subprocess.Popen,
    project_path: Path,
    timeout: int = STARTUP_TIMEOUT,
) -> int:
    """Wait until this project's detached confirm server is accepting requests.

    Returns the server pid recorded in the project lock, or 0 on timeout.
    ``proc.pid`` is not used for identity: on Windows a venv ``python.exe``
    may be a launcher whose child is the real interpreter.
    """
    deadline = time.time() + timeout
    last_error = ''
    health_url = _server_url(port, '/api/health')
    while time.time() < deadline:
        returncode = proc.poll()
        if returncode is not None:
            logger.error('confirm UI exited during startup (code=%s)', returncode)
            return 0
        try:
            with _urlopen_local(health_url, timeout=1) as resp:
                data = json.load(resp)
                lock = _read_lock(project_path / LOCK_FILE_NAME)
                server_pid = _lock_pid(lock)
                if (
                    resp.status == 200
                    and isinstance(data, dict)
                    and data.get('service') == 'confirm_ui'
                    and data.get('project') == str(project_path)
                    and lock is not None
                    and lock.get('port') == port
                    and data.get('pid') == server_pid
                ):
                    return server_pid
                last_error = 'health response belongs to another service or project'
        except (OSError, ValueError, urllib.error.URLError) as exc:
            last_error = str(exc)
        time.sleep(0.2)
    logger.error(
        'confirm UI did not become ready at %s within %ss%s',
        health_url,
        timeout,
        f' (last error: {last_error})' if last_error else '',
    )
    return 0


def _launch_background_server(
    project_path: Path,
    *,
    preferred_port: int,
    exact_port: bool,
    idle_timeout: int,
    open_browser: bool,
) -> tuple[subprocess.Popen, int, Path]:
    """Start the confirm server child and wait until it is reachable."""
    confirm_dir = project_path / CONFIRM_DIR_NAME
    confirm_dir.mkdir(parents=True, exist_ok=True)
    log_path = confirm_dir / 'server.log'
    port = preferred_port if exact_port else _find_free_port(preferred_port)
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
    with log_path.open('a', encoding='utf-8') as log:
        proc = _popen_detached(
            cmd,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            logger=logger,
        )
    logger.info('log: %s', log_path)
    server_pid = _wait_for_server_ready(port, proc, project_path)
    if not server_pid:
        if proc.poll() is None:
            proc.terminate()
        raise RuntimeError(f'confirm UI failed to become reachable: {_server_url(port)}')
    _sync_session_state(confirm_dir, server_port=port, event='server-ready')
    url = _server_url(port)
    logger.info('started confirm UI in background: %s (pid=%s)', url, server_pid)
    if open_browser:
        open_preview_browser(url, logger=logger)
    return proc, port, log_path


def _live_lock(lock_file: Path) -> Optional[dict]:
    """Return a live lock; stale entries are overwritten by the recovered child."""
    existing = _read_lock(lock_file)
    if not existing:
        return None
    if _process_alive(_lock_pid(existing)):
        return existing
    return None


def _preferred_recovery_port(lock_file: Path, fallback: int) -> int:
    """Prefer a stale lock's port so an already-open browser can reconnect."""
    existing = _read_lock(lock_file)
    try:
        port = int((existing or {}).get('port', 0) or 0)
        return _validate_port(port) if port else fallback
    except (TypeError, ValueError):
        return fallback


def _open_browser_async(url: str, delay: float = 0.4) -> None:
    """Open the browser after Flask has had a moment to bind its socket."""
    def _open() -> None:
        time.sleep(delay)
        open_preview_browser(url, logger=logger)

    threading.Thread(target=_open, daemon=True).start()


def _wait_for_result(
    result_file: Path,
    proc: subprocess.Popen,
    timeout: int,
    expected_stage: str,
) -> int:
    """Wait until this launch writes a fresh result file or the server exits."""
    logger.info('waiting for browser confirmation...')
    deadline = None if timeout <= 0 else time.time() + timeout
    while True:
        status = _wait_result_status(result_file, expected_stage)
        if status is not None:
            return status

        returncode = proc.poll()
        if returncode is not None:
            logger.error('confirm UI exited before a fresh result was written')
            return returncode or 1

        if deadline is not None and time.time() >= deadline:
            logger.error(
                'timed out waiting for browser confirmation — the page is still '
                'open; re-check %s before falling back to chat', result_file,
            )
            return 124

        time.sleep(0.5)


def _result_stage(result_file: Path) -> Optional[str]:
    """Return the current result stage (Stage 1 or final), or None."""
    if not result_file.is_file():
        return None
    try:
        data = _read_result_object(result_file)
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    stage = _stage_key(data.get('stage'))
    status = data.get('status')
    if stage == 'stage1' and status == 'stage1-confirmed':
        return stage
    if stage == 'final' and status == 'confirmed':
        return stage
    return None


def _stage_key(value: object) -> Optional[str]:
    """Normalize the two current recommendation/result stage names."""
    if value is None:
        return None
    raw = str(value).strip().lower()
    if raw == 'stage1':
        return 'stage1'
    if raw == 'stage2':
        return 'stage2'
    if raw == 'final':
        return 'final'
    return None


def _recommendation_stage(data: dict) -> int:
    """Return a recommendation payload's declared stage."""
    stage = _stage_key(data.get('stage'))
    if stage == 'stage1':
        return 1
    if stage == 'stage2':
        return 2
    return 0


def _stage_name(number: Optional[int]) -> Optional[str]:
    """Return the canonical stage key for a stage number."""
    if number == 1:
        return 'stage1'
    if number == 2:
        return 'stage2'
    return None


def _result_stage_number(stage: Optional[str]) -> int:
    """Return result progression: stage1=1, final=2."""
    if stage == 'stage1':
        return 1
    if stage == 'final':
        return 2
    return 0


def _expected_recommendation_stage(result_stage: Optional[str]) -> int:
    """Return the recommendation stage that follows the current result."""
    if result_stage in {'stage1', 'final'}:
        return 2
    return 1


def _stage_recommendations_path(confirm_dir: Path, stage_number: int) -> Path:
    """Return the stage-specific recommendation path for one handoff."""
    return confirm_dir / RECOMMENDATION_STAGE_NAMES[stage_number]


def _stage1_sha256(confirm_dir: Path) -> str:
    """Hash the complete authored recommendation, independent of timestamps."""
    return _json_sha256(_read_json_object(confirm_dir / RECOMMENDATION_STAGE_NAMES[1]))


def _fresh_template_restart(confirm_dir: Path) -> bool:
    """A changed Stage-1 recommendation invalidates every prior receipt."""
    if not (confirm_dir / RESULT_NAME).is_file():
        return True
    try:
        result = _read_result_object(confirm_dir / RESULT_NAME)
        return result.get('stage1_sha256') != _stage1_sha256(confirm_dir)
    except (OSError, json.JSONDecodeError, ValueError):
        return True


def _active_recommendations_path(confirm_dir: Path) -> Path:
    """Resolve the recommendation file for the current two-stage session."""
    if _fresh_template_restart(confirm_dir):
        return _stage_recommendations_path(confirm_dir, 1)
    result_stage = _result_stage(confirm_dir / RESULT_NAME)
    expected_stage = _expected_recommendation_stage(result_stage)
    return _stage_recommendations_path(confirm_dir, expected_stage)


def _read_active_recommendations(
    confirm_dir: Path,
    *,
    retries: int = 2,
) -> tuple[Path, dict]:
    """Read and validate the recommendation payload active for this stage."""
    rec_file = _active_recommendations_path(confirm_dir)
    data = _read_json_object(rec_file, retries=retries)
    for stage_number, filename in RECOMMENDATION_STAGE_NAMES.items():
        if rec_file.name != filename:
            continue
        actual_stage = _recommendation_stage(data)
        if actual_stage != stage_number:
            raise ValueError(
                f'{filename} must declare stage={_stage_name(stage_number)}, '
                f'found {_stage_name(actual_stage) or "absent"}'
            )
        # Template and Stage 1 digests cover the authored spelling. Normalize
        # Stage 1 for display and lock restoration only after computing them.
        normalized = _canvas_recommendations(data)
        if stage_number == 2:
            data = normalized
            selection = _read_template_selection(confirm_dir / TEMPLATE_SELECTION_NAME)
            if data.get('selection_sha256') != selection['selection_sha256']:
                raise ValueError(f'{filename} selection_sha256 must match template_selection.json')
            if 'suggestions' in data:
                data['suggestions'] = _normalized_suggestions(data['suggestions'])
            _stage2_defaults(data)
            production_error = _stage2_production_recommendations_error(data)
            if production_error:
                raise ValueError(production_error)
        else:
            _text_recommendation(data, 'reference_doc')
        break
    return rec_file, data


def _template_confirmation_required(project_path: Path) -> bool:
    """Return whether the confirmed project state has an active template."""
    confirm_dir = project_path / CONFIRM_DIR_NAME
    return _read_template_installation(project_path)['mode'] == 'templates'


def _template_stage2_error(
    recommendations: dict,
    *,
    template_required: bool,
) -> Optional[str]:
    """Require the natural-language template plan in template Stage 2."""
    plan = recommendations.get('template_application')
    if template_required and not (isinstance(plan, dict) and isinstance(plan.get('value'), str)):
        return (
            'template Stage 2 recommendations must include '
            'template_application.value'
        )
    return None


def _localized_text_present(candidate: dict, field: str) -> bool:
    """Return whether a candidate carries non-empty localized prose."""
    return any(
        isinstance(candidate.get(key), str) and bool(candidate[key].strip())
        for key in (field, f'{field}_zh', f'{field}_zh_tw', f'{field}_en', f'{field}_ja')
    )


def _text_recommendation(data: dict, key: str) -> str:
    field = data.get(key, {'value': ''})
    if not isinstance(field, dict) or not isinstance(field.get('value'), str):
        raise ValueError(f'{key}.value must be a string')
    return field['value'].strip()


def _canvas_value(value: object) -> str:
    """Validate new choices without imposing today's grammar on stored receipts."""
    if not isinstance(value, str):
        raise ValueError('canvas must be a string')
    key = normalize_canvas_format(value)
    if not key or key in CANVAS_FORMATS:
        return key
    match = re.fullmatch(r'([0-9]{2,4})[ \t]*[x×][ \t]*([0-9]{2,4})', key)
    if match:
        width, height = map(int, match.groups())
        if 96 <= width <= 5376 and 96 <= height <= 5376:
            return f'{width}x{height}'
    raise ValueError('canvas must be empty, a registered format or alias, or integer WxH (96–5376 px per side)')


def _canvas_recommendations(data: dict) -> dict:
    """Validate and normalize canvas choices without changing the authored input."""
    data = dict(data)
    recommend = data.get('recommend')
    if isinstance(recommend, dict) and 'canvas' in recommend:
        data['recommend'] = {**recommend, 'canvas': _canvas_value(recommend['canvas'])}
    if 'canvas' in data:
        field = data['canvas']
        if isinstance(field, dict):
            data['canvas'] = {**field, 'value': _canvas_value(field.get('value'))}
        else:
            data['canvas'] = _canvas_value(field)
    return data


def _recommended(data: dict, key: str, default: object) -> object:
    field = data.get(key, default)
    if _recommendation_locked(field) and 'value' not in field:
        raise ValueError(f'locked {key}.value is required')
    recommend = data.get('recommend')
    if not _recommendation_locked(field) and isinstance(recommend, dict) and key in recommend:
        return recommend[key]
    return field.get('value', default) if isinstance(field, dict) else field


def _normalize_constraints(values: dict, recommendations: Optional[dict] = None) -> None:
    """Canonicalize the same common choices on recommendation and submission."""
    if recommendations is not None:
        for key in (*_COMMON_FIELDS, 'custom_requirements'):
            if key not in values:
                default = 'unrestricted' if key in _COMMON_FIELDS else ''
                values[key] = _recommended(recommendations, key, default)
        for key in ('image_usage', 'delivery_purpose'):
            if values[key] == '':
                values[key] = 'unrestricted'
        if values.get('image_ai_path') in ('', 'unrestricted'):
            values['image_ai_path'] = 'auto'
    values['image_usage'] = _image_sources(values.get('image_usage', ['unrestricted']))
    if values.setdefault('delivery_purpose', 'unrestricted') not in (
        'unrestricted', 'presentation', 'balanced', 'text',
    ):
        raise ValueError('delivery_purpose must be unrestricted, presentation, balanced or text')
    for key in ('page_count', 'custom_requirements'):
        value = values.get(key, '')
        if not isinstance(value, str):
            raise ValueError(f'{key} must be a string')
        values[key] = value.strip()
    if values['custom_requirements'] == 'unrestricted':
        values['custom_requirements'] = ''
    values['page_count'] = values['page_count'] or 'unrestricted'
    try:
        page_count_bounds(values['page_count'])
    except ValueError as exc:
        raise ValueError(f'page_count: {exc}') from exc
    if recommendations is not None and 'image_ai_path' not in values:
        path = _recommended(recommendations, 'image_ai_path', None)
        if path not in (None, 'none') and (
            values['image_usage'] == ['unrestricted'] or 'ai' in values['image_usage']
        ):
            values['image_ai_path'] = path
    if 'image_ai_path' in values:
        validate_ai_path(values['image_ai_path'], values['image_usage'])
    if values['image_usage'] == ['unrestricted']:
        values.setdefault('image_ai_path', 'auto')
    elif 'ai' not in values['image_usage']:
        values.pop('image_ai_path', None)


def _has_legacy_candidates(data: dict) -> bool:
    return any(_candidate_list(data.get(key)) for key in ('design_directions', 'color', 'typography'))


def _stage2_defaults(data: dict) -> None:
    """Resolve omitted controls in memory, keeping the authored files and digests intact."""
    recommend = data.setdefault('recommend', {})
    if not isinstance(recommend, dict):
        raise ValueError('recommend must be an object')
    for key in _PRESET_FIELDS + _BEHAVIOR_FIELDS:
        field = data.get(key)
        if isinstance(field, dict) and 'value' in field:
            field['value'] = _normalized_choice(key, field['value'])
        elif isinstance(field, str):
            data[key] = field.strip()
        if key in recommend:
            recommend[key] = _normalized_choice(key, recommend[key])
    legacy_mode = recommend.get('generation_mode')
    if legacy_mode is None and 'generation_mode' in data:
        legacy_mode = _recommended(data, 'generation_mode', None)
        if legacy_mode is not None:
            recommend['generation_mode'] = legacy_mode
    refine = data.setdefault('refine_spec', {'value': recommend.get('refine_spec', False)})
    forced = legacy_mode == 'split' or (isinstance(refine, dict) and refine.get('value') is True)
    # Old grids without either outline control used complete slide briefs.
    legacy = _has_legacy_candidates(data) and 'outline_mode' not in data
    depth = data.setdefault('design_spec_depth', {'value': 'complete' if forced or legacy else 'brief'})
    planned = forced or (isinstance(depth, dict) and depth.get('value') == 'complete')
    outline = data.get('outline_mode', 'planned' if planned else 'unrestricted')
    if isinstance(outline, str):
        data['outline_mode'] = {'value': outline}
    if isinstance(data.get('template_application'), str):
        data['template_application'] = {'value': data['template_application']}
    if isinstance(data.get('page_count'), str):
        data['page_count'] = {'value': data['page_count']}
    if isinstance(data.get('image_notes'), str):
        data['image_notes'] = {'value': data['image_notes']}
    _text_recommendation(data, 'image_notes')

    values = {key: _recommended(data, key, 'unrestricted') for key in _COMMON_FIELDS}
    values['custom_requirements'] = _text_recommendation(data, 'custom_requirements')
    if 'image_ai_path' in recommend or 'image_ai_path' in data:
        values['image_ai_path'] = _recommended(data, 'image_ai_path', None)
    _normalize_constraints(values)
    if 'ai' in values['image_usage']:
        values.setdefault('image_ai_path', 'auto')
    for key in ('image_usage', 'delivery_purpose', 'image_ai_path'):
        if key in values:
            recommend[key] = values[key]
    for key in ('page_count', 'custom_requirements'):
        field = data.setdefault(key, {})
        if not isinstance(field, dict):
            raise ValueError(f'{key}.value must be a string')
        field['value'] = values[key]


def _recommendation_locked(field: object) -> bool:
    """Return whether the profile explicitly locks this field."""
    return isinstance(field, dict) and field.get('locked') is True


def _outline_error(mode: object, depth: str, requires_complete: bool) -> Optional[str]:
    """Check the two independent choices without silently weakening a lock."""
    if mode not in ('unrestricted', 'planned'):
        return 'outline_mode must be "unrestricted" or "planned"'
    if mode == 'unrestricted':
        if requires_complete:
            return 'outline_mode must be "planned" when Spec Refinement is enabled (or legacy split mode is set)'
        if depth != 'brief':
            return 'outline_mode "unrestricted" requires design_spec_depth "brief"'
    return None


def _stage2_production_recommendations_error(
    recommendations: dict,
) -> Optional[str]:
    """Require every production control in current Stage 2 recommendations."""
    recommend = recommendations.get('recommend')
    if not isinstance(recommend, dict):
        recommend = {}
    generation_mode = recommend.get('generation_mode')
    if generation_mode is not None and generation_mode not in ('continuous', 'split'):
        return 'recommend.generation_mode must be "continuous" or "split"'
    generation_lock = recommendations.get('generation_mode')
    if _recommendation_locked(generation_lock) and generation_lock.get('value') != generation_mode:
        return 'recommend.generation_mode must match the locked generation_mode.value'
    refine_spec = recommendations.get('refine_spec')
    if (
        not isinstance(refine_spec, dict)
        or not isinstance(refine_spec.get('value'), bool)
    ):
        return 'Stage 2 recommendations must include refine_spec.value as a boolean'
    page_count = recommendations.get('page_count')
    if _recommendation_locked(page_count) and (
        not isinstance(page_count.get('value'), str) or not page_count['value'].strip()
    ):
        return 'Stage 2 recommendations must include non-empty page_count.value text when locked'
    design_spec_depth = recommendations.get('design_spec_depth')
    design_spec_depth_value = (
        design_spec_depth.get('value')
        if isinstance(design_spec_depth, dict)
        else None
    )
    if (
        not isinstance(design_spec_depth_value, str)
        or design_spec_depth_value not in _DESIGN_SPEC_DEPTH_VALUES
    ):
        return (
            'Stage 2 recommendations must include design_spec_depth.value as '
            '"brief" or "complete"'
        )
    requires_complete = generation_mode == 'split' or refine_spec['value']
    if design_spec_depth_value == 'brief' and requires_complete:
        return (
            'Stage 2 recommendations must set design_spec_depth.value to '
            '"complete" and outline_mode.value to "planned" when refine_spec.value is true '
            '(or legacy recommend.generation_mode is "split")'
        )
    outline = recommendations.get('outline_mode', 'planned')
    if isinstance(outline, dict):
        if not isinstance(outline.get('locked', False), bool):
            return 'outline_mode.locked must be a boolean'
        outline = outline.get('value')
    error = _outline_error(outline, design_spec_depth_value, requires_complete)
    if error:
        return error
    try:
        sources = _image_sources(_recommended(recommendations, 'image_usage', ['unrestricted']))
        path = _recommended(recommendations, 'image_ai_path', None)
        if 'ai' in sources or path is not None:
            validate_ai_path(path, sources)
    except ValueError as exc:
        return str(exc)
    return None


def _stage2_production_result_error(
    result: dict,
    recommendations: Optional[dict] = None,
) -> Optional[str]:
    """Require every user-confirmed production control in the final payload."""
    for key in _STAGE2_PRODUCTION_KEYS:
        field = (recommendations or {}).get(key)
        if _recommendation_locked(field) and result.get(key) != field.get('value'):
            return f'final Stage 2 payload must preserve the locked {key} value'
    generation_mode = result.get('generation_mode')
    if generation_mode is not None and generation_mode not in ('continuous', 'split'):
        return 'final generation_mode must be "continuous" or "split"'
    if not isinstance(result.get('refine_spec'), bool):
        return 'final Stage 2 payload must include refine_spec as a boolean'
    design_spec_depth = result.get('design_spec_depth')
    if (
        not isinstance(design_spec_depth, str)
        or design_spec_depth not in _DESIGN_SPEC_DEPTH_VALUES
    ):
        return (
            'final Stage 2 payload must include design_spec_depth as "brief" '
            'or "complete"'
        )
    requires_complete = generation_mode == 'split' or result['refine_spec']
    if design_spec_depth == 'brief' and requires_complete:
        return (
            'final Stage 2 payload must set design_spec_depth to "complete" '
            'and outline_mode to "planned" when refine_spec is true '
            '(or legacy generation_mode is "split")'
        )
    error = _outline_error(result.get('outline_mode', 'planned'), design_spec_depth, requires_complete)
    if error:
        return error
    try:
        sources = _image_sources(result.get('image_usage', ['unrestricted']))
        if 'ai' in sources or 'image_ai_path' in result:
            validate_ai_path(result.get('image_ai_path'), sources)
    except ValueError as exc:
        return str(exc)
    return None


def _palette_error(color: object, label: str) -> Optional[str]:
    """Validate one complete user-facing palette."""
    if not isinstance(color, dict):
        return f'{label} must be an object'
    palette = color.get('palette')
    if not isinstance(palette, dict):
        palette = color
    for role in _PALETTE_ROLES:
        value = palette.get(role)
        if role == 'body_text' and value is None:
            value = palette.get('text')
        if not isinstance(value, str) or not _HEX_COLOR_RE.fullmatch(value.strip()):
            return f'{label}.palette.{role} must be a HEX color'
    return None


def _positive_number(value: object) -> bool:
    """Return whether a JSON value is a positive finite number."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return number > 0 and number != float('inf')


def _preset_ids(key: str) -> set[str]:
    """Resolve a picker field against its own catalog without loading preset prose."""
    if key == 'icons':
        return {entry['id'] for entry in _read_json_object(_CATALOGS_PATH)['icons']}
    return selector_preset_ids('image_rendering' if key == 'image_strategy' else key)


def _validate_font_suggestion(item: dict, label: str) -> None:
    """Check a pairing before the editor supplies the remaining font and size slots."""
    for field in ('title_font', 'body_font', 'title_english', 'body_english'):
        if field.endswith('_english') and field not in item:
            continue
        if not isinstance(item.get(field), str) or not item[field].strip():
            raise ValueError(f'{label}.{field} must be a non-empty font name')
        if field.endswith('_english') and ',' in item[field]:
            raise ValueError(f'{label}.{field} must specify one English font name')
        item[field] = item[field].strip()
    sizes = item.get('sizes', {})
    if not isinstance(sizes, dict) or sizes.keys() - set(_TYPOGRAPHY_SIZE_ROLES):
        raise ValueError(f'{label}.sizes must be an object with title, subtitle or annotation sizes')
    values = {f'sizes.{role}': size for role, size in sizes.items()}
    if 'body_size' in item:
        values['body_size'] = item['body_size']
    for field, value in values.items():
        if type(value) not in (int, float) or not _positive_number(value):
            raise ValueError(f'{label}.{field} must be a positive number in pixels')


def _visual_suggestions(key: str, items: object) -> list[dict]:
    """Normalize short IDs and validate up to three independent picker options."""
    if not isinstance(items, list) or len(items) > 3:
        raise ValueError(f'suggestions.{key} must be an array of at most 3 items')
    ids = _preset_ids(key) if key in (*_PRESET_FIELDS, 'icons') else None
    options = []
    for index, raw in enumerate(items):
        label = f'suggestions.{key}[{index}]'
        if ids is not None and isinstance(raw, str):
            raw = {'id': raw}
        if not isinstance(raw, dict):
            raise ValueError(f'{label} must be an object')
        item = dict(raw)
        for field in ('name', 'note'):
            if field in item and not isinstance(item[field], str):
                raise ValueError(f'{label}.{field} must be a string')
        if ids is not None:
            value = item.get('id')
            if not isinstance(value, str) or value.strip() not in ids:
                raise ValueError(f'{label}.id must be a {key} ID from /api/catalogs, got {value!r}')
            item['id'] = value.strip()
        elif key == 'color':
            palette = item.get('palette')
            if not isinstance(palette, dict) or set(palette) != set(_PALETTE_ROLES):
                raise ValueError(f'{label}.palette requires the six roles {", ".join(_PALETTE_ROLES)}')
            error = _palette_error(item, label)
            if error:
                raise ValueError(error)
        else:
            _validate_font_suggestion(item, label)
        options.append(item)
    return options


def _normalized_suggestions(raw: object) -> dict:
    """Validate hints in isolation so defaults and locks never see them as choices."""
    if not isinstance(raw, dict):
        raise ValueError('suggestions must be an object')
    unknown = raw.keys() - set(_VISUAL_FIELDS + _COMMON_FIELDS)
    if unknown:
        raise ValueError(f'Unknown suggestions field: {sorted(unknown)[0]}')
    common = {key: raw[key] for key in _COMMON_FIELDS if key in raw}
    if 'page_count' in common:
        pages = common['page_count']
        if type(pages) is int:
            common['page_count'] = str(pages)
        elif not isinstance(pages, str) or not pages.strip():
            raise ValueError('suggestions.page_count must be an integer or a page range')
    try:
        _normalize_constraints(common)
    except ValueError as exc:
        raise ValueError(f'suggestions.{exc}') from exc
    return {
        key: common[key] if key in _COMMON_FIELDS else _visual_suggestions(key, value)
        for key, value in raw.items()
    }


def _is_english_language(language: object) -> bool:
    """Return whether a recommendation language is an English locale."""
    if not isinstance(language, str):
        return False
    try:
        return language_base(language) == 'en'
    except LanguageTagError:
        return False


def _recommendation_language(recommendations: dict) -> object:
    """Return the deck's main language without conflating it with UI ``lang``."""
    value = recommendations.get(
        'primary_language', recommendations.get('content_language') or recommendations.get('language', ''),
    )
    if isinstance(value, dict):
        return value.get('value') or value.get('id') or value.get('code') or ''
    return value


def _primary_language(data: dict) -> str:
    """Allow cleared language choices, validating every non-empty tag."""
    value = _recommendation_language(data)
    if not isinstance(value, str):
        raise LanguageTagError('primary_language must be a string')
    return normalize_language_tag(value) if value.strip() else ''


def _typography_font_value(
    font: dict,
    field: str,
    *,
    english_primary: bool,
) -> object:
    """Return a canonical typography font value, accepting its language-aware alias."""
    legacy_field = 'latin' if field == 'english' or english_primary else 'cjk'
    value = font.get(field)
    if not isinstance(value, str) or not value.strip():
        value = font.get(legacy_field)
    return value


def _typography_error(
    typography: object,
    label: str,
    *,
    require_sizes: bool,
    main_language: object = '',
) -> Optional[str]:
    """Validate one complete user-facing typography recommendation or choice."""
    if not isinstance(typography, dict):
        return f'{label} must be an object'
    english_primary = _is_english_language(main_language)
    for role in ('heading', 'body'):
        font = typography.get(role)
        if not isinstance(font, dict):
            return f'{label}.{role} must be an object'
        fields = (('primary', 'latin' if english_primary else 'cjk'),)
        if not english_primary:
            fields += (('english', 'latin'),)
        for field, legacy_field in fields:
            value = _typography_font_value(
                font,
                field,
                english_primary=english_primary,
            )
            if not isinstance(value, str) or not value.strip():
                return (
                    f'{label}.{role}.{field} '
                    f'(or legacy {legacy_field}) must be non-empty'
                )
        if not isinstance(font.get('css'), str) or not font['css'].strip():
            return f'{label}.{role}.css must be non-empty'
    if not _positive_number(typography.get('body_size')):
        return f'{label}.body_size must be a positive number'
    if not require_sizes:
        return None
    sizes = typography.get('sizes')
    if not isinstance(sizes, dict):
        return f'{label}.sizes must be an object'
    for role in _TYPOGRAPHY_SIZE_ROLES:
        if not _positive_number(sizes.get(role)):
            return f'{label}.sizes.{role} must be a positive number'
    return None


def _typography_signature(
    typography: dict,
    *,
    main_language: object,
) -> tuple[str, ...]:
    """Return the language-relevant font choices that distinguish one candidate."""
    english_primary = _is_english_language(main_language)
    fields = ('primary',) if english_primary else ('primary', 'english')
    values = []
    for role in ('heading', 'body'):
        font = typography[role]
        for field in fields:
            value = _typography_font_value(
                font,
                field,
                english_primary=english_primary,
            )
            values.append(str(value).strip().casefold())
    return tuple(values)


def _typography_candidates_fixed_error(
    candidates: list,
    *,
    main_language: object,
) -> Optional[str]:
    """Reject contradictions in an explicitly fixed typography contract."""
    fixed = [
        isinstance(candidate, dict) and candidate.get('fixed') is True
        for candidate in candidates
    ]
    if any(fixed):
        if not all(fixed):
            return 'typography.fixed must be true on every candidate or omitted'
        signatures = [
            _typography_signature(
                candidate,
                main_language=main_language,
            )
            for candidate in candidates
        ]
        if any(signature != signatures[0] for signature in signatures[1:]):
            return 'fixed typography candidates must repeat the same font combination'
        return None
    return None


def _candidate_list(spec: object) -> list:
    """Return candidates from the current or legacy recommendation shape."""
    if not isinstance(spec, dict):
        return []
    candidates = spec.get('candidates')
    if not isinstance(candidates, list):
        candidates = spec.get('options')
    return candidates if isinstance(candidates, list) else []


def _common_partition(values: dict) -> tuple[list[str], list[str]]:
    """Derive acquisition, page and reading constraints independently of design directions."""
    restricted, unrestricted = [], []
    for key in _COMMON_FIELDS:
        free = values.get(key, '') in ('', 'unrestricted', ['unrestricted'])
        (unrestricted if free else restricted).append(key)
    if values.get('custom_requirements'):
        restricted.append('custom_requirements')
    return restricted, unrestricted


def _partition_error(data: dict, *, final: bool) -> Optional[str]:
    restricted = data.get('restricted_fields')
    unrestricted = data.get('unrestricted_fields')
    if not isinstance(restricted, list) or not isinstance(unrestricted, list):
        return 'restricted_fields and unrestricted_fields must both be lists'
    fields = restricted + unrestricted
    if not all(isinstance(key, str) for key in fields) or len(set(fields)) != len(fields):
        return 'restricted_fields and unrestricted_fields must contain distinct field names'
    # Older clients sent only the six visual names. Upgrade them before persistence.
    names = set(fields)
    if names != set(_VISUAL_FIELDS):
        if final:
            fixed, free = _common_partition(data)
            if not (set(fixed) <= set(restricted) and set(free) <= set(unrestricted)):
                return 'restricted_fields and unrestricted_fields must agree with the confirmed values'
        expected = set(_VISUAL_FIELDS + _COMMON_FIELDS)
        if 'custom_requirements' in names and data.get('custom_requirements'):
            expected.add('custom_requirements')
        if names != expected:
            return 'restricted_fields and unrestricted_fields must partition all constraints exactly once'
    for key in _VISUAL_FIELDS:
        if key in unrestricted:
            if data['design_direction_mode'] == 'direction':
                return 'direction mode requires all visual fields in restricted_fields'
            if final and data.get(key) not in (None, '', 'unrestricted'):
                return f'unrestricted_fields cannot include a supplied {key} value'
    return None


def _direction_contract_error(data: dict, *, recommendations: Optional[dict] = None) -> Optional[str]:
    """Validate a recommendation or a final selection against the same six dimensions."""
    final = recommendations is not None
    directions = data.get('design_directions', {})
    if not isinstance(directions, dict):
        return 'design_directions must be an object'
    if final and 'design_directions' in data and set(directions) != {'selected'}:
        return 'final design_directions must contain only selected'
    if not isinstance(directions.get('locked', False), bool):
        return 'design_directions.locked must be a boolean'
    source = recommendations if final else data
    initial = source.get('design_directions', {})
    has_candidates = bool(_candidate_list(initial))
    default = 0 if has_candidates else 'unrestricted'
    selected = directions.get('selected', default)
    if selected != 'unrestricted' and (type(selected) is not int or not 0 <= selected <= 2):
        return 'design_directions.selected must be "unrestricted" or an integer from 0 to 2'
    if not has_candidates and selected != 'unrestricted':
        return 'design_directions.selected requires candidates for a concrete direction'
    if final and _recommendation_locked(initial) and (
        (has_candidates and 'selected' not in directions) or selected != initial.get('selected', default)
    ):
        return 'final payload must preserve the locked design_directions.selected'
    explicit = any(key in data for key in _DIRECTION_METADATA)
    if not final and not has_candidates and data.get('design_direction_mode') == 'unrestricted':
        explicit = 'restricted_fields' in data or 'unrestricted_fields' in data
    if final and not explicit:
        if ('design_directions' in data or initial.get('selected') == 'unrestricted'
                or 'design_direction_mode' in source):
            return 'final payload must include design_direction_mode and both field lists'
        # Older clients submitted only the edited component values.
        return None

    if explicit:
        mode = data.get('design_direction_mode')
        if mode not in ('direction', 'unrestricted'):
            return 'design_direction_mode must be "direction" or "unrestricted"'
        if mode == 'direction' and not has_candidates:
            return 'design_direction_mode "direction" requires candidates'
        if 'design_directions' in data and (mode == 'unrestricted') != (selected == 'unrestricted'):
            return 'design_direction_mode contradicts design_directions.selected'
        error = _partition_error(data, final=final)
        if error:
            return error

    for key in _VISUAL_LOCK_KEYS:
        field = source.get(key)
        if not _recommendation_locked(field):
            continue
        if 'value' not in field or field['value'] in (None, '', 'unrestricted'):
            return f'locked {key} requires a concrete value'
        if explicit and key.removesuffix('_behavior') not in data['restricted_fields']:
            return f'restricted_fields must include the locked {key} choice'
        if final and data.get(key) != field['value']:
            return f'final payload must preserve the locked {key} value'
    return None


def _stage2_design_directions_error(
    recommendations: dict,
    *,
    main_language: object = '',
) -> Optional[str]:
    """Validate profile locks and any supplied legacy systems."""
    error = _direction_contract_error(recommendations)
    if error:
        return error
    main_language = main_language or _recommendation_language(recommendations)
    locked = {
        key: recommendations[key]['value'] for key in _VISUAL_LOCK_KEYS
        if _recommendation_locked(recommendations.get(key))
    }
    for key in ('mode', 'visual_style'):
        if f'{key}_behavior' in locked and locked.get(key) != 'custom':
            return f'locked {key}_behavior requires a locked {key}=custom'
    error = _visual_values_error(locked, list(locked), main_language)
    if error:
        return error
    directions = recommendations.get('design_directions')
    if isinstance(directions, dict) and not isinstance(directions.get('candidates', []), list):
        return 'design_directions.candidates must be an array'
    candidates = _candidate_list(directions)
    if candidates:
        if len(candidates) != 3:
            return 'Stage 2 design_directions must include exactly 3 candidates'
        typography_candidates = []
        direction_ids = set()
        for index, candidate in enumerate(candidates, start=1):
            label = f'design_directions.candidates[{index - 1}]'
            if not isinstance(candidate, dict):
                return f'{label} must be an object'
            direction_id = str(candidate.get('id') or '').strip()
            if not direction_id:
                return f'{label}.id must be non-empty'
            if direction_id in direction_ids:
                return f'{label}.id must be unique'
            direction_ids.add(direction_id)
            if not _localized_text_present(candidate, 'name'):
                return f'{label} requires a non-empty localized name'
            for field in ('mode', 'visual_style', 'icons'):
                if not isinstance(candidate.get(field), str) or not candidate[field].strip():
                    return f'{label}.{field} must be non-empty'
                if candidate[field].strip() == 'unrestricted':
                    return f'{label}.{field} must be concrete'
            if candidate['mode'] != 'custom':
                return f'{label}.mode must be custom'
            if not _localized_text_present(candidate, 'mode_behavior'):
                return f'{label}.mode=custom requires non-empty localized mode_behavior'
            if candidate['visual_style'] != 'custom':
                return f'{label}.visual_style must be custom'
            if not _localized_text_present(candidate, 'visual_style_behavior'):
                return (
                    f'{label}.visual_style=custom requires non-empty localized '
                    'visual_style_behavior'
                )
            error = _palette_error(candidate.get('color'), f'{label}.color')
            if error:
                return error
            error = _typography_error(
                candidate.get('typography'),
                f'{label}.typography',
                require_sizes=False,
                main_language=main_language,
            )
            if error:
                return error
            typography_candidates.append(candidate['typography'])
            image_strategy = candidate.get('image_strategy')
            if not isinstance(image_strategy, dict):
                return f'{label}.image_strategy must be an object'
            rendering = str(image_strategy.get('rendering') or '').strip()
            if not rendering:
                return f'{label}.image_strategy.rendering must be non-empty'
            if rendering != 'custom':
                return f'{label}.image_strategy.rendering must be custom'
            for prose_field in ('name', 'visual', 'mood'):
                if not _localized_text_present(image_strategy, prose_field):
                    return (
                        f'{label}.image_strategy requires non-empty localized '
                        f'{prose_field}'
                    )
            if not _localized_text_present(image_strategy, 'behavior'):
                return (
                    f'{label}.image_strategy.rendering=custom requires non-empty '
                    'localized behavior'
                )
        return _typography_candidates_fixed_error(
            typography_candidates,
            main_language=main_language,
        )

    # Standalone legacy grids are optional and independent.
    colors = _candidate_list(recommendations.get('color'))
    for index, color in enumerate(colors):
        error = _palette_error(color, f'color.candidates[{index}]')
        if error:
            return error
    typography = _candidate_list(recommendations.get('typography'))
    for index, candidate in enumerate(typography):
        error = _typography_error(
            candidate,
            f'typography.candidates[{index}]',
            require_sizes=False,
            main_language=main_language,
        )
        if error:
            return error
    if main_language:
        return _typography_candidates_fixed_error(
            typography,
            main_language=main_language,
        )
    return None


def _stage2_custom_candidates_error(recommendations: dict) -> Optional[str]:
    """Validate optional legacy standalone custom alternatives."""
    candidates = recommendations.get('custom_candidates')
    if candidates is None:
        return None
    if not isinstance(candidates, dict):
        return 'custom_candidates must be an object when present'

    for field in ('mode', 'visual_style'):
        candidate = candidates.get(field)
        if candidate is None:
            continue
        if not isinstance(candidate, dict):
            return f'custom_candidates.{field} must be an object'
        for prose_field in ('name', 'behavior'):
            if not _localized_text_present(candidate, prose_field):
                return (
                    f'custom_candidates.{field} requires non-empty localized '
                    f'{prose_field}'
                )

    image_candidate = candidates.get('image_strategy')
    if image_candidate is None:
        return None
    if not isinstance(image_candidate, dict):
        return 'custom_candidates.image_strategy must be an object'
    if image_candidate.get('rendering') != 'custom':
        return 'custom_candidates.image_strategy.rendering must be custom'
    for prose_field in ('name', 'visual', 'mood', 'behavior'):
        if not _localized_text_present(image_candidate, prose_field):
            return (
                'custom_candidates.image_strategy requires non-empty localized '
                f'{prose_field}'
            )
    return None


def _submission_stage_error(
    confirm_dir: Path,
    submitted_stage: Optional[str],
    *,
    recommendations_file: Path,
    recommendations: dict,
    template_required: bool,
) -> Optional[str]:
    """Reject a confirmation that does not match the staged recommendation."""
    rec_stage_number = _recommendation_stage(recommendations)
    if rec_stage_number == 0:
        return 'recommendations must declare stage1 or stage2'

    if rec_stage_number == 2:
        try:
            previous_result = _read_result_object(confirm_dir / RESULT_NAME)
        except (OSError, json.JSONDecodeError, ValueError):
            previous_result = {}
        main_language = _recommendation_language(previous_result)
        recommendation_error = _template_stage2_error(
            recommendations,
            template_required=template_required,
        )
        if recommendation_error:
            return recommendation_error
        recommendation_error = _stage2_custom_candidates_error(recommendations)
        if recommendation_error:
            return recommendation_error
        recommendation_error = _stage2_design_directions_error(
            recommendations,
            main_language=main_language,
        )
        if recommendation_error:
            return recommendation_error

    allowed_submissions = {
        1: {'stage1'},
        2: {'final'},
    }
    if submitted_stage not in allowed_submissions[rec_stage_number]:
        expected = 'final' if rec_stage_number == 2 else 'stage1'
        return (
            f'confirmation stage mismatch: {recommendations_file.name} is '
            f'{_stage_name(rec_stage_number)}, so the submitted stage must be '
            f'{expected}'
        )

    previous_stage = (
        None
        if _fresh_template_restart(confirm_dir)
        else _result_stage(confirm_dir / RESULT_NAME)
    )
    allowed_predecessors = {
        1: {None},
        2: {'stage1'},
    }
    if previous_stage not in allowed_predecessors[rec_stage_number]:
        expected_previous = 'stage1' if rec_stage_number == 2 else 'no prior result'
        return (
            f'confirmation predecessor mismatch: {_stage_name(rec_stage_number)} '
            f'requires a confirmed {expected_previous} result, found '
            f'{previous_stage or "absent"}'
        )
    return None


def _custom_selection_error(result: dict) -> Optional[str]:
    """Require behavior prose whenever a creative custom choice is selected."""
    for key in ('mode', 'visual_style'):
        behavior = result.get(f'{key}_behavior')
        if result.get(key) == 'custom' and not (isinstance(behavior, str) and behavior.strip()):
            return f'{key}=custom requires non-empty {key}_behavior'
    image_strategy = result.get('image_strategy')
    if isinstance(image_strategy, dict) and image_strategy.get('rendering') == 'custom':
        behavior = image_strategy.get('behavior') or image_strategy.get('custom')
        if not isinstance(behavior, str) or not behavior.strip():
            return 'image_strategy.rendering=custom requires non-empty behavior'
    return None


def _stage2_solution_error(
    result: dict,
    *,
    recommendations: dict,
    main_language: object = '',
) -> Optional[str]:
    """Check only the confirmed constraints, preserving legacy full submissions."""
    if 'image_rendering' in result:
        return 'Use image_strategy.rendering for Stage 2. image_rendering belongs in spec_lock.md under colors.'
    production_error = _stage2_production_result_error(result, recommendations)
    if production_error:
        return production_error

    error = _direction_contract_error(result, recommendations=recommendations)
    if error:
        return error
    required = result.get('restricted_fields')
    if required is None:
        required = ['color', 'typography']
        if 'ai' in _image_sources(result.get('image_usage', ['unrestricted'])):
            required.append('image_strategy')
    return _visual_values_error(result, required, main_language)


def _normalize_final(result: dict, recommendations: dict) -> None:
    """Fill omitted controls without turning examples into restrictions."""
    legacy_mode = recommendations.get('recommend', {}).get('generation_mode')
    if legacy_mode is not None:
        result.setdefault('generation_mode', legacy_mode)
    for key in ('refine_spec', 'outline_mode', 'design_spec_depth'):
        result.setdefault(key, recommendations[key]['value'])
    if 'image_notes' in result and not isinstance(result['image_notes'], str):
        raise ValueError('image_notes must be a string')
    if 'template_application' in recommendations:
        result.setdefault('template_application', recommendations['template_application']['value'])
        if not isinstance(result['template_application'], str):
            raise ValueError('template_application must be a string')
    _normalize_constraints(result, recommendations)
    compact = not any(key in result for key in _DIRECTION_METADATA) and not _has_legacy_candidates(recommendations)
    if compact:
        if 'image_notes' in recommendations and result['image_usage'] != ['none']:
            result.setdefault('image_notes', _text_recommendation(recommendations, 'image_notes'))
        for key in _VISUAL_LOCK_KEYS:
            value = _recommended(recommendations, key, None)
            if value not in (None, '', 'unrestricted'):
                result.setdefault(key, value)
    _normalize_custom_selections(result)
    if not compact:
        return
    result['design_direction_mode'] = 'unrestricted'
    result['restricted_fields'] = [
        key for key in _VISUAL_FIELDS
        if result.get(key) not in (None, '', 'unrestricted')
        and _recommended(recommendations, key, None) not in (None, '', 'unrestricted')
    ]
    result['unrestricted_fields'] = [key for key in _VISUAL_FIELDS if key not in result['restricted_fields']]


def _persist_constraints(result: dict) -> None:
    """Store a canonical partition even for clients that sent only visual fields."""
    if 'restricted_fields' not in result:
        result['design_direction_mode'] = 'unrestricted'
        result['restricted_fields'] = [key for key in _VISUAL_FIELDS if key in result]
    fixed, free = _common_partition(result)
    chosen = result['restricted_fields']
    open_visuals = [key for key in _VISUAL_FIELDS if key not in chosen]
    for key in open_visuals:
        result.pop(key, None)
    result['unrestricted_fields'] = open_visuals + free
    result['restricted_fields'] = [key for key in _VISUAL_FIELDS if key in chosen] + fixed


def _visual_values_error(result: dict, required: list[str], main_language: object) -> Optional[str]:
    """Apply the same value checks to profile locks and selected restrictions."""
    for key in _PRESET_FIELDS:
        value = result.get(key)
        # Legacy submissions can supply presets without a field partition.
        if key not in required and value in (None, '', 'unrestricted'):
            continue
        label = key
        if key == 'image_strategy':
            label = 'image_strategy.rendering'
            value = value.get('rendering') if isinstance(value, dict) else None
        if not isinstance(value, str) or not value or value == 'unrestricted':
            return f'restricted_fields requires a concrete {label} value'
        if value != 'custom' and value not in _preset_ids(key):
            return f'Unknown {label} preset {value!r}. Choose an ID from /api/catalogs or custom with behavior.'

    if 'icons' in required:
        icons = result.get('icons')
        if not isinstance(icons, str) or icons.strip() in ('', 'unrestricted'):
            return 'restricted_fields requires a concrete icons value'

    if 'color' in required:
        color = result.get('color')
        color_error = _palette_error(color, 'color')
        color_custom = (
            isinstance(color, dict)
            and color.get('name') == 'custom'
            and isinstance(color.get('custom'), str)
            and color['custom'].strip()
        )
        if color_error and not color_custom:
            return color_error

    if 'typography' in required:
        typography_error = _typography_error(
            result.get('typography'),
            'typography',
            require_sizes=True,
            main_language=main_language,
        )
        if typography_error:
            return typography_error

    return _custom_selection_error(result)


def _normalized_choice(key: str, value: object) -> object:
    """Normalize both sides of a profile lock before comparing them."""
    if isinstance(value, str):
        return value.strip()
    if key != 'image_strategy' or not isinstance(value, dict):
        return value
    strategy = dict(value)
    legacy_behavior = strategy.pop('custom', None)
    if 'behavior' not in strategy and legacy_behavior:
        strategy['behavior'] = legacy_behavior
    for field in ('rendering', 'behavior'):
        if isinstance(strategy.get(field), str):
            strategy[field] = strategy[field].strip()
    if strategy.get('rendering') != 'custom':
        strategy.pop('behavior', None)
    return strategy


def _normalize_custom_selections(result: dict) -> None:
    """Keep custom prose only for the creative choices actually selected."""
    result.pop('image_strategy_custom', None)
    for key in _PRESET_FIELDS + _BEHAVIOR_FIELDS:
        if key in result:
            result[key] = _normalized_choice(key, result[key])
    for key in ('mode', 'visual_style'):
        if result.get(key) != 'custom':
            result.pop(f'{key}_behavior', None)


def _expected_result_stage(confirm_dir: Path) -> str:
    """Return the result stage expected from the current recommendations."""
    try:
        _, recommendations = _read_active_recommendations(confirm_dir)
    except (OSError, json.JSONDecodeError, ValueError):
        return 'final'
    return {
        1: 'stage1',
        2: 'final',
    }.get(_recommendation_stage(recommendations), 'final')


def _file_version(path: Path) -> Optional[str]:
    """Return a cheap file version for polling state, or None when absent."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _read_session(confirm_dir: Path) -> dict:
    """Read session.json if present, returning an object."""
    session_file = confirm_dir / SESSION_NAME
    if not session_file.exists():
        return {}
    try:
        return _read_json_object(session_file)
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _build_session_state(
    confirm_dir: Path,
    *,
    server_port: Optional[int] = None,
    event: Optional[str] = None,
) -> dict:
    """Derive the resumable Confirm UI state from disk artifacts."""
    previous = _read_session(confirm_dir)
    rec_file = _active_recommendations_path(confirm_dir)
    result_file = confirm_dir / RESULT_NAME

    rec_stage_number = 0
    rec_stage = None
    rec_error = None
    if rec_file.exists():
        try:
            rec_file, rec_data = _read_active_recommendations(confirm_dir)
            rec_stage_number = _recommendation_stage(rec_data)
            rec_stage = _stage_name(rec_stage_number)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            rec_error = str(exc)

    fresh_restart = _fresh_template_restart(confirm_dir)
    result_stage = None if fresh_restart else _result_stage(result_file)
    result_stage_number = _result_stage_number(result_stage)

    if result_stage == 'final':
        expected_stage_number = None
        status = 'done'
        current_stage = 'final'
    elif result_stage == 'stage1':
        expected_stage_number = 2
        ready = rec_stage_number == 2
        status = 'ready_user' if ready else 'waiting_agent'
        current_stage = 'stage2' if ready else 'stage1'
    else:
        expected_stage_number = 1
        ready = rec_stage_number == 1
        status = 'ready_user' if ready else 'waiting_agent'
        current_stage = 'stage1'

    session = {
        'phase': 'strategist',
        'status': status,
        'current_stage': current_stage,
        'expected_stage': _stage_name(expected_stage_number),
        'expected_stage_number': expected_stage_number,
        'recommendation_stage': rec_stage,
        'recommendation_stage_number': rec_stage_number,
        'recommendation_file': rec_file.name,
        'recommendation_version': _file_version(rec_file),
        'recommendation_error': rec_error,
        'result_stage': result_stage,
        'result_stage_number': result_stage_number,
        'result_version': _file_version(result_file),
        'server_port': server_port or previous.get('server_port'),
        'event': event or previous.get('event') or 'derived',
    }

    session.update({
        'template_selection_version': _file_version(confirm_dir / TEMPLATE_SELECTION_NAME),
        'template_install_version': _file_version(confirm_dir.parent / 'template_install.json'),
    })

    if result_stage == 'final':
        session.update({
            'template_status': 'ready',
            'template_error': None,
        })
        return session

    if result_stage is None:
        ready_error = _stage1_ready_error(confirm_dir)
        if ready_error:
            session.update({
                'status': 'error',
                'template_status': 'error',
                'template_error': ready_error,
            })
            if not session.get('recommendation_error'):
                session['recommendation_error'] = ready_error
            return session
        session.update({
            'template_status': 'ready_user',
            'template_error': None,
        })
        return session

    ready_error = _stage2_ready_error(
        confirm_dir.parent,
        confirm_dir,
        rec_file if rec_stage_number == 2 else None,
    )
    if ready_error:
        session.update({
            'status': 'waiting_agent',
            'current_stage': 'stage1',
            'expected_stage': 'stage2',
            'expected_stage_number': 2,
            'template_status': 'waiting_agent',
            'template_error': ready_error,
        })
        return session
    session.update({
        'template_status': 'ready',
        'template_error': None,
    })
    return session


def _write_session_state(confirm_dir: Path, session: dict) -> None:
    """Persist session.json only when stable state changes."""
    previous = _read_session(confirm_dir)
    comparable_previous = dict(previous)
    comparable_current = dict(session)
    comparable_previous.pop('updated_at', None)
    comparable_current.pop('updated_at', None)
    if comparable_previous == comparable_current:
        return
    session = dict(session)
    session['updated_at'] = time.strftime('%Y-%m-%dT%H:%M:%S')
    _write_json_atomic(confirm_dir / SESSION_NAME, session)


def _sync_session_state(
    confirm_dir: Path,
    *,
    server_port: Optional[int] = None,
    event: Optional[str] = None,
) -> dict:
    """Derive and persist the current session state."""
    session = _build_session_state(
        confirm_dir,
        server_port=server_port,
        event=event,
    )
    _write_session_state(confirm_dir, session)
    return session


# Earlier-stage choices are not rendered on later pages, so their values live
# only in browser STATE and would be lost on an in-run refresh. Fold them from
# result.json into Stage-2 recommendations so the same live run resumes from the
# user's actual communication contract and complete deck-solution choices.
_CONTRACT_RECOMMEND_KEYS = (
    'canvas',
)
_CONTRACT_VALUE_KEYS = (
    'audience',
    'communication_intent',
    'audience_outcome',
    'core_message',
    'delivery_context',
    'artifact_afterlife',
    'content_divergence',
    'reference_doc',
)
_STAGE1_CONTRACT_KEYS = _CONTRACT_RECOMMEND_KEYS + _CONTRACT_VALUE_KEYS
_PROACTIVE_EXECUTION_DEFAULTS = {
    'proactive_speaker_notes': True,
    'proactive_custom_animations': True,
    'proactive_narration_audio': False,
}
_LOCKED_RECOMMENDATIONS_KEY = '_locked_recommendations'


def _resolve_proactive_execution_values(
    source: dict,
) -> tuple[dict[str, bool], Optional[str]]:
    """Resolve proactive-execution booleans with backward-compatible defaults."""
    values = {}
    for key, default in _PROACTIVE_EXECUTION_DEFAULTS.items():
        if key not in source:
            values[key] = default
            continue
        raw_value = source[key]
        if isinstance(raw_value, dict):
            if 'value' not in raw_value or not isinstance(raw_value['value'], bool):
                return {}, f'{key}.value must be a boolean'
            raw_value = raw_value['value']
        elif not isinstance(raw_value, bool):
            return {}, f'{key} must be a boolean'
        values[key] = raw_value
    return values, None


def _normalize_proactive_execution_result(
    result: dict,
    defaults: dict[str, bool],
) -> Optional[str]:
    """Write the independent raw confirmation booleans to the final result."""
    values = {}
    for key, default in defaults.items():
        value = result.get(key, default)
        if not isinstance(value, bool):
            return f'{key} must be a boolean'
        values[key] = value
    result.update(values)
    return None


def _merge_confirmed_choices(data: dict, result_file: Path) -> None:
    """Fold already-confirmed choices into later-stage recommendations."""
    try:
        res = _read_result_object(result_file)
    except (OSError, json.JSONDecodeError, ValueError):
        return
    if _result_stage(result_file) != 'stage1':
        return
    recommend = data.setdefault('recommend', {})
    if not isinstance(recommend, dict):
        recommend = data['recommend'] = {}
    data['primary_language'] = _recommendation_language(res)
    for key in _CONTRACT_RECOMMEND_KEYS:
        if key in res:
            data.pop(key, None)  # A stale Stage 2 lock would outrank recommend[key] in the UI.
            recommend[key] = res[key]
    for key in _CONTRACT_VALUE_KEYS:
        data[key] = {'value': res.get(key) or ''}


def _apply_locked_recommendations(
    result: dict,
    recommendations: dict,
    previous_result: dict,
) -> dict:
    """Restore locks from the same recommendations used to validate the submission."""
    # This marker is server-owned; never accept a client-supplied carry-over map.
    result.pop(_LOCKED_RECOMMENDATIONS_KEY, None)
    stage1 = _recommendation_stage(recommendations) == 1
    locked_values = {}
    previous_locks = previous_result.get(_LOCKED_RECOMMENDATIONS_KEY)
    if not stage1 and isinstance(previous_locks, dict):
        # Older Stage 1 receipts can contain locks owned by Stage 2.
        locked_values = {
            key: previous_locks[key] for key in _STAGE1_CONTRACT_KEYS if key in previous_locks
        }

    for key, field in recommendations.items():
        if stage1 and key not in _STAGE1_CONTRACT_KEYS:
            continue
        if not stage1 and key in _STAGE1_CONTRACT_KEYS:
            continue
        # Keep submitted values intact so validation can reject edits to locks.
        if key in _STAGE2_PRODUCTION_KEYS or key == 'primary_language':
            continue
        # Compact v8 submissions inherit omitted visual locks in _normalize_final.
        if key in _VISUAL_LOCK_KEYS and (
            'design_direction_mode' in result or not _has_legacy_candidates(recommendations)
        ):
            continue
        if _recommendation_locked(field) and 'value' in field:
            locked_values[key] = field['value']
    for key, value in locked_values.items():
        result[key] = value
    return locked_values


def _wait_only_for_result(
    result_file: Path,
    lock_file: Path,
    timeout: int,
    target_stage: str = 'final',
) -> int:
    """Attach to an already-running confirm server and wait for a target stage.

    No child is launched here: the page is open from the preceding ``--daemon``
    launch, so liveness is tracked via the recorded pid, not a ``proc`` handle.
    Only the stage guard is used (no mtime gate), because intermediate submits
    may happen before this wait command is issued.
    """
    logger.info('waiting for browser confirmation stage=%s...', target_stage)
    deadline = None if timeout <= 0 else time.time() + timeout
    while True:
        result_status = _wait_result_status(result_file, target_stage)
        if result_status is not None:
            return result_status

        confirm_dir = result_file.parent
        if target_stage == 'stage1':
            readiness_error = _stage1_ready_error(confirm_dir)
        else:
            recommendations_file = _active_recommendations_path(confirm_dir)
            readiness_error = _stage2_ready_error(
                confirm_dir.parent,
                confirm_dir,
                recommendations_file,
            )
        if readiness_error:
            logger.error(
                'confirmation stage=%s is not ready: %s',
                target_stage,
                readiness_error,
            )
            return 1

        lock = _read_lock(lock_file)
        pid = _lock_pid(lock)
        if not pid or not _process_alive(pid):
            logger.error('confirm server is no longer running before stage=%s was confirmed', target_stage)
            return 1

        if deadline is not None and time.time() >= deadline:
            logger.error(
                'timed out waiting for confirmation stage=%s — the page may still '
                'be open; re-check %s before falling back to chat', target_stage, result_file,
            )
            return 124

        time.sleep(0.5)


def _wait_result_status(
    result_file: Path,
    target_stage: str,
) -> Optional[int]:
    """Return a terminal wait status when the persisted result resolves the target."""
    if _fresh_template_restart(result_file.parent):
        return None
    current_stage = _result_stage(result_file)
    if current_stage == target_stage:
        if target_stage == 'stage1':
            try:
                _read_template_selection(
                    result_file.parent / TEMPLATE_SELECTION_NAME,
                )
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                logger.error(
                    'Stage 1 result has no valid template selection: %s',
                    exc,
                )
                return 2
        logger.info('confirmation stage=%s received: %s', target_stage, result_file)
        if target_stage == 'stage1':
            logger.info(
                '[NEXT] Stage 1 is intermediate: install the selected roots (if any), '
                'author fresh Stage 2, then wait for final confirmation.'
            )
        return 0
    if _result_stage_number(current_stage) > _result_stage_number(target_stage):
        logger.error(
            'confirmation skipped expected stage=%s and advanced to %s',
            target_stage,
            current_stage,
        )
        return 2
    return None


def _verify_confirm_server(project_path: Path, port: int, pid: int) -> bool:
    """Require /api/health to confirm ownership before stopping a confirm server."""
    try:
        _validate_port(port)
        with _urlopen_local(_server_url(port, '/api/health'), timeout=1) as resp:
            data = json.load(resp)
            if (
                resp.status == 200
                and isinstance(data, dict)
                and data.get('service') == 'confirm_ui'
                and data.get('project') == str(project_path)
                and data.get('pid') == pid
                and pid > 0
            ):
                return True
            raise ValueError('health response does not match this project confirm_ui server')
    except (OSError, ValueError) as exc:
        logger.error(
            'cannot verify confirm UI ownership for %s: %s. No service was stopped; '
            'inspect %s and remove it only after confirming it is stale or copied',
            project_path, exc, project_path / LOCK_FILE_NAME,
        )
        return False


def _shutdown_existing(lock_file: Path, project_path: Optional[Path] = None) -> int:
    """Stop a confirm server left running for this project (idempotent).

    Step 4 always calls this on exit so the page never lingers on its selected
    port. Verifies /api/health ownership before sending graceful /api/shutdown
    or SIGTERM, so stale/copied locks never signal unrelated processes.
    """
    existing = _read_lock(lock_file)
    if not existing:
        logger.info('no confirm server running — nothing to stop')
        return 0
    pid = _lock_pid(existing)
    try:
        port = int(existing.get('port', 0) or 0)
    except (TypeError, ValueError):
        port = 0
    if not _process_alive(pid):
        _clear_lock(lock_file)
        logger.info('confirm server already stopped; cleared stale lock')
        return 0
    owner_project = (project_path or lock_file.parent).resolve()
    if not _verify_confirm_server(owner_project, port, pid):
        return 1
    # Graceful first: the server flushes and releases its own lock.
    if port:
        try:
            req = urllib.request.Request(
                f'http://127.0.0.1:{port}/api/shutdown',
                data=b'{"reason": "step4-cleanup"}',
                headers={'Content-Type': 'application/json'},
                method='POST',
            )
            _urlopen_local(req, timeout=3)
        except OSError:
            pass  # server may already be exiting; fall through to the kill path
    for _ in range(20):  # up to ~2s for the graceful exit to land
        if not _process_alive(pid):
            break
        time.sleep(0.1)
    if _process_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    _clear_lock(lock_file)
    logger.info('confirm server stopped (pid=%s)', pid)
    return 0


def _build_catalogs() -> dict:
    """Return the static catalog set with the canvas list synced live from
    ``config.CANVAS_FORMATS`` — the single source of truth for canvas formats —
    so the confirm page can never drift from the pipeline's real formats. The
    set of formats and their dimensions come from config; four-language labels
    and use text are kept from catalogs.json (with a plain fallback for new ids).
    """
    data = json.loads(_CATALOGS_PATH.read_text(encoding='utf-8'))
    try:
        import config  # scripts/ is on sys.path (injected at import time)
        formats = config.CANVAS_FORMATS
    except (ImportError, AttributeError):  # missing module/attr → static canvas
        return data
    existing = {
        c.get('id'): c
        for c in data.get('canvas', [])
        if isinstance(c, dict) and c.get('id')
    }
    canvas = []
    for cid, fmt in formats.items():
        entry = dict(existing.get(cid, {}))
        entry['id'] = cid
        entry['dim'] = fmt.get('dimensions', entry.get('dim', ''))
        entry['viewbox'] = fmt.get('viewbox', entry.get('viewbox', ''))
        if not entry.get('label'):
            name = fmt.get('name', cid)
            entry['label'] = name
            entry.setdefault('label_zh', name)
            entry.setdefault('label_en', name)
        if not entry.get('use_en') and fmt.get('use_case'):
            entry['use_en'] = fmt['use_case']
        canvas.append(entry)
    data['canvas'] = canvas
    data['canvas_aliases'] = CANVAS_FORMAT_ALIASES
    return data


def _icon_preview_svg(library: str, name: str) -> str:
    """Read a trusted sample SVG from the bundled icon templates."""
    icon_path = _ICON_LIBRARY_DIR / library / f'{name}.svg'
    raw = icon_path.read_text(encoding='utf-8')
    raw = re.sub(r'<\?xml[^>]*>\s*', '', raw)
    raw = re.sub(r'<!--.*?-->\s*', '', raw, flags=re.S)
    return raw.strip()


def _build_icon_previews() -> dict:
    previews = {}
    for library, names in _ICON_PREVIEW_SAMPLES.items():
        items = []
        for name in names:
            try:
                items.append({'name': name, 'svg': _icon_preview_svg(library, name)})
            except OSError as exc:
                logger.warning('icon preview sample missing: %s/%s (%s)', library, name, exc)
        previews[library] = items
    return previews


# --- app --------------------------------------------------------------------

def create_app(
    project_dir: str,
    idle_timeout: int = 900,
    lock_file: Optional[Path] = None,
    server_port: Optional[int] = None,
) -> Flask:
    """Create and configure the Flask app for a given project directory."""
    project_path = Path(project_dir).resolve()
    confirm_dir = project_path / CONFIRM_DIR_NAME

    app = Flask(__name__, static_folder='static', static_url_path='/static')
    app.config['PROJECT_PATH'] = project_path
    app.config['CONFIRM_DIR'] = confirm_dir
    app.config['LOCK_FILE'] = lock_file
    app.config['SERVER_PORT'] = server_port
    app.config['LAST_REQUEST_TIME'] = time.time()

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
        app.config['LAST_REQUEST_TIME'] = time.time()

    def _exit_with_lock_release(code: int = 0) -> None:
        lf = app.config.get('LOCK_FILE')
        if lf is not None:
            _release_lock(lf)
        os._exit(code)

    def _idle_watchdog():
        if idle_timeout <= 0:
            return
        while True:
            time.sleep(10)
            elapsed = time.time() - app.config['LAST_REQUEST_TIME']
            if elapsed > idle_timeout:
                logger.info('idle for %ds, shutting down', idle_timeout)
                _exit_with_lock_release(0)

    watchdog = threading.Thread(target=_idle_watchdog, daemon=True)
    watchdog.start()

    @app.route('/api/shutdown', methods=['POST'])
    def shutdown():
        data = request.get_json(silent=True) or {}
        reason = data.get('reason') or 'shutdown'

        def _stop():
            time.sleep(0.5)  # let HTTP response flush before killing the process
            logger.info('shutting down (%s)', reason)
            _exit_with_lock_release(0)
        threading.Thread(target=_stop, daemon=True).start()
        return jsonify({'status': 'ok'})

    @app.route('/')
    def index():
        return send_from_directory(app.static_folder, 'index.html')

    @app.route('/api/health')
    def health():
        """Expose a cheap readiness probe for the daemon launcher."""
        rec_file = _active_recommendations_path(confirm_dir)
        rec_ok = False
        stage = None
        if rec_file.exists():
            try:
                rec_file, rec_data = _read_active_recommendations(
                    confirm_dir,
                    retries=0,
                )
                rec_ok = True
                stage = _recommendation_stage(rec_data)
            except (OSError, json.JSONDecodeError, ValueError):
                rec_ok = False
        resp = jsonify({
            'status': 'ok',
            'service': 'confirm_ui',
            'pid': os.getpid(),
            'project': str(project_path),
            'recommendations': rec_ok,
            'stage': stage,
            'session': _build_session_state(
                confirm_dir,
                server_port=app.config.get('SERVER_PORT'),
            ),
        })
        resp.headers['Cache-Control'] = 'no-store'
        return resp

    @app.route('/api/session')
    def get_session():
        """Expose the derived template/Strategist wizard state for polling."""
        session = _sync_session_state(
            confirm_dir,
            server_port=app.config.get('SERVER_PORT'),
            event='poll',
        )
        resp = jsonify(session)
        resp.headers['Cache-Control'] = 'no-store'
        return resp

    @app.route('/api/catalogs')
    def get_catalogs():
        """Serve the option universe; canvas is synced live from config.py so
        the static catalogs.json copy can never drift from the real formats."""
        try:
            resp = jsonify(_build_catalogs())
            resp.headers['Cache-Control'] = 'no-store'
            return resp
        except (OSError, json.JSONDecodeError) as exc:
            return jsonify({'error': f'invalid catalogs.json: {exc}'}), 500

    @app.route('/api/icon-previews')
    def get_icon_previews():
        """Serve real sample icons from templates/icons for the icon chooser."""
        resp = jsonify(_build_icon_previews())
        resp.headers['Cache-Control'] = 'no-store'
        return resp

    @app.route('/api/recommendations')
    def get_recommendations():
        """Serve the Strategist-authored recommendations for this project."""
        result_file = confirm_dir / RESULT_NAME
        if (
            _result_stage(result_file) == 'final'
            and not _fresh_template_restart(confirm_dir)
        ):
            return jsonify({
                'error': (
                    'the current run is complete; revise recommendations.stage1.json '
                    '(revision for a new round) before starting another'
                ),
            }), 409
        rec_file = _active_recommendations_path(confirm_dir)
        if not rec_file.exists():
            return jsonify({'error': f'{rec_file.name} not found'}), 404
        try:
            rec_file, data = _read_active_recommendations(confirm_dir)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            return jsonify({
                'error': f'invalid current recommendation file: {exc}',
            }), 400
        rec_stage_number = _recommendation_stage(data)
        if rec_stage_number == 1:
            stage1_error = _stage1_ready_error(confirm_dir)
            if stage1_error:
                return jsonify({
                    'error': f'Stage 1 is not ready: {stage1_error}',
                }), 409
            try:
                template_options, _ = _build_template_options(confirm_dir, recommendation=data)
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                return jsonify({
                    'error': f'invalid template options: {exc}',
                }), 409
            data['template_options'] = template_options
            data = _canvas_recommendations(data)
            data.setdefault('reference_doc', {'value': ''})
            template_required = False
        else:
            stage2_error = _stage2_ready_error(
                project_path,
                confirm_dir,
                rec_file,
            )
            if stage2_error:
                return jsonify({
                    'error': f'Stage 2 is waiting for the confirmed installation: {stage2_error}',
                }), 409
            try:
                template_required = _template_confirmation_required(project_path)
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                return jsonify({
                    'error': f'cannot determine active template mode: {exc}',
                }), 409
        # Later stages render only downstream sections, so fold earlier confirmed
        # choices from result.json back in. An in-run refresh then re-inits from
        # the user's choices instead of catalog defaults.
        if rec_stage_number >= 2 and result_file.exists():
            _merge_confirmed_choices(data, result_file)
        try:
            tag = _primary_language(data)
        except LanguageTagError as exc:
            return jsonify({'error': f'invalid primary_language: {exc}'}), 409
        if _recommendation_locked(data.get('primary_language')):
            data['primary_language']['value'] = tag
        else:
            data['primary_language'] = tag
        if not template_required:
            data.pop('template_application', None)
        if rec_stage_number == 2:
            recommendation_error = _template_stage2_error(
                data,
                template_required=template_required,
            )
            if recommendation_error:
                return jsonify({'error': recommendation_error}), 409
            recommendation_error = _stage2_custom_candidates_error(data)
            if recommendation_error:
                return jsonify({'error': recommendation_error}), 409
            recommendation_error = _stage2_design_directions_error(data)
            if recommendation_error:
                return jsonify({'error': recommendation_error}), 409
            if not _candidate_list(data.get('design_directions')):
                data['design_direction_mode'] = 'unrestricted'
            proactive_values, proactive_error = (
                _resolve_proactive_execution_values(data)
            )
            if proactive_error:
                return jsonify({'error': proactive_error}), 409
            for key, value in proactive_values.items():
                if not _recommendation_locked(data.get(key)):
                    data[key] = {'value': value}
        # Template application is authored by Strategist from the installed
        # workspace and current content. Never expose legacy mode fields as
        # user-facing confirmation controls.
        recommend = data.get('recommend')
        if isinstance(recommend, dict):
            recommend.pop('template_reuse_scope', None)
            recommend.pop('template_adherence', None)
        data.pop('template_reuse_scope', None)
        data.pop('template_adherence', None)
        # The page polls this endpoint after each confirmation until the AI
        # creates the next stage file, so it must never be cached.
        resp = jsonify(data)
        resp.headers['Cache-Control'] = 'no-store'
        return resp

    @app.route('/api/confirm', methods=['POST'])
    def confirm():
        """Persist the user's final choices to result.json for the AI to read."""
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({'error': 'invalid payload'}), 400
        confirm_dir.mkdir(parents=True, exist_ok=True)
        result = dict(payload)
        template_selection_payload = result.pop('template_selection', None)
        result_file = confirm_dir / RESULT_NAME
        raw_stage = result.get('stage')
        stage = _stage_key(raw_stage)
        if raw_stage is not None and stage is None:
            return jsonify({'error': 'invalid confirmation stage'}), 400
        try:
            rec_file, current_recommendations = _read_active_recommendations(
                confirm_dir,
            )
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            return jsonify({
                'error': (
                    'cannot confirm without valid current recommendations: '
                    f'{exc}'
                ),
            }), 409
        rec_stage_number = _recommendation_stage(current_recommendations)
        stage1_sha256 = (
            _json_sha256(current_recommendations) if rec_stage_number == 1
            else _stage1_sha256(confirm_dir)
        )
        selection_receipt = None
        selection_file = confirm_dir / TEMPLATE_SELECTION_NAME
        write_selection = False
        if rec_stage_number == 1:
            stage1_error = _stage1_ready_error(confirm_dir)
            if stage1_error:
                return jsonify({
                    'error': f'Stage 1 is not ready: {stage1_error}',
                }), 409
            if not isinstance(template_selection_payload, dict):
                return jsonify({
                    'error': (
                        'Stage 1 payload must include template_selection with '
                        'mode and selection_keys'
                    ),
                }), 400
            try:
                template_options, template_candidates = _build_template_options(
                    confirm_dir,
                    recommendation=current_recommendations,
                )
                if result.pop('options_sha256', None) != template_options['options_sha256']:
                    return jsonify({'error': 'Stage 1 options changed; reload the page'}), 409
                selection_receipt = _resolve_template_confirmation(
                    template_selection_payload,
                    template_candidates,
                    template_options['options_sha256'],
                    project_path,
                )
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                return jsonify({
                    'error': f'invalid Stage 1 template selection: {exc}',
                }), 400
            template_required = selection_receipt['mode'] == 'templates'
            write_selection = True

        else:
            if template_selection_payload is not None:
                return jsonify({
                    'error': 'template_selection is accepted only in Stage 1',
                }), 400
            if ('selection_sha256' in result
                    and result['selection_sha256'] != current_recommendations['selection_sha256']):
                return jsonify({'error': 'Stage 1 selection_sha256 changed; reload the page'}), 409
            stage2_error = _stage2_ready_error(
                project_path,
                confirm_dir,
                rec_file,
            )
            if stage2_error:
                return jsonify({
                    'error': f'Stage 2 is waiting for the confirmed installation: {stage2_error}',
                }), 409
            try:
                template_required = _template_confirmation_required(project_path)
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                return jsonify({
                    'error': f'cannot determine active template mode: {exc}',
                }), 409
            if not template_required:
                current_recommendations.pop('template_application', None)
        stage_error = _submission_stage_error(
            confirm_dir,
            stage,
            recommendations_file=rec_file,
            recommendations=current_recommendations,
            template_required=template_required,
        )
        if stage_error:
            return jsonify({'error': stage_error}), 409
        try:
            if 'canvas' in result:
                result['canvas'] = _canvas_value(result['canvas'])
            if rec_stage_number == 1:
                current_recommendations = _canvas_recommendations(current_recommendations)
                default_canvas = _recommended(current_recommendations, 'canvas', None)
                if default_canvas is not None:
                    result.setdefault('canvas', default_canvas)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        previous_result = {}
        if rec_stage_number >= 2:
            try:
                previous_result = _read_result_object(result_file)
            except (OSError, ValueError) as exc:
                return jsonify({'error': f'cannot read the Stage 1 result: {exc}'}), 409
        try:
            if rec_stage_number == 1:
                tag = _primary_language(current_recommendations)
                if 'primary_language' in result and not _recommendation_locked(
                    current_recommendations.get('primary_language')
                ):
                    tag = _primary_language(result)
                result.setdefault('reference_doc', _text_recommendation(current_recommendations, 'reference_doc'))
            else:
                tag = _primary_language(previous_result)
                for key in _STAGE1_CONTRACT_KEYS:
                    if key in previous_result:
                        result[key] = previous_result[key]
                result['reference_doc'] = previous_result.get('reference_doc', '')
            result['primary_language'] = tag
        except LanguageTagError as exc:
            return jsonify({'error': f'invalid primary_language: {exc}'}), 400
        if rec_stage_number == 2:
            result.pop('recommend', None)
            result.pop('suggestions', None)
            proactive_defaults, proactive_recommendation_error = (
                _resolve_proactive_execution_values(current_recommendations)
            )
            if proactive_recommendation_error:
                return jsonify({
                    'error': proactive_recommendation_error,
                }), 409
            proactive_result_error = _normalize_proactive_execution_result(
                result,
                proactive_defaults,
            )
            if proactive_result_error:
                return jsonify({'error': proactive_result_error}), 400
        locked_values = _apply_locked_recommendations(
            result,
            current_recommendations,
            previous_result,
        )
        if not isinstance(result['reference_doc'], str):
            return jsonify({'error': 'reference_doc must be a string'}), 400
        result['reference_doc'] = result['reference_doc'].strip()
        if rec_stage_number == 2:
            try:
                # Earlier sessions may have stored the user's original alias.
                if 'canvas' in result:
                    result['canvas'] = _canvas_value(result['canvas'])
                _normalize_final(result, current_recommendations)
            except ValueError as exc:
                return jsonify({'error': str(exc)}), 400
            solution_error = _stage2_solution_error(
                result,
                recommendations=current_recommendations,
                main_language=tag,
            )
            if solution_error:
                return jsonify({'error': solution_error}), 400
            _persist_constraints(result)
        else:
            _normalize_custom_selections(result)
            custom_error = _custom_selection_error(result)
            if custom_error:
                return jsonify({'error': custom_error}), 400
        # Formula realization is Executor-owned. Accept the retired field from
        # older recommendations/clients, but never persist it in a new receipt.
        result.pop('formula_policy', None)
        locked_values.pop('formula_policy', None)
        if rec_stage_number == 1 or not template_required:
            result.pop('template_application', None)
            locked_values.pop('template_application', None)
        result.pop('template_reuse_scope', None)
        result.pop('template_adherence', None)
        if stage == 'stage1':
            result['stage'] = 'stage1'
            result['status'] = 'stage1-confirmed'
            if locked_values:
                result[_LOCKED_RECOMMENDATIONS_KEY] = locked_values
        else:
            result.pop(_LOCKED_RECOMMENDATIONS_KEY, None)
            result['stage'] = 'final'
            result['status'] = 'confirmed'
        if _stage1_sha256(confirm_dir) != stage1_sha256:
            return jsonify({'error': 'Stage 1 recommendations changed; reload the page'}), 409
        result['stage1_sha256'] = stage1_sha256
        result['selection_sha256'] = (
            selection_receipt['selection_sha256'] if selection_receipt is not None
            else previous_result['selection_sha256']
        )
        result['confirmed_at'] = time.strftime('%Y-%m-%dT%H:%M:%S')
        if write_selection and selection_receipt is not None:
            _write_json_atomic(selection_file, selection_receipt)
        _write_json_atomic(result_file, result)
        _sync_session_state(
            confirm_dir,
            server_port=app.config.get('SERVER_PORT'),
            event=f'{result["stage"]}-submitted',
        )
        logger.info('%s confirmation written to %s', result['stage'], result_file)
        return jsonify({'status': 'ok'})

    return app


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='PPT Master template and Strategist confirmation UI',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('project_dir', help='Path to project directory')
    parser.add_argument(
        '--port', type=int, default=None,
        help=f'Exact port to listen on (default: first free port from {DEFAULT_PORT})',
    )
    parser.add_argument('--no-browser', action='store_true', help='Do not auto-open browser')
    parser.add_argument(
        '--daemon', action='store_true',
        help='Start the server in the background; combine with --wait to block until confirmation',
    )
    parser.add_argument(
        '--wait', action='store_true',
        help='With --daemon, wait until the active result.json stage is written',
    )
    parser.add_argument(
        '--wait-only', action='store_true',
        help='Attach to the confirm server for this project and wait for an '
             'already-open page to write the requested receipt. If it is '
             'already persisted, return without recovery; otherwise recover a '
             'dead server on the recorded/default port so browser polling can resume.',
    )
    parser.add_argument(
        '--wait-stage', default='final', metavar='{stage1,final}',
        help='Wait for this result.json stage (default: final). Use stage1 '
             'after opening the combined template/communication page.',
    )
    parser.add_argument(
        '--wait-timeout', type=int, default=WAIT_TIMEOUT_DEFAULT,
        help=f'Seconds the wait caller blocks before returning (default: {WAIT_TIMEOUT_DEFAULT}; '
             '0 = no limit). Kept under the caller\'s tool timeout; the detached server lives on.',
    )
    parser.add_argument(
        '--timeout', type=int, default=900,
        help='Server idle timeout in seconds (default: 900; 0 = disabled)',
    )
    parser.add_argument(
        '--shutdown', action='store_true',
        help='Stop a confirm server left running for this project, then exit '
             '(idempotent). Run at the end of Step 4 so the page never lingers '
             'on its selected port before live preview starts.',
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format='[%(asctime)s] [%(levelname)s] confirm_ui: %(message)s',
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
    if not project_path.is_dir():
        logger.error('%s is not a directory', project_path)
        return 1
    wait_stage = _stage_key(str(args.wait_stage).strip().lower())
    if wait_stage not in {'stage1', 'final'}:
        logger.error('--wait-stage must be stage1 or final')
        return 2

    # Step 4 cleanup: stop any lingering confirm server and exit. Independent of
    # recommendation files (the page may never have been confirmed).
    if args.shutdown:
        return _shutdown_existing(project_path / LOCK_FILE_NAME)

    # Staged wait: attach to the server launched by --daemon and block until
    # the page writes the requested Strategist receipt.
    if args.wait_only:
        lock_file = project_path / LOCK_FILE_NAME
        confirm_dir = project_path / CONFIRM_DIR_NAME
        result_file = confirm_dir / RESULT_NAME
        wait_status = _wait_result_status(result_file, wait_stage)
        if wait_status is not None:
            return wait_status
        if wait_stage == 'stage1':
            readiness_error = _stage1_ready_error(confirm_dir)
        else:
            recommendations_file = _active_recommendations_path(confirm_dir)
            readiness_error = _stage2_ready_error(
                project_path,
                confirm_dir,
                recommendations_file,
            )
        if readiness_error:
            logger.error(
                'confirmation stage=%s is not ready: %s',
                wait_stage,
                readiness_error,
            )
            return 1
        if not _live_lock(lock_file):
            launch_error = _confirmation_launch_error(confirm_dir)
            if launch_error:
                logger.error('%s', launch_error)
                return 1
            exact_port = args.port is not None
            recovery_port = (
                args.port
                if exact_port
                else _preferred_recovery_port(lock_file, DEFAULT_PORT)
            )
            try:
                _, actual_port, _ = _launch_background_server(
                    project_path,
                    preferred_port=recovery_port,
                    exact_port=exact_port,
                    idle_timeout=args.timeout,
                    open_browser=False,
                )
            except (OSError, RuntimeError) as exc:
                logger.error('%s', exc)
                return 1
            if actual_port != recovery_port and not args.no_browser:
                open_preview_browser(_server_url(actual_port), logger=logger)
            logger.info(
                'recovered confirm UI for wait-only at %s; the browser polling should resume',
                _server_url(actual_port),
            )
        return _wait_only_for_result(
            result_file,
            lock_file,
            args.wait_timeout,
            wait_stage,
        )

    confirm_dir = project_path / CONFIRM_DIR_NAME
    launch_error = _confirmation_launch_error(confirm_dir)
    if launch_error:
        logger.error('%s', launch_error)
        return 1

    if args.daemon:
        lock_file = project_path / LOCK_FILE_NAME
        existing = _read_lock(lock_file)
        existing_pid = _lock_pid(existing)
        if existing:
            if existing_pid != os.getpid() and _process_alive(existing_pid):
                existing_port = existing.get('port', '?')
                logger.error(
                    'confirm UI is already running for this project '
                    '(pid=%s, port=%s). Open http://%s:%s',
                    existing_pid, existing_port, PUBLIC_HOST, existing_port,
                )
                return 1
            _clear_lock(lock_file)

        confirm_dir = project_path / CONFIRM_DIR_NAME
        result_file = confirm_dir / RESULT_NAME
        expected_stage = _expected_result_stage(confirm_dir)
        try:
            proc, port, _ = _launch_background_server(
                project_path,
                preferred_port=args.port if args.port is not None else DEFAULT_PORT,
                exact_port=args.port is not None,
                idle_timeout=args.timeout,
                open_browser=not args.no_browser,
            )
        except (OSError, RuntimeError) as exc:
            logger.error('%s', exc)
            return 1
        if args.wait:
            return _wait_for_result(
                result_file,
                proc,
                args.wait_timeout,
                expected_stage,
            )
        return 0

    try:
        port = args.port if args.port is not None else _find_free_port(DEFAULT_PORT)
    except (OSError, RuntimeError) as exc:
        logger.error('Cannot open a local Confirm UI port: %s', exc)
        return 1

    # Per-project mutual exclusion: refuse duplicate launches. Stale locks
    # (dead pid) are overwritten by _claim_lock.
    lock_file = project_path / LOCK_FILE_NAME
    existing = _claim_lock(lock_file, port)
    if existing:
        existing_pid = existing.get('pid', '?')
        existing_port = existing.get('port', '?')
        logger.error(
            'confirm UI is already running for this project '
            '(pid=%s, port=%s). Open http://%s:%s, or run: kill %s',
            existing_pid, existing_port, PUBLIC_HOST, existing_port, existing_pid,
        )
        return 1
    atexit.register(_release_lock, lock_file)

    def _on_sigterm(signum: int, _frame) -> None:
        logger.info('received signal %s, exiting', signum)
        sys.exit(0)
    try:
        signal.signal(signal.SIGTERM, _on_sigterm)
    except (ValueError, OSError):
        pass

    app = create_app(
        str(project_path),
        idle_timeout=args.timeout,
        lock_file=lock_file,
        server_port=port,
    )

    url = _server_url(port)
    if not args.no_browser:
        _open_browser_async(url)

    logger.info('running at %s', url)
    logger.info('project: %s', project_path)
    logger.info('idle timeout: %ds (0 = disabled)', args.timeout)
    app.run(host=PUBLIC_HOST, port=port, debug=False)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
