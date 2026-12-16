#!/usr/bin/env python3
"""
PPT Master - SVG Annotation Utilities

Read, write, and manage edit annotations in SVG files.
Annotations are stored as custom XML attributes (data-edit-target, data-edit-annotation)
on SVG elements, enabling AI-driven targeted editing.

Usage:
    (library module — imported by server.py and check_annotations.py)

Dependencies:
    Standard library and the local SVG preset shorthand module
"""

import re
import xml.etree.ElementTree as ET
from copy import deepcopy
from typing import Iterable, Optional

from pptx_to_svg.preset_shorthand import is_preset_shorthand

SVG_NS = 'http://www.w3.org/2000/svg'
XLINK_NS = 'http://www.w3.org/1999/xlink'

# Register namespaces to avoid generated ns0/ns1 prefixes in saved SVGs.
ET.register_namespace('', SVG_NS)
ET.register_namespace('xlink', XLINK_NS)


TEMP_ID_VERSION = 3  # v2 skipped root cleanup when it began skipping preset layers.
# Only ids this tool generates; a user id like "_edit_gradient" is not transient.
_TEMP_ID_RE = re.compile(r'_edit_\d+')
_LOCAL_URL_RE = re.compile(r'''url\(\s*(['"]?)#([^)'"\s]+)\1\s*\)''', re.IGNORECASE)


def plain_text(elem: ET.Element) -> str:
    """Read plain text split by comments and PIs, excluding their own content."""
    return (elem.text or '') + ''.join(
        child.tail or '' for child in elem if not isinstance(child.tag, str)
    )


def _referenced_ids(root: ET.Element, *, version: int = TEMP_ID_VERSION) -> set[str]:
    """Keep fragment targets even when their authored ids look transient."""
    referenced = set()
    for elem in root.iter():
        for name, value in elem.attrib.items():
            referenced.update(match.group(2) for match in _LOCAL_URL_RE.finditer(value))
            if name.rsplit('}', 1)[-1] == 'href' and value.startswith('#'):
                referenced.add(value[1:])
        if _local_name(elem) == 'style':
            # v1's parser joined comment/PI tails, v2 kept only the first run.
            style = (elem.text or '') if version == 2 else plain_text(elem)
            referenced.update(match.group(2) for match in _LOCAL_URL_RE.finditer(style))
            referenced.update(re.findall(r'#(_edit_\d+)\b', style))
    return referenced


def is_atomic_preset(elem: ET.Element) -> bool:
    """Identify a registry-owned group in either authored preset encoding."""
    return elem.tag in ('g', f'{{{SVG_NS}}}g') and elem.get('data-pptx-authoring') == 'preset'


def generated_preset_layers(root: ET.Element) -> set[ET.Element]:
    """Return the children and nested preview layers of atomic presets."""
    return {
        layer
        for group in root.iter() if is_atomic_preset(group)
        for child in group
        for layer in child.iter()
    }


def _is_clip(elem: ET.Element) -> bool:
    return elem.tag in ('clipPath', f'{{{SVG_NS}}}clipPath')


def _temp_id_plan(root: ET.Element, version: int) -> dict[ET.Element, Optional[str]]:
    """Resolve addresses on the same source elements without mutating them."""
    referenced = _referenced_ids(root, version=version)
    ids = {elem: elem.get('id') for elem in root.iter() if isinstance(elem.tag, str)}
    # A clip shorthand must supply its own id. Generated clip geometry and
    # preset layers cannot consume slots belonging to later editable siblings.
    skipped = set()
    document = root if version >= 3 else None
    if version >= 2:
        skipped = generated_preset_layers(root)
        for clip in ids:
            if _is_clip(clip):
                skipped.update(clip.iter())
    ordinary = []
    shorthands = []
    for elem, eid in ids.items():
        if elem in skipped or (elem is root and version == 2):
            continue
        if version >= 2 and is_atomic_preset(elem) and eid:
            continue
        if version >= 2 and elem is not root and is_preset_shorthand(elem, root=document):
            # Only a rect may omit its source id. Assign these last so that
            # expansion's persistent group ids never renumber ordinary nodes.
            if elem.tag in ('rect', f'{{{SVG_NS}}}rect') and eid is None:
                shorthands.append(elem)
            continue
        if eid and _TEMP_ID_RE.fullmatch(eid) and eid not in referenced:
            ids[elem] = None
        if elem is not root and ids[elem] is None:
            ordinary.append(elem)

    retained_ids = set(ids.values())
    counter = 0
    for elem in ordinary + shorthands:
        while f'_edit_{counter}' in retained_ids:
            counter += 1
        ids[elem] = f'_edit_{counter}'
        counter += 1
    return ids


def legacy_temp_ids_ambiguous(root: ET.Element, targets: Iterable[str], version: int = 1) -> bool:
    """Require every draft address to name the same unique element in both versions."""
    if version not in (1, 2):
        return True
    wanted = set(targets)

    def resolve(plan_version: int) -> Optional[dict[str, ET.Element]]:
        matched = {}
        for elem, eid in _temp_id_plan(root, plan_version).items():
            if eid in wanted:
                if eid in matched:
                    return None
                matched[eid] = elem
        return matched if matched.keys() == wanted else None

    original = resolve(version)
    return original is None or original != resolve(TEMP_ID_VERSION)


def assign_temp_ids(root: ET.Element) -> None:
    """Clear unused temporary ids and assign deterministic ids to editable descendants."""
    for elem, eid in _temp_id_plan(root, TEMP_ID_VERSION).items():
        if eid is None:
            elem.attrib.pop('id', None)
        elif elem.get('id') != eid:
            elem.set('id', eid)


def _find_by_id(root: ET.Element, element_id: str) -> Optional[ET.Element]:
    """Find an element by its id attribute in the SVG tree."""
    for elem in root.iter():
        if elem.get('id') == element_id:
            return elem
    return None


def _find_with_parent(
    root: ET.Element, element_id: str,
) -> tuple[Optional[ET.Element], Optional[ET.Element]]:
    """Find an element and its parent by id."""
    for parent in root.iter():
        for child in list(parent):
            if child.get('id') == element_id:
                return child, parent
    return None, None


def _local_name(elem: ET.Element) -> str:
    if not isinstance(elem.tag, str):
        return ''
    return elem.tag.split('}', 1)[1] if '}' in elem.tag else elem.tag


def _first_number(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    match = re.search(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', value)
    return float(match.group(0)) if match else None


def _format_number(value: float) -> str:
    text = f'{value:.3f}'.rstrip('0').rstrip('.')
    return text or '0'


def _tspan_baseline(text_el: ET.Element, tspan_el: ET.Element) -> Optional[tuple[float, float]]:
    cur_x = _first_number(text_el.get('x'))
    cur_y = _first_number(text_el.get('y'))
    for child in list(text_el):
        if _local_name(child) != 'tspan':
            continue
        x_val = _first_number(child.get('x'))
        y_val = _first_number(child.get('y'))
        dx_val = _first_number(child.get('dx'))
        dy_val = _first_number(child.get('dy'))
        if x_val is not None:
            cur_x = x_val
        elif dx_val is not None:
            cur_x = (cur_x or 0.0) + dx_val
        if y_val is not None:
            cur_y = y_val
        elif dy_val is not None:
            cur_y = (cur_y or 0.0) + dy_val
        if child is tspan_el:
            break
    if cur_x is None or cur_y is None:
        return None
    return cur_x, cur_y


def _adjust_following_tspan_dy(
    text_el: ET.Element,
    target: ET.Element,
) -> None:
    """Keep later line-break tspans visually stable when one sibling is removed."""
    children = [child for child in text_el if isinstance(child.tag, str)]
    try:
        idx = children.index(target)
    except ValueError:
        return
    if idx + 1 >= len(children):
        return
    next_el = children[idx + 1]
    if _local_name(next_el) != 'tspan' or next_el.get('y') is not None or next_el.get('dy') is None:
        return
    next_baseline = _tspan_baseline(text_el, next_el)
    if next_baseline is None:
        return
    prev_y: Optional[float] = None
    for prior in reversed(children[:idx]):
        if _local_name(prior) != 'tspan':
            continue
        prior_baseline = _tspan_baseline(text_el, prior)
        if prior_baseline is not None:
            prev_y = prior_baseline[1]
            break
    if prev_y is None:
        prev_y = _first_number(text_el.get('y')) or 0.0
    next_el.set('dy', _format_number(next_baseline[1] - prev_y))


def _copy_text_attrs(src: ET.Element, dst: ET.Element, skip: set[str]) -> None:
    for key, value in src.attrib.items():
        if key not in skip:
            dst.set(key, value)


def promote_tspan_to_text(
    root: ET.Element,
    element_id: str,
    x: str,
    y: str,
) -> tuple[bool, Optional[str]]:
    """Promote a moved direct-child <tspan> into an independent <text>.

    Writing vertical movement into ``dy`` changes the baseline for following
    tspans. Promotion preserves the edited line as its own object whose final
    position lives in x/y, while adjacent lines remain anchored in the parent.
    """
    target, text_el = _find_with_parent(root, element_id)
    if target is None or text_el is None:
        return False, 'not-found'
    if _local_name(target) != 'tspan' or _local_name(text_el) != 'text':
        return False, 'not-tspan'

    grandparent: Optional[ET.Element] = None
    for candidate in root.iter():
        if text_el in list(candidate):
            grandparent = candidate
            break
    if grandparent is None:
        return False, 'parent-not-found'

    _adjust_following_tspan_dy(text_el, target)

    new_text = ET.Element(f'{{{SVG_NS}}}text')
    _copy_text_attrs(text_el, new_text, {'id', 'x', 'y', 'dx', 'dy'})
    _copy_text_attrs(target, new_text, {'id', 'x', 'y', 'dx', 'dy', 'transform'})
    new_text.set('id', element_id)
    new_text.set('x', x)
    new_text.set('y', y)

    if len(list(target)) == 0:
        new_text.text = ''.join(target.itertext())
    else:
        new_text.text = target.text
        for child in list(target):
            new_text.append(deepcopy(child))

    target_index = list(text_el).index(target)
    tail = target.tail
    text_el.remove(target)
    if tail:
        if target_index == 0:
            text_el.text = (text_el.text or '') + tail
        else:
            prev = list(text_el)[target_index - 1]
            prev.tail = (prev.tail or '') + tail

    parent_index = list(grandparent).index(text_el)
    grandparent.insert(parent_index + 1, new_text)
    if not any(isinstance(child.tag, str) for child in text_el) and not plain_text(text_el).strip():
        # Remove the empty wrapper but keep its comments and PIs in document order.
        grandparent[parent_index:parent_index + 1] = list(text_el)
    return True, None


def parse_annotations(root: ET.Element) -> list[dict]:
    """Extract all annotations from an SVG element tree."""
    annotations = []
    for elem in root.iter():
        if elem.get('data-edit-target') == 'true':
            annotations.append({
                'element_id': elem.get('id', ''),
                'tag': elem.tag.split('}', 1)[1] if '}' in elem.tag else elem.tag,
                'annotation': elem.get('data-edit-annotation', ''),
            })
    return annotations


def set_annotation(root: ET.Element, element_id: str, annotation: str) -> bool:
    """Add or update an annotation on an SVG element. Returns True if found."""
    elem = _find_by_id(root, element_id)
    if elem is None:
        return False
    elem.set('data-edit-target', 'true')
    elem.set('data-edit-annotation', annotation)
    return True


def remove_annotation(root: ET.Element, element_id: str) -> bool:
    """Remove annotation attributes from an SVG element. Returns True if found."""
    elem = _find_by_id(root, element_id)
    if elem is None:
        return False
    elem.attrib.pop('data-edit-target', None)
    elem.attrib.pop('data-edit-annotation', None)
    return True


# ---------------------------------------------------------------------------
# Direct (AI-free) editing — used by server.py POST /api/slide/<name>/edit.
# These mutate the element itself (text content / presentation attributes)
# instead of leaving an annotation marker for the AI to act on. Value
# validation is the caller's responsibility; these helpers only write.
# ---------------------------------------------------------------------------

# Attributes that must never be edited from the browser property panel.
PROTECTED_ATTRS = frozenset({
    'id', 'class', 'data-edit-target', 'data-edit-annotation',
})
PROTECTED_ATTR_SUFFIXES = frozenset({
    'href',
})


def is_editable_attr(key: str) -> bool:
    """Return True when a raw SVG attribute is safe to edit from the UI."""
    key_lower = key.lower()
    if key_lower in PROTECTED_ATTRS:
        return False
    if key_lower.startswith('on'):
        return False
    if key_lower in PROTECTED_ATTR_SUFFIXES or key_lower.endswith(':href'):
        return False
    return True


def set_text(root: ET.Element, element_id: str, text: str) -> tuple[bool, Optional[str]]:
    """Set an element's text content (L1). Returns (ok, reason).

    Refuses elements that own <tspan> children: overwriting ``.text`` there
    would orphan the tspans and destroy the multi-line layout. The caller
    should target the specific <tspan> instead.
    """
    elem = _find_by_id(root, element_id)
    if elem is None:
        return False, 'not-found'
    for child in elem:
        if _local_name(child) == 'tspan':
            return False, 'has-tspan-children'
    elem.text = text
    for child in elem:
        if not isinstance(child.tag, str):
            child.tail = None
    return True, None


def set_attributes(
    root: ET.Element, element_id: str, attrs: dict,
) -> tuple[bool, Optional[str]]:
    """Set whitelisted presentation attributes (L2). Returns (ok, reason).

    Enforces is_editable_attr as a hard gate (defence in depth — server.py
    also validates values before calling here). Writes nothing if any key is
    disallowed, so a rejected request leaves the element untouched.
    """
    elem = _find_by_id(root, element_id)
    if elem is None:
        return False, 'not-found'
    for key in attrs:
        if not is_editable_attr(key):
            return False, f'attr-not-allowed:{key}'
    for key, value in attrs.items():
        if value is None:
            elem.attrib.pop(key, None)
        else:
            elem.set(key, str(value))
    return True, None


def remove_attribute(
    root: ET.Element, element_id: str, key: str,
) -> tuple[bool, Optional[str]]:
    """Remove a whitelisted attribute (used by undo when the old value was unset).

    Returns (ok, reason). Enforces is_editable_attr so undo can only touch the
    same surface a direct edit could.
    """
    if not is_editable_attr(key):
        return False, f'attr-not-allowed:{key}'
    elem = _find_by_id(root, element_id)
    if elem is None:
        return False, 'not-found'
    elem.attrib.pop(key, None)
    return True, None


def strip_unused_temp_ids(root: ET.Element, keep_ids: set) -> None:
    """Drop transient ``_edit_N`` ids except those in ``keep_ids`` and any
    element still carrying a submitted annotation (its id is the AI's locator).

    Mirrors the cleanup in server.py's save-all so a direct edit never
    strips the id an unsaved/saved annotation depends on.
    """
    protected = set(keep_ids) | _referenced_ids(root)
    layers = generated_preset_layers(root)
    for elem in root.iter():
        if elem.get('data-edit-target') == 'true' or is_atomic_preset(elem) or _is_clip(elem) or elem in layers:
            eid = elem.get('id')
            if eid:
                protected.add(eid)
    for elem in root.iter():
        eid = elem.get('id', '')
        if _TEMP_ID_RE.fullmatch(eid) and eid not in protected:
            elem.attrib.pop('id', None)
