#!/usr/bin/env python3
"""PPT Master - Shared SVG icon validation for checking, inlining and native export.

Usage:
    Validate assets and the result of replacing slide icon placeholders.

Examples:
    reject_icon_presets(icon_root, source=str(icon_path))

Dependencies:
    Standard library and local SVG helpers.
"""

from collections import Counter
from xml.etree import ElementTree as ET

from pptx_to_svg.preset_authoring import AUTHORING_ATTR, AUTHORING_VALUE
from pptx_to_svg.preset_shorthand import PRESET_SHORTHAND_ATTR
from svg_xml import is_svg_element, reject_boolean_stubs


def icon_placeholders(root: ET.Element) -> list[ET.Element]:
    """Find real SVG icon instances, including prefixed and paired use elements."""
    return [
        elem for elem in root.iter()
        if elem.get('data-icon') is not None and is_svg_element(elem, 'use', root=root)
    ]


def preserves_icon_color(element: ET.Element) -> bool:
    """Recognize the opt-in on a project icon root or one placement."""
    return element.get('data-icon-style', '').strip().lower() == 'preserve-color'


def require_inlined_icons(root: ET.Element, *, source: str) -> None:
    """Block publication when icon expansion leaves a placeholder behind."""
    remaining = icon_placeholders(root)
    if remaining:
        name = remaining[0].get('data-icon')
        raise ValueError(
            f'{source}: unresolved <use data-icon="{name}"> placeholder. '
            'Inline all icons and use ordinary SVG geometry inside icon assets.'
        )


def preset_markers(root: ET.Element) -> Counter:
    """Track slide-local markers across in-memory and on-disk icon expansion."""
    return Counter(
        (elem.tag, elem.get('id'), elem.get('data-pptx-prst'), elem.get(PRESET_SHORTHAND_ATTR))
        for elem in root.iter()
        if (elem.get(AUTHORING_ATTR) == AUTHORING_VALUE or elem.get(PRESET_SHORTHAND_ATTR) is not None)
        and is_svg_element(elem, root=root)
    )


def reject_icon_presets(root: ET.Element, *, source: str, existing: Counter | None = None) -> None:
    """Reject unexpanded geometry and authored presets originating from icons."""
    reject_boolean_stubs(root, source=source)
    if preset_markers(root) - (existing or Counter()):
        raise ValueError(
            f'{source}: icon assets cannot contain authored presets '
            f'({AUTHORING_ATTR}="{AUTHORING_VALUE}") or shorthands ({PRESET_SHORTHAND_ATTR}). '
            'Please move native presets onto the slide or use ordinary SVG icon geometry.'
        )
