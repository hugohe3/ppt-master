#!/usr/bin/env python3
"""
PPT Master - SVG Selection Scope

Describe annotated SVG subtrees, verify local revisions and restore the
original slides from a single Live Preview snapshot.

Usage:
    Import from svg_editor.scope or use check_annotations.py.

Examples:
    verify_project_scope(Path("projects/demo"), slide="01.svg")

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import hashlib
import json
import time
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from collections.abc import Iterable
from copy import deepcopy
from pathlib import Path

from delivery_artifacts import utc_timestamp, write_atomic_json
from slide_roster import discover_slide_svgs
from svg_write_guard import guarded_svg_batch, reject_svg_symlinks
from svg_xml import is_svg_element, parse_expansion_svg

from .annotations import (
    element_fragment_ids,
    is_temp_id,
    parse_annotations,
    strip_unused_temp_ids,
)

_SNAPSHOT = 'live_preview/scope_snapshot.json'
_AUDIT = 'live_preview/annotations.jsonl'
_GEOMETRY = ('x', 'y', 'width', 'height', 'cx', 'cy', 'r', 'transform')


def _sha(source: bytes) -> str:
    return hashlib.sha256(source).hexdigest()


def _tag(elem: ET.Element) -> str:
    return elem.tag.rsplit('}', 1)[-1] if isinstance(elem.tag, str) else 'markup'


def _slide_path(project: Path, name: str) -> Path:
    """Check both request parameters and names read back from runtime files."""
    if (not isinstance(name, str) or not name.endswith('.svg')
            or any(c in name for c in ('/', '\\', '..', ':', '\0'))):
        raise ValueError('Invalid slide name. Use a filename such as 01.svg.')
    path = project / 'svg_output' / name
    reject_svg_symlinks(path)
    return path


def _slides(project: Path, slide: str | None) -> list[Path]:
    directory = project / 'svg_output'
    reject_svg_symlinks(directory)
    if not directory.is_dir():
        raise FileNotFoundError(f'Expected a project with svg_output/: {project}')
    if slide is not None:
        return [_slide_path(project, slide)]
    return [_slide_path(project, p.name) for p in discover_slide_svgs(directory)]


def _animation_rows(data: object, slide: str) -> list[dict]:
    """Read native groups, Morph endpoints and explicit effect lists for one slide."""
    names = (slide, Path(slide).stem)
    rows = []

    def add(target: object, trigger: object = None) -> None:
        row = {k: v for k, v in (('target', target), ('trigger_shape', trigger))
               if isinstance(v, str) and v}
        if row and row not in rows:
            rows.append(row)

    def visit(node: object, group: str | None = None) -> None:
        if isinstance(node, list):
            for entry in node:
                visit(entry, group)
        elif isinstance(node, dict):
            if any(node[k] not in names for k in ('slide', 'file', 'slide_name', 'slide_id') if k in node):
                return
            target = node.get('target', group)
            if 'effects' not in node or 'trigger_shape' in node:
                add(target, node.get('trigger_shape'))
            groups = node.get('groups')
            if isinstance(groups, dict):
                for key, config in groups.items():
                    visit(config, key)
            for key in ('effects', 'animations', 'sequence'):
                if key in node:
                    child = node[key]
                    if isinstance(child, dict):
                        child = child.get(slide, child.get(Path(slide).stem, child))
                    visit(child, target)

    pages = data.get('slides', data) if isinstance(data, dict) else data
    if isinstance(pages, dict):
        for name, page in pages.items():
            if name in names:
                visit(page)
            morph = page.get('morph') if isinstance(page, dict) else None
            if isinstance(morph, dict) and isinstance(morph.get('pairs'), dict):
                for pair in morph['pairs'].values():
                    if isinstance(pair, dict):
                        if name in names:
                            add(pair.get('to'))
                        if morph.get('from') in names:
                            add(pair.get('from'))
        if pages is data and not any(name in pages for name in names):
            visit(pages)
    else:
        for page in pages:
            if isinstance(page, dict) and page.get('name', slide) in names:
                visit(page)
    return rows


def _animations(project: Path, warnings: list[str]) -> object:
    path = project / 'animations.json'
    try:
        reject_svg_symlinks(path)
        data = json.loads(path.read_text(encoding='utf-8'))
        pages = data.get('slides', data) if isinstance(data, dict) else data
        if not isinstance(pages, (dict, list)):
            raise ValueError('Expected an object or list of slides')
        return data
    except FileNotFoundError:
        return {}
    except (ValueError, OSError, RecursionError) as exc:
        warnings.append(f'Could not read animations.json: {exc}')
        return {}


def _animation_ids(refs: Iterable) -> set[str]:
    ids = set()
    for ref in ([refs] if isinstance(refs, (str, dict)) else refs):
        if isinstance(ref, str):
            ids.add(ref)
        elif isinstance(ref, dict):
            ids.update(ref[k] for k in ('target', 'trigger_shape') if isinstance(ref.get(k), str))
    return ids


class _Definitions:
    """Trace references from each side through chained definitions, including cycles."""

    def __init__(self, root: ET.Element, selected: set[ET.Element]) -> None:
        self.owners = {}
        self.refs = {}
        inside = set()
        for parent in root.iter():
            if not is_svg_element(parent, 'defs'):
                continue
            for entry in parent:
                self.refs[entry] = set()
                for elem in entry.iter():
                    inside.add(elem)
                    if elem.get('id'):
                        self.owners[elem.get('id')] = entry
                    self.refs[entry].update(element_fragment_ids(elem))
        self.target = self.used_by(selected - inside)
        self.other = self.used_by(set(root.iter()) - inside - selected)

    def used_by(self, elements: Iterable[ET.Element]) -> set[str]:
        pending = [ref for elem in elements for ref in element_fragment_ids(elem)]
        seen = set()
        while pending:
            ref = pending.pop()
            if ref in self.owners and ref not in seen:
                seen.add(ref)
                pending.extend(self.refs[self.owners[ref]])
        return seen


def _preview_xml(elem: ET.Element) -> str:
    preview = deepcopy(elem)
    preview.tail = None
    for image in preview.iter():
        if not is_svg_element(image, 'image'):
            continue
        for key, value in image.attrib.items():
            if (key.rsplit('}', 1)[-1] == 'href' and len(value) > 256
                    and value.lstrip()[:5].lower() == 'data:'):
                header = value[:100].partition(',')[0]
                image.set(key, f'{header},[truncated]')
    return ET.tostring(preview, encoding='unicode')


def _summary(elem: ET.Element) -> dict:
    return {
        'element_id': elem.get('id', ''), 'tag': _tag(elem),
        'geometry': {k: elem.get(k) for k in _GEOMETRY if k in elem.attrib},
        'text_preview': ' '.join(''.join(elem.itertext()).split())[:60],
    }


def _context(path: Path, animations: object, *, pending_only: bool = False) -> dict | None:
    source = path.read_bytes()
    root = parse_expansion_svg(source, preserve_markup=True)
    targets = [e for e in root.iter() if e.get('data-edit-target') == 'true']
    if pending_only and not targets:
        return None
    parents = {child: parent for parent in root.iter() for child in parent}
    selected = {node for e in targets for node in e.iter()}
    defs = _Definitions(root, selected)
    rows = _animation_rows(animations, path.name)
    siblings = set(root)
    details = []
    for elem, annotation in zip(targets, parse_annotations(root)):
        chain = []
        parent = parents.get(elem)
        if parent is not None:
            siblings.update(parent)
        while parent is not None:
            chain.append(parent)
            parent = parents.get(parent)
        chain.reverse()
        groups = []
        markers = []
        for node in [*chain, *elem.iter()]:
            attrs = {k: v for k, v in node.attrib.items() if k.startswith(('data-pptx-', 'data-native-'))}
            if node in chain and is_svg_element(node, 'g'):
                pptx = {k: v for k, v in attrs.items() if k.startswith('data-pptx-')}
                groups.append({'id': node.get('id', ''), **pptx})
            if attrs:
                markers.append({'element_id': node.get('id', ''), 'tag': _tag(node), **attrs})
        eid = annotation['element_id']
        addresses = {eid, *(group['id'] for group in groups)}
        details.append({
            **annotation, 'is_temp_id': is_temp_id(eid), 'ancestors': groups,
            'xml': _preview_xml(elem), 'referenced_defs': sorted(defs.used_by(elem.iter())),
            'native_markers': markers,
            'animation_refs': [row for row in rows if addresses.intersection(row.values())],
        })
    shared = sorted(defs.target & defs.other)
    siblings.difference_update(selected)
    return {
        'slide': path.name, 'path': path.resolve().as_posix(), 'source_sha256': _sha(source),
        'targets': details,
        'siblings_summary': [_summary(e) for e in root.iter() if e in siblings
                             and isinstance(e.tag, str) and not is_svg_element(e, 'defs')],
        'shared_defs': shared,
        'warnings': ['Clone shared definitions under new IDs before restyling the selection.'] if shared else [],
    }


def extract_slide_scope_context(svg_path: Path) -> dict:
    """Read one standalone SVG or a slide inside a project."""
    path = Path(svg_path).absolute()
    reject_svg_symlinks(path)
    if path.suffix != '.svg':
        raise ValueError('Expected an .svg file')
    project = path.parent.parent if path.parent.name == 'svg_output' else path.parent
    warnings = []
    page = _context(path, _animations(project, warnings))
    page['warnings'].extend(warnings)
    return page


def extract_project_scope_context(project_dir: Path, *, slide: str | None = None) -> dict:
    """Describe submitted annotations in roster order, never staged browser edits."""
    project = Path(project_dir).absolute()
    warnings = []
    if project.is_file():
        if slide is not None:
            raise ValueError('Use --slide with a project directory')
        pages = [extract_slide_scope_context(project)]
    else:
        paths = _slides(project, slide)
        animations = _animations(project, warnings)
        pages = []
        for path in paths:
            page = _context(path, animations, pending_only=slide is None)
            if page is not None:
                pages.append(page)
    return {'status': 'ok', 'slides': pages, 'warnings': warnings}


def _issue(kind: str, eid: str, detail: str) -> dict:
    return {'kind': kind, 'element_id': eid, 'detail': detail}


def _text(parent: ET.Element, value: str | None) -> str:
    """Ignore container indentation but preserve whitespace in text runs."""
    if value and (value.strip() or _tag(parent) in ('text', 'tspan', 'textPath', 'a')
                  or parent.get('{http://www.w3.org/XML/1998/namespace}space') == 'preserve'):
        return value
    return ''


def _signature(elem: ET.Element) -> tuple:
    """Compare expanded XML names and unordered attributes. Tails belong to the parent."""
    return (elem.tag, tuple(sorted(elem.items())), _text(elem, elem.text),
            tuple((_signature(child), _text(elem, child.tail)) for child in elem))


def _match_children(old: ET.Element, new: ET.Element) -> dict[ET.Element, ET.Element]:
    """Match IDs first and anchor anonymous siblings by content before pairing edits."""
    by_id = {e.get('id'): e for e in new if e.get('id')}
    pairs = {e: by_id[e.get('id')] for e in old if e.get('id') in by_id}
    unnamed = [e for e in old if not e.get('id')]
    candidates = [e for e in new if not e.get('id')]
    if not unnamed or not candidates:
        return pairs

    # A changed selection can be nested under an anonymous group. An added
    # group of the same type must not displace that parent.
    owners = {node.get('id'): e for e in candidates for node in e.iter() if node.get('id')}
    taken = set()
    for child in unnamed:
        for node in child.iter():
            match = owners.get(node.get('id'))
            if match is not None and match not in taken and child.tag == match.tag:
                pairs[child] = match
                taken.add(match)
                break

    # A target may become identical to an adjacent anonymous sibling. Keep
    # exact positional matches first when there was no insertion or deletion.
    if len(unnamed) == len(candidates):
        for child, match in zip(unnamed, candidates):
            if child not in pairs and match not in taken and _signature(child) == _signature(match):
                pairs[child] = match
                taken.add(match)
    for key in (_signature, lambda e: e.tag):
        available = defaultdict(deque)
        for child in candidates:
            if child not in taken:
                available[key(child)].append(child)
        for child in unnamed:
            if child not in pairs and (matches := available[key(child)]):
                pairs[child] = matches.popleft()
                taken.add(pairs[child])
    return pairs


class _ScopeGuard:
    """Compare the protected skeleton recursively, stopping at authorized subtree roots."""

    def __init__(self, root: ET.Element, targets: set[str], retained: set[str], additions: bool) -> None:
        self.targets = targets
        self.additions = additions
        self.issues = []
        self.remaining = set()
        self.ids = {e: e.get('id', '') for e in root.iter()}
        selected = {node for e, eid in self.ids.items() if eid in targets for node in e.iter()}
        self.defs = _Definitions(root, selected)
        self.embedded = {owner: ref for ref, owner in self.defs.owners.items()
                         if owner in selected and ref in self.defs.other}
        # Normalize only removals authorized by the editor, never additions or
        # renumbering. Keep the original addresses for diagnostics.
        strip_unused_temp_ids(root, retained | targets)
        # Clearing a submitted annotation may also drop its generated ID.
        for elem, eid in self.ids.items():
            if eid in targets and eid not in retained and is_temp_id(eid):
                elem.attrib.pop('id', None)

    def _report(self, kind: str, elem: ET.Element, detail: str) -> None:
        eid = self.ids.get(elem) or elem.get('id') or f'<{_tag(elem)}>'
        self.issues.append(_issue(kind, eid, detail))

    def _definition(self, old: ET.Element, new: ET.Element | None) -> None:
        if new is not None and _signature(old) == _signature(new):
            return
        ids = {self.ids[e] for e in old.iter()}
        target = bool(ids & self.defs.target)
        outside = bool(ids & self.defs.other)
        if target and not outside:
            return
        kind = 'shared-def-mutated' if target else 'out-of-scope-def-mutated'
        self._report(kind, old, 'Protected definition changed or disappeared. Clone it under a new ID.')

    def compare(self, old: ET.Element, new: ET.Element) -> None:
        # A target group can contain definitions used outside its subtree.
        # Check those by reference even if the whole group was deleted.
        if self.embedded:
            owners = _Definitions(new, set()).owners
            for entry, ref in self.embedded.items():
                self._definition(entry, owners.get(ref))
        self._compare_node(old, new)

    def _compare_node(self, old: ET.Element, new: ET.Element) -> None:
        if self.ids[old] in self.targets:
            return
        if (old.tag != new.tag or old.attrib != new.attrib
                or _text(old, old.text) != _text(new, new.text)):
            self._report('out-of-scope-modified', old, 'Tag, attributes or text changed.')
        pairs = _match_children(old, new)
        taken = set(pairs.values())
        # A removed permanent ID is an attribute edit when its original
        # element is still present in the same slot.
        if len(old) == len(new):
            for child, match in zip(old, new):
                if (child not in pairs and match not in taken and self.ids[child] not in self.targets
                        and child.tag == match.tag and child.get('id') != match.get('id')):
                    pairs[child] = match
                    taken.add(match)
        expected = [pairs[e] for e in old if e in pairs and self.ids[e] not in self.targets]
        expected_set = set(expected)
        actual = [e for e in new if e in expected_set]
        reordered = {e for e, other in zip(expected, actual) if e is not other}
        for child in old:
            match = pairs.get(child)
            if _text(old, child.tail) != _text(old, match.tail if match is not None else None):
                self._report('out-of-scope-modified', old, 'Text following a child changed.')
            if is_svg_element(old, 'defs'):
                self._definition(child, match)
                continue
            if self.ids[child] in self.targets:
                if match is not None and match.get('data-edit-target') == 'true':
                    self.remaining.add(self.ids[child])
                continue
            if match is None:
                if is_svg_element(child, 'defs'):
                    for entry in child:
                        self._definition(entry, None)
                else:
                    self._report('out-of-scope-deleted', child, 'Element removed or moved to another parent.')
                continue
            if match in reordered:
                self._report('out-of-scope-reordered', child, 'Sibling order changed.')
            self._compare_node(child, match)
        for child in new:
            if child in taken:
                continue
            if is_svg_element(old, 'defs') or is_svg_element(child, 'defs'):
                if _text(new, child.tail):
                    self._report('out-of-scope-modified', old, 'Text following a definition changed.')
                continue
            can_add = self.additions and (is_svg_element(old, 'svg') or is_svg_element(old, 'g'))
            if not can_add or _text(new, child.tail):
                self._report('out-of-scope-added', child, 'New element outside the selection.')


def _index_ids(root: ET.Element) -> dict[str, ET.Element]:
    ids = {}
    for elem in root.iter():
        eid = elem.get('id')
        if eid:
            if eid in ids:
                raise ValueError(f'Duplicate SVG id: {eid}. Use unique IDs before verifying.')
            ids[eid] = elem
    return ids


def verify_scope_diff(
    before_bytes: bytes, after_bytes: bytes, target_ids: Iterable[str], *,
    allow_additions: bool = False, animation_refs: Iterable | None = None,
) -> dict:
    """Check exactly the supplied XML bytes without reading project state."""
    targets = {target_ids} if isinstance(target_ids, str) else set(target_ids)
    result = {
        'status': 'error', 'before_sha256': _sha(before_bytes), 'after_sha256': _sha(after_bytes),
        'targets_count': len(targets), 'targets_modified': 0, 'targets_unchanged': 0,
        'out_of_scope_count': 0, 'violations': [], 'integrity_warnings': [],
    }
    try:
        old = parse_expansion_svg(before_bytes, preserve_markup=True)
        new = parse_expansion_svg(after_bytes, preserve_markup=True)
        before = _index_ids(old)
        after = _index_ids(new)
        if targets - before.keys():
            raise ValueError(f'Target IDs missing from the original slide: {sorted(targets - before.keys())}')
        unchanged = sum(_signature(before[eid]) == _signature(after[eid]) for eid in targets & after.keys())
        result['targets_unchanged'] = unchanged
        result['targets_modified'] = len(targets) - unchanged
        motion = _animation_ids(animation_refs or ())
        guard = _ScopeGuard(old, targets, set(after) | motion, allow_additions)
        guard.compare(old, new)
        guard.remaining.update(eid for eid in targets & after.keys()
                               if after[eid].get('data-edit-target') == 'true')
        for eid in sorted(guard.remaining):
            result['integrity_warnings'].append(_issue(
                'remaining-annotation', eid, 'Selection still carries a pending annotation.',
            ))
    except (ET.ParseError, ValueError, RecursionError) as exc:
        result['error'] = str(exc)
        return result

    issues = guard.issues
    result['out_of_scope_count'] = len(issues)
    references = {ref for elem in new.iter() for ref in element_fragment_ids(elem)}
    for ref in sorted(references - after.keys()):
        issues.append(_issue('dangling-ref', ref, 'Local SVG reference has no matching ID.'))
    for ref in sorted(motion - after.keys()):
        issues.append(_issue('broken-animation-ref', ref, 'Animation target or trigger is missing.'))
    result['violations'] = issues
    result['status'] = 'violations' if issues else 'ok'
    return result


def _receipt(name: str, entry: dict) -> dict:
    return {'slide': name, 'source_sha256': entry['source_sha256'], 'target_ids': entry['target_ids']}


def capture_scope_snapshot(project_dir: Path, *, slide: str | None = None) -> dict:
    """Atomically capture the selected pending slides, keeping the last nonempty snapshot."""
    project = Path(project_dir).absolute()
    snapshot = project / _SNAPSHOT
    reject_svg_symlinks(snapshot)
    warnings = []
    animations = _animations(project, warnings)
    pages = {}
    for path in _slides(project, slide):
        source = path.read_bytes()
        root = parse_expansion_svg(source)
        annotations = parse_annotations(root)
        if not annotations:
            continue
        ids = _index_ids(root)
        targets = [a['element_id'] for a in annotations]
        if not all(targets):
            raise ValueError(f'{path.name}: assign an ID to every annotated element before capturing.')
        pages[path.name] = {
            'source_sha256': _sha(source), 'source': source.decode('utf-8'),
            'target_ids': targets, 'annotations': annotations,
            'animation_refs': [r for r in _animation_rows(animations, path.name)
                               if ids.keys() & r.values()],
        }
    if pages:
        write_atomic_json(snapshot, {'version': 1, 'captured_at': utc_timestamp(), 'slides': pages})
    elif snapshot.exists():
        warnings.append('No pending annotations selected. The previous snapshot was left intact.')
    return {'status': 'ok', 'slides': [_receipt(k, v) for k, v in pages.items()], 'warnings': warnings}


def _snapshot_pages(project: Path, slide: str | None) -> list[tuple[Path, dict, bytes]]:
    """Validate the entire selection before allowing any writes."""
    path = project / _SNAPSHOT
    reject_svg_symlinks(path)
    if slide is not None:
        _slide_path(project, slide)
    if not path.is_file():
        raise FileNotFoundError('No scope snapshot. Run --snapshot before editing the annotated slides.')
    data = json.loads(path.read_text(encoding='utf-8'))
    pages = data.get('slides') if isinstance(data, dict) else None
    if not isinstance(pages, dict) or not pages or data.get('version') != 1:
        raise ValueError('Invalid scope snapshot. Capture a new snapshot from the original slides.')
    if slide is not None and slide not in pages:
        raise FileNotFoundError(f'Slide not present in scope snapshot: {slide}')
    result = []
    for name in ([slide] if slide is not None else pages):
        page = pages[name]
        svg = _slide_path(project, name)
        if not isinstance(page, dict) or not isinstance(page.get('source'), str):
            raise ValueError(f'Invalid scope snapshot for {name}')
        source = page['source'].encode('utf-8')
        if _sha(source) != page.get('source_sha256'):
            raise ValueError(f'Scope snapshot digest mismatch for {name}')
        annotations = parse_annotations(parse_expansion_svg(source))
        targets = [a['element_id'] for a in annotations]
        if (not targets or not all(targets) or targets != page.get('target_ids')
                or not isinstance(page.get('animation_refs'), list)):
            raise ValueError(f'Invalid scope snapshot metadata for {name}')
        result.append((svg, page, source))
    return result


def verify_project_scope(
    project_dir: Path, *, slide: str | None = None, allow_additions: bool = False,
) -> dict:
    """Verify all requested baselines, including saved and current animation addresses."""
    project = Path(project_dir).absolute()
    warnings = []
    animations = _animations(project, warnings)
    pages = []
    for path, page, source in _snapshot_pages(project, slide):
        refs = _animation_ids(page['animation_refs'])
        refs.update(_animation_ids(_animation_rows(animations, path.name)))
        try:
            result = verify_scope_diff(
                source, path.read_bytes(), page['target_ids'],
                allow_additions=allow_additions, animation_refs=refs,
            )
        except OSError as exc:
            result = {'status': 'error', 'error': str(exc)}
        pages.append({'slide': path.name, **result})
    statuses = {p['status'] for p in pages}
    status = 'error' if 'error' in statuses else 'violations' if 'violations' in statuses else 'ok'
    return {'status': status, 'slides': pages, 'warnings': warnings}


def rollback_project_scope(
    project_dir: Path, *, slide: str | None = None, force: bool = False,
) -> dict:
    """Restore the exact captured bytes. Force republishes even an unchanged slide."""
    project = Path(project_dir).absolute()
    audit = project / _AUDIT
    reject_svg_symlinks(audit)
    plans, pages, records = [], [], []
    for path, page, source in _snapshot_pages(project, slide):
        current = path.read_bytes()
        if force or current != source:
            plans.append((path, current, source))
        pages.append(_receipt(path.name, page))
        records.append({
            'ts': time.time(), 'file': path.name, 'action': 'scope_rollback',
            'before_sha256': _sha(current), 'after_sha256': page['source_sha256'],
        })
    warnings = []
    restored = False
    try:
        with audit.open('a', encoding='utf-8', newline='\n') as stream:
            guarded_svg_batch(plans)
            restored = True
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False) + '\n')
    except OSError as exc:
        if not restored:
            raise
        warnings.append(f'Slides restored but rollback audit failed: {exc}')
    return {'status': 'ok', 'slides': pages, 'warnings': warnings}
