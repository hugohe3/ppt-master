#!/usr/bin/env python3
"""
SVG Icon Embedding Tool

Replaces icon placeholders in SVG files with actual icon code.

Placeholder syntax (every SVG must include the exact project-local namespace):
    <use data-icon="chunk-filled/rocket" x="100" y="200" width="48" height="48" fill="#0076A8"/>
    <use data-icon="tabler-filled/home" x="100" y="200" width="48" height="48" fill="#0076A8"/>
    <use data-icon="tabler-outline/home" x="100" y="200" width="48" height="48" fill="#0076A8"/>
    <use data-icon="tabler-outline/home" x="100" y="200" width="48" height="48" fill="#0076A8" stroke-width="3"/>
    <use data-icon="custom/arch_section" x="100" y="200" width="600" height="200" data-icon-style="preserve-color"/>
    <use data-icon="imported/layered_slide_06_ill01"/>

Use size="48" alone to scale the longer edge to 48. Explicit dimensions take precedence.

Optional `stroke-width` (stroke-style libraries only — e.g. tabler-outline):
    Default 2 (matches the source). Pass 1.5 for thin, 3 for bold.
    Ignored on fill-style libraries.

After replacement:
    <g transform="translate(100, 200) scale(3)" fill="#0076A8">
      <path d="..."/>
    </g>

Project icon namespaces (subdirectories of <project>/icons/):
    chunk-filled/      - 640+ fill icons, 16x16 viewBox
    tabler-filled/     - 1000+ fill icons, 24x24 viewBox (use prefix: tabler-filled/name)
    tabler-outline/    - 5000+ stroke icons, 24x24 viewBox (use prefix: tabler-outline/name)
    phosphor-duotone/  - 1200+ duotone icons, 256x256 viewBox (single color + 0.2-opacity backplate)
    simple-icons/      - 3400+ brand logos, 24x24 viewBox (brand-inset library — used alongside the chosen primary library, NOT as a standalone library for generic icons)
    imported/          - extracted vector illustrations with data-icon-style="preserve-color"; preserve source colors and natural viewBox aspect ratio
    custom/            - project drawings; mark the SVG root or its use with data-icon-style="preserve-color"

Bundled icons must first be copied into the project with icon_sync.py. This
tool never reads templates/icons directly and never accepts a bare icon name.

Usage:
    python3 scripts/svg_finalize/embed_icons.py <svg_file> [svg_file2] ...
    python3 scripts/svg_finalize/embed_icons.py svg_output/*.svg

Options:
    --dry-run             Only show what would be replaced, without modifying files
    --verbose             Show detailed information
"""

from __future__ import annotations

import argparse
import html
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from xml.dom import minidom
from xml.etree import ElementTree as ET
from xml.parsers import expat

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from resource_paths import icon_dir_for_svg  # noqa: E402
from svg_finalize.icon_contract import (  # noqa: E402
    icon_placeholders,
    preserves_icon_color,
    preset_markers,
    reject_icon_presets,
    require_inlined_icons,
)
from svg_to_pptx.drawingml.utils import (  # noqa: E402
    INHERITABLE_ATTRS,
    PROJECT_STROKE_ENUM_VALUES,
    parse_inline_style,
    parse_project_geometry_length,
)
from svg_to_pptx.use_expander import parse_use_viewbox  # noqa: E402
from svg_xml import svg_element_spans  # noqa: E402

configure_utf8_stdio()


# Icon base size per library
ICON_BASE_SIZES = {
    'chunk-filled': 16,
    'tabler-filled': 24,
    'tabler-outline': 24,
    'phosphor-duotone': 256,
    'simple-icons': 24,
    'imported': 24,
}
_ICON_IDENTIFIER_RE = re.compile(
    r'(?P<library>[a-z0-9][a-z0-9-]*)/(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)'
)
_ICON_COLOR_RE = re.compile(
    r'#(?:[0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})'
    r'|[a-z]+|(?:rgba?|hsla?)\([0-9\s.,%]+\)',
    re.IGNORECASE | re.ASCII,
)
_NUMBER_PATTERN = r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?'
_TRANSFORM_FUNCTION_PATTERN = (
    rf'(?:matrix|translate|scale|rotate|skewX|skewY)\(\s*{_NUMBER_PATTERN}'
    rf'(?:(?:\s*,\s*|\s+){_NUMBER_PATTERN})*\s*\)'
)
_ICON_TRANSFORM_RE = re.compile(
    rf'{_TRANSFORM_FUNCTION_PATTERN}(?:\s*,?\s*{_TRANSFORM_FUNCTION_PATTERN})*',
    re.ASCII,
)
_ICON_STROKE_WIDTH_RE = re.compile(rf'{_NUMBER_PATTERN}(?:px|em|%)?')
_SVG_ATTR_RE = re.compile(r'''\s+([\w.:-]+)\s*=\s*(["'])(.*?)\2''', re.DOTALL)
_LOCAL_URL_RE = re.compile(r'''url\(\s*(['"]?)#([^\s)'"\\]+)\1\s*\)''', re.IGNORECASE)
DEFAULT_ICON_BASE_SIZE = 24
BaseGeometry = float | tuple[float, float, float, float]


def _xml_attr(value: object) -> str:
    """Escape a value for insertion into a quoted SVG attribute."""
    return html.escape(str(value), quote=True)


def _validate_icon_attr(value: str, attr: str, pattern: re.Pattern[str]) -> str:
    """Reject unsafe icon attributes while preserving legal source spelling."""
    if pattern.fullmatch(value.strip()) is None:
        raise ValueError(f'Invalid icon {attr}: {value!r}; use a plain SVG {attr} value')
    return value


def _get_viewbox_size(content: str) -> float:
    """Extract the width from viewBox attribute (assumed square). Returns 0 if not found."""
    m = re.search(r'viewBox=["\']0 0 ([\d.]+)', content)
    if m:
        return float(m.group(1))
    return 0


def _format_number(value: object) -> str:
    """Format SVG numeric values compactly without losing meaningful precision."""
    if isinstance(value, float):
        return f'{value:.12g}'
    return str(value)


def _base_geometry(base_size: BaseGeometry) -> tuple[float, float, float, float]:
    """Normalize scalar icon size and full viewBox geometry."""
    if isinstance(base_size, tuple):
        return base_size
    return 0.0, 0.0, float(base_size), float(base_size)


def _detect_icon_style(content: str) -> str:
    """Detect whether an icon is fill-based or stroke-based."""
    root = _root_presentation_attrs(content)
    if root.get('stroke', '').lower() == 'currentcolor' and root.get('fill', '').lower() == 'none':
        return 'stroke'
    # Some assets declare their outline paint on individual shapes.
    if (
        re.search(r'''\sstroke\s*=\s*(["'])\s*currentcolor\s*\1''', content, re.IGNORECASE)
        and re.search(r'''\sfill\s*=\s*(["'])\s*none\s*\1''', content, re.IGNORECASE)
    ):
        return 'stroke'
    return 'fill'


def _extract_svg_body(content: str) -> list[str]:
    """Return the root SVG body for preserve-color assets without editing attrs."""
    match = re.search(r'<svg\b[^>]*>(.*)</svg>\s*$', content, re.DOTALL)
    if not match:
        return []
    body = match.group(1).strip()
    return [body] if body else []


def _presentation_attrs(tag: str) -> dict[str, str]:
    """Resolve inline style over presentation attributes on one icon tag."""
    attrs = {name: value.strip() for name, _, value in _SVG_ATTR_RE.findall(tag)}
    attrs.update(parse_inline_style(attrs.get('style')))
    return attrs


def _root_presentation_attrs(content: str) -> dict[str, str]:
    root = re.search(r'<svg\b[^>]*>', content)
    return _presentation_attrs(root[0]) if root else {}


def _outline_defaults(content: str) -> dict[str, str]:
    """Carry outline defaults from the root discarded during expansion."""
    attrs = _root_presentation_attrs(content)
    defaults = {
        name: attrs[name] for name in ('stroke-linecap', 'stroke-linejoin')
        if attrs.get(name) in PROJECT_STROKE_ENUM_VALUES[name]
    }
    if 'stroke-miterlimit' in attrs:
        defaults['stroke-miterlimit'] = attrs['stroke-miterlimit']
    return defaults


def _normalize_evenodd_path(attrs: str) -> str:
    """Encode even-odd holes as opposite contour directions for DrawingML."""
    if (_attr_value(attrs, 'fill-rule') or '').strip() != 'evenodd':
        return attrs
    data = _attr_value(attrs, 'd')
    if not data:
        return attrs

    from svg_to_pptx import shape_boolean
    from svg_to_pptx.drawingml import paths

    try:
        pathops = shape_boolean._load_pathops()
        commands = paths.svg_path_to_absolute(paths.parse_svg_path(data))
        path = shape_boolean._commands_to_pathops(paths.normalize_path_commands(commands), pathops)
        path.fillType = pathops.FillType.EVEN_ODD
        winding = shape_boolean._simplify_path(path, pathops)
        data = shape_boolean._pathops_to_svg_path(winding, pathops)
    except (OSError, RuntimeError, TypeError, ValueError, ArithmeticError) as exc:
        print(f'[WARN] Keeping original even-odd icon path: {exc}', file=sys.stderr)
        return attrs

    def replace_geometry(match: re.Match[str]) -> str:
        if match[1] == 'd':
            return f' d="{_xml_attr(data)}"'
        return '' if match[1] in ('fill-rule', 'clip-rule') else match[0]

    return _SVG_ATTR_RE.sub(replace_geometry, attrs)


def _extract_shape_elements(content: str, style: str) -> list[str]:
    """Extract icon geometry with the paint overrides needed by its style."""
    shape_tags = ('path', 'circle', 'rect', 'line', 'polyline', 'polygon', 'ellipse')
    pattern = r'<(' + '|'.join(shape_tags) + r')(\s[^>]*)?(?:/>|></\1>)'
    matches = re.findall(pattern, content, re.DOTALL)

    # An outline icon's root is fill="none" stroke="currentColor"; an element that
    # overrides it (fill="currentColor", optionally stroke="none") is a filled
    # detail and keeps that paint. generate_icon_group resolves currentColor.
    def inherit_paint(match: re.Match[str]) -> str:
        name, _, value = match.groups()
        if name == 'stroke-width':
            return ''
        if name in ('fill', 'stroke'):
            value = value.strip().lower()
            if value in ('currentcolor', 'none'):
                if style == 'stroke' and (name, value) in (('fill', 'currentcolor'), ('stroke', 'none')):
                    return match[0]
                return ''
            if re.fullmatch(r'#[0-9a-f]{3,6}', value):
                return ''
        return match[0]

    defaults = _outline_defaults(content) if style == 'stroke' else {}
    elements = []
    for tag, attrs in matches:
        attrs = _SVG_ATTR_RE.sub(inherit_paint, attrs)
        if defaults:
            child = _presentation_attrs(attrs)
            if child.get('stroke', '').lower() != 'none':
                attrs += ''.join(
                    f' {name}="{_xml_attr(value)}"'
                    for name, value in defaults.items() if name not in child
                )
        elif style == 'fill' and tag == 'path' and 'fill-rule' in attrs:
            attrs = _normalize_evenodd_path(attrs)
        elements.append(f'<{tag}{attrs}/>')

    return elements


def _split_icon_identifier(icon_name: str) -> tuple[str, str]:
    """Parse one complete canonical ``library/name`` identifier."""
    match = _ICON_IDENTIFIER_RE.fullmatch(icon_name)
    if match is None:
        raise ValueError(
            "data-icon must be a complete project-local library/name identifier: "
            f"{icon_name!r}"
        )
    return match.group('library'), match.group('name')


def _resolve_in_dir(icon_name: str, icons_dir: Path) -> tuple[Path, float]:
    """Resolve one canonical identifier against exactly one icon root."""
    library, name = _split_icon_identifier(icon_name)
    return (
        icons_dir / library / f'{name}.svg',
        ICON_BASE_SIZES.get(library, DEFAULT_ICON_BASE_SIZE),
    )


def _casefold_icon_name_in_dir(icon_name: str, icons_dir: Path) -> str | None:
    """Return the exact on-disk identifier when only casing differs."""
    if not icons_dir.is_dir():
        return None

    try:
        requested_lib, expected_name = _split_icon_identifier(icon_name)
    except ValueError:
        return None
    search_dirs = [icons_dir / requested_lib]

    expected_filename = f'{expected_name}.svg'.casefold()
    for search_dir in search_dirs:
        if not search_dir.is_dir():
            continue
        matches = sorted(
            path for path in search_dir.iterdir()
            if path.is_file()
            and path.suffix.casefold() == '.svg'
            and path.name.casefold() == expected_filename
        )
        if len(matches) != 1:
            continue
        relative = matches[0].relative_to(icons_dir).with_suffix('')
        return relative.as_posix()
    return None


def suggest_icon_name(
    icon_name: str,
    icons_dir: Path,
) -> str | None:
    """Suggest exact casing inside the declared project-local namespace."""
    return _casefold_icon_name_in_dir(icon_name, icons_dir)


def resolve_icon_path(icon_name: str, icons_dir: Path) -> tuple[Path, float]:
    """Resolve one complete identifier only under the supplied icon root."""
    icon_path, base_size = _resolve_in_dir(icon_name, icons_dir)
    resolved_root = icons_dir.resolve()
    try:
        icon_path.resolve().relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(
            f"data-icon escapes the project-local icon root: {icon_name!r}"
        ) from exc
    return icon_path, base_size


def _rebase_preserve_asset_hrefs(
    content: str,
    source_dir: Path,
    target_dir: Path,
) -> str:
    """Rebase relative hrefs when a preserve-color asset is inlined."""
    pattern = re.compile(
        r'(\b(?:xlink:)?href\s*=\s*)(["\'])(.*?)\2',
        re.IGNORECASE | re.DOTALL,
    )

    def replace(match: re.Match[str]) -> str:
        value = match.group(3)
        if value.startswith(("#", "/")):
            return match.group(0)
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or not parsed.path:
            return match.group(0)
        source_target = (source_dir / parsed.path).resolve()
        try:
            relative = Path(os.path.relpath(source_target, target_dir)).as_posix()
        except ValueError:
            return match.group(0)
        rewritten = urlunsplit(("", "", relative, parsed.query, parsed.fragment))
        return f'{match.group(1)}{match.group(2)}{rewritten}{match.group(2)}'

    return pattern.sub(replace, content)


def extract_paths_from_icon(
    icon_path: Path,
    target_color: str = '#000000',
    *,
    target_dir: Path | None = None,
    use_element: ET.Element | None = None,
) -> tuple[list[str], str, BaseGeometry]:
    """
    Extract drawable elements from an icon SVG file.

    Returns:
        (elements, style, base_size)
        style: 'fill', 'stroke', or 'preserve'
        base_size: square icon size, or full viewBox geometry for preserve assets
    """
    if not icon_path.exists():
        return [], 'fill', 16

    content = icon_path.read_text(encoding='utf-8')
    # Check the complete asset before extraction discards the SVG wrapper
    # and its namespace declarations. Expanding a native preset here would
    # silently turn the original shape or connector into freeform paths.
    try:
        icon_root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ValueError(f'{icon_path}: invalid icon XML: {exc}') from exc
    reject_icon_presets(icon_root, source=str(icon_path))
    require_inlined_icons(icon_root, source=str(icon_path))
    if preserves_icon_color(icon_root) or (use_element is not None and preserves_icon_color(use_element)):
        geometry = (
            parse_use_viewbox(icon_root) if 'viewBox' in icon_root.attrib
            else _base_geometry(DEFAULT_ICON_BASE_SIZE)
        )
        elements = _extract_svg_body(content)
        root_attrs = _root_presentation_attrs(content)
        # The body may still use prefixes declared on the discarded SVG root,
        # including foreign metadata that must stay outside the SVG namespace.
        prefixes = [name for name in root_attrs if name.startswith('xmlns:')]
        inherited = ''.join(
            f' {name}="{_xml_attr(html.unescape(root_attrs[name]))}"'
            for name in (*INHERITABLE_ATTRS, 'opacity', 'display', 'visibility', *prefixes)
            if name in root_attrs
        )
        if elements and inherited:
            elements = [f'<g{inherited}>{elements[0]}</g>']
        if target_dir is not None:
            elements = [
                _rebase_preserve_asset_hrefs(
                    element,
                    icon_path.parent,
                    target_dir,
                )
                for element in elements
            ]
        return elements, 'preserve', geometry

    style = _detect_icon_style(content)
    base_size = _get_viewbox_size(content) or 16
    elements = _extract_shape_elements(content, style)
    return elements, style, base_size


def _attr_value(tag_text: str, attr: str) -> str | None:
    """Return an attribute value from a raw tag, accepting either quote style."""
    match = re.search(
        rf'(?<!\S){re.escape(attr)}\s*=\s*(["\'])(.*?)\1',
        tag_text,
        re.DOTALL,
    )
    return match.group(2) if match else None


def parse_use_element(use_match: str | ET.Element) -> dict[str, str | float]:
    """
    Parse attributes of a use element.

    Args:
        use_match: Parsed use element or a raw SVG fragment

    Returns:
        Attribute dictionary
    """
    attrs: dict[str, str | float] = {}
    if isinstance(use_match, str):
        try:
            placeholders = icon_placeholders(ET.fromstring(use_match))
        except ET.ParseError as exc:
            raise ValueError(f'Invalid icon placeholder XML: {exc}') from exc
        if len(placeholders) != 1:
            raise ValueError('Expected one <use data-icon> placeholder')
        use_match = placeholders[0]
    values = use_match.attrib

    # Extract data-icon
    icon_value = values.get('data-icon')
    if icon_value:
        attrs['icon'] = icon_value

    # Extract numeric attributes
    for attr in ['x', 'y', 'width', 'height']:
        value = values.get(attr)
        if value is not None:
            attrs[attr] = parse_project_geometry_length(value, attr)
    if 'size' in values:
        size = parse_project_geometry_length(values['size'], 'size')
        if size <= 0:
            raise ValueError('Icon size must be positive')
        attrs['size'] = size

    # Extract fill color
    fill_value = values.get('fill')
    if fill_value is not None:
        attrs['fill'] = _validate_icon_attr(fill_value, 'fill', _ICON_COLOR_RE)

    # Stroke-style icons may be authored with natural SVG semantics:
    # fill="none" stroke="#HEX". Keep accepting fill as the canonical color
    # carrier, but preserve stroke so outline icons do not collapse to none.
    stroke_value = values.get('stroke')
    if stroke_value is not None:
        attrs['stroke'] = _validate_icon_attr(stroke_value, 'stroke', _ICON_COLOR_RE)

    # Live preview direct edits may write an absolute transform matrix back to
    # the placeholder. Preserve it so the expanded icon matches the edited
    # browser geometry instead of falling back to the original x/y placement.
    transform_value = values.get('transform')
    if transform_value is not None:
        attrs['transform'] = _validate_icon_attr(transform_value, 'transform', _ICON_TRANSFORM_RE)

    # Extract optional stroke-width override (stroke-style icons only).
    # Tabler-outline ships at stroke-width=2; passing 1.5 reads thin, 3 reads bold.
    stroke_width_value = values.get('stroke-width')
    if stroke_width_value is not None:
        attrs['stroke-width'] = _validate_icon_attr(stroke_width_value, 'stroke-width', _ICON_STROKE_WIDTH_RE)

    # These belong to the authored object, rather than the icon's local
    # geometry. Keep them on the replacement group, including visibility.
    for name, value in values.items():
        if _is_context_attr(name):
            attrs[name] = value

    return attrs


def _is_context_attr(name: str) -> bool:
    """Keep presentation and edit metadata on the replacement group."""
    return name in {
        'id', 'class', 'style', 'opacity', 'display', 'visibility',
        'fill-opacity', 'stroke-opacity', 'stroke-miterlimit', 'clip-path', 'filter',
    } or name.startswith(('data-pptx-', 'data-edit-'))


def resolve_icon_color(attrs: dict[str, str | float], style: str) -> str:
    """Resolve the caller-provided color for fill or stroke icon libraries."""
    if style == 'preserve':
        return 'preserve'

    inline = parse_inline_style(str(attrs.get('style', '')))
    fill = inline.get('fill') or str(attrs.get('fill', '')).strip()
    stroke = inline.get('stroke') or str(attrs.get('stroke', '')).strip()
    if fill:
        _validate_icon_attr(fill, 'fill', _ICON_COLOR_RE)
    if stroke:
        _validate_icon_attr(stroke, 'stroke', _ICON_COLOR_RE)

    if style == 'stroke':
        if 'stroke' in inline and stroke.lower() != 'none':
            return stroke
        if fill and fill.lower() != 'none':
            return fill
        if stroke and stroke.lower() != 'none':
            return stroke
        return inline.get('stroke', '#000000')

    if fill:
        return fill
    if stroke and stroke.lower() != 'none':
        return stroke
    return '#000000'


def collect_svg_ids(content: str | ET.Element) -> set[str]:
    """Collect document IDs before embedding instance-local icon content."""
    root = ET.fromstring(content) if isinstance(content, str) else content
    return {elem_id for elem in root.iter() if (elem_id := elem.get('id'))}


def _namespace_icon_elements(elements: list[str], used_ids: set[str]) -> list[str]:
    """Reserve a deterministic instance prefix and rewrite its local references."""
    content = '\n'.join(elements)
    # Keep namespace declarations on the original nodes, including xmlns=""
    # resets. Losing one can turn private icon metadata into SVG geometry.
    try:
        document = minidom.parseString(f'<g xmlns:xlink="http://www.w3.org/1999/xlink">{content}</g>')
    except expat.ExpatError as exc:
        raise ValueError('Icon content is not valid SVG; repair the project-local icon XML and retry') from exc
    with document:
        nodes = document.getElementsByTagName('*')
        local_ids = {elem_id for elem in nodes if (elem_id := elem.getAttribute('id'))}
        if not local_ids:
            return elements
        instance = 1
        while any(elem_id.startswith(f'icon-instance-{instance}-') for elem_id in used_ids):
            instance += 1
        mapping = {elem_id: f'icon-instance-{instance}-{elem_id}' for elem_id in local_ids}
        used_ids.update(mapping.values())
        for elem in nodes:
            for name, value in elem.attributes.items():
                if not value or name == 'xmlns' or name.startswith('xmlns:'):
                    continue
                if name == 'id':
                    elem.setAttribute(name, mapping[value])
                elif name.rsplit(':', 1)[-1] == 'href' and value.startswith('#'):
                    if value[1:] in mapping:
                        elem.setAttribute(name, f'#{mapping[value[1:]]}')
                elif 'url' in value.lower():
                    elem.setAttribute(name, _LOCAL_URL_RE.sub(
                        lambda match: f'url({match[1]}#{mapping.get(match[2], match[2])}{match[1]})', value,
                    ))
        return [child.toxml() for child in document.documentElement.childNodes]


def generate_icon_group(
    attrs: dict[str, str | float],
    elements: list[str],
    style: str,
    base_size: BaseGeometry,
    *,
    used_ids: set[str] | None = None,
) -> str:
    """
    Generate the icon's <g> element.

    Args:
        attrs:     Attributes of the use element
        elements:  List of drawable SVG elements
        style:     'fill', 'stroke', or 'preserve'
        base_size: Icon's natural size, or full viewBox geometry for preserve assets
        used_ids:  Document IDs, extended with each embedded instance's internal IDs

    Returns:
        Complete <g> element string
    """
    min_x, min_y, base_width, base_height = _base_geometry(base_size)
    x = attrs.get('x', 0)
    y = attrs.get('y', 0)
    color = resolve_icon_color(attrs, style)
    icon_name = attrs.get('icon', 'unknown')

    scale_x = float(attrs.get('width', base_width)) / base_width
    scale_y = float(attrs.get('height', base_height)) / base_height
    if 'size' in attrs and 'width' not in attrs and 'height' not in attrs:
        scale_x = scale_y = float(attrs['size']) / max(base_width, base_height)
    elif style == 'preserve':
        # A single dimension scales the illustration uniformly. Two dimensions
        # keep the original explicit mapping, including deliberate stretching.
        if 'width' not in attrs:
            scale_x = scale_y
        elif 'height' not in attrs:
            scale_y = scale_x

    if attrs.get('transform'):
        # This transform is authoritative: the editor computes it from the
        # expanded <g>, so composing it with x/y would apply placement twice.
        transform = str(attrs['transform'])
    elif abs(scale_x - 1) < 1e-6 and abs(scale_y - 1) < 1e-6:
        transform = f'translate({_format_number(x)}, {_format_number(y)})'
    elif abs(scale_x - scale_y) < 1e-6:
        transform = f'translate({_format_number(x)}, {_format_number(y)}) scale({_format_number(scale_x)})'
    else:
        transform = (
            f'translate({_format_number(x)}, {_format_number(y)}) '
            f'scale({_format_number(scale_x)}, {_format_number(scale_y)})'
        )

    if used_ids is None:
        used_ids = set()
    if attrs.get('id'):
        used_ids.add(str(attrs['id']))
    elements_str = '\n    '.join(_namespace_icon_elements(elements, used_ids))
    if style == 'stroke' and attrs.get('style'):
        # A fill supplied as the icon color must not flood the outline's interior.
        inline = parse_inline_style(str(attrs['style']))
        if 'fill' in inline:
            del inline['fill']
            attrs = attrs.copy()
            del attrs['style']
            if inline:
                attrs['style'] = ';'.join(f'{key}:{value}' for key, value in inline.items())
    context_attrs = ''.join(
        f' {key}="{_xml_attr(value)}"'
        for key, value in attrs.items()
        if _is_context_attr(key)
    )

    if style == 'preserve':
        if min_x or min_y:
            inner_transform = f'translate({_format_number(-min_x)}, {_format_number(-min_y)})'
            elements_str = f'<g transform="{_xml_attr(inner_transform)}">\n    {elements_str}\n    </g>'
        return f'''<!-- icon: {_xml_attr(icon_name)} -->
  <g transform="{_xml_attr(transform)}"{context_attrs}>
    {elements_str}
  </g>'''

    if style == 'stroke':
        # Default to 2 — matches the source stroke-width baked into tabler-outline
        # (and any other stroke library) so omitting the attribute reproduces
        # pre-change visual output.
        stroke_width = attrs.get('stroke-width', '2')
        color_attrs = f'fill="none" stroke="{_xml_attr(color)}" stroke-width="{_xml_attr(stroke_width)}"'

        def resolve_detail_fill(match: re.Match[str]) -> str:
            if match[1] == 'fill' and match[3].strip().lower() == 'currentcolor':
                return f' fill="{_xml_attr(color)}"'
            return match[0]

        elements_str = _SVG_ATTR_RE.sub(resolve_detail_fill, elements_str)
    else:
        color_attrs = f'fill="{_xml_attr(color)}"'

    return f'''<!-- icon: {_xml_attr(icon_name)} -->
  <g transform="{_xml_attr(transform)}" {color_attrs}{context_attrs}>
    {elements_str}
  </g>'''


def process_svg_file(
    svg_path: Path,
    icons_dir: Path,
    dry_run: bool = False,
    verbose: bool = False,
) -> int:
    """
    Process a single SVG file, replacing all icon placeholders.

    Args:
        svg_path: SVG file path
        icons_dir: Icon directory path
        dry_run: Whether to only preview without modifying
        verbose: Whether to show detailed information

    Returns:
        Number of icons replaced
    """
    if not svg_path.exists():
        raise FileNotFoundError(f"SVG file not found: {svg_path}")
    
    content = svg_path.read_bytes()
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ValueError(f'{svg_path.name}: invalid SVG XML: {exc}') from exc
    placeholders = icon_placeholders(root)
    if not placeholders:
        if verbose:
            print(f"[SKIP] No icon placeholders: {svg_path}")
        return 0
    
    # Replace only the matched XML spans, preserving comments, prefixes and
    # unchanged page bytes, including BOM and original newline spelling.
    spans = svg_element_spans(content, root, placeholders, 'Icon placeholders')
    new_content = content
    used_ids = collect_svg_ids(root)
    for elem, span in reversed(spans.items()):
        if len(elem) or (elem.text or '').strip():
            raise ValueError(f'{svg_path.name}: <use data-icon> placeholders must be empty')
        attrs = parse_use_element(elem)
        
        icon_name = attrs.get('icon')
        if not icon_name:
            raise ValueError(
                f'{svg_path.name}: icon placeholder has an empty data-icon value'
            )

        try:
            icon_path, _ = resolve_icon_path(str(icon_name), icons_dir)
        except ValueError as exc:
            raise ValueError(f'{svg_path.name}: {exc}') from exc
        if not icon_path.exists():
            suggestion = suggest_icon_name(str(icon_name), icons_dir)
            hint = (
                f"; identifiers are case-sensitive; use '{suggestion}'"
                if suggestion else ""
            )
            raise FileNotFoundError(
                f'{svg_path.name}: project-local icon not found: '
                f'{icon_name}{hint}'
            )

        elements, style, base_size = extract_paths_from_icon(
            icon_path,
            target_dir=svg_path.parent,
            use_element=elem,
        )
        color = resolve_icon_color(attrs, style)
        if not elements:
            raise ValueError(
                f'{svg_path.name}: icon has no embeddable shapes: {icon_name}'
            )
        
        replacement = generate_icon_group(attrs, elements, style, base_size, used_ids=used_ids)
        if span.namespace is not None:
            replacement = replacement.replace('<g ', f'<g xmlns="{span.namespace}" ', 1)
        
        if verbose or dry_run:
            print(f"  [*] {icon_name}: x={attrs.get('x', 0)}, y={attrs.get('y', 0)}, "
                  f"size={attrs.get('width', base_size)}, fill={color}, style={style}")
        
        new_content = new_content[:span.start] + replacement.encode('utf-8') + new_content[span.end:]

    try:
        expanded = ET.fromstring(new_content)
    except ET.ParseError as exc:
        raise ValueError(f'{svg_path.name}: invalid expanded SVG XML: {exc}') from exc
    reject_icon_presets(expanded, source=svg_path.name, existing=preset_markers(root))
    require_inlined_icons(expanded, source=svg_path.name)
    if not dry_run:
        svg_path.write_bytes(new_content)
    replaced_count = len(spans)
    
    status = "[PREVIEW]" if dry_run else "[OK]"
    print(f"{status} {svg_path.name} ({replaced_count} icons)")
    
    return replaced_count


def main() -> int:
    """Run the CLI entry point."""
    parser = argparse.ArgumentParser(
        description='Replace icon placeholders in SVG files with actual icon code',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  python3 scripts/svg_finalize/embed_icons.py svg_output/01_cover.svg
  python3 scripts/svg_finalize/embed_icons.py svg_output/*.svg
  python3 scripts/svg_finalize/embed_icons.py --dry-run svg_output/*.svg
        '''
    )
    
    parser.add_argument('files', nargs='+', help='SVG files to process')
    parser.add_argument('--dry-run', action='store_true',
                        help='Only show what would be replaced, without modifying files')
    parser.add_argument('--verbose', '-v', action='store_true',
                        help='Show detailed information')
    
    args = parser.parse_args()
    
    if args.dry_run:
        print("[PREVIEW] Preview mode (no files will be modified)")
    print()
    
    total_replaced = 0
    total_files = 0
    
    try:
        for file_pattern in args.files:
            svg_path = Path(file_pattern)
            icons_dir = icon_dir_for_svg(svg_path)
            count = process_svg_file(
                svg_path,
                icons_dir,
                args.dry_run,
                args.verbose,
            )
            total_replaced += count
            if count > 0:
                total_files += 1
    except (OSError, ValueError) as exc:
        print(f'[ERROR] {exc}', file=sys.stderr)
        return 1
    
    print()
    print(f"[Summary] Total: {total_files} file(s), {total_replaced} icon(s)" +
          (" (preview)" if args.dry_run else " replaced"))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
