#!/usr/bin/env python3
"""PPT Master SVG quality-check implementation.

Owns SVG, project-contract, template, and report validation. The stable CLI and
compatibility import surface remain in ``scripts/svg_quality_checker.py``.

Usage:
    Import through ``svg_quality_checker`` or invoke the stable script.

Examples:
    from svg_quality_checker import SVGQualityChecker

Dependencies:
    Standard library plus local PPT Master validation modules.
"""

import copy
import hashlib
import html
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Callable, Dict, List, Tuple
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from compact_svg_styles import mechanical_style_patch
from native_payloads import NativePayloadError, hydrate_native_payload_refs
from pptx_to_svg.preset_shorthand import is_preset_shorthand, reject_preset_shorthands
from pptx_workspace import (
    IMAGE_EXTENSIONS,
    NATIVE_STRUCTURE_PATH,
    SOURCE_PPTX_PATH,
)
from project_management.image_policy import design_image_sources, image_source_allowed, quick_image_task_errors
from project_management.spec_blocks import (
    TEMPLATE_SPEC_NAME_RE as _TEMPLATE_SPEC_NAME_RE,
    image_resource_rows,
    is_reference_heading,
    markdown_lines,
    outline_mode,
    project_information,
    split_spec_blocks,
    template_spec_paths as _template_spec_paths,
)
from slide_roster import discover_slide_svgs
from svg_authoring_contract import canonical_authoring_errors
from svg_authoring_view import (
    SEMANTIC_OBJECT_ATTRIBUTE,
    SEMANTIC_SHAPE_KIND,
    SEMANTIC_TABLE_KIND,
    preset_preview_matches_carrier,
    semantic_shape_foreign_children,
    semantic_shape_text_component,
)
from svg_finalize.icon_contract import icon_placeholders, preserves_icon_color, reject_icon_presets
from svg_xml import (
    BOOLEAN_ATTR,
    BOOLEAN_FIX,
    COMPONENT_ATTR,
    COMPONENT_FIX,
    DIAGRAM_ATTR,
    DIAGRAM_FIX,
    MERMAID_ATTR,
    MERMAID_FIX,
    boolean_stubs,
    component_stubs,
    diagram_stubs,
    mermaid_stubs,
    is_svg_element,
)
from text_measure import FRAME_ASCENT_EM, FRAME_DESCENT_EM, VISUAL_DESCENT_EM, cjk_orphan_length
from typography_summary import format_typography, summarize_svg_typography

from . import (
    backdrop_contrast,
    diagnostics,
    frame_density,
    image_occlusion,
    image_references,
    line_geometry,
    panel_spacing,
    svg_contracts,
    text_containers,
    vertical_alignment,
)
from .image_references import NON_VISUAL_SVG_TAGS as _NON_VISUAL_SVG_TAGS
from .xml_support import (
    SVG_NS,
    XLINK_NS,
    element_label as _element_label,
    local_name as _local_name,
)

try:
    from project_utils import (
        CANVAS_FORMATS,
        normalize_canvas_format,
        validate_communication_trace,
        validate_outline_hyperlinks,
        validate_outline_roster,
        validate_slide_numbers,
    )
except ImportError:
    print("Warning: Unable to import project_utils")
    CANVAS_FORMATS = {}
    validate_communication_trace = None
    validate_outline_hyperlinks = None
    validate_outline_roster = None
    validate_slide_numbers = None

from svg_to_pptx.canvas_contract import (
    CanvasContractError,
    parse_project_svg_root,
    parse_project_viewbox,
)

try:
    from project_management.project_specs import (
        IMAGE_TERMINAL_STATUSES,
        parse_spec_lock as _parse_spec_lock,
        parse_spec_lock_image_value as _parse_spec_lock_image_value,
        uses_compiled_lock,
        validate_project_artifacts,
    )
except ImportError:
    IMAGE_TERMINAL_STATUSES = {}
    _parse_spec_lock = None  # spec_lock anchor comparison will be skipped
    _parse_spec_lock_image_value = None

try:
    from svg_to_pptx.animation_config import (
        advance_only_config,
        load_animation_config as _load_animation_config,
        usable_animation_group_id as _usable_animation_group_id,
        validate_animation_config as _validate_animation_config,
        validate_animation_config_errors as _validate_animation_config_errors,
        validate_transition_config as _validate_transition_config,
    )
except ImportError as exc:
    _load_animation_config = None
    _validate_animation_config = None
    _validate_animation_config_errors = None
    _validate_transition_config = None
    _animation_config_import_error = str(exc)

    def _usable_animation_group_id(raw: str | None) -> str | None:
        return raw if raw and raw.strip() else None
else:
    _animation_config_import_error = None

try:
    from svg_to_pptx.drawingml.utils import (
        IDENTITY_MATRIX as _IDENTITY_MATRIX,
        PROJECT_PAINT_PROPERTIES as _PAINT_PROPERTIES,
        PROJECT_TEXT_IMAGE_FILL_ATTR as _TEXT_IMAGE_FILL_ATTR,
        accumulated_transform_matrix as _accumulated_matrix,
        detect_text_lang as _detect_text_lang,
        font_px_to_hpt as _font_px_to_hpt,
        is_cjk_char as _is_cjk_char,
        is_nonuniform_scale_matrix as _is_nonuniform_scale_matrix,
        is_picture_effect_carrier as _is_picture_effect_carrier,
        matrix_multiply as _matrix_multiply,
        parse_inline_style as _parse_inline_style,
        parse_project_geometry_length as _parse_project_geometry_length,
        parse_project_image_aspect_ratio as _parse_project_image_aspect_ratio,
        parse_project_opacity as _parse_project_opacity,
        parse_project_paint as _parse_project_paint,
        parse_svg_color as _parse_export_color,
        parse_svg_length as _parse_svg_length,
        parse_transform_matrix as _parse_transform_matrix,
        preset_is_aspect_sensitive as _preset_is_aspect_sensitive,
        project_definition_index as _project_definition_index,
        project_mask_errors as _project_mask_errors,
        px_to_emu as _px_to_emu,
        rect_to_dml_xfrm as _rect_to_dml_xfrm,
        redundant_font_stack_faces as _redundant_font_stack_faces,
        resolve_project_radii as _resolve_project_radii,
        split_project_text_clusters as _split_project_text_clusters,
        svg_hidden_reason as _svg_hidden_reason,
        transform_point as _transform_point,
        unsafe_exported_font_faces as _unsafe_exported_font_faces,
        validate_dml_shape_matrix as _validate_dml_shape_matrix,
    )
except ImportError:
    _IDENTITY_MATRIX = None
    _PAINT_PROPERTIES = None
    _TEXT_IMAGE_FILL_ATTR = 'data-pptx-text-image-fill'
    _accumulated_matrix = None
    _detect_text_lang = None
    _font_px_to_hpt = None
    _is_cjk_char = None
    _is_nonuniform_scale_matrix = None
    _is_picture_effect_carrier = None
    _matrix_multiply = None
    _parse_inline_style = None
    _parse_project_geometry_length = None
    _parse_project_image_aspect_ratio = None
    _parse_project_opacity = None
    _parse_project_paint = None
    _parse_export_color = None
    _parse_svg_length = None
    _parse_transform_matrix = None
    _preset_is_aspect_sensitive = None
    _project_definition_index = None
    _project_mask_errors = None
    _px_to_emu = None
    _rect_to_dml_xfrm = None
    _redundant_font_stack_faces = None
    _resolve_project_radii = None
    _split_project_text_clusters = None
    _svg_hidden_reason = None
    _transform_point = None
    _unsafe_exported_font_faces = None
    _validate_dml_shape_matrix = None

try:
    from hyperlink_contract import (
        SHAPE_HYPERLINK_ATTR as _SHAPE_HYPERLINK_ATTR,
        effective_top_level as _effective_top_level,
        project_hyperlink_errors as _project_hyperlink_errors,
        svg_hyperlink_href as _svg_hyperlink_href,
    )
except ImportError:
    _SHAPE_HYPERLINK_ATTR = 'data-pptx-shape-hyperlink'
    _project_hyperlink_errors = None

    def _effective_top_level(child: ET.Element) -> ET.Element:
        return child

try:
    from svg_to_pptx.drawingml.converter import (
        SvgNativeConversionError as _SvgNativeConversionError,
        collect_hidden_visuals as _collect_hidden_visuals,
        collect_unsupported_visuals as _collect_unsupported_visuals,
        preserved_native_text_body as _preserved_native_text_body,
    )
except ImportError:
    _SvgNativeConversionError = None
    _collect_hidden_visuals = None
    _collect_unsupported_visuals = None
    _preserved_native_text_body = None

try:
    from svg_to_pptx.drawingml.styles import (
        OOXML_PATTERN_PRESETS,
        parse_pattern_colors as _parse_pattern_colors,
        parse_pattern_preset as _parse_pattern_preset,
    )
except ImportError:
    OOXML_PATTERN_PRESETS = frozenset()
    _parse_pattern_preset = None
    _parse_pattern_colors = None

try:
    from svg_to_pptx.drawingml.connectors import resolve_connector_targets as _resolve_connector_targets
    from svg_to_pptx.drawingml.context import ConvertContext as _ConvertContext
    from svg_to_pptx.drawingml.elements import (
        _read_image_size as _dml_read_image_size,
        _resolve_image_meet_fit,
        clip_path_is_noop_plain_rect as _clip_path_is_noop_plain_rect,
        clipped_meet_error as _clipped_meet_error,
        drawingml_text_frame_width_emu as _drawingml_text_frame_width_emu,
        empty_clip_path_reason as _empty_clip_path_reason,
        estimate_single_line_text_frame_width as _estimate_single_line_text_frame_width,
        load_project_image_source as _load_project_image_source,
        parse_project_nested_svg_crop as _parse_project_nested_svg_crop,
        project_clip_path_errors as _project_clip_path_errors,
        project_image_errors as _project_image_errors,
        validate_single_line_text_run_advances as _validate_single_line_text_run_advances,
        validate_preset_geometry_metadata as _validate_preset_geometry_metadata,
    )
except ImportError:
    _resolve_connector_targets = None
    _ConvertContext = None
    _dml_read_image_size = None
    _resolve_image_meet_fit = None
    _clip_path_is_noop_plain_rect = None
    _clipped_meet_error = None
    _drawingml_text_frame_width_emu = None
    _empty_clip_path_reason = None
    _estimate_single_line_text_frame_width = None
    _load_project_image_source = None
    _parse_project_nested_svg_crop = None
    _project_clip_path_errors = None
    _project_image_errors = None
    _validate_single_line_text_run_advances = None
    _validate_preset_geometry_metadata = None

try:
    from svg_to_pptx.drawingml.text_properties import (
        normalize_project_text_segments as _normalize_project_text_segments,
        parse_project_font_weight as _parse_project_font_weight,
        parse_project_text_anchor as _parse_project_text_anchor,
        resolve_project_xml_space as _resolve_project_xml_space,
        resolve_project_font_sizes as _resolve_project_font_sizes,
        resolve_project_letter_spacings as _resolve_project_letter_spacings,
    )
except ImportError:
    _normalize_project_text_segments = None
    _parse_project_font_weight = None
    _parse_project_text_anchor = None
    _resolve_project_xml_space = None
    _resolve_project_font_sizes = None
    _resolve_project_letter_spacings = None

try:
    from pptx_to_svg.preset_authoring import (
        AUTHORING_ATTR as _AUTHORING_ATTR,
        authored_preset_encoding as _authored_preset_encoding,
        validate_authored_preset_group as _validate_authored_preset_group,
        validate_authored_preset_tree as _validate_authored_preset_tree,
    )
except ImportError:
    _AUTHORING_ATTR = 'data-pptx-authoring'
    _authored_preset_encoding = None
    _validate_authored_preset_group = None
    _validate_authored_preset_tree = None

try:
    from pptx_shapes import (
        CONNECTOR_PRESET_TYPES as _CONNECTOR_PRESET_TYPES,
        resolve_preset_preview_hash as _resolve_preset_preview_hash,
    )
except ImportError:
    _CONNECTOR_PRESET_TYPES = frozenset()
    _resolve_preset_preview_hash = None

try:
    from svg_to_pptx.native_objects import (
        validate_native_object_marker as _validate_native_object_marker,
    )
except ImportError:
    _validate_native_object_marker = None

try:
    from svg_to_pptx.native_objects import (
        validate_native_object_marker_with_warnings as _validate_native_object_marker_with_warnings,
    )
except ImportError:
    _validate_native_object_marker_with_warnings = None

try:
    from svg_to_pptx.native_objects import (
        native_object_marker_warnings as _native_object_marker_warnings,
    )
except ImportError:
    _native_object_marker_warnings = None

try:
    from svg_to_pptx.native_objects import (
        INLINE_FORMULA_ATTR as _INLINE_FORMULA_ATTR,
        PSEUDO_REPLACEMENT_ATTRS as _PSEUDO_REPLACEMENT_ATTRS,
        estimate_inline_formula_vertical_extent as _estimate_inline_formula_vertical_extent,
        native_fallback_kind as _native_fallback_kind,
        inline_formula_marker_errors as _inline_formula_marker_errors,
        native_marker_legacy_warnings as _native_marker_legacy_warnings,
        native_replacement_kind as _native_replacement_kind,
        native_replacement_status as _native_replacement_status,
        require_fresh_native_fallback as _require_fresh_native_fallback,
    )
except ImportError:
    _INLINE_FORMULA_ATTR = 'data-pptx-inline-formula'
    _PSEUDO_REPLACEMENT_ATTRS = frozenset({
        'data-pptx-chart',
        'data-pptx-table',
        'data-pptx-formula',
        'data-pptx-native-chart',
        'data-pptx-native-table',
        'data-pptx-native-formula',
    })
    _estimate_inline_formula_vertical_extent = None
    _native_fallback_kind = None
    _inline_formula_marker_errors = None
    _native_marker_legacy_warnings = None
    _native_replacement_kind = None
    _native_replacement_status = None
    _require_fresh_native_fallback = None

try:
    from svg_to_pptx.native_objects.marker_status import (
        collect_active_native_markers as _collect_active_native_markers,
        design_spec_missing_native_ready_warnings as _design_spec_missing_native_ready_warnings,
        native_marker_release_block_reason as _native_marker_release_block_reason,
        native_marker_status_errors as _native_marker_status_errors,
        parse_design_spec_native_ready as _parse_design_spec_native_ready,
        reconcile_design_spec_native_ready as _reconcile_design_spec_native_ready,
    )
except ImportError:
    _collect_active_native_markers = None
    _design_spec_missing_native_ready_warnings = None
    _native_marker_release_block_reason = None
    _native_marker_status_errors = None
    _parse_design_spec_native_ready = None
    _reconcile_design_spec_native_ready = None

try:
    from svg_to_pptx.semantic_markers import (
        SEMANTIC_ATTRS as _SEMANTIC_ATTRS,
        STRUCTURAL_ROLES as _STRUCTURAL_ROLES,
        is_static_page_frame as _is_static_page_frame,
        validate_semantic_markers as _validate_semantic_markers,
    )
except ImportError:
    _SEMANTIC_ATTRS = frozenset({
        'data-pptx-page-role',
        'data-pptx-role',
    })
    _STRUCTURAL_ROLES = frozenset({
        'background',
        'chrome',
        'decoration',
        'footer',
        'header',
        'logo',
        'page-number',
        'watermark',
    })
    _is_static_page_frame = None
    _validate_semantic_markers = None

try:
    from svg_to_pptx.use_expander import (
        UseExpansionError as _UseExpansionError,
        expand_local_use_references as _expand_local_use_references,
        expand_use_data_icons as _expand_use_data_icons,
    )
except ImportError:
    _UseExpansionError = None
    _expand_local_use_references = None
    _expand_use_data_icons = None

try:
    from svg_to_pptx.tspan_flattener import (
        classify_paragraph_block as _classify_paragraph_block,
        flatten_positional_tspans as _flatten_positional_tspans,
        has_mergeable_leading_text as _has_mergeable_leading_text,
        nested_positional_tspan_errors as _nested_positional_tspan_errors,
    )
except ImportError:
    _classify_paragraph_block = None
    _flatten_positional_tspans = None
    _has_mergeable_leading_text = None
    _nested_positional_tspan_errors = None

try:
    from svg_to_pptx.pptx_package.template_structure import (
        TemplateStructureError as _TemplateStructureError,
        _is_authored_preset_atom as _is_authored_preset_atom,
        load_pptx_structure_lock as _load_pptx_structure_lock,
        parse_optional_layout_slides as _parse_optional_layout_slides,
        parse_template_slide as _parse_template_structure_slide,
        parse_template_slides as _parse_template_structure_slides,
        structured_layout_definition_files as _structured_layout_definition_files,
        _structure_subtree_signature as _structure_subtree_signature,
        template_lock_errors as _template_lock_errors,
        template_prototype_errors as _template_prototype_errors,
        validate_template_svg as _validate_template_structure_svg,
    )
except ImportError:
    _TemplateStructureError = None
    _is_authored_preset_atom = None
    _load_pptx_structure_lock = None
    _parse_optional_layout_slides = None
    _parse_template_structure_slide = None
    _parse_template_structure_slides = None
    _structured_layout_definition_files = None
    _structure_subtree_signature = None
    _template_lock_errors = None
    _template_prototype_errors = None
    _validate_template_structure_svg = None

try:
    from svg_to_pptx.drawingml.theme_colors import (
        ThemeColorError as _ThemeColorError,
        resolve_project_colors as _resolve_project_colors,
    )
    from svg_to_pptx.drawingml.theme_fonts import (
        ThemeFontError as _ThemeFontError,
        resolve_project_typography as _resolve_project_typography,
    )
except ImportError:
    _ThemeColorError = None
    _ThemeFontError = None
    _resolve_project_colors = None
    _resolve_project_typography = None

try:
    from svg_finalize.embed_icons import (
        parse_use_element as _parse_icon_use,
        resolve_icon_path as _resolve_icon_path,
        suggest_icon_name as _suggest_icon_name,
    )
except ImportError:
    _parse_icon_use = None
    _resolve_icon_path = None
    _suggest_icon_name = None

try:
    from resource_paths import (
        SVG_WORK_DIR_NAMES as _SVG_WORK_DIR_NAMES,
        icon_dir_for_svg as _icon_dir_for_svg,
        project_root_for_svg_path as _project_root_for_svg_path,
        resolve_external_image_reference as _resolve_external_image_reference,
    )
except ImportError:
    _SVG_WORK_DIR_NAMES = frozenset()
    _icon_dir_for_svg = None
    _project_root_for_svg_path = None
    _resolve_external_image_reference = None


_ImagePlacement = Tuple[Path, str, Tuple[str, ...], Tuple[float, float, float, float] | None]
_ImageReferences = Dict[str, set[Path | None]]

HEX_VALUE_RE = re.compile(
    r"#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})"
)

# Master/Layout preflight validation. Structured deck/layout-template projects
# are checked at authoring time; the exporter remains the final OOXML/package
# authority. Flat projects only receive the negative guard that rejects authored
# structure metadata. Template roster/placeholder checks always run. Current
# bundled templates opt in to complete structure validation through their
# native_structure_mode: structured declaration. Legacy template-mode packages
# fail closed; Create Template must author a new current-contract workspace.
_CHECK_PPTX_STRUCTURED_PROJECT = True

_SPEC_RELATIONSHIPS_LINE_RE = re.compile(
    r'^\s*-\s*\*\*Relationships(?:\s*\([^)]*\))?\*\*\s*[:：]\s*(?P<value>.*)$'
)
_CARRIED_RELATION_WORD_RE = re.compile(
    r'\b(?:order|link|parent|membership)\b', re.IGNORECASE
)


def count_carried_relationship_pages(design_spec_text: str) -> int:
    """Keep the legacy four-atom line count for callers without slide identities."""
    count = 0
    for line in design_spec_text.splitlines():
        match = _SPEC_RELATIONSHIPS_LINE_RE.match(line)
        if match and _CARRIED_RELATION_WORD_RE.search(match.group('value')):
            count += 1
    return count


_PLAIN_RELATIONSHIPS_LINE_RE = re.compile(
    r'^\s*-\s*Relationships\s*[:：]\s*(?P<value>.*)$', re.IGNORECASE,
)
_RELATIONSHIP_NONE_RE = re.compile(
    r'^(?:none\b|(?:无|没有)(?:明确|显式)?(?:关系|关联)?(?=$|[（(，,。；;：:]))',
    re.IGNORECASE,
)
_RELATIONSHIP_RE = re.compile(
    r'(?P<negated>(?:没有|不存在|无|不|未)(?:明确|直接|任何|构成|形成)?\s*|\b(?:no|not|without)\s+)?'
    r'(?:(?a:\b(?:order|link|parent|membership|contrast|overlap)\b)'
    r'|顺序|先后(?:顺序)?|时序|序列|依次|递进|因果|关联|相连|连接|对应|依赖|映射'
    r'|父子|上下级|层级|从属|隶属|归属|属于|同属|包含|分组|成员关系'
    r'|并列|对照|对比(?!度)|重叠|交叠|交集|相交|交叉)',
    re.IGNORECASE,
)


def _slide_relationship_status(block: str) -> str:
    """Classify one slide without interpreting arbitrary prose as a relationship."""
    status = 'unparsed'
    for line in block.splitlines():
        match = _SPEC_RELATIONSHIPS_LINE_RE.match(line) or _PLAIN_RELATIONSHIPS_LINE_RE.match(line)
        if not match:
            continue
        value = match['value'].strip('`* ')
        if _RELATIONSHIP_NONE_RE.match(value):
            status = 'none'
        elif any(not atom['negated'] for atom in _RELATIONSHIP_RE.finditer(value)):
            return 'named'
    return status


_BARE_HEX_VALUE_RE = re.compile(
    r"(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})"
)
_BOUNDS_ATTR = 'data-pptx-bounds'
_MORPH_STAGING_ATTR = 'data-pptx-morph-staging'
_BOUNDS_OVERFLOW_TOLERANCE = 1.0
_BOUNDS_OVERFLOW_ERROR_RATIO = 0.05
_ROUNDTRIP_TEXT_CALIBRATION_CAP = 0.10
# A missing advance alone says nothing about glyph coverage. Limit this
# cross-platform advisory to symbols known to depend on font fallback.
_HIGH_RISK_SYMBOLS = frozenset('↗↘↖↙➔➜➝➞➡➢➣➤▸▹◂◃▪▫')
_PARAGRAPH_LINE_GAP_MIN_RATIO = 0.9
_PARAGRAPH_LINE_GAP_MAX_RATIO = 2.05
_PARAGRAPH_LINE_X_TOLERANCE = 0.5
_PARAGRAPH_LINE_MIN_TOTAL_CHARS = 12
_PARAGRAPH_LINE_MIN_LONGEST_CHARS = 8
_PARAGRAPH_LINE_TERMINATOR_RE = re.compile(r'[.!?。！？;；]["\'”’）)]*$')
_PARAGRAPH_LIST_MARKER_RE = re.compile(
    r'^\s*(?:[•·・▪◦‣]\s*|[-–—*]\s+|\d+[.)、]\s+|[（(]\d+[）)]\s*)\S+'
)
_LEGACY_PPTX_ATTRIBUTE_RENAMES = {
    'data-pptx-module-bounds': _BOUNDS_ATTR,
    'data-pptx-placeholder-bounds': _BOUNDS_ATTR,
    'data-pptx-placeholder-carrier': 'data-pptx-carrier',
    'data-pptx-placeholder-binding': 'data-pptx-binding',
    'data-pptx-placeholder-idx': 'data-pptx-idx',
}
_PPTX_ROOT_STRUCTURE_ATTRS = (
    'data-pptx-master',
    'data-pptx-master-name',
    'data-pptx-layout',
    'data-pptx-layout-name',
)
_PPTX_ROOT_VISIBILITY_ATTRS = (
    'data-pptx-show-master-shapes',
    'data-pptx-show-inherited-shapes',
)
_PPTX_STRUCTURE_ATTRS = frozenset({
    *_PPTX_ROOT_STRUCTURE_ATTRS,
    *_PPTX_ROOT_VISIBILITY_ATTRS,
    'data-pptx-layer',
    'data-pptx-layout-kind',
    'data-pptx-placeholder',
    'data-pptx-binding',
    'data-pptx-carrier',
    'data-pptx-idx',
})
_PPTX_PLACEHOLDER_DETAIL_ATTRS = frozenset({
    'data-pptx-binding',
    'data-pptx-idx',
})
_PPTX_STRUCTURE_SECTION_RE = re.compile(
    r"(?ms)^##[ \t]+pptx_structure[ \t]*\r?\n(.*?)(?=^##[ \t]+|\Z)"
)
_PPTX_STRUCTURE_MODE_RE = re.compile(
    r"(?m)^-[ \t]+mode[ \t]*:[ \t]*([^\s#]+)[ \t]*(?:#.*)?$"
)
def _compact_preset_ancestor_paint(
    root: ET.Element,
) -> list[tuple[str, tuple[str, ...]]]:
    """Return compact presets affected by compatible ancestor paint."""
    if (
        _authored_preset_encoding is None
        or _validate_authored_preset_group is None
    ):
        return []
    parents = {
        child: parent
        for parent in root.iter()
        for child in parent
    }
    affected: list[tuple[str, tuple[str, ...]]] = []
    for group in root.iter():
        if (
            not is_svg_element(group, root=root)
            or _authored_preset_encoding(group) != 'compact'
            or _validate_authored_preset_group(group)
        ):
            continue
        relevant = {'opacity'}
        if group.get('fill') != 'none' and group.get('fill-opacity') is None:
            relevant.add('fill-opacity')
        if group.get('stroke') != 'none':
            for name in (
                'stroke-opacity',
                'stroke-dasharray',
                'stroke-linecap',
                'stroke-linejoin',
                'stroke-miterlimit',
            ):
                if group.get(name) is None:
                    relevant.add(name)

        inherited: set[str] = set()
        ancestor = parents.get(group)
        while ancestor is not None:
            declarations = {
                name: ancestor.get(name) or ''
                for name in relevant
                if ancestor.get(name) is not None
            }
            for declaration in (ancestor.get('style') or '').split(';'):
                name, separator, value = declaration.partition(':')
                name = name.strip().lower()
                if separator and name in relevant:
                    declarations[name] = value.strip()
            for name, value in declarations.items():
                normalized = value.strip().lower()
                if name in {'opacity', 'fill-opacity', 'stroke-opacity'}:
                    try:
                        if float(normalized) == 1:
                            continue
                    except ValueError:
                        pass
                elif name == 'stroke-dasharray' and normalized == 'none':
                    continue
                elif name == 'stroke-linecap' and normalized == 'butt':
                    continue
                elif name == 'stroke-linejoin' and normalized == 'miter':
                    continue
                inherited.add(name)
            ancestor = parents.get(ancestor)
        if inherited:
            affected.append((
                group.get('id') or '(no id)',
                tuple(sorted(inherited)),
            ))
    return affected


def _declared_pptx_structure_mode(project_path: Path) -> str | None:
    """Return the explicitly locked SVG structure mode without a fallback."""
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


def _generated_theme_contract_errors(project_path: Path) -> List[str]:
    """Validate the current-project theme contract required by release export."""
    if (
        _ThemeColorError is None
        or _ThemeFontError is None
        or _resolve_project_colors is None
        or _resolve_project_typography is None
    ):
        return [
            "PowerPoint theme contract validation is unavailable because the "
            "theme loader modules could not be imported."
        ]
    try:
        _resolve_project_typography(project_path)
        _resolve_project_colors(project_path)
    except (_ThemeFontError, _ThemeColorError, ValueError) as exc:
        return [str(exc)]
    return []


def _parse_positive_bounds(
    value: str,
) -> Tuple[float, float, float, float]:
    """Parse one positive x/y/width/height boundary."""
    raw_values = [item for item in re.split(r"[\s,]+", value.strip()) if item]
    if len(raw_values) != 4:
        raise ValueError("must contain exactly four numbers: x y width height")
    try:
        values = tuple(float(item) for item in raw_values)
    except ValueError as exc:
        raise ValueError("must contain only numeric values") from exc
    if not all(math.isfinite(item) for item in values):
        raise ValueError("must contain only finite values")
    if values[2] <= 0 or values[3] <= 0:
        raise ValueError("must use positive width and height")
    return values


def _placeholder_bounds_error(value: str) -> str | None:
    """Return a concise error for invalid design-zone bounds."""
    try:
        _parse_positive_bounds(value)
    except ValueError as exc:
        return str(exc)
    return None


def _local_pptx_structure_errors(
    root: ET.Element,
    svg_path: Path,
    *,
    require_structure: bool,
) -> List[str]:
    """Validate the authoring shape of the structured SVG contract."""
    errors: List[str] = []
    root_values = {
        attr: (root.get(attr) or '').strip()
        for attr in _PPTX_ROOT_STRUCTURE_ATTRS
    }
    has_root_structure = any(root_values.values())
    if require_structure or has_root_structure:
        missing = [attr for attr, value in root_values.items() if not value]
        if missing:
            errors.append(
                f"{svg_path.name}: structured SVG root is missing "
                + ', '.join(missing)
            )
    for attr in _PPTX_ROOT_VISIBILITY_ATTRS:
        raw = root.get(attr)
        if raw is not None and raw not in {'true', 'false'}:
            errors.append(
                f"{svg_path.name}: root {attr} must be exactly 'true' or 'false'"
            )

    parent_by_id = {
        id(child): parent
        for parent in root.iter()
        for child in list(parent)
    }
    for elem in root.iter():
        tag = elem.tag.rsplit('}', 1)[-1]
        element_id = elem.get('id') or f"<{tag}>"
        parent = parent_by_id.get(id(elem))

        if elem is not root:
            nested_root_attrs = [
                attr for attr in (
                    *_PPTX_ROOT_STRUCTURE_ATTRS,
                    *_PPTX_ROOT_VISIBILITY_ATTRS,
                )
                if elem.get(attr) is not None
            ]
            if nested_root_attrs:
                errors.append(
                    f"{svg_path.name}: {element_id} carries root-only metadata "
                    + ', '.join(nested_root_attrs)
                )

        if elem.get('data-pptx-layout-kind') is not None:
            errors.append(
                f"{svg_path.name}: data-pptx-layout-kind is a legacy distillation "
                "attribute; restore the page to the structured contract"
            )

        layer = (elem.get('data-pptx-layer') or '').strip().lower()
        placeholder = (elem.get('data-pptx-placeholder') or '').strip().lower()
        if layer in {'master', 'layout'}:
            if parent is not root:
                errors.append(
                    f"{svg_path.name}: {element_id} data-pptx-layer={layer!r} "
                    "must be a direct child of the root <svg>"
                )
            if tag == 'g' and not (
                (_is_authored_preset_atom is not None and _is_authored_preset_atom(elem))
                or (_is_picture_effect_carrier is not None and _is_picture_effect_carrier(elem))
            ):
                errors.append(
                    f"{svg_path.name}: {element_id} is a <g> marked as {layer}; "
                    "Master/Layout fixed visuals must be root-level atomic elements"
                )
            if placeholder:
                errors.append(
                    f"{svg_path.name}: {element_id} cannot be both a fixed "
                    f"{layer} element and a placeholder slot"
                )

        detail_attrs = [
            attr for attr in _PPTX_PLACEHOLDER_DETAIL_ATTRS
            if elem.get(attr) is not None
        ]
        if detail_attrs and not placeholder:
            errors.append(
                f"{svg_path.name}: {element_id} uses placeholder detail metadata "
                "without data-pptx-placeholder"
            )

        if placeholder:
            if parent is not root:
                errors.append(
                    f"{svg_path.name}: placeholder slot {element_id} must be a "
                    "direct child of the root <svg>"
                )
            if tag != 'g':
                errors.append(
                    f"{svg_path.name}: placeholder slot {element_id} must be a "
                    "root-level <g>"
                )
            if not (elem.get('id') or '').strip():
                errors.append(
                    f"{svg_path.name}: every placeholder slot <g> requires a stable id"
                )
            wrapper_attrs = sorted(
                attr.rsplit('}', 1)[-1]
                for attr in elem.attrib
                if attr != 'id'
                and not attr.rsplit('}', 1)[-1].startswith('data-pptx-')
            )
            if wrapper_attrs:
                errors.append(
                    f"{svg_path.name}: placeholder slot {element_id} is an "
                    "authoring boundary and may carry only id/data-pptx-*; remove "
                    + ', '.join(wrapper_attrs)
                )
            bounds = (elem.get('data-pptx-bounds') or '').strip()
            if not bounds:
                errors.append(
                    f"{svg_path.name}: placeholder slot {element_id} requires "
                    "data-pptx-bounds"
                )
            else:
                bounds_error = _placeholder_bounds_error(bounds)
                if bounds_error:
                    errors.append(
                        f"{svg_path.name}: placeholder slot {element_id} bounds "
                        + bounds_error
                    )

            binding = (
                elem.get('data-pptx-binding') or 'carrier'
            ).strip().lower()
            if binding not in {'carrier', 'proxy'}:
                errors.append(
                    f"{svg_path.name}: placeholder slot {element_id} has unknown "
                    f"binding {binding!r}; use carrier or proxy"
                )
            carrier_descendants = [
                child for child in elem.iter()
                if child is not elem
                and child.get('data-pptx-carrier') is not None
            ]
            visual_children = [
                child for child in list(elem)
                if child.tag.rsplit('}', 1)[-1] not in _NON_VISUAL_SVG_TAGS
            ]
            direct_carriers = [
                child for child in visual_children
                if (child.get('data-pptx-carrier') or '').strip().lower()
                == 'true'
            ]
            nested_carriers = [
                child for child in carrier_descendants
                if parent_by_id.get(id(child)) is not elem
            ]
            if nested_carriers:
                names = ', '.join(
                    child.get('id') or f"<{child.tag.rsplit('}', 1)[-1]}>"
                    for child in nested_carriers
                )
                errors.append(
                    f"{svg_path.name}: placeholder slot {element_id} has nested "
                    f"carrier marker(s): {names}; the carrier must be a direct child"
                )
            if binding == 'carrier':
                if len(visual_children) != 1 or len(direct_carriers) != 1:
                    errors.append(
                        f"{svg_path.name}: placeholder slot {element_id} requires "
                        "exactly one visual direct child, marked "
                        "data-pptx-carrier=\"true\""
                    )
            if binding == 'proxy':
                if placeholder != 'object':
                    errors.append(
                        f"{svg_path.name}: proxy binding is allowed only for an "
                        f"object placeholder, not {placeholder!r}"
                    )
                if carrier_descendants:
                    errors.append(
                        f"{svg_path.name}: proxy placeholder slot {element_id} must "
                        "not declare a visible placeholder carrier"
                    )
                if not visual_children:
                    errors.append(
                        f"{svg_path.name}: proxy placeholder slot {element_id} must "
                        "contain visible Slide-local content"
                    )

        carrier_value = elem.get('data-pptx-carrier')
        if carrier_value is not None:
            if carrier_value.strip().lower() != 'true':
                errors.append(
                    f"{svg_path.name}: {element_id} "
                    "data-pptx-carrier must equal true"
                )
            if parent is None or not (
                parent.get('data-pptx-placeholder') or ''
            ).strip():
                errors.append(
                    f"{svg_path.name}: placeholder carrier {element_id} must be a "
                    "direct child of a root placeholder slot"
                )

        if tag in _NON_VISUAL_SVG_TAGS and (layer or placeholder):
            errors.append(
                f"{svg_path.name}: non-visual {element_id} cannot carry "
                "Master/Layout/placeholder ownership"
            )

    return list(dict.fromkeys(errors))


def _normalize_hex_rgb(value: str) -> str | None:
    """Normalize 3/4/6/8-digit HEX to alpha-free ``RRGGBB``."""
    if not HEX_VALUE_RE.fullmatch(value):
        return None
    color = value[1:]
    if len(color) in {3, 4}:
        color = ''.join(channel * 2 for channel in color)
    return color[:6].upper()


# Cheap numeric envelope for font-size role enforcement. Semantic role assignment
# is prompt-owned; Checker only verifies that a used value is close to at least
# one declared size anchor.
FONT_SIZE_ANCHOR_TOLERANCE_PX = 2.0
SPARSE_UNDECLARED_FONT_SIZE_MAX_OCCURRENCES = 2

# Oversampling alone does not imply distortion and is often harmless for small
# logos. Warn about downscaling only when the source also has material on-disk
# weight, because PPTX embeds the compressed source asset rather than raw pixels.
# 1280px=96 SVG px/in; at 1.5 device px/SVG px on 1080p, 2x becomes ~3x on-screen—visibly soft; smaller is not warned.
IMAGE_UPSCALE_WARN_RATIO = 2.0
IMAGE_DOWNSIZE_WARN_RATIO = 4.0
IMAGE_DOWNSIZE_WARN_MIN_BYTES = 1024 * 1024

def _spec_declared_kind(spec_path: Path) -> str | None:
    """Return one spec's kind, from its filename when it carries one."""
    match = _TEMPLATE_SPEC_NAME_RE.fullmatch(spec_path.name)
    if match is not None:
        return match.group('kind')
    return _design_spec_kind(spec_path)


def _roster_spec_paths(directory: Path) -> list[Path]:
    """Return every spec in one directory that owns an SVG roster."""
    roster = []
    for spec in _template_spec_paths(directory):
        match = _TEMPLATE_SPEC_NAME_RE.fullmatch(spec.name)
        if match is not None:
            if match.group('kind') in {'layout', 'deck'}:
                roster.append(spec)
        elif _design_spec_kind(spec) not in {'brand', 'style'}:
            roster.append(spec)
    return roster


def _roster_spec_path(directory: Path) -> Path | None:
    """Return the effective spec that owns this directory's SVG roster.

    A project root may carry both Layout and Deck. Layout owns reusable
    structure when present; Deck owns it only when no Layout is installed.
    """
    roster = _roster_spec_paths(directory)
    for spec in roster:
        if spec.name == 'design_spec.md':
            return spec
    for kind in ('layout', 'deck'):
        for spec in roster:
            if _spec_declared_kind(spec) == kind:
                return spec
    return None


def _design_spec_kind(spec_path: Path) -> str | None:
    """Return ``kind`` declared in Design Spec frontmatter.

    Lightweight detector that does not require PyYAML — scans only the
    frontmatter block (``---`` delimited).
    """
    try:
        text = spec_path.read_text(encoding='utf-8')
    except OSError:
        return None
    if not text.startswith('---\n'):
        return None
    end = text.find('\n---\n', 4)
    if end == -1:
        return None
    fm_block = text[4:end]
    for line in fm_block.splitlines():
        stripped = line.strip()
        match = re.fullmatch(
            r'''kind\s*:\s*(?:(['"])(brand|style|layout|deck)\1|'''
            r'''(brand|style|layout|deck))'''
            r'''(?:\s+#.*)?\s*''',
            stripped,
        )
        if match:
            return match.group(2) or match.group(3)
    return None


def _declared_template_structure_mode(target_path: Path) -> str | None:
    """Return a template directory's explicit native structure mode."""
    directory = target_path.parent if target_path.is_file() else target_path
    spec_path = _roster_spec_path(directory)
    if spec_path is None:
        return None
    try:
        text = spec_path.read_text(encoding='utf-8')
    except OSError:
        return None
    if not text.startswith('---\n'):
        return None
    end = text.find('\n---\n', 4)
    if end == -1:
        return None
    match = re.search(
        r'^native_structure_mode:\s*([A-Za-z0-9_-]+)\s*$',
        text[4:end],
        re.MULTILINE,
    )
    return match.group(1).lower() if match else None


def _declared_template_canvas_viewbox(target_path: Path) -> str | None:
    """Return a template design spec's locked root-canvas value."""
    directory = target_path.parent if target_path.is_file() else target_path
    spec_path = _roster_spec_path(directory)
    if spec_path is None:
        return None
    try:
        text = spec_path.read_text(encoding='utf-8')
    except OSError:
        return None
    if not text.startswith('---\n'):
        return None
    end = text.find('\n---\n', 4)
    if end == -1:
        return None
    match = re.search(
        r'^canvas_viewbox:\s*["\']?([^"\'\r\n]+?)["\']?\s*$',
        text[4:end],
        re.MULTILINE,
    )
    return match.group(1).strip() if match else None


def _template_structure_checks_enabled(target_path: Path) -> bool:
    """Return whether positive structure checks apply to this template."""
    return _declared_template_structure_mode(target_path) == 'structured'


def _direct_defs_index(
    root: ET.Element,
) -> tuple[Dict[str, ET.Element], set[str]]:
    """Return direct ``<defs>`` children by id plus duplicate ids."""
    definitions: Dict[str, ET.Element] = {}
    duplicates: set[str] = set()
    for defs_elem in root.iter():
        if _local_name(defs_elem) != 'defs':
            continue
        for child in defs_elem:
            definition_id = (child.get('id') or '').strip()
            if not definition_id:
                continue
            if definition_id in definitions:
                duplicates.add(definition_id)
            definitions[definition_id] = child
    return definitions, duplicates


def _effective_presentation_value(
    elem: ET.Element,
    name: str,
    parent_by_id: Dict[int, ET.Element],
) -> str | None:
    """Resolve one inherited presentation property for validation."""
    current: ET.Element | None = elem
    while current is not None:
        style_values = (
            _parse_inline_style(current.get('style'))
            if _parse_inline_style is not None else {}
        )
        if name in style_values:
            return style_values[name]
        direct = current.get(name)
        if direct is not None:
            return direct
        current = parent_by_id.get(id(current))
    return None


def _parse_viewbox_values(viewbox: str) -> Tuple[float, float, float, float] | None:
    """Parse a root viewBox into four numeric values."""
    try:
        parsed = parse_project_viewbox(viewbox)
    except CanvasContractError:
        return None
    return 0.0, 0.0, float(parsed.width), float(parsed.height)


def _parse_placeholders_fallback(block: str) -> Dict[str, Tuple[str, ...]]:
    """Tiny YAML-free reader for the documented ``placeholders:`` shape.

    Used only when PyYAML is unavailable. Recognized lines (indentation-aware,
    two-space indent assumed):

    .. code-block:: yaml

        placeholders:
          01_cover: ["{{TITLE}}", "{{LOGO}}"]
          03_content: []
          03a_content_two_col:
            - "{{LEFT_TITLE}}"
            - "{{RIGHT_TITLE}}"

    Anything outside this minimal grammar is silently skipped — designers who
    rely on advanced YAML should install pyyaml.
    """
    out: Dict[str, Tuple[str, ...]] = {}
    inline_re = re.compile(
        r"^\s{2}([A-Za-z0-9_]+)\s*:\s*\[(.*)\]\s*$"
    )
    empty_re = re.compile(r"^\s{2}([A-Za-z0-9_]+)\s*:\s*\[\s*\]\s*$")
    block_header_re = re.compile(r"^\s{2}([A-Za-z0-9_]+)\s*:\s*$")
    item_re = re.compile(r'^\s{4}-\s*"?([^"]+)"?\s*$')

    in_section = False
    current_block_key: str | None = None
    current_items: List[str] = []

    def _flush_block() -> None:
        nonlocal current_block_key, current_items
        if current_block_key is not None:
            out[current_block_key] = tuple(current_items)
            current_block_key = None
            current_items = []

    for line in block.splitlines():
        if line.startswith("placeholders:"):
            in_section = True
            continue
        if not in_section:
            continue

        # End of section: dedent to a non-key line.
        if line and not line.startswith(" "):
            _flush_block()
            in_section = False
            continue

        if current_block_key is not None:
            m = item_re.match(line)
            if m:
                value = m.group(1).strip().strip('"').strip("'")
                if value:
                    current_items.append(value)
                continue
            # Block ended.
            _flush_block()

        if empty_re.match(line):
            key = empty_re.match(line).group(1)
            out[key] = ()
            continue

        m = inline_re.match(line)
        if m:
            key, raw = m.group(1), m.group(2)
            items = [p.strip().strip('"').strip("'") for p in raw.split(",")]
            out[key] = tuple(item for item in items if item)
            continue

        m = block_header_re.match(line)
        if m:
            current_block_key = m.group(1)
            current_items = []
            continue

    _flush_block()
    return out


@dataclass(frozen=True)
class _MapRegion:
    """A painted image rectangle intersected with an optional rounded clip in slide coordinates."""

    bounds: text_containers.Bounds
    clip: text_containers.Bounds | None = None
    rx: float = 0
    ry: float = 0

    def contains(self, box: text_containers.Bounds) -> bool:
        x0, y0, x1, y1 = box
        left, top, right, bottom = self.bounds
        if not (left <= x0 <= x1 <= right and top <= y0 <= y1 <= bottom):
            return False
        if not self.clip or not self.rx or not self.ry:
            return True
        # The furthest box corner must be inside the rounded corner's ellipse.
        # A full ellipse is a rounded rectangle with both radii at their maxima.
        left, top, right, bottom = self.clip
        dx = max(0, left + self.rx - x0, x1 - right + self.rx)
        dy = max(0, top + self.ry - y0, y1 - bottom + self.ry)
        return (dx / self.rx) ** 2 + (dy / self.ry) ** 2 <= 1


@dataclass(frozen=True)
class _ReadingLimits:
    small_pt: float
    limit_pct: int
    table_pt: float
    body_floor_pt: float
    body_target_pt: float
    body_small_pt: float
    body_limit_pct: int


_READING_LIMITS = {
    'balanced': _ReadingLimits(
        small_pt=11, limit_pct=40, table_pt=10.5,
        body_floor_pt=12, body_target_pt=13.5, body_small_pt=12.75, body_limit_pct=30,
    ),
    'presentation': _ReadingLimits(
        small_pt=12, limit_pct=25, table_pt=12,
        body_floor_pt=15, body_target_pt=18, body_small_pt=16.5, body_limit_pct=25,
    ),
    'text': _ReadingLimits(
        small_pt=9, limit_pct=45, table_pt=9,
        body_floor_pt=10.5, body_target_pt=12, body_small_pt=11.25, body_limit_pct=35,
    ),
}

_SLIDE_CANVAS_FORMATS = frozenset({'ppt169', 'ppt43', 'ppt1610'})
_SURFACE_ADVISORY_MIN_PX = {
    'a4': 22.0,
    'a4_landscape': 22.0,
    'letter': 22.0,
    'letter_landscape': 22.0,
    'ecommerce_detail': 22.0,
    'ig_portrait': 24.0,
    'xiaohongshu': 24.0,
    'moments': 24.0,
    'pinterest': 24.0,
    'story': 26.0,
    'wechat': 18.0,
    'og_card': 20.0,
    'fb_cover': 16.0,
    'banner': 24.0,
    'youtube_banner': 24.0,
    'social_header': 20.0,
    'linkedin_banner': 18.0,
    'invitation': 22.0,
    'business_card': 20.0,
    'cinema219': 26.0,
    'ultrawide': 26.0,
    'rollup': 26.0,
}


def _canvas_surface_profile(
    canvas: Optional[Tuple[float, float, float, float]],
) -> Tuple[Optional[str], bool]:
    """Return (registered_format_id_or_None, is_slide_canvas) for a viewBox."""
    if not canvas or canvas[2] <= 0 or canvas[3] <= 0:
        return 'ppt169', True
    vw, vh = canvas[2], canvas[3]
    for fmt_key, info in CANVAS_FORMATS.items():
        if abs(vw - info['width']) < 0.5 and abs(vh - info['height']) < 0.5:
            return fmt_key, fmt_key in _SLIDE_CANVAS_FORMATS
    ratio = vw / vh
    if vw >= 900 and vh >= 500 and any(
        abs(ratio - target) <= 0.02 for target in (16 / 9, 4 / 3, 16 / 10)
    ):
        return None, True
    return None, False


def _non_slide_advisory_min_px(
    canvas_id: Optional[str],
    canvas: Tuple[float, float, float, float],
) -> float:
    """Viewing-distance advisory body floor (SVG px) for non-slide surfaces."""
    if canvas_id and canvas_id in _SURFACE_ADVISORY_MIN_PX:
        return _SURFACE_ADVISORY_MIN_PX[canvas_id]
    vw, vh = canvas[2], canvas[3]
    short = min(vw, vh)
    long_side = max(vw, vh)
    span = min(long_side, 3.0 * short)
    start_px = round(span * 0.029)
    return float(max(10, round(start_px * 0.85)))


class SVGQualityChecker:
    """SVG quality checker"""

    # Default placeholder convention per page-type prefix. This is a *hint*,
    # not a hard contract: templates may define their own placeholder vocabulary
    # via `placeholders:` in design_spec.md frontmatter (see
    # references/template-designer.md §4). Missing default placeholders surface
    # as warnings, never errors — designers may legitimately swap
    # `{{THANK_YOU}}` for `{{CLOSING_MESSAGE}}`, omit `{{DATE}}` when irrelevant,
    # or build content variants with bespoke slot vocabularies.
    #
    # Variants reuse the parent type's expectation (`03a_content_two_col.svg`
    # is matched by the same `content` rules as `03_content.svg`).
    #
    # Keys are page-type tokens, not numbered stems: template numbering is
    # presentation order within one template and shifts when the optional
    # TOC page is present (`02_chapter` in a four-page roster, `03_chapter`
    # in a five-page roster with `02_toc`), so the defaults must apply to
    # both spellings.
    DEFAULT_PLACEHOLDER_CONVENTION = {
        "cover": ("{{TITLE}}",),  # only the title is universally expected
        "chapter": ("{{CHAPTER_TITLE}}",),
        "toc": (),  # TOC layouts vary too widely to assert anything
        "content": ("{{PAGE_TITLE}}",),
        "ending": (),  # ending pages legitimately use varied vocabularies
    }

    def __init__(
        self,
        *,
        template_mode: bool = False,
        quick_generate: bool = False,
        canonical_authoring: bool = False,
        no_animations: bool = False,
        animation_config: str | None = None,
    ):
        self.template_mode = template_mode
        self._image_pixel_sizes: Dict[Path, Tuple[float, float]] = {}
        self.scan_banner = True
        self.quick_generate = quick_generate
        self.canonical_authoring = canonical_authoring
        self.no_animations = no_animations
        self.animation_config = animation_config
        self.results = []
        self.typography_prefix = ''
        self._typography: dict[str, dict[str, Counter]] = {}
        self._font_usage: dict[str, dict] = {}
        self._input_issues: list[str] = []
        self._roundtrip_source_fingerprint: Dict[str, object] | None = None
        self.summary = {
            'total': 0,
            'passed': 0,
            'warnings': 0,
            'errors': 0
        }
        self.issue_types = defaultdict(int)
        # spec_lock anchor comparison state (populated only when
        # _parse_spec_lock is available and a spec_lock.md is found near the SVG)
        self._lock_cache: Dict[Path, Dict] = {}
        self._anchor_value_summary: Dict[str, Dict[str, set]] = {
            'colors': defaultdict(set),
            'fonts': defaultdict(set),
            'sizes': defaultdict(set),
        }
        self._undeclared_size_occurrences: Counter[str] = Counter()
        self._undeclared_size_counts_ready = False
        self._lock_seen = False  # True when a palette or typography anchor is present.
        self._theme_checked_projects: set[Path] = set()
        self._source_manifest_cache: Dict[
            Path,
            Tuple[Dict, str | None],
        ] = {}
        self._project_facts_cache: Dict[
            Path,
            Tuple[frozenset[str], frozenset[str]],
        ] = {}
        self._source_manifest_errors_reported: set[Path] = set()
        # Template-mode aggregation (populated by check_directory when
        # template_mode=True). Each entry is (severity, kind, message) where
        # severity is 'error' or 'warning'. Printed in print_summary.
        self._template_issues: List[Tuple[str, str, str]] = []
        self._spec_only_template_kind: str | None = None
        self._template_roster_pages = 0
        self._animation_issues: List[Tuple[str, str]] = []
        self._illustration_issues: List[Tuple[str, str, str]] = []
        self._communication_trace_issues: List[Tuple[str, str]] = []
        self._communication_traced_projects: set[Path] = set()
        self._pptx_structure_issues: List[Tuple[str, str]] = []
        self._visual_craft_issues: List[Tuple[str, str, str]] = []
        self._craft_pages: list[dict] = []
        self._has_incomplete_page_roster = False
        self._structured_native_slots: list[str] = []
        self._active_slide_count: int | None = None
        # Early/page stages see part of the roster, so a slide jump's upper
        # bound waits for the final gate.
        self.partial_roster = False
        self._prototype_by_output: Dict[Path, Path] = {}
        self._active_prototype_path: Path | None = None
        self._active_template_reuse_scope: str | None = None
        self._prototype_root_cache: Dict[Path, ET.Element | None] = {}
        self._source_import_summary: Dict[str, object] = {
            'warning_count': 0,
            'by_code': {},
        }
        self._aggregate_counts_applied = False

    @staticmethod
    def _append_inherited_info(
        result: Dict,
        kind: str,
        message: str,
    ) -> None:
        """Record prototype-owned diagnostics outside the warning channel."""
        result['info'].setdefault('inherited', []).append({
            'kind': kind,
            'message': message,
        })

    def _active_prototype_root(self) -> ET.Element | None:
        """Parse the selected mirror prototype once for inherited checks."""
        if (
            self._active_template_reuse_scope != 'mirror'
            or self._active_prototype_path is None
        ):
            return None
        path = self._active_prototype_path.resolve()
        if path in self._prototype_root_cache:
            return self._prototype_root_cache[path]
        try:
            root = ET.parse(path).getroot()
            hydrate_native_payload_refs(root, path)
        except (OSError, ET.ParseError, NativePayloadError):
            root = None
        self._prototype_root_cache[path] = root
        return root

    def check_file(
        self,
        svg_file: str,
        expected_format: str = None,
        *,
        expected_viewbox: str | None = None,
        expected_viewbox_label: str = "expected canvas",
    ) -> Dict:
        """
        Check a single SVG file

        Args:
            svg_file: SVG file path
            expected_format: Expected canvas format (e.g., 'ppt169')

        Returns:
            Check result dictionary
        """
        svg_path = Path(svg_file)

        if not svg_path.exists():
            return {
                'file': str(svg_file),
                'exists': False,
                'errors': ['File does not exist'],
                'warnings': [],
                'passed': False
            }

        result = {
            'file': svg_path.name,
            'path': str(svg_path),
            'exists': True,
            'errors': [],
            'warnings': [],
            'info': {},
            'passed': True
        }

        root = None
        try:
            source_bytes = svg_path.read_bytes()
            result['source_sha256'] = hashlib.sha256(source_bytes).hexdigest()
            content = source_bytes.decode('utf-8')

            # 0. Parse XML once — every other check assumes the file is valid
            # XML. Bail early on failure so the regex-based checks below don't
            # produce misleading errors on a broken document.
            root = self._parse_xml_root(content, result)
            if root is not None:
                self._check_canonical_authoring(root, result, source_bytes)
                try:
                    hydrated_payloads = hydrate_native_payload_refs(root, svg_path)
                except NativePayloadError as exc:
                    result['errors'].append(
                        f"Invalid native payload reference: {exc}"
                    )
                else:
                    if hydrated_payloads:
                        result['info']['native_payload_refs'] = hydrated_payloads

                roster = discover_slide_svgs(svg_path.parent) if self.quick_generate else []
                if (
                    roster
                    and svg_path.name == roster[0].name
                    and not (
                        root.get('lang')
                        or root.get('{http://www.w3.org/XML/1998/namespace}lang')
                    )
                ):
                    result['warnings'].append(
                        'Quick Mode roster declares no deck language: put '
                        'lang="<BCP-47>" (vi-VN, he-IL, ...) on the first '
                        "page's root <svg>; export reads it for run proofing "
                        'language, right-to-left defaults, theme script slots '
                        'and docProps (advisory)'
                    )

                # 1. Check viewBox
                self._check_viewbox(
                    root,
                    svg_path,
                    result,
                    expected_format,
                    expected_viewbox=expected_viewbox,
                    expected_viewbox_label=expected_viewbox_label,
                )
                self._check_legacy_pptx_attributes(root, svg_path, result)
                self._record_carrier_receipt(root, result)

                # 1a. Validate exact importer transport before compatible
                # inline geometry is materialized on the shared tree.
                svg_contracts.check_nested_svg_crop_contract(root, result)

                # 2. Check forbidden elements
                svg_contracts.check_forbidden_elements(content, root, result)
                svg_contracts.check_mask_contract(root, result)

                # 2a. Validate direct geometry lengths and stroke widths.
                svg_contracts.check_geometry_length_values(root, result)
                self._check_shape_coordinate_ranges(root, result)

                # 2b. Validate line-presentation grammar and mappings.
                svg_contracts.check_stroke_style_values(root, result)

                # 2c. Validate image fit/crop grammar and mappings.
                self._check_image_contract(root, svg_path, result)
                svg_contracts.check_image_aspect_ratio_values(root, result)

                # 2d. Validate complete path-data and point-list grammar.
                svg_contracts.check_freeform_geometry_values(root, result)

                # 2e. Validate complete transform grammar and native mappings.
                svg_contracts.check_transform_values(root, result)

                # 2f. Validate opacity grammar and native alpha mappings.
                svg_contracts.check_opacity_values(root, result)

                # 2g. Validate the closed authoring-property surface and
                # conditional definition interfaces before export.
                svg_contracts.check_authoring_property_contract(root, result)
                svg_contracts.check_text_property_contract(root, result)
                self._check_preserved_txbody_contract(root, result)
                svg_contracts.check_paint_compatibility(root, result)
                svg_contracts.check_reference_spelling(root, result)
                svg_contracts.check_definition_contract(root, result)
                svg_contracts.check_paint_reference_contract(root, result)
                svg_contracts.check_marker_contract(root, result)
                svg_contracts.check_clip_path_contract(root, result)

                # 2h. Validate the supported shadow/glow filter interface.
                svg_contracts.check_imported_effect_status(root, result)
                svg_contracts.check_filter_effects(root, result)

                # 2i. Validate gradient definitions, stops, and coordinates.
                svg_contracts.check_gradient_interfaces(root, result)

                # 3. Check font-size values
                svg_contracts.check_font_size_values(content, result)

                # 4. Check fonts
                self._check_fonts(content, result)

                # 5. Check text wrapping methods
                self._check_text_elements(content, root, result)
                self._check_semantic_shape_text(root, result)
                if not self.template_mode:
                    self._check_internal_source_leaks(root, svg_path, result)

                # 5b. Validate native hyperlink targets and carrier structure.
                self._check_hyperlinks(root, result)

                # 6. Check image references (file existence and resolution)
                self._check_image_references(root, svg_path, result)

                # 7. Check icon placeholders resolve before post-processing.
                self._check_icon_placeholders(root, svg_path, result)

                # 7b. Reject visual elements the native converter cannot dispatch.
                self._check_unsupported_visual_elements(root, result)
                self._check_hidden_elements(root, result)

                # 7c. Fail closed on invalid PPTX preset/adjustment metadata.
                self._check_preset_geometry_metadata(root, result)
                self._check_preset_geometry_transforms(root, result)

                # 8. Check object-level animation anchor quality.
                self._check_animation_group_ids(root, svg_path, result)

                # 8b. Check <pattern> elements declare a PPTX preset.
                self._check_pattern_fills(root, result)

                # 8c. Check explicit native replacement markers before export.
                self._check_native_object_markers(root, result)

                # 8d. Validate explicit master/layout/placeholder metadata.
                if (
                    _template_structure_checks_enabled(svg_path)
                    if self.template_mode
                    else _CHECK_PPTX_STRUCTURED_PROJECT
                ):
                    self._check_pptx_structure_metadata(root, svg_path, result)

                # 8e. Validate rendering-neutral page/structure compiler hints.
                self._check_semantic_markers(root, svg_path, result)

                # 9. Compare values with spec_lock anchors. Additional colors
                #    and fonts are informational. Generated-page type sizes may
                #    stay sparse twice; the third occurrence is an error. Other
                #    spec-backed SVG locations retain advisory review. Templates
                #    do not ship a spec_lock.md, so skip in template mode.
                if not self.template_mode:
                    self._check_spec_lock_alignment(
                        content,
                        svg_path,
                        result,
                        root=root,
                    )

                # 10. Check web-sourced image attribution. Templates don't carry
                #    image_sources.json; skip in template mode.
                if not self.template_mode:
                    self._check_sourced_image_attribution(
                        root,
                        svg_path,
                        result,
                    )

                # 11. Contrast and reading-size checks.
                if not self.template_mode:
                    self._check_solid_background_contrast(
                        root,
                        result,
                    )
                    self._check_opaque_pattern_overlay(root, result)
                    self._check_readability(root, svg_path, result, content)
                    self._check_cjk_orphan_wraps(root, result)
                    if self.canonical_authoring:
                        self._check_production_copy(root, result)
                    self._record_craft_page(root, svg_path)

            # Determine pass/fail
            if self.template_mode:
                self._classify_preserved_mirror_geometry(svg_path, result)
            result['passed'] = len(result['errors']) == 0

        except Exception as e:
            result['errors'].append(f"Failed to read file: {e}")
            result['passed'] = False

        return self._record_result(result, root)

    def _classify_preserved_mirror_geometry(self, svg_path: Path, result: Dict) -> None:
        """Report immutable source geometry as inherited, never exempt edits.

        The materializer records the exact published SVG hash. Only its text
        width estimates and source-object overlap qualify; XML, assets, native
        payloads and reusable structure remain fully blocking.
        """
        manifest_path = svg_path.parent / 'template_execution_manifest.json'
        try:
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if (not isinstance(manifest, dict)
                or manifest.get('schema') != 'ppt-master.template-execution-manifest.v1'
                or manifest.get('replication_mode') != 'mirror'
                or manifest.get('source_geometry_unchanged') is not True
                or not re.fullmatch(r'[0-9a-f]{64}', str(manifest.get('source_package_sha256', '')))):
            return
        entries = manifest.get('templates')
        if not isinstance(entries, list):
            return
        if not any(isinstance(entry, dict)
                   and entry.get('prototype') == svg_path.name
                   and entry.get('source_svg_sha256') == result.get('source_sha256')
                   for entry in entries):
            return
        dependencies = manifest.get('source_files_sha256')
        if not isinstance(dependencies, dict) or not dependencies:
            return
        try:
            for relative, digest in dependencies.items():
                path = (svg_path.parent / relative).resolve()
                path.relative_to(svg_path.parent.parent.resolve())
                if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                    return
        except (OSError, ValueError, TypeError):
            return
        result['info']['mirror_source_unchanged'] = True
        source_import = manifest.get('source_import')
        if isinstance(source_import, dict):
            self._source_import_summary = source_import
        for bucket in ('errors', 'warnings'):
            for message in list(result[bucket]):
                if (
                    (message.startswith('<text') and ' exceeds ' in message)
                    or (message.startswith('<g ') and ' data-pptx-bounds overlaps ' in message)
                    or ('separate colliding text' in message)
                ):
                    result[bucket].remove(message)
                    result['info'].setdefault('inherited', []).append({
                        'kind': 'mirror-source-geometry', 'message': message,
                    })

    def _record_result(self, result: Dict, root: ET.Element | None = None) -> Dict:
        """Append one file result and update aggregate counters."""
        if root is not None and (self.template_mode or 'output_page' in result['info']):
            # Templates and round-trip pages skip the regular readability checks.
            try:
                self._record_typography(root, Path(result['path']))
            except (ValueError, TypeError, LookupError, ArithmeticError, RecursionError):
                pass  # Unmeasurable source content must not affect validation.
        result['diagnostics'] = diagnostics.file_diagnostics(result, root)
        self.summary['total'] += 1
        if result['passed']:
            if result['warnings']:
                self.summary['warnings'] += 1
            else:
                self.summary['passed'] += 1
        else:
            self.summary['errors'] += 1

        # Categorize issue types
        for error in result['errors']:
            self.issue_types[self._categorize_issue(error)] += 1

        self.results.append(result)
        return result

    def input_error(self, message: str) -> None:
        """Report an input failure even if no file result can be produced."""
        print(f"[ERROR] {message}")
        self._input_issues.append(message)
        self.summary['errors'] += 1
        self.issue_types['Input issues'] += 1

    def check_roundtrip_workspace(self, workspace: str) -> List[Dict]:
        """Check edited text on the resolved round-trip output page roster."""
        from authoring_roundtrip import (
            AuthoringRoundtripError,
            _generate_baseline_bundle,
            _load_current_assets,
            _load_documents,
            _load_page_plan,
            _parse_svg,
            roundtrip_source_fingerprint,
        )

        project_path = Path(workspace).resolve()
        authoring_dir = project_path / 'authoring-svg-flat'
        self._has_incomplete_page_roster = False
        self._structured_native_slots: list[str] = []
        if not project_path.is_dir():
            self.input_error(f"Round-trip workspace does not exist: {project_path}")
            return []
        if not authoring_dir.is_dir():
            self.input_error(f"Round-trip workspace has no authoring-svg-flat/: {project_path}")
            return []

        try:
            self._roundtrip_source_fingerprint = roundtrip_source_fingerprint(project_path)
            source_root, source_proxy_dir, documents, _, _ = _load_documents(
                project_path,
                authoring_dir,
            )
            pages, _ = _load_page_plan(
                project_path,
                authoring_dir,
                documents,
            )
            current_assets, inventory = _load_current_assets(
                project_path,
                authoring_dir,
                documents,
            )
            baseline_temporary, baseline_dir, baseline_assets = (
                _generate_baseline_bundle(
                    project_path,
                    source_root,
                    source_proxy_dir,
                    documents,
                    inventory,
                )
            )
        except (AuthoringRoundtripError, OSError, ValueError) as exc:
            self.input_error(f"Invalid round-trip workspace: {exc}")
            return []

        documents_by_slide = {
            document.source_slide: document
            for document in documents.values()
        }
        self._active_slide_count = len(pages)
        print(
            f"\n[SCAN] Checking {len(pages)} round-trip output SVG page(s) "
            "for edited-text horizontal capacity (single-line width per "
            "positioned line; vertical wrapping is not modeled)...\n"
        )
        try:
            baseline_roots = {
                source_slide: _parse_svg(
                    baseline_dir / document.name,
                )
                for source_slide, document in documents_by_slide.items()
            }
            for page in pages:
                result = self._check_roundtrip_file(
                    authoring_dir / page.svg_name,
                    documents_by_slide[page.source_slide],
                    baseline_roots[page.source_slide],
                    current_assets,
                    baseline_assets,
                    output_index=page.output_index,
                    source_slide=page.source_slide,
                )
                self._print_result(result)
        finally:
            baseline_temporary.cleanup()
        return self.results

    def _check_roundtrip_file(
        self,
        svg_path: Path,
        source_document,
        baseline_root: ET.Element,
        current_assets,
        baseline_assets,
        *,
        output_index: int,
        source_slide: int,
    ) -> Dict:
        """Check one resolved round-trip page, scoping text checks to edited text."""
        result = {
            'file': svg_path.name,
            'path': str(svg_path),
            'exists': svg_path.is_file(),
            'errors': [],
            'warnings': [],
            'info': {
                'output_page': output_index,
                'source_slide': source_slide,
            },
            'passed': True,
        }
        if not svg_path.is_file():
            result['errors'].append('File does not exist')
            result['passed'] = False
            return self._record_result(result)

        root = None
        try:
            source_bytes = svg_path.read_bytes()
            result['source_sha256'] = hashlib.sha256(source_bytes).hexdigest()
            content = source_bytes.decode('utf-8')
            root = self._parse_xml_root(content, result)
            if root is not None:
                self._check_authoring_stubs(root, result)
                self._check_icon_placeholders(root, svg_path, result)
                self._check_viewbox(root, svg_path, result, None)
                included_text_ids, unchanged_text_ids = (
                    self._roundtrip_text_diff_ids(
                        root,
                        source_document,
                        baseline_root,
                        current_assets,
                        baseline_assets,
                    )
                )
                result['info']['edited_text_elements'] = len(included_text_ids)
                unchanged_shape_ids = self._roundtrip_unchanged_semantic_shape_ids(
                    root,
                    source_document,
                    baseline_root,
                    current_assets,
                    baseline_assets,
                )
                self._check_semantic_shape_text(
                    root,
                    result,
                    included_text_ids=included_text_ids,
                    unchanged_shape_ids=unchanged_shape_ids,
                )
                if included_text_ids:
                    scoped_content = self._roundtrip_text_scope_content(
                        root,
                        included_text_ids,
                    )
                    changed_font_families = (
                        self._roundtrip_changed_font_families(
                            root,
                            baseline_root,
                            included_text_ids,
                        )
                    )
                    svg_contracts.check_font_size_values(scoped_content, result)
                    self._check_fonts(
                        scoped_content,
                        result,
                        font_families=changed_font_families,
                    )
                    self._check_text_output_geometry(
                        root,
                        result,
                        included_text_ids=included_text_ids,
                    )
                    self._check_text_bounds(
                        root,
                        result,
                        included_text_ids=included_text_ids,
                    )
                self._check_roundtrip_text_frames(
                    root,
                    result,
                    included_text_ids,
                    unchanged_text_ids,
                    baseline_root=baseline_root,
                )
                self._check_roundtrip_unsupported_table_edits(
                    root,
                    result,
                    included_text_ids,
                )
                self._check_roundtrip_chart_edits(root, baseline_root, source_document, result)
            result['passed'] = len(result['errors']) == 0
        except Exception as exc:
            result['errors'].append(f"Failed to read file: {exc}")
            result['passed'] = False
        return self._record_result(result, root)

    @staticmethod
    def _check_roundtrip_chart_edits(root, baseline_root, source_document, result: Dict) -> None:
        """Surface source-only chart losses before the round-trip export."""
        from authoring_roundtrip import (
            _layered_ref_index,
            _parse_svg,
            chart_rebuild_warning,
            prepare_imported_chart_edit,
        )
        baseline_by_ref = {node.get('data-pptx-source-ref'): node for node in baseline_root.iter()
                           if node.get('data-pptx-source-ref')}
        candidates = [node for node in root.iter() if node.get('data-pptx-replace-with') == 'chart'
                      and node.get('data-pptx-source-ref') in baseline_by_ref]
        if not candidates:
            return
        sources = _layered_ref_index(_parse_svg(source_document.layered_source_path))
        project_path = source_document.authoring_path.parent.parent
        for node in candidates:
            source_ref = node.get('data-pptx-source-ref')
            source = sources.get(source_ref)
            if source is None:
                continue
            try:
                _package, reason = prepare_imported_chart_edit(
                    node, baseline_by_ref[source_ref], source,
                    current_root=root, baseline_root=baseline_root,
                )
            except RuntimeError as exc:
                result['errors'].append(f"{_element_label(node)}: {exc}")
                continue
            if reason:
                result['warnings'].append(
                    f"{_element_label(node)} source_ref={source_ref}: "
                    + chart_rebuild_warning(project_path, source_document.source_slide, source_ref, reason)
                )

    @staticmethod
    def _check_roundtrip_unsupported_table_edits(
        root: ET.Element,
        result: Dict,
        included_text_ids: set[int],
    ) -> None:
        """Warn when an edited page rewrites a table the importer could not
        carry natively: it exports as shapes and a baked grid, not ``a:tbl``."""
        if not included_text_ids:
            return
        for frame in root.iter(f'{{{SVG_NS}}}g'):
            status = frame.get('data-pptx-replacement-status') or ''
            if not status.startswith('unsupported-table'):
                continue
            if not any(
                id(text) in included_text_ids
                for text in frame.iter(f'{{{SVG_NS}}}text')
            ):
                continue
            result['warnings'].append(
                f"{_element_label(frame)}: edited text belongs to a source table "
                f"the importer marked {status}; this page exports the table as "
                "positioned text over a baked grid, not a native a:tbl. Leave the "
                "table unchanged to restore the original, or accept shape output"
            )

    @staticmethod
    def _roundtrip_unchanged_semantic_shape_ids(
        root: ET.Element,
        source_document,
        baseline_root: ET.Element,
        current_assets,
        baseline_assets,
    ) -> set[int]:
        """Return semantic shape element ids whose source-ref subtree is unchanged."""
        from authoring_roundtrip import (
            _definition_changes,
            authoring_source_ref_is_unchanged,
        )
        from svg_authoring_view import SOURCE_REF_ATTRIBUTE

        baseline_by_ref: Dict[str, ET.Element] = {}
        for element in baseline_root.iter():
            source_ref = element.get(SOURCE_REF_ATTRIBUTE)
            if source_ref is not None:
                baseline_by_ref[source_ref] = element
        _, changed_definition_ids = _definition_changes(
            root,
            baseline_root,
            current_assets,
            baseline_assets,
        )
        unchanged_ids: set[int] = set()
        for shape in root.iter(f'{{{SVG_NS}}}g'):
            if shape.get(SEMANTIC_OBJECT_ATTRIBUTE) != SEMANTIC_SHAPE_KIND:
                continue
            source_ref = shape.get(SOURCE_REF_ATTRIBUTE)
            if not source_ref:
                continue
            record = source_document.source_refs.get(source_ref)
            baseline_owner = baseline_by_ref.get(source_ref)
            if (
                record is not None
                and baseline_owner is not None
                and authoring_source_ref_is_unchanged(
                    shape,
                    baseline_owner,
                    current_assets,
                    baseline_assets,
                    changed_definition_ids=changed_definition_ids,
                )
            ):
                unchanged_ids.add(id(shape))
        return unchanged_ids

    @staticmethod
    def _check_semantic_shape_text(
        root: ET.Element,
        result: Dict,
        *,
        included_text_ids: set[int] | None = None,
        unchanged_shape_ids: set[int] | None = None,
    ) -> None:
        """Report the exporter's semantic-shape contract before conversion."""
        parents = {id(child): parent for parent in root.iter() for child in parent}
        for shape in root.iter(f'{{{SVG_NS}}}g'):
            if shape.get(SEMANTIC_OBJECT_ATTRIBUTE) != SEMANTIC_SHAPE_KIND:
                continue
            if _svg_hidden_reason is not None and _svg_hidden_reason(
                shape, parents, preserve_native_carriers=True,
            ) is not None:
                continue
            try:
                component = semantic_shape_text_component(
                    shape, included_text_ids=included_text_ids,
                )
            except ValueError as exc:
                result['errors'].append(f"{_element_label(shape)}: {exc}")
                continue
            if unchanged_shape_ids is None or id(shape) not in unchanged_shape_ids:
                foreign = semantic_shape_foreign_children(shape)
                if foreign:
                    tags = ', '.join(sorted({_local_name(child) for child in foreign}))
                    result['errors'].append(
                        f"{_element_label(shape)}: Semantic shape contains extra "
                        f"child element(s) that single-shape export would drop ({tags}); "
                        "move extra shapes outside the semantic shape group or remove "
                        'data-pptx-semantic-object="shape"'
                    )
            if (
                component is None
                or _classify_paragraph_block is None
                or not any(
                    _local_name(child) == 'tspan'
                    and any(child.get(name) for name in ('x', 'y', 'dy'))
                    for child in component
                )
                or _classify_paragraph_block(
                    component, preserve_line_breaks=True,
                ) is not None
            ):
                continue
            result['errors'].append(
                f"{_element_label(shape)}: multi-line semantic shape text must "
                "stay one paragraph block, which export otherwise splits into "
                "several text components; write the first line on <text x y> "
                "and each later line as <tspan x dy>, never an absolute tspan y"
            )

    @staticmethod
    def _roundtrip_text_diff_ids(
        root: ET.Element,
        source_document,
        baseline_root: ET.Element,
        current_assets,
        baseline_assets,
    ) -> tuple[set[int], set[int]]:
        """Return edited and hash-unchanged source text carrier identities."""
        from authoring_roundtrip import (
            _definition_changes,
            authoring_source_ref_is_unchanged,
        )
        from svg_authoring_view import (
            SOURCE_PROXY_ATTRIBUTE,
            SOURCE_PROXY_KIND,
            SOURCE_REF_ATTRIBUTE,
        )

        baseline_by_ref: Dict[str, ET.Element] = {}
        for element in baseline_root.iter():
            source_ref = element.get(SOURCE_REF_ATTRIBUTE)
            if source_ref is None:
                continue
            if source_ref in baseline_by_ref:
                raise ValueError(
                    f"Regenerated baseline repeats source ref {source_ref!r}"
                )
            baseline_by_ref[source_ref] = element
        _, changed_definition_ids = _definition_changes(
            root,
            baseline_root,
            current_assets,
            baseline_assets,
        )
        parent_by_id = {
            id(child): parent
            for parent in root.iter()
            for child in list(parent)
        }
        unchanged_by_owner: Dict[int, bool] = {}
        baseline_signatures: Dict[int, Counter] = {}
        baseline_parent_by_id = {
            id(child): parent
            for parent in baseline_root.iter()
            for child in list(parent)
        }
        included: set[int] = set()
        unchanged_text: set[int] = set()
        for text_element in root.iter(f'{{{SVG_NS}}}text'):
            current: ET.Element | None = text_element
            source_owner: ET.Element | None = None
            source_ref: str | None = None
            source_proxy = False
            while current is not None:
                if (
                    current.get(SOURCE_PROXY_ATTRIBUTE)
                    == SOURCE_PROXY_KIND
                ):
                    source_proxy = True
                if source_owner is None:
                    candidate = current.get(SOURCE_REF_ATTRIBUTE)
                    if candidate:
                        source_owner = current
                        source_ref = candidate
                current = parent_by_id.get(id(current))
            if source_proxy:
                continue
            if source_owner is not None and source_ref is not None:
                record = source_document.source_refs.get(source_ref)
                if record is not None and record.representation == 'source-proxy':
                    continue
                owner_key = id(source_owner)
                unchanged = unchanged_by_owner.get(owner_key)
                if unchanged is None:
                    baseline_owner = baseline_by_ref.get(source_ref)
                    unchanged = bool(
                        record is not None
                        and baseline_owner is not None
                        and authoring_source_ref_is_unchanged(
                            source_owner,
                            baseline_owner,
                            current_assets,
                            baseline_assets,
                            changed_definition_ids=changed_definition_ids,
                            current_root=root,
                            baseline_root=baseline_root,
                        )
                    )
                    unchanged_by_owner[owner_key] = unchanged
                if unchanged:
                    unchanged_text.add(id(text_element))
                    continue
                # The owner changed, but this text may be one of the owner's
                # source texts moved vertically or left alone while a sibling
                # was edited: same runs, same x, same anchor. The source deck
                # already proved that it fits its frame, so it calibrates the
                # estimator instead of being re-estimated against it.
                baseline_owner = baseline_by_ref.get(source_ref)
                if baseline_owner is not None:
                    pool = baseline_signatures.get(owner_key)
                    if pool is None:
                        pool = Counter(
                            SVGQualityChecker._roundtrip_text_signature(
                                baseline_text,
                                baseline_parent_by_id,
                            )
                            for baseline_text in baseline_owner.iter(
                                f'{{{SVG_NS}}}text'
                            )
                        )
                        baseline_signatures[owner_key] = pool
                    signature = SVGQualityChecker._roundtrip_text_signature(
                        text_element,
                        parent_by_id,
                    )
                    if pool[signature] > 0:
                        pool[signature] -= 1
                        unchanged_text.add(id(text_element))
                        continue
            included.add(id(text_element))
        return included, unchanged_text

    @staticmethod
    def _roundtrip_text_signature(
        text_element: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> Tuple:
        """Width-relevant identity of one text: runs, style, x, anchor."""
        clone = copy.deepcopy(text_element)
        for node in clone.iter():
            for name in ('y', 'dy', 'id'):
                node.attrib.pop(name, None)
            if node is not clone:
                node.attrib.pop('x', None)
        clone.attrib.pop('x', None)
        effective = tuple(
            (
                name,
                _effective_presentation_value(text_element, name, parent_by_id)
                if _effective_presentation_value is not None
                else text_element.get(name),
            )
            for name in (
                'font-family',
                'font-size',
                'font-weight',
                'font-style',
                'letter-spacing',
                'text-anchor',
            )
        )
        return (
            text_element.get('x'),
            effective,
            ET.tostring(clone, encoding='unicode'),
        )

    @staticmethod
    def _roundtrip_edited_text_ids(
        root: ET.Element,
        source_document,
        baseline_root: ET.Element,
        current_assets,
        baseline_assets,
    ) -> set[int]:
        """Return edited text carrier identities for compatibility callers."""
        included, _unchanged = SVGQualityChecker._roundtrip_text_diff_ids(
            root,
            source_document,
            baseline_root,
            current_assets,
            baseline_assets,
        )
        return included

    @staticmethod
    def _roundtrip_text_scope_content(
        root: ET.Element,
        included_text_ids: set[int],
    ) -> str:
        """Serialize only edited text and its inherited presentation chain."""
        def clone_relevant(element: ET.Element) -> ET.Element | None:
            if (
                _local_name(element) == 'text'
                and id(element) in included_text_ids
            ):
                return copy.deepcopy(element)
            children = [
                clone
                for child in list(element)
                if (clone := clone_relevant(child)) is not None
            ]
            if element is not root and not children:
                return None
            clone = ET.Element(element.tag, dict(element.attrib))
            for child in children:
                clone.append(child)
            return clone

        scoped_root = clone_relevant(root)
        if scoped_root is None:
            return ''
        return ET.tostring(scoped_root, encoding='unicode')

    @staticmethod
    def _resolved_font_family(
        element: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> str | None:
        """Resolve inherited SVG font-family at one text carrier."""
        current: ET.Element | None = element
        while current is not None:
            style_values = (
                _parse_inline_style(current.get('style'))
                if _parse_inline_style is not None
                else {}
            )
            value = style_values.get('font-family')
            if value is None:
                value = current.get('font-family')
            if isinstance(value, str) and value.strip():
                normalized = value.strip()
                if normalized.casefold() not in {'inherit', 'unset'}:
                    return normalized
            current = parent_by_id.get(id(current))
        return None

    @staticmethod
    def _roundtrip_relative_path(
        element: ET.Element,
        ancestor: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> tuple[int, ...] | None:
        """Return child indices from one source-ref owner to a descendant."""
        reverse_path: List[int] = []
        current = element
        while current is not ancestor:
            parent = parent_by_id.get(id(current))
            if parent is None:
                return None
            reverse_path.append(
                next(
                    index
                    for index, child in enumerate(list(parent))
                    if child is current
                )
            )
            current = parent
        return tuple(reversed(reverse_path))

    @staticmethod
    def _roundtrip_baseline_context(
        current_owner: ET.Element,
        baseline_owner: ET.Element,
        path: tuple[int, ...],
    ) -> ET.Element:
        """Follow a matching relative path, stopping at the closest context."""
        current = current_owner
        baseline = baseline_owner
        for index in path:
            current_children = list(current)
            baseline_children = list(baseline)
            if index >= len(current_children) or index >= len(baseline_children):
                break
            current_child = current_children[index]
            baseline_child = baseline_children[index]
            if _local_name(current_child) != _local_name(baseline_child):
                break
            current = current_child
            baseline = baseline_child
        return baseline

    @classmethod
    def _roundtrip_changed_font_families(
        cls,
        root: ET.Element,
        baseline_root: ET.Element,
        included_text_ids: set[int],
    ) -> List[str]:
        """Return resolved edited fonts that differ from the source baseline."""
        from svg_authoring_view import SOURCE_REF_ATTRIBUTE

        parent_by_id = {
            id(child): parent
            for parent in root.iter()
            for child in list(parent)
        }
        baseline_parent_by_id = {
            id(child): parent
            for parent in baseline_root.iter()
            for child in list(parent)
        }
        baseline_by_ref = {
            source_ref: element
            for element in baseline_root.iter()
            if (source_ref := element.get(SOURCE_REF_ATTRIBUTE))
        }
        changed: List[str] = []
        seen: set[str] = set()
        for text_element in root.iter(f'{{{SVG_NS}}}text'):
            if id(text_element) not in included_text_ids:
                continue
            current_owner: ET.Element | None = text_element
            source_ref: str | None = None
            while current_owner is not None:
                source_ref = current_owner.get(SOURCE_REF_ATTRIBUTE)
                if source_ref:
                    break
                current_owner = parent_by_id.get(id(current_owner))
            baseline_owner = (
                baseline_by_ref.get(source_ref)
                if source_ref is not None
                else None
            )
            for carrier in text_element.iter():
                if _local_name(carrier) not in {'text', 'tspan'}:
                    continue
                if not re.sub(r'\s+', ' ', ''.join(carrier.itertext())).strip():
                    continue
                current_family = cls._resolved_font_family(
                    carrier,
                    parent_by_id,
                )
                if current_family is None:
                    continue
                baseline_context = baseline_root
                if current_owner is not None and baseline_owner is not None:
                    relative_path = cls._roundtrip_relative_path(
                        carrier,
                        current_owner,
                        parent_by_id,
                    )
                    if relative_path is not None:
                        baseline_context = cls._roundtrip_baseline_context(
                            current_owner,
                            baseline_owner,
                            relative_path,
                        )
                baseline_family = cls._resolved_font_family(
                    baseline_context,
                    baseline_parent_by_id,
                )
                normalized = cls._normalize_font_stack(current_family)
                if (
                    baseline_family is not None
                    and normalized
                    == cls._normalize_font_stack(baseline_family)
                ):
                    continue
                if normalized and normalized not in seen:
                    changed.append(current_family)
                    seen.add(normalized)
        return changed

    def _check_roundtrip_text_frames(
        self,
        root: ET.Element,
        result: Dict,
        included_text_ids: set[int],
        unchanged_text_ids: set[int],
        baseline_root: ET.Element | None = None,
    ) -> None:
        """Calibrate source text widths, then check edited owning frames."""
        helpers = (
            _estimate_single_line_text_frame_width,
            _parse_project_font_weight,
            _parse_project_geometry_length,
            _parse_project_text_anchor,
            _resolve_project_font_sizes,
            _resolve_project_letter_spacings,
        )
        if any(helper is None for helper in helpers):
            result['warnings'].append(
                'Unable to import text metrics; skipped edited-text frame-fit check'
            )
            return
        try:
            font_sizes = _resolve_project_font_sizes(root)
            letter_spacings = _resolve_project_letter_spacings(
                root,
                font_sizes,
            )
        except ValueError:
            return

        parent_by_id = {
            id(child): parent
            for parent in root.iter()
            for child in list(parent)
        }
        measured_unchanged = 0
        positive_overflow_ratios: List[float] = []
        for text_element in root.iter(f'{{{SVG_NS}}}text'):
            if id(text_element) not in unchanged_text_ids:
                continue
            if self._has_non_visual_ancestor(
                text_element,
                root,
                parent_by_id,
            ):
                continue
            if (
                self._is_hidden_element(text_element, parent_by_id)
                or self._has_zero_opacity(text_element, parent_by_id)
            ):
                continue
            visible_text = ''.join(text_element.itertext())
            if (
                not visible_text.strip()
                or ('{{' in visible_text and '}}' in visible_text)
            ):
                continue
            estimated = self._estimated_text_bounds(
                text_element,
                parent_by_id,
                font_sizes,
                letter_spacings,
                include_headroom=True,
            )
            if estimated is None:
                continue
            _frame_label, frame, _frame_error, frame_is_inferred = (
                self._roundtrip_text_frame(
                    text_element,
                    parent_by_id,
                )
            )
            if frame is None or frame_is_inferred:
                continue
            measured_unchanged += 1
            metrics = self._bounds_overflow_metrics(estimated, frame)
            if metrics is not None and metrics[1] > 0:
                positive_overflow_ratios.append(metrics[1])

        calibration = min(
            max(positive_overflow_ratios, default=0.0),
            _ROUNDTRIP_TEXT_CALIBRATION_CAP,
        )
        source_slot_overflow = self._roundtrip_source_slot_overflow(baseline_root)
        result['info']['roundtrip_text_calibration'] = {
            'factor': calibration,
            'measured_unchanged': measured_unchanged,
            'positive_unchanged': len(positive_overflow_ratios),
        }
        for text_element in root.iter(f'{{{SVG_NS}}}text'):
            if id(text_element) not in included_text_ids:
                continue
            if self._has_non_visual_ancestor(
                text_element,
                root,
                parent_by_id,
            ):
                continue
            if (
                self._is_hidden_element(text_element, parent_by_id)
                or self._has_zero_opacity(text_element, parent_by_id)
            ):
                continue
            visible_text = ''.join(text_element.itertext())
            if (
                not visible_text.strip()
                or ('{{' in visible_text and '}}' in visible_text)
            ):
                continue
            estimated = self._estimated_text_bounds(
                text_element,
                parent_by_id,
                font_sizes,
                letter_spacings,
                include_headroom=True,
            )
            if estimated is None:
                continue
            frame_label, frame, frame_error, frame_is_inferred = (
                self._roundtrip_text_frame(
                    text_element,
                    parent_by_id,
                )
            )
            text_label = self._text_diagnostic_label(text_element)
            if frame is None:
                detail = f': {frame_error}' if frame_error else ''
                result['warnings'].append(
                    f'Cannot verify owning frame for edited {text_label}{detail}; '
                    'set data-pptx-bounds on the authored text group or group '
                    'the text with its containing rect; preserve existing imported frames'
                )
                continue
            metrics = self._bounds_overflow_metrics(estimated, frame)
            if metrics is None or metrics[1] <= 0:
                continue
            _axes, horizontal_ratio, _vertical_ratio = metrics
            corrected_horizontal_ratio = max(
                horizontal_ratio - calibration,
                0.0,
            )
            if corrected_horizontal_ratio <= 0:
                continue
            # The source text of this same slot already reached this far.
            if horizontal_ratio <= source_slot_overflow.get(
                self._roundtrip_frame_source_ref(text_element, parent_by_id),
                0.0,
            ):
                continue
            left, top, right, bottom = estimated
            frame_left, frame_top, frame_right, frame_bottom = frame
            overflow_detail = (
                f'overflow horizontal {corrected_horizontal_ratio:.1%} after '
                f'{calibration:.1%} same-page source calibration '
                f'(raw {horizontal_ratio:.1%})'
                if calibration > 0
                else f'overflow horizontal {horizontal_ratio:.1%}'
            )
            finding = (
                f'{text_label} exceeds owning frame {frame_label} on the '
                f'horizontal axis: estimated text ({left:.1f}, {top:.1f})-'
                f'({right:.1f}, {bottom:.1f}), frame ({frame_left:.1f}, '
                f'{frame_top:.1f})-({frame_right:.1f}, {frame_bottom:.1f}), '
                f'{overflow_detail}; shorten or '
                'reflow the edited text, or '
                'enlarge its owning frame'
            )
            if frame_is_inferred:
                finding += (
                    '; frame inferred from a containing rect sibling; '
                    'set data-pptx-bounds on the authored text group to declare its bounds'
                )
            diagnostics.record(
                result, 'warning' if frame_is_inferred else 'error', finding,
                rule='text_frame_overflow', repair_kind='layout_decision',
                element_id=text_element.get('id'), metrics=diagnostics.bounds_metrics(estimated, frame),
                fix_hint='Reflow the edited text inside its owning frame or adjust the authored frame.',
            )

    @staticmethod
    def _roundtrip_frame_source_ref(
        text_element: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> str | None:
        """Return the source ref of the object whose frame owns one text."""
        current: ET.Element | None = text_element
        while current is not None:
            if current.get('data-pptx-frame') is not None:
                return current.get('data-pptx-source-ref')
            if current.get('data-pptx-bounds') is not None:
                return None
            current = parent_by_id.get(id(current))
        return None

    def _roundtrip_source_slot_overflow(
        self,
        baseline_root: ET.Element | None,
    ) -> Dict[str | None, float]:
        """Measure how far each imported slot's own source text overflows it."""
        if baseline_root is None:
            return {}
        try:
            font_sizes = _resolve_project_font_sizes(baseline_root)
            letter_spacings = _resolve_project_letter_spacings(
                baseline_root,
                font_sizes,
            )
        except ValueError:
            return {}
        parent_by_id = {
            id(child): parent
            for parent in baseline_root.iter()
            for child in list(parent)
        }
        overflow: Dict[str | None, float] = {}
        for text_element in baseline_root.iter(f'{{{SVG_NS}}}text'):
            source_ref = self._roundtrip_frame_source_ref(
                text_element,
                parent_by_id,
            )
            if source_ref is None:
                continue
            estimated = self._estimated_text_bounds(
                text_element,
                parent_by_id,
                font_sizes,
                letter_spacings,
                include_headroom=True,
            )
            _label, frame, _error, _inferred = self._roundtrip_text_frame(
                text_element,
                parent_by_id,
            )
            if estimated is None or frame is None:
                continue
            metrics = self._bounds_overflow_metrics(estimated, frame)
            if metrics is not None and metrics[1] > 0:
                overflow[source_ref] = max(
                    overflow.get(source_ref, 0.0),
                    metrics[1],
                )
        return overflow

    @staticmethod
    def _rect_geometry(rect: ET.Element) -> text_containers.Bounds:
        """Resolve a local rect before applying its ancestor transforms."""
        x = _parse_project_geometry_length(rect.get('x') or '0', 'x')
        y = _parse_project_geometry_length(rect.get('y') or '0', 'y')
        width = _parse_project_geometry_length(rect.get('width'), 'width')
        height = _parse_project_geometry_length(rect.get('height'), 'height')
        if not all(math.isfinite(v) for v in (x, y, width, height)) or width <= 0 or height <= 0:
            raise ValueError('must use finite positive width and height')
        return x, y, width, height

    @classmethod
    def _roundtrip_text_frame(
        cls,
        text_element: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> Tuple[
        str | None,
        Tuple[float, float, float, float] | None,
        str | None,
        bool,
    ]:
        """Resolve owning bounds or a containing rect in the text's own group."""
        current: ET.Element | None = text_element
        while current is not None:
            attribute = (
                'data-pptx-frame' if current.get('data-pptx-frame') is not None
                else 'data-pptx-bounds'
            )
            raw_frame = current.get(attribute)
            if raw_frame is not None:
                label = f'{_element_label(current)} {attribute}'
                try:
                    frame = _parse_positive_bounds(raw_frame)
                except ValueError as exc:
                    return label, None, f'{label} {exc}', False
                transformed = cls._transformed_rect_bounds(
                    current,
                    frame,
                    parent_by_id,
                )
                if transformed is None:
                    return (
                        label,
                        None,
                        f'{label} has an unresolved transform',
                        False,
                    )
                return label, transformed, None, False
            current = parent_by_id.get(id(current))

        if _parse_project_geometry_length is None:
            return None, None, 'the SVG length parser is unavailable', False
        parent = parent_by_id.get(id(text_element))
        if parent is None or _local_name(parent) != 'g':
            return None, None, None, False
        try:
            anchor_x = _parse_project_geometry_length(text_element.get('x') or '0', 'x')
            anchor_y = _parse_project_geometry_length(text_element.get('y') or '0', 'y')
        except (TypeError, ValueError):
            return None, None, 'the text anchor cannot be resolved', False
        anchor = cls._transformed_rect_bounds(
            text_element, (anchor_x, anchor_y, 0, 0), parent_by_id,
        )
        if anchor is None:
            return None, None, 'the text anchor has an unresolved transform', False
        rect_errors: List[str] = []
        siblings = list(parent)
        current_index = siblings.index(text_element)
        rects = sorted(
            (
                (abs(index - current_index), index, sibling)
                for index, sibling in enumerate(siblings)
                if _local_name(sibling) == 'rect'
                and sibling.get('data-pptx-role') not in {'decoration', 'background'}
            ),
            key=lambda item: (item[0], item[1]),
        )
        for _distance, _index, rect in rects:
            label = _element_label(rect)
            try:
                bounds = cls._rect_geometry(rect)
            except (TypeError, ValueError) as exc:
                rect_errors.append(f'{label} {exc}')
                continue
            transformed = cls._transformed_rect_bounds(rect, bounds, parent_by_id)
            if transformed is None:
                rect_errors.append(f'{label} has an unresolved transform')
            elif (
                transformed[0] <= anchor[0] <= transformed[2]
                and transformed[1] <= anchor[1] <= transformed[3]
            ):
                return label, transformed, None, True
        return (
            None,
            None,
            rect_errors[0] if rect_errors else None,
            False,
        )

    def _check_canonical_authoring(
        self,
        root: ET.Element,
        result: Dict,
        source_bytes: bytes,
    ) -> None:
        """Report SVG that was not compact when authored (advisory).

        The exporter accepts explicit declarations, so drift from the compact
        form never blocks. ``compact_svg_styles.py --inplace`` applies the
        deterministic normalization on request for authored project pages; it
        is not applied to structured template rosters, where per-slide
        compaction would make shared Master/Layout atoms diverge and shift
        native fallback hashes. Mirror materialization compacts its own tree
        before publication.
        """
        if not self.canonical_authoring:
            return
        errors = canonical_authoring_errors(
            root,
            # Authored-preset/native frames can intentionally retain the
            # helper's exact precision. Imported projections compact their
            # model-facing frames before publication, where provenance is
            # still known.
            compact_native_frames=False,
        )
        if not errors:
            return
        if self.template_mode:
            result['warnings'].extend(
                f"Noncanonical compact authoring: {error} "
                "(advisory; structured rosters keep their explicit form)"
                for error in errors
            )
            return
        for error in errors:
            message = f"Noncanonical compact authoring: {error}"
            if "redundant inherited style declarations" in error:
                safe = mechanical_style_patch(source_bytes, root) is not None
                hint = (
                    "Rerun this checker with --fix-mechanical to compact safe inherited styles."
                    if safe else "Keep explicit styles where inheritance or native fallback parity is uncertain."
                )
                diagnostics.record(
                    result, 'warning', f"{message} (advisory). {hint}",
                    rule='redundant_inherited_styles', fix_hint=hint,
                    repair_kind='mechanical_auto' if safe else 'semantic_decision',
                )
            else:
                result['warnings'].append(f"{message} (advisory)")

    def _parse_xml_root(self, content: str, result: Dict) -> ET.Element | None:
        """Parse the SVG content as well-formed XML.

        SVG is strict XML.  AI-generated decks frequently produce content that
        looks fine in HTML5-tolerant previews but fails strict XML parsing —
        common causes are HTML named entities (&nbsp; &mdash; &copy;…) and
        bare XML reserved characters in text (R&D, error < 5%).  Such pages
        cannot be exported to PPTX, so we surface them here as a hard error
        before any downstream check looks at them.

        Returns the parsed root when the document is well-formed; otherwise
        appends an error and returns None.
        """
        try:
            return ET.fromstring(content)
        except ET.ParseError as e:
            result['errors'].append(
                f"Invalid XML: {e} — SVG must be well-formed XML. "
                f"Use raw Unicode for typography (—, ©, →, NBSP); "
                f"escape XML reserved chars as &amp; &lt; &gt; &quot; &apos; "
                f"(see references/shared-standards-core.md §1)."
            )
            return None

    def _check_viewbox(
        self,
        root: ET.Element,
        svg_path: Path,
        result: Dict,
        expected_format: str = None,
        *,
        expected_viewbox: str | None = None,
        expected_viewbox_label: str = "expected canvas",
    ):
        """Validate the root page canvas and its project-level locks."""
        viewbox = root.get('viewBox')
        try:
            parsed = parse_project_svg_root(
                root,
                context=svg_path.name,
            )
        except CanvasContractError as exc:
            result['errors'].append(str(exc))
            return
        assert viewbox is not None
        result['info']['viewbox'] = viewbox
        if viewbox != parsed.canonical or not parsed.has_integer_dimensions:
            if parsed.has_integer_dimensions:
                recommendation = f'write viewBox="{parsed.canonical}"'
            else:
                recommendation = (
                    "fractional dimensions are reserved for compatible imported "
                    "custom slide sizes; new authoring uses integer pixels"
                )
            result['warnings'].append(
                f"Compatible non-canonical root viewBox {viewbox!r}; {recommendation}."
            )

        contracts: list[tuple[str, str]] = []
        if expected_viewbox is not None:
            contracts.append((expected_viewbox_label, expected_viewbox))
        elif not self.template_mode:
            lock = self._get_spec_lock(svg_path)
            if lock is not None and 'canvas' in lock:
                locked_viewbox = lock.get('canvas', {}).get('viewBox')
                if not locked_viewbox:
                    result['errors'].append(
                        "spec_lock.md canvas section must declare viewBox"
                    )
                else:
                    contracts.append(("spec_lock canvas", locked_viewbox))

        if expected_format and CANVAS_FORMATS:
            expected_format = normalize_canvas_format(expected_format)
        if expected_format in CANVAS_FORMATS:
            contracts.append((
                f"canvas format {expected_format!r}",
                CANVAS_FORMATS[expected_format]['viewbox'],
            ))
        elif expected_format is not None:
            result['errors'].append(f"Unsupported canvas format: {expected_format}")

        seen_contracts: set[tuple[str, str]] = set()
        for label, raw_expected in contracts:
            contract_key = (label, raw_expected)
            if contract_key in seen_contracts:
                continue
            seen_contracts.add(contract_key)
            try:
                expected = parse_project_viewbox(
                    raw_expected,
                    context=f"{label} viewBox",
                )
            except CanvasContractError as exc:
                result['errors'].append(str(exc))
                continue
            if parsed != expected:
                result['errors'].append(
                    f"viewBox mismatch: {label} requires '{expected.canonical}', "
                    f"got '{parsed.canonical}'"
                )

    def _check_image_contract(
        self,
        root: ET.Element,
        svg_path: Path,
        result: Dict,
    ) -> None:
        """Validate picture frames, references, and bytes before export."""
        if _project_image_errors is None:
            result['errors'].append(
                'Unable to import the image validator; cannot verify picture '
                'frames or media'
            )
            return
        _working_root, _parent_by_id, images = self._visible_image_elements(root)
        for image in images:
            result['errors'].extend(
                _project_image_errors(
                    image,
                    svg_path.parent,
                    allow_template_placeholders=self.template_mode,
                )
            )

    def _record_carrier_receipt(
        self,
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Record factual visible-carrier use without grading the design."""
        parent_by_id = {
            id(child): parent
            for parent in root.iter()
            for child in list(parent)
        }
        geometry_tags = (
            'rect',
            'circle',
            'ellipse',
            'line',
            'polyline',
            'polygon',
            'path',
        )
        geometry_counts = Counter({tag: 0 for tag in geometry_tags})
        preset_names: Counter[str] = Counter()
        native_objects = Counter({
            'chart': 0,
            'table': 0,
            'formula_block': 0,
            'formula_inline': 0,
            'other': 0,
        })
        marker_counts = Counter({'start': 0, 'mid': 0, 'end': 0})
        text_count = 0
        icon_count = 0
        page_frame_geometry = 0

        for element in root.iter():
            if (
                element is root
                or self._is_hidden_element(element, parent_by_id)
                or self._has_non_visual_ancestor(element, root, parent_by_id)
                or self._has_zero_opacity(element, parent_by_id)
            ):
                continue

            tag = _local_name(element)
            if tag == 'text':
                text_count += 1
            elif tag == 'use' and element.get('data-icon') is not None:
                icon_count += 1

            if element.get(_INLINE_FORMULA_ATTR) is not None:
                native_objects['formula_inline'] += 1
            replacement_kind = self._carrier_native_replacement_kind(element)
            if replacement_kind:
                key = (
                    'formula_block'
                    if replacement_kind == 'formula'
                    else replacement_kind
                )
                native_objects[key if key in native_objects else 'other'] += 1

            preset = (element.get('data-pptx-prst') or '').strip()
            if preset:
                preset_names[preset] += 1
                if self._carrier_page_frame_role(element, root, parent_by_id):
                    page_frame_geometry += 1
                continue
            if tag not in geometry_counts:
                continue

            # A preset's visible path owns its markers, but its geometry has
            # already been counted as one native preset above.
            if not self._has_preset_ancestor(element, root, parent_by_id):
                geometry_counts[tag] += 1
                if self._carrier_page_frame_role(element, root, parent_by_id):
                    page_frame_geometry += 1
            style_values = (
                _parse_inline_style(element.get('style'))
                if _parse_inline_style is not None
                else {}
            )
            for position in ('start', 'mid', 'end'):
                raw_marker = (
                    style_values.get(f'marker-{position}')
                    or element.get(f'marker-{position}')
                    or ''
                ).strip().lower()
                if raw_marker and raw_marker != 'none':
                    marker_counts[position] += 1

        working_root, working_parents, images = self._visible_image_elements(root)
        image_receipt = self._carrier_image_receipt(working_root, working_parents, images)
        viewbox = _parse_viewbox_values(root.get('viewBox', ''))
        framing_canvas = (
            (viewbox[0], viewbox[1], viewbox[2], viewbox[3])
            if viewbox and viewbox[2] > 0 and viewbox[3] > 0
            else (0.0, 0.0, 1280.0, 720.0)
        )
        result['info']['carrier_receipt'] = {
            'text_elements': text_count,
            'images': image_receipt,
            'icons': icon_count,
            'effects': self._carrier_effect_receipt(root, parent_by_id),
            'framing': frame_density.analyze_page_framing(working_root, working_parents, framing_canvas),
            'geometry': {
                'svg_elements': dict(geometry_counts),
                'preset_shapes': sum(preset_names.values()),
                'preset_names': dict(sorted(preset_names.items())),
                'page_frame_elements': page_frame_geometry,
                'marker_uses': dict(marker_counts),
            },
            'native_objects': dict(native_objects),
        }

    @classmethod
    def _carrier_effect_receipt(
        cls,
        root: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> Dict:
        """Count factual visible effect declarations and resolved references."""
        ignored_tags = frozenset({
            'clippath',
            'defs',
            'marker',
            'mask',
            'pattern',
            'symbol',
        })
        emphasis_properties = (
            'fill',
            'font-weight',
            'font-size',
            'font-style',
            'text-decoration',
            'letter-spacing',
        )
        definition_kinds: Dict[str, str] = {}
        for element in root.iter():
            definition_id = (element.get('id') or '').strip()
            if definition_id:
                definition_kinds[definition_id] = _local_name(element).casefold()

        def declared_value(
            element: ET.Element,
            style_values: Dict[str, str],
            name: str,
        ) -> str | None:
            if name in style_values:
                return style_values[name]
            return element.get(name)

        def reference_kind(value: str | None) -> str:
            match = re.fullmatch(
                r'url\(\s*#([^)]+?)\s*\)',
                (value or '').strip(),
                re.IGNORECASE,
            )
            return definition_kinds.get(match.group(1), '') if match else ''

        def has_ignored_ancestor(element: ET.Element) -> bool:
            current: ET.Element | None = element
            while current is not None and current is not root:
                if _local_name(current).casefold() in ignored_tags:
                    return True
                current = parent_by_id.get(id(current))
            return False

        effects = Counter({
            'inline_emphasis_runs': 0,
            'gradient_uses': 0,
            'filter_uses': 0,
            'text_effects': 0,
        })
        gradient_kinds = {'lineargradient', 'radialgradient'}
        text_paint_kinds = gradient_kinds | {'pattern'}

        for element in root.iter():
            if (
                element is root
                or has_ignored_ancestor(element)
                or cls._has_non_visual_ancestor(element, root, parent_by_id)
                or cls._is_hidden_element(element, parent_by_id)
                or cls._has_zero_opacity(element, parent_by_id)
            ):
                continue

            style_values = (
                _parse_inline_style(element.get('style'))
                if _parse_inline_style is not None
                else {}
            )
            fill_kind = reference_kind(
                declared_value(element, style_values, 'fill')
            )
            raw_stroke = declared_value(element, style_values, 'stroke')
            stroke_kind = reference_kind(raw_stroke)
            effects['gradient_uses'] += sum(
                kind in gradient_kinds for kind in (fill_kind, stroke_kind)
            )

            raw_filter = declared_value(element, style_values, 'filter')
            if reference_kind(raw_filter) == 'filter':
                effects['filter_uses'] += 1

            tag = _local_name(element).casefold()
            if tag == 'tspan':
                current = parent_by_id.get(id(element))
                inside_text = False
                while current is not None:
                    if _local_name(current).casefold() == 'text':
                        inside_text = True
                        break
                    current = parent_by_id.get(id(current))
                if (
                    inside_text
                    and not any(
                        element.get(name) is not None
                        for name in ('x', 'y', 'dx', 'dy')
                    )
                    and any(
                        name in style_values or element.get(name) is not None
                        for name in emphasis_properties
                    )
                ):
                    effects['inline_emphasis_runs'] += 1

            if tag in {'text', 'tspan'}:
                has_filter = (
                    'filter' in style_values
                    or element.get('filter') is not None
                )
                has_stroke = bool(
                    raw_stroke
                    and raw_stroke.strip()
                    and raw_stroke.strip().casefold() != 'none'
                )
                if (
                    fill_kind in text_paint_kinds
                    or stroke_kind in text_paint_kinds
                    or has_filter
                    or has_stroke
                ):
                    effects['text_effects'] += 1

        return dict(effects)

    @staticmethod
    def _carrier_native_replacement_kind(element: ET.Element) -> str:
        """Return one native replacement kind without turning bad data into a check."""
        if _native_replacement_kind is not None:
            try:
                return (_native_replacement_kind(element) or '').strip().lower()
            except ValueError:
                pass
        return (
            element.get('data-pptx-replace-with')
            or element.get('data-pptx-native')
            or ''
        ).strip().lower()

    @staticmethod
    def _has_preset_ancestor(
        element: ET.Element,
        root: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> bool:
        """Return whether geometry is only the visible detail of a preset atom."""
        current = parent_by_id.get(id(element))
        while current is not None and current is not root:
            if (current.get('data-pptx-prst') or '').strip():
                return True
            current = parent_by_id.get(id(current))
        return False

    @staticmethod
    def _carrier_page_frame_role(
        element: ET.Element,
        root: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> bool:
        """Return whether an element belongs to declared page framing."""
        current: ET.Element | None = element
        while current is not None:
            role = (current.get('data-pptx-role') or '').strip().lower()
            if role in {'background', 'decoration'}:
                return True
            if current is root:
                break
            current = parent_by_id.get(id(current))
        return False

    @staticmethod
    def _resolved_image_clip(
        display_owner: ET.Element,
        target: ET.Element,
        definitions: Dict[str, ET.Element],
        duplicates: set[str],
        parent_by_id: Dict[int, ET.Element],
    ) -> ET.Element | None:
        """Resolve a single visible clip using the native picture contract."""
        match = re.fullmatch(r'url\(#([^)]+)\)', target.get('clip-path', '').strip())
        if not match or match[1] in duplicates or _project_clip_path_errors is None:
            return None
        clip = definitions.get(match[1])
        if clip is None or clip.tag != f'{{{SVG_NS}}}clipPath':
            return None
        if _empty_clip_path_reason(target, definitions, parent_by_id):
            return None

        # Isolate this reference so an invalid sibling cannot suppress a valid clip.
        instance = ET.Element(f'{{{SVG_NS}}}svg')
        ET.SubElement(instance, f'{{{SVG_NS}}}defs').append(clip)
        instance.append(display_owner)
        try:
            return None if _project_clip_path_errors(instance) else clip
        except (ValueError, ArithmeticError):
            return None

    @classmethod
    def _has_shaped_image_clip(cls, display_owner, crop, definitions, duplicates, parent_by_id) -> bool:
        """Count only a resolved, effective clip on this placement."""
        target = crop.image if crop is not None and crop.image.get('clip-path') else display_owner
        clip = cls._resolved_image_clip(display_owner, target, definitions, duplicates, parent_by_id)
        if clip is None:
            return False
        try:
            if target is not display_owner:
                # An inner clip uses the visible crop window in source coordinates.
                frame = (crop.view_box_x, crop.view_box_y, crop.view_box_width, crop.view_box_height)
            else:
                style = _parse_inline_style(target.get('style'))
                frame = tuple(
                    _parse_project_geometry_length(style.get(key, target.get(key, '0')), key)
                    for key in ('x', 'y', 'width', 'height')
                )
            return not _clip_path_is_noop_plain_rect(clip, *frame, parent_by_id)
        except (ValueError, ArithmeticError):
            # Contract checks own malformed geometry and its diagnostics.
            return False

    @staticmethod
    def _has_background_role(
        elem: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        root: ET.Element,
    ) -> bool:
        """Return whether an element or non-root ancestor carries data-pptx-role=background."""
        cur: ET.Element | None = elem
        while cur is not None and cur is not root:
            if (cur.get('data-pptx-role') or '').strip().lower() == 'background':
                return True
            cur = parent_by_id.get(id(cur))
        return False

    def _carrier_image_receipt(
        self,
        working_root: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        images: List[ET.Element],
    ) -> Dict:
        """Summarize visible placements, image treatments and frame share."""
        viewbox = _parse_viewbox_values(working_root.get('viewBox') or '')
        canvas_area = (
            abs(viewbox[2] * viewbox[3])
            if viewbox is not None and viewbox[2] and viewbox[3]
            else 0.0
        )
        frame_shares: List[float] = []
        filenames = set()
        subject_placements = background_placements = 0
        shaped_clips = nested_crops = 0
        fit_modes = Counter({'meet': 0, 'slice': 0, 'none': 0})
        definitions, duplicates = (
            _project_definition_index(working_root)
            if images and _project_definition_index is not None else ({}, set())
        )

        for image in images:
            href = image.get('href') or image.get(f'{{{XLINK_NS}}}href') or ''
            if href.startswith('data:'):
                filenames.add('(embedded)')
            elif href:
                path_name = Path(unquote(urlsplit(href).path)).name
                filenames.add(path_name or href[:80])

            if self._has_background_role(image, parent_by_id, working_root):
                background_placements += 1
                continue
            subject_placements += 1

            display_owner = image
            parent = parent_by_id.get(id(image))
            if (
                parent is not None
                and parent is not working_root
                and _local_name(parent) == 'svg'
            ):
                display_owner = parent
            crop = None
            try:
                if display_owner is not image and _parse_project_nested_svg_crop is not None:
                    crop = _parse_project_nested_svg_crop(display_owner, parent_by_id)
                    nested_crops += 1
                elif display_owner is image and _parse_project_image_aspect_ratio is not None:
                    align, mode = _parse_project_image_aspect_ratio(image.get('preserveAspectRatio'))
                    fit_modes['none' if align == 'none' else mode] += 1
            except (ValueError, ArithmeticError):
                pass  # Invalid transports and fits have no inferred treatment.
            if (
                definitions
                and (display_owner is image or crop is not None)
                and self._has_shaped_image_clip(display_owner, crop, definitions, duplicates, parent_by_id)
            ):
                shaped_clips += 1

            try:
                x = float(display_owner.get('x') or '0')
                y = float(display_owner.get('y') or '0')
                width = float(display_owner.get('width') or '0')
                height = float(display_owner.get('height') or '0')
            except (TypeError, ValueError):
                continue
            if width <= 0 or height <= 0 or canvas_area <= 0:
                continue
            transformed = self._transformed_rect_edge_lengths(
                display_owner,
                (x, y, width, height),
                parent_by_id,
            )
            if transformed is not None:
                width, height = transformed
            frame_shares.append(abs(width * height) / canvas_area)

        return {
            'placements': subject_placements,
            'background_placements': background_placements,
            'shaped_clips': shaped_clips,
            'nested_crops': nested_crops,
            'fit_modes': dict(fit_modes),
            'files': sorted(filenames),
            'max_frame_share': round(max(frame_shares), 4) if frame_shares else 0.0,
        }

    def _check_fonts(
        self,
        content: str,
        result: Dict,
        *,
        font_families: List[str] | None = None,
    ):
        """Check font usage.

        PPTX stores concrete typefaces per run with no CSS fallback. The
        converter resolves each SVG font stack to exported latin / EA typefaces;
        validate those exported values rather than the visual-preview tail.
        """
        font_matches = (
            self._font_family_values(content)
            if font_families is None
            else font_families
        )

        if not font_matches:
            return

        result['info']['fonts'] = sorted(set(font_matches))
        if _unsafe_exported_font_faces is None:
            result['warnings'].append(
                "Unable to import svg_to_pptx font resolver; skipped exported-font safety check"
            )
            return

        warned_unsafe = False
        warned_redundant = False
        for font_family in font_matches:
            if not warned_unsafe:
                unsafe = [
                    f"{role}={family}"
                    for role, family in _unsafe_exported_font_faces(font_family).items()
                ]
                if unsafe:
                    result['warnings'].append(
                        "Font stack exports non-PPT-safe typeface(s) to PPTX "
                        f"({', '.join(unsafe)}): {font_family} — missing faces "
                        "substitute to wider OS fallback fonts (e.g. Verdana) "
                        "and cause unexpected line wraps; use Windows PPT-safe "
                        "faces (Arial, Segoe UI, Calibri, Cambria, Georgia, "
                        "Microsoft YaHei, SimSun) unless target-installed"
                    )
                    warned_unsafe = True
            if not warned_redundant and _redundant_font_stack_faces is not None:
                redundant = _redundant_font_stack_faces(font_family)
                if redundant:
                    detail = "; ".join(
                        f"{role}=[{', '.join(faces)}]"
                        for role, faces in redundant.items()
                    )
                    result['warnings'].append(
                        "Font stack lists redundant same-script fallback "
                        f"faces ({detail}): {font_family} — PPTX exports only "
                        "the first face per script (keep at most one Latin + "
                        "one CJK face per stack)"
                    )
                    warned_redundant = True
            if warned_unsafe and warned_redundant:
                break

    @staticmethod
    def _font_family_values(content: str) -> List[str]:
        """Extract SVG font-family values from attributes and inline styles."""
        return SVGQualityChecker._svg_property_values(content, 'font-family')

    @staticmethod
    def _svg_property_values(content: str, property_name: str) -> List[str]:
        """Extract a SVG property from direct attributes and inline styles."""
        values: List[str] = []
        attr_re = re.compile(
            rf'\b{re.escape(property_name)}\s*=\s*(["\'])(.*?)\1',
            re.IGNORECASE | re.DOTALL,
        )
        for match in attr_re.finditer(content):
            values.append(html.unescape(match.group(2)).strip())

        for match in re.finditer(r'\bstyle\s*=\s*(["\'])(.*?)\1', content, re.IGNORECASE | re.DOTALL):
            style_value = html.unescape(match.group(2))
            for part in style_value.split(';'):
                if ':' not in part:
                    continue
                name, value = part.split(':', 1)
                if name.strip().lower() == property_name.lower():
                    values.append(value.strip())
        return [value for value in values if value]

    def _check_text_elements(self, content: str, root: ET.Element, result: Dict):
        """Check text elements and wrapping methods"""
        # Count text and tspan elements
        text_count = content.count('<text')
        tspan_count = content.count('<tspan')

        result['info']['text_elements'] = text_count
        result['info']['tspan_elements'] = tspan_count

        self._check_module_bounds_contract(root, result)
        self._check_text_output_geometry(root, result)
        self._check_text_bounds(root, result)
        self._check_fragmented_paragraph_text(root, result)
        self._check_unmergeable_leading_text(root, result)
        self._check_nested_positional_tspans(root, result)

    def _load_project_fact_leaks(
        self,
        svg_path: Path,
    ) -> Tuple[frozenset[str], frozenset[str]]:
        """Collect project-local .facts.json fact IDs and internal research filenames."""
        project_dir = (
            svg_path.parent.parent
            if svg_path.parent.name in ('svg_output', 'svg_final')
            else svg_path.parent
        ).resolve()
        cached = self._project_facts_cache.get(project_dir)
        if cached is not None:
            return cached
        sources_dir = project_dir / 'sources'
        fact_ids: set[str] = set()
        filenames: set[str] = set()
        if sources_dir.is_dir():
            for facts_path in sorted(sources_dir.glob('*.facts.json')):
                filenames.add(facts_path.name)
                stem = facts_path.name[:-len('.facts.json')]
                sibling_md = sources_dir / f'{stem}.md'
                if sibling_md.is_file():
                    filenames.add(sibling_md.name)
                try:
                    payload = json.loads(facts_path.read_text(encoding='utf-8'))
                except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if isinstance(payload, dict) and isinstance(payload.get('facts'), list):
                    for item in payload['facts']:
                        if not isinstance(item, dict):
                            continue
                        raw_id = str(item.get('fact_id') or '').strip()
                        # Topic research assigns sequential F001-style IDs. Other alphanumeric
                        # labels are ambiguous with public model names and document references.
                        if re.fullmatch(r'F[0-9]{3,}', raw_id):
                            fact_ids.add(raw_id)
        entry = (frozenset(fact_ids), frozenset(filenames))
        self._project_facts_cache[project_dir] = entry
        return entry

    def _check_internal_source_leaks(
        self,
        root: ET.Element,
        svg_path: Path,
        result: Dict,
    ) -> None:
        """Reject visible slide text that prints internal .facts.json IDs or filenames."""
        fact_ids, filenames = self._load_project_fact_leaks(svg_path)
        if not fact_ids and not filenames:
            return
        combined = '\n'.join(self._visible_svg_text_blocks(root, preserve_lines=True))
        if not combined:
            return
        ranges = re.findall(r'(?<![A-Za-z0-9_-])F[0-9]{3,}(?:-F[0-9]{3,})*(?![A-Za-z0-9_-])', combined)
        leaked_ids = sorted(fact_ids.intersection(fid for token in ranges for fid in token.split('-')))
        leaked_files = sorted(
            fn for fn in filenames
            if re.search(r'(?<![\w.-])' + re.escape(fn) + r'(?![\w-]|\.\w)', combined)
        )
        if not leaked_ids and not leaked_files:
            return
        parts = []
        if leaked_ids:
            sample = ', '.join(leaked_ids[:6])
            extra = f' (+{len(leaked_ids) - 6} more)' if len(leaked_ids) > 6 else ''
            parts.append(f'fact ID(s) {sample}{extra}')
        if leaked_files:
            parts.append(f'workspace filename(s) {", ".join(leaked_files[:4])}')
        diagnostics.record(
            result,
            'error',
            'Visible slide text leaks internal provenance '
            + ' and '.join(parts)
            + ' from sources/*.facts.json; cite human-readable source names on slides '
              'and keep Fact IDs internal.',
            rule='internal_fact_id_leak',
            metrics={'fact_ids': leaked_ids, 'filenames': leaked_files},
            fix_hint='Remove internal Fact IDs (e.g. F001) and workspace research filenames from visible <text>.',
        )

    def _check_hyperlinks(self, root: ET.Element, result: Dict) -> None:
        """Validate the standard SVG anchor surface shared with export."""
        anchors = [
            elem for elem in root.iter()
            if _local_name(elem) == 'a'
        ]
        transports = [
            elem for elem in root.iter()
            if elem.get(_SHAPE_HYPERLINK_ATTR) is not None
        ]
        if not anchors and not transports:
            return
        result['info']['hyperlinks'] = len(anchors) + len(transports)
        if _project_hyperlink_errors is None:
            result['errors'].append(
                'Unable to import hyperlink validator; cannot verify SVG links'
            )
            return
        errors = _project_hyperlink_errors(
            root, slide_count=None if self.partial_roster else self._active_slide_count,
        )
        result['errors'].extend(f'Invalid SVG hyperlink: {error}' for error in errors)
        if errors or self.template_mode or not self.canonical_authoring:
            return

        # Record internal vs external link telemetry and flag pointless self-jumps.
        file_name = str(result.get('file') or '')
        stem = Path(file_name).stem if file_name else ''
        slide_match = re.match(r'^(\d+)(?:[^0-9]|$)', stem) or re.match(
            r'^slide[_-]?0*([1-9][0-9]*)(?:[^0-9]|$)', stem, re.IGNORECASE
        )
        current_slide = int(slide_match.group(1)) if slide_match else None
        multi_slide = (
            (self._active_slide_count is not None and self._active_slide_count > 1)
            or (self._active_slide_count is None and current_slide is not None and current_slide > 1)
        )
        internal_links = 0
        external_links = 0

        def _classify_and_check_self(href: str, group_id: Optional[str]) -> None:
            nonlocal internal_links, external_links
            if href.startswith('#slide-'):
                internal_links += 1
                if multi_slide and current_slide is not None and href == f'#slide-{current_slide}':
                    diagnostics.record(
                        result, 'warning',
                        f'Hyperlink {href} points to the current slide ({current_slide}).',
                        rule='self_slide_jump', group_id=group_id,
                        metrics={'target': href, 'slide': current_slide},
                        fix_hint='Point #slide-N to a different slide or remove the redundant self-link.',
                    )
            else:
                external_links += 1

        for transport in transports:
            href = (transport.get(_SHAPE_HYPERLINK_ATTR) or '').strip()
            if href:
                _classify_and_check_self(href, transport.get('id'))

        # A group click is copied to every leaf in DrawingML. Several numbered
        # entries sharing one click deserve review even when the target exists.
        for anchor in anchors:
            href = _svg_hyperlink_href(anchor)
            group = _effective_top_level(anchor)
            _classify_and_check_self(href, group.get('id'))
            if not href.startswith('#slide-') or group is anchor:
                continue
            labels = {}
            for node in group.iter(f'{{{SVG_NS}}}text'):
                label = ' '.join(''.join(node.itertext()).split())
                match = re.match(r'^(\d{1,3})[.)、]?\s+[^\W\d_]', label)
                if match:
                    labels[match[1]] = label[:40]
            if len(labels) >= 2:
                samples = list(labels.values())[:3]
                diagnostics.record(
                    result, 'warning',
                    f'{len(labels)} numbered entries share {href}: {", ".join(samples)}.',
                    rule='shared_slide_jump', group_id=group.get('id'),
                    metrics={'target': href, 'count': len(labels), 'samples': samples},
                    fix_hint='Verify each entry. Link individual subgroups for distinct destinations.',
                )
        result['info']['internal_links'] = internal_links
        result['info']['external_links'] = external_links

    def _check_nested_positional_tspans(
        self,
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Reject nested baseline jumps that DrawingML runs cannot represent."""
        if _nested_positional_tspan_errors is None:
            return
        result['errors'].extend(_nested_positional_tspan_errors(root))

    @classmethod
    def _single_line_text_runs(
        cls,
        text_el: ET.Element,
    ) -> List[Tuple[ET.Element, str]] | None:
        """Return normalized inline runs, or ``None`` for positioned text."""
        raw_runs = cls._inline_text_segments(text_el, 'default')
        if raw_runs is None:
            return None
        return cls._normalize_source_text_runs(raw_runs)

    @classmethod
    def _inline_text_segments(
        cls,
        container: ET.Element,
        inherited_xml_space: str,
        *,
        include_container_dx: bool = False,
    ) -> List[Tuple[ET.Element, str, str]] | None:
        """Collect inline text and empty dx markers, rejecting baseline jumps."""
        if (
            _normalize_project_text_segments is None
            or _resolve_project_xml_space is None
            or _parse_svg_length is None
        ):
            return None
        raw_runs: List[Tuple[ET.Element, str, str]] = []

        def append_run(owner: ET.Element, raw: str, xml_space: str) -> None:
            if raw:
                raw_runs.append((owner, xml_space, raw))

        def collect(element: ET.Element, inherited: str) -> bool:
            try:
                xml_space = _resolve_project_xml_space(
                    element,
                    inherited,
                )
            except ValueError:
                return False
            if (
                cls._is_tspan(element)
                and element.get('dx') is not None
                and (element is not container or include_container_dx)
            ):
                try:
                    dx = _parse_svg_length(element.get('dx'))
                except ValueError:
                    return False
                if dx:
                    raw_runs.append((element, xml_space, ''))
            if element.text:
                append_run(element, element.text, xml_space)
            for child in list(element):
                # An inline hyperlink (``<a>`` wrapping ``<tspan>`` runs, the
                # form native-hyperlinks.md requires) is a transparent style
                # container: its runs are measured like any other inline run.
                if not (cls._is_tspan(child) or _local_name(child) == 'a'):
                    return False
                if any(child.get(name) is not None for name in ('x', 'y', 'dy')):
                    return False
                if child.get('dx') is not None and not cls._is_tspan(child):
                    return False
                if any(
                    name.startswith('data-paragraph-')
                    for name in child.attrib
                ):
                    return False
                if not collect(child, xml_space):
                    return False
                if child.tail:
                    append_run(element, child.tail, xml_space)
            return True

        if not collect(container, inherited_xml_space):
            return None
        return raw_runs

    @staticmethod
    def _normalize_source_text_runs(
        raw_runs: List[Tuple[ET.Element, str, str]],
    ) -> List[Tuple[ET.Element, str]]:
        """Normalize collected segments while retaining their style owner."""
        normalized = dict(_normalize_project_text_segments([
            (xml_space, raw)
            for _owner, xml_space, raw in raw_runs
        ]))
        return [
            (owner, normalized.get(index, ''))
            for index, (owner, _xml_space, raw) in enumerate(raw_runs)
            if not raw or index in normalized
        ]

    @classmethod
    def _paragraph_line_text_runs(
        cls,
        text_el: ET.Element,
        line_group: List[ET.Element],
        synthetic_first: ET.Element | None,
    ) -> List[Tuple[ET.Element, str]] | None:
        """Return one classified visual line's normalized source runs."""
        if (
            _normalize_project_text_segments is None
            or _resolve_project_xml_space is None
        ):
            return None
        try:
            parent_xml_space = _resolve_project_xml_space(text_el, 'default')
        except ValueError:
            return None

        raw_runs: List[Tuple[ET.Element, str, str]] = []
        for member in line_group:
            if member is synthetic_first:
                if member.text:
                    raw_runs.append((text_el, parent_xml_space, member.text))
                continue
            member_runs = cls._inline_text_segments(
                member,
                parent_xml_space,
                include_container_dx=member is not line_group[0],
            )
            if member_runs is None:
                return None
            raw_runs.extend(member_runs)
            if member.tail:
                raw_runs.append((text_el, parent_xml_space, member.tail))
        return cls._normalize_source_text_runs(raw_runs)

    @staticmethod
    def _unchanged_txbody_group_ids(
        root: ET.Element,
    ) -> set[int]:
        """Return imported shape groups whose original text body will survive."""
        if _preserved_native_text_body is None:
            return set()
        unchanged: set[int] = set()
        for group in root.iter(f'{{{SVG_NS}}}g'):
            try:
                if _preserved_native_text_body(
                    group,
                    trust_runtime_snapshot=False,
                ) is not None:
                    unchanged.add(id(group))
            except _SvgNativeConversionError:
                # The dedicated txBody contract check owns the diagnostic.
                continue
        return unchanged

    @staticmethod
    def _check_preserved_txbody_contract(
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Validate imported txBody payloads independently of text geometry."""
        if _preserved_native_text_body is None:
            return
        errors: set[str] = set()
        for group in root.iter(f'{{{SVG_NS}}}g'):
            try:
                _preserved_native_text_body(
                    group,
                    trust_runtime_snapshot=False,
                )
            except _SvgNativeConversionError as exc:
                errors.add(
                    f'{_element_label(group)} cannot preserve source '
                    f'txBody: {exc}'
                )
        result['errors'].extend(sorted(errors))

    @staticmethod
    def _has_ancestor_id(
        elem: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        ancestor_ids: set[int],
    ) -> bool:
        current = parent_by_id.get(id(elem))
        while current is not None:
            if id(current) in ancestor_ids:
                return True
            current = parent_by_id.get(id(current))
        return False

    @classmethod
    def _resolved_single_line_text_runs(
        cls,
        text_el: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        font_sizes: Dict[int, float],
        letter_spacings: Dict[int, float],
    ) -> List[Dict] | None:
        """Resolve the same run metrics used by generated text-frame sizing."""
        source_runs = cls._single_line_text_runs(text_el)
        if source_runs is None:
            return None
        return cls._resolved_text_runs(
            source_runs,
            parent_by_id,
            font_sizes,
            letter_spacings,
        )

    @classmethod
    def _resolved_text_runs(
        cls,
        source_runs: List[Tuple[ET.Element, str]],
        parent_by_id: Dict[int, ET.Element],
        font_sizes: Dict[int, float],
        letter_spacings: Dict[int, float],
    ) -> List[Dict]:
        """Resolve run metrics shared by single and classified text lines."""
        resolved: List[Dict] = []
        for owner, text in source_runs:
            raw_weight = (
                _effective_presentation_value(
                    owner,
                    'font-weight',
                    parent_by_id,
                )
                or 'normal'
            ).strip().lower()
            weight = _parse_project_font_weight(raw_weight).canonical
            family = (
                _effective_presentation_value(
                    owner,
                    'font-family',
                    parent_by_id,
                )
                or ''
            )
            opacity_chain: List[str] = []
            current: ET.Element | None = owner
            while current is not None:
                style_values = (
                    _parse_inline_style(current.get('style'))
                    if _parse_inline_style is not None else {}
                )
                raw_opacity = style_values.get('opacity')
                if raw_opacity is None:
                    raw_opacity = current.get('opacity')
                if raw_opacity is not None:
                    opacity_chain.append(raw_opacity.strip())
                current = parent_by_id.get(id(current))
            resolved.append({
                'owner': owner,
                'text': text,
                'font_size': font_sizes[id(owner)],
                'font_weight': weight,
                'font_family': family,
                'letter_spacing': letter_spacings[id(owner)],
                'font_style': _effective_presentation_value(
                    owner,
                    'font-style',
                    parent_by_id,
                ) or 'normal',
                'text_decoration': _effective_presentation_value(
                    owner,
                    'text-decoration',
                    parent_by_id,
                ) or 'none',
                'fill_raw': _effective_presentation_value(
                    owner,
                    'fill',
                    parent_by_id,
                ) or '#000000',
                'fill_opacity': _effective_presentation_value(
                    owner,
                    'fill-opacity',
                    parent_by_id,
                ) or '1',
                'stroke_raw': _effective_presentation_value(
                    owner,
                    'stroke',
                    parent_by_id,
                ) or 'none',
                'stroke_width': _effective_presentation_value(
                    owner,
                    'stroke-width',
                    parent_by_id,
                ) or '1',
                'stroke_opacity': _effective_presentation_value(
                    owner,
                    'stroke-opacity',
                    parent_by_id,
                ) or '1',
                'opacity_chain': tuple(reversed(opacity_chain)),
                'inline_formula': owner.get(_INLINE_FORMULA_ATTR),
            })
            if not text:
                resolved[-1]['_inline_dx'] = _parse_svg_length(
                    owner.get('dx'),
                    font_size=font_sizes[id(owner)],
                )
                resolved[-1]['inline_formula'] = None
        return cls._coalesce_checker_text_runs(resolved)

    @staticmethod
    def _coalesce_checker_text_runs(runs: List[Dict]) -> List[Dict]:
        """Join only runs whose resolved source styles are provably equal."""
        if _detect_text_lang is None:
            return runs
        style_keys = (
            'font_size',
            'font_weight',
            'font_family',
            'letter_spacing',
            'font_style',
            'text_decoration',
            'fill_raw',
            'fill_opacity',
            'stroke_raw',
            'stroke_width',
            'stroke_opacity',
            'opacity_chain',
        )

        def signature(run: Dict) -> Tuple:
            return (
                _detect_text_lang(str(run.get('text', ''))),
                *(run.get(key) for key in style_keys),
            )

        merged: List[Dict] = []
        previous_signature: Tuple | None = None
        for run in runs:
            if run.get('inline_formula') is not None or '_inline_dx' in run:
                merged.append(run)
                previous_signature = None
                continue
            current_signature = signature(run)
            if merged and current_signature == previous_signature:
                candidate = {
                    **merged[-1],
                    'text': (
                        str(merged[-1].get('text', ''))
                        + str(run.get('text', ''))
                    ),
                }
                candidate_signature = signature(candidate)
                if candidate_signature == previous_signature:
                    merged[-1] = candidate
                    previous_signature = candidate_signature
                    continue
            merged.append(run)
            previous_signature = current_signature
        return merged

    @staticmethod
    def _text_line_vertical_extent(
        runs: List[Dict],
        font_size: float,
    ) -> Tuple[float, float]:
        """Return native-math-aware ascent/descent for checker bounds."""
        ascent = font_size * FRAME_ASCENT_EM
        descent = font_size * FRAME_DESCENT_EM
        if _estimate_inline_formula_vertical_extent is None:
            return ascent, descent
        for run in runs:
            latex = run.get('inline_formula')
            if latex is None:
                continue
            try:
                run_font_size = float(run.get('font_size', font_size))
                extent = _estimate_inline_formula_vertical_extent(str(latex))
            except (TypeError, ValueError):
                continue
            ascent = max(ascent, run_font_size * extent.ascent_em)
            descent = max(descent, run_font_size * extent.descent_em)
        return ascent, descent

    def _check_text_output_geometry(
        self,
        root: ET.Element,
        result: Dict,
        *,
        included_text_ids: set[int] | None = None,
    ) -> None:
        """Reject measurable run advances or frames with non-positive geometry."""
        helpers = (
            _drawingml_text_frame_width_emu,
            _estimate_single_line_text_frame_width,
            _parse_project_font_weight,
            _resolve_project_font_sizes,
            _resolve_project_letter_spacings,
            _validate_single_line_text_run_advances,
        )
        if any(helper is None for helper in helpers):
            return
        try:
            font_sizes = _resolve_project_font_sizes(root)
            letter_spacings = _resolve_project_letter_spacings(root, font_sizes)
        except ValueError:
            return

        parent_by_id = {
            id(child): parent
            for parent in root.iter()
            for child in list(parent)
        }
        unchanged_groups = self._unchanged_txbody_group_ids(root)
        errors: List[str] = []
        for text_el in root.iter(f'{{{SVG_NS}}}text'):
            if (
                included_text_ids is not None
                and id(text_el) not in included_text_ids
            ):
                continue
            chain: List[ET.Element] = []
            current: ET.Element | None = text_el
            while current is not None:
                chain.append(current)
                current = parent_by_id.get(id(current))
            if any(
                _local_name(current) in _NON_VISUAL_SVG_TAGS
                for current in chain
            ):
                continue
            if self._has_ancestor_id(text_el, parent_by_id, unchanged_groups):
                continue
            try:
                runs = self._resolved_single_line_text_runs(
                    text_el,
                    parent_by_id,
                    font_sizes,
                    letter_spacings,
                )
                if not runs:
                    continue
                if not ''.join(str(run['text']) for run in runs).strip():
                    continue
                text_width = _estimate_single_line_text_frame_width(runs)
                ext_cx = _drawingml_text_frame_width_emu(
                    text_width,
                    font_sizes[id(text_el)],
                )
            except (KeyError, TypeError, ValueError):
                continue
            if ext_cx < 1:
                errors.append(
                    f'{_element_label(text_el)} negative letter-spacing '
                    'produces a non-positive DrawingML text-frame extent '
                    f'(cx={ext_cx})'
                )
                continue
            try:
                _validate_single_line_text_run_advances(runs)
            except ValueError as exc:
                errors.append(f'{_element_label(text_el)} {exc}')
        result['errors'].extend(errors)

    @classmethod
    def _positioned_text_lines(
        cls,
        text_el: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        font_sizes: Dict[int, float],
        letter_spacings: Dict[int, float],
    ) -> List[Tuple[ET.Element, float, float, List[Dict], float]] | None:
        """Resolve direct positioned tspans into estimable visual lines."""
        if _parse_project_geometry_length is None:
            return None
        children = list(text_el)
        if not children:
            return None
        line_groups = None
        synthetic_first = None
        leads_with_inline_run = (
            cls._is_tspan(children[0]) and not cls._is_line_tspan(children[0])
        )
        has_leading = (
            _has_mergeable_leading_text(text_el)
            if _has_mergeable_leading_text is not None
            else bool((text_el.text or '').strip() or leads_with_inline_run)
        )
        if has_leading:
            if _classify_paragraph_block is None:
                return None
            paragraph = _classify_paragraph_block(
                text_el,
                preserve_line_breaks=True,
            )
            if paragraph is None:
                return None
            _base, _extras, _breaks, line_groups, synthetic_first = paragraph
        elif any(
            descendant.get('dx') is not None
            for child in children
            if not cls._is_line_tspan(child)
            for descendant in child.iter()
        ):
            line_groups = []
            for child in children:
                if not (cls._is_tspan(child) or _local_name(child) == 'a'):
                    return None
                if cls._is_line_tspan(child):
                    line_groups.append([child])
                elif line_groups:
                    line_groups[-1].append(child)
                else:
                    return None
        if line_groups is not None:
            try:
                current_y = _parse_project_geometry_length(
                    text_el.get('y') or '0',
                    'y',
                )
                parent_x = _parse_project_geometry_length(
                    text_el.get('x') or '0',
                    'x',
                )
            except ValueError:
                return None

            lines: List[
                Tuple[ET.Element, float, float, List[Dict], float]
            ] = []
            for line_group in line_groups:
                starter = line_group[0]
                if starter is synthetic_first:
                    line_element = text_el
                    line_x = parent_x
                    line_y = current_y
                else:
                    if starter.get('x') is None:
                        return None
                    line_element = starter
                    try:
                        line_x = _parse_project_geometry_length(
                            starter.get('x'),
                            'x',
                        )
                        line_y = (
                            _parse_project_geometry_length(
                                starter.get('y'),
                                'y',
                            )
                            if starter.get('y') is not None
                            else current_y
                        )
                        if starter.get('dx') is not None:
                            line_x += _parse_project_geometry_length(
                                starter.get('dx'),
                                'dx',
                            )
                        if starter.get('dy') is not None:
                            line_y += _parse_project_geometry_length(
                                starter.get('dy'),
                                'dy',
                            )
                    except ValueError:
                        return None

                current_y = line_y
                source_runs = cls._paragraph_line_text_runs(
                    text_el,
                    line_group,
                    synthetic_first,
                )
                if source_runs is None:
                    return None
                try:
                    runs = cls._resolved_text_runs(
                        source_runs,
                        parent_by_id,
                        font_sizes,
                        letter_spacings,
                    )
                except (KeyError, TypeError, ValueError):
                    return None
                if not runs:
                    continue
                try:
                    font_size = max(float(run['font_size']) for run in runs)
                except (KeyError, TypeError, ValueError):
                    return None
                lines.append((
                    line_element,
                    line_x,
                    line_y,
                    runs,
                    font_size,
                ))
            return lines or None

        if any(
            not cls._is_tspan(child)
            or not cls._is_line_tspan(child)
            or child.get('x') is None
            or (child.tail or '').strip()
            for child in children
        ):
            return None

        try:
            current_y = _parse_project_geometry_length(
                text_el.get('y') or '0',
                'y',
            )
        except ValueError:
            return None

        lines: List[Tuple[ET.Element, float, float, List[Dict], float]] = []
        for child in children:
            try:
                line_x = _parse_project_geometry_length(child.get('x'), 'x')
                line_y = (
                    _parse_project_geometry_length(child.get('y'), 'y')
                    if child.get('y') is not None
                    else current_y
                )
                if child.get('dx') is not None:
                    line_x += _parse_project_geometry_length(
                        child.get('dx'),
                        'dx',
                    )
                if child.get('dy') is not None:
                    line_y += _parse_project_geometry_length(
                        child.get('dy'),
                        'dy',
                    )
                runs = cls._resolved_single_line_text_runs(
                    child,
                    parent_by_id,
                    font_sizes,
                    letter_spacings,
                )
            except (KeyError, TypeError, ValueError):
                return None
            current_y = line_y
            if not runs:
                continue
            try:
                font_size = max(float(run['font_size']) for run in runs)
            except (KeyError, TypeError, ValueError):
                return None
            lines.append((child, line_x, line_y, runs, font_size))
        return lines or None

    @classmethod
    def _imported_model_text_lines(
        cls,
        text_el: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        font_sizes: Dict[int, float],
        letter_spacings: Dict[int, float],
    ) -> List[Tuple[ET.Element, float, float, List[Dict], float]] | None:
        """Measure an imported ``lines`` / ``paragraphs`` text one row per tspan.

        ``pptx_to_svg.py --roundtrip`` projects multi-line source text as
        nested ``<tspan>`` rows without ``x`` / ``dy`` and records the row
        advance in ``data-paragraph-line-height``; the exporter reads that
        model, so the estimator must not measure the rows as one line.
        """
        if text_el.get('data-pptx-text-model') not in {'lines', 'paragraphs'}:
            return None
        if _parse_project_geometry_length is None:
            return None
        try:
            base_x = _parse_project_geometry_length(text_el.get('x') or '0', 'x')
            base_y = _parse_project_geometry_length(text_el.get('y') or '0', 'y')
        except ValueError:
            return None
        source_runs: List[Tuple[ET.Element, str]] = []

        def collect(element: ET.Element) -> None:
            if element.text and element.text.strip():
                source_runs.append((element, re.sub(r'\s+', ' ', element.text)))
            for child in list(element):
                if _local_name(child) not in {'tspan', 'a'}:
                    continue
                collect(child)
                if child.tail and child.tail.strip():
                    source_runs.append((element, re.sub(r'\s+', ' ', child.tail)))

        collect(text_el)
        if not source_runs:
            return None

        def row_of(owner: ET.Element) -> ET.Element | None:
            current: ET.Element | None = owner
            while current is not None and current is not text_el:
                parent = parent_by_id.get(id(current))
                if parent is text_el:
                    return current
                current = parent
            return None

        rows: List[Tuple[ET.Element | None, List[Tuple[ET.Element, str]]]] = []
        for owner, text in source_runs:
            row = row_of(owner)
            if rows and rows[-1][0] is row:
                rows[-1][1].append((owner, text))
            else:
                rows.append((row, [(owner, text)]))
        try:
            line_height = float(text_el.get('data-paragraph-line-height') or 0)
        except ValueError:
            line_height = 0.0
        lines: List[Tuple[ET.Element, float, float, List[Dict], float]] = []
        y = base_y
        try:
            for index, (row, row_runs) in enumerate(rows):
                resolved = cls._resolved_text_runs(
                    row_runs,
                    parent_by_id,
                    font_sizes,
                    letter_spacings,
                )
                if not resolved:
                    continue
                size = max(float(run['font_size']) for run in resolved)
                if index > 0:
                    y += line_height if line_height > 0 else size * 1.2
                    if row is not None:
                        y += float(row.get('data-paragraph-space-before') or 0)
                lines.append((row if row is not None else text_el, base_x, y, resolved, size))
        except (KeyError, TypeError, ValueError):
            return None
        return lines or None

    @classmethod
    def _resolved_text_lines(
        cls,
        text_el: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        font_sizes: Dict[int, float],
        letter_spacings: Dict[int, float],
    ) -> List[Tuple[ET.Element, float, float, List[Dict], float]] | None:
        """Resolve one text carrier into the lines used by width estimation."""
        lines: List[Tuple[ET.Element, float, float, List[Dict], float]] | None
        model_lines = cls._imported_model_text_lines(
            text_el,
            parent_by_id,
            font_sizes,
            letter_spacings,
        )
        if model_lines:
            return model_lines
        try:
            runs = cls._resolved_single_line_text_runs(
                text_el,
                parent_by_id,
                font_sizes,
                letter_spacings,
            )
        except (KeyError, TypeError, ValueError):
            return None
        if runs:
            try:
                lines = [(
                    text_el,
                    _parse_project_geometry_length(text_el.get('x') or '0', 'x'),
                    _parse_project_geometry_length(text_el.get('y') or '0', 'y'),
                    runs,
                    max(float(run['font_size']) for run in runs),
                )]
            except (KeyError, TypeError, ValueError):
                return None
        else:
            lines = cls._positioned_text_lines(
                text_el,
                parent_by_id,
                font_sizes,
                letter_spacings,
            )
        return lines or None

    @classmethod
    def _estimated_text_line_polygons(
        cls,
        lines: List[Tuple[ET.Element, float, float, List[Dict], float]],
        parent_by_id: Dict[int, ET.Element],
        *,
        include_headroom: bool = False,
    ) -> List[Tuple[Tuple[Tuple[float, float], ...], float, bool]] | None:
        """Return per-line transformed 4-corner quads ``(corners, font_size, axis_aligned)``."""
        if any(helper is None for helper in (
            _estimate_single_line_text_frame_width,
            _IDENTITY_MATRIX,
            _matrix_multiply,
            _parse_project_text_anchor,
            _parse_transform_matrix,
            _transform_point,
        )):
            return None
        polygons: List[Tuple[Tuple[Tuple[float, float], ...], float, bool]] = []
        for line_el, x, y, line_runs, font_size in lines:
            try:
                width = float(_estimate_single_line_text_frame_width(
                    line_runs,
                    include_headroom=include_headroom,
                ))
                raw_anchor = (
                    _effective_presentation_value(
                        line_el,
                        'text-anchor',
                        parent_by_id,
                    )
                    or 'start'
                ).strip().lower()
                anchor = _parse_project_text_anchor(raw_anchor).value
            except (TypeError, ValueError):
                continue
            if not all(math.isfinite(value) for value in (x, y, width, font_size)):
                continue
            if width <= 0 or font_size <= 0:
                continue
            if anchor == 'middle':
                left, right = x - width / 2, x + width / 2
            elif anchor == 'end':
                left, right = x - width, x
            elif anchor == 'start':
                left, right = x, x + width
            else:
                continue
            ascent, descent = cls._text_line_vertical_extent(line_runs, font_size)
            top, bottom = y - ascent, y + descent
            matrix = cls._accumulated_transform_matrix(line_el, parent_by_id)
            if matrix is None:
                continue
            try:
                corners = tuple(
                    _transform_point(matrix, cx, cy)
                    for cx, cy in (
                        (left, top),
                        (right, top),
                        (right, bottom),
                        (left, bottom),
                    )
                )
            except (TypeError, ValueError):
                continue
            axis_aligned = (
                abs(float(matrix[1])) < 1e-9 and abs(float(matrix[2])) < 1e-9
            )
            polygons.append((corners, font_size, axis_aligned))
        return polygons or None

    @staticmethod
    def _is_invisible_text_paint(
        element: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        *,
        check_color_alpha: bool = False,
    ) -> bool:
        """Return whether a text element has neither visible fill nor visible stroke."""
        fill = (_effective_presentation_value(element, 'fill', parent_by_id) or '#000000').strip().lower()
        fill_op_raw = _effective_presentation_value(element, 'fill-opacity', parent_by_id)
        fill_op = 1.0
        if fill_op_raw is not None:
            try:
                val = fill_op_raw.strip()
                fill_op = float(val[:-1]) / 100.0 if val.endswith('%') else float(val)
            except ValueError:
                fill_op = 1.0
        has_fill = fill not in {'none', 'transparent'} and fill_op > 0.0

        stroke = (_effective_presentation_value(element, 'stroke', parent_by_id) or 'none').strip().lower()
        stroke_op_raw = _effective_presentation_value(element, 'stroke-opacity', parent_by_id)
        stroke_op = 1.0
        if stroke_op_raw is not None:
            try:
                val = stroke_op_raw.strip()
                stroke_op = float(val[:-1]) / 100.0 if val.endswith('%') else float(val)
            except ValueError:
                stroke_op = 1.0
        stroke_w_raw = _effective_presentation_value(element, 'stroke-width', parent_by_id)
        stroke_w = 1.0
        if stroke_w_raw is not None:
            try:
                stroke_w = float(stroke_w_raw.strip().rstrip('px'))
            except ValueError:
                stroke_w = 1.0
        has_stroke = stroke not in {'none', 'transparent'} and stroke_op > 0.0 and stroke_w > 0.0
        if check_color_alpha and _parse_export_color is not None:
            has_fill = has_fill and _parse_export_color(fill)[1] > 0
            has_stroke = has_stroke and _parse_export_color(stroke)[1] > 0
        return not has_fill and not has_stroke

    @classmethod
    def _quads_overlap_depth(
        cls,
        quad_a: Tuple[Tuple[float, float], ...],
        axis_a: bool,
        quad_b: Tuple[Tuple[float, float], ...],
        axis_b: bool,
    ) -> Tuple[float, float] | None:
        """Return ``(overlap_x, overlap_y)`` for AABBs or ``(penetration, penetration)`` via 2D SAT."""
        xs_a = [p[0] for p in quad_a]
        ys_a = [p[1] for p in quad_a]
        xs_b = [p[0] for p in quad_b]
        ys_b = [p[1] for p in quad_b]
        ow, oh = cls._bounds_overlap_dimensions(
            (min(xs_a), min(ys_a), max(xs_a), max(ys_a)),
            (min(xs_b), min(ys_b), max(xs_b), max(ys_b)),
        )
        if ow <= 0.0 or oh <= 0.0:
            return None
        if axis_a and axis_b:
            return ow, oh

        min_penetration = float('inf')
        for poly in (quad_a, quad_b):
            for idx in range(len(poly)):
                x1, y1 = poly[idx]
                x2, y2 = poly[(idx + 1) % len(poly)]
                ex, ey = x2 - x1, y2 - y1
                length = math.hypot(ex, ey)
                if length <= 1e-9:
                    continue
                nx, ny = -ey / length, ex / length
                proj_a = [p[0] * nx + p[1] * ny for p in quad_a]
                proj_b = [p[0] * nx + p[1] * ny for p in quad_b]
                overlap = min(max(proj_a), max(proj_b)) - max(min(proj_a), min(proj_b))
                if overlap <= 0.0:
                    return None
                if overlap < min_penetration:
                    min_penetration = overlap
        if not math.isfinite(min_penetration) or min_penetration <= 0.0:
            return None
        return min_penetration, min_penetration

    @classmethod
    def _estimated_text_bounds(
        cls,
        text_el: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        font_sizes: Dict[int, float],
        letter_spacings: Dict[int, float],
        *,
        include_headroom: bool = True,
        lines: List[Tuple[ET.Element, float, float, List[Dict], float]] | None = None,
        polygons: list | None = None,
    ) -> Tuple[float, float, float, float] | None:
        """Use the same line geometry for collisions, containers and page or module bounds."""
        if polygons is None:
            if lines is None:
                lines = cls._resolved_text_lines(text_el, parent_by_id, font_sizes, letter_spacings)
            polygons = cls._estimated_text_line_polygons(
                lines or [], parent_by_id, include_headroom=include_headroom,
            )
        if not polygons:
            return None
        xs, ys = zip(*(point for corners, _, _ in polygons for point in corners))
        return min(xs), min(ys), max(xs), max(ys)

    @staticmethod
    def _accumulated_transform_matrix(
        element: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ):
        """Return the element-to-root transform matrix when available."""
        if _accumulated_matrix is None:
            return None
        try:
            return _accumulated_matrix(element, parent_by_id)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _transformed_rect_bounds(
        cls,
        element: ET.Element,
        bounds: Tuple[float, float, float, float],
        parent_by_id: Dict[int, ET.Element],
    ) -> Tuple[float, float, float, float] | None:
        """Transform one local rectangle into root SVG coordinates."""
        if _transform_point is None:
            return None
        matrix = cls._accumulated_transform_matrix(element, parent_by_id)
        if matrix is None:
            return None
        x, y, width, height = bounds
        try:
            corners = [
                _transform_point(matrix, corner_x, corner_y)
                for corner_x, corner_y in (
                    (x, y),
                    (x + width, y),
                    (x + width, y + height),
                    (x, y + height),
                )
            ]
        except (TypeError, ValueError):
            return None
        xs = [point[0] for point in corners]
        ys = [point[1] for point in corners]
        return min(xs), min(ys), max(xs), max(ys)

    @classmethod
    def _transformed_rect_edge_lengths(
        cls,
        element: ET.Element,
        bounds: Tuple[float, float, float, float],
        parent_by_id: Dict[int, ET.Element],
    ) -> Tuple[float, float] | None:
        """Return frame-axis lengths after accumulated SVG transforms."""
        if _transform_point is None:
            return None
        matrix = cls._accumulated_transform_matrix(element, parent_by_id)
        if matrix is None:
            return None
        x, y, width, height = bounds
        try:
            origin = _transform_point(matrix, x, y)
            width_end = _transform_point(matrix, x + width, y)
            height_end = _transform_point(matrix, x, y + height)
        except (TypeError, ValueError):
            return None
        rendered_w = math.hypot(
            width_end[0] - origin[0],
            width_end[1] - origin[1],
        )
        rendered_h = math.hypot(
            height_end[0] - origin[0],
            height_end[1] - origin[1],
        )
        if rendered_w <= 0 or rendered_h <= 0:
            return None
        return rendered_w, rendered_h

    @classmethod
    def _text_width_diagnostic(
        cls,
        text_element: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        font_sizes: Dict[int, float],
        letter_spacings: Dict[int, float],
        *,
        container_width: float,
        include_headroom: bool,
    ) -> str | None:
        """Summarize the overflowing line's effective per-cluster width."""
        if (
            _estimate_single_line_text_frame_width is None
            or _is_cjk_char is None
            or _split_project_text_clusters is None
            or not math.isfinite(container_width)
            or container_width <= 0
        ):
            return None
        lines = cls._resolved_text_lines(
            text_element,
            parent_by_id,
            font_sizes,
            letter_spacings,
        )
        if lines is None:
            return None

        widest: Tuple[float, List[str], float] | None = None
        for line_element, _x, _y, runs, _font_size in lines:
            clusters: List[str] = []
            weighted_font_size = 0.0
            try:
                for run in runs:
                    run_clusters = [
                        cluster
                        for cluster in _split_project_text_clusters(
                            str(run.get('text', ''))
                        )
                        if not cluster.isspace()
                    ]
                    run_font_size = float(run['font_size'])
                    clusters.extend(run_clusters)
                    weighted_font_size += run_font_size * len(run_clusters)
                raw_width = float(_estimate_single_line_text_frame_width(
                    runs,
                    include_headroom=include_headroom,
                ))
            except (KeyError, TypeError, ValueError):
                continue
            if not clusters or not math.isfinite(raw_width) or raw_width <= 0:
                continue
            transformed = cls._transformed_rect_edge_lengths(
                line_element,
                (0.0, 0.0, raw_width, 1.0),
                parent_by_id,
            )
            rendered_width = transformed[0] if transformed is not None else raw_width
            if not math.isfinite(rendered_width) or rendered_width <= 0:
                continue
            rendered_font_size = (
                weighted_font_size
                / len(clusters)
                * rendered_width
                / raw_width
            )
            if widest is None or rendered_width > widest[0]:
                widest = rendered_width, clusters, rendered_font_size

        if widest is None:
            return None
        rendered_width, clusters, rendered_font_size = widest
        per_cluster = rendered_width / len(clusters)
        if not math.isfinite(per_cluster) or per_cluster <= 0:
            return None

        cjk_clusters = [
            any(_is_cjk_char(ch) for ch in cluster)
            for cluster in clusters
        ]
        if all(cjk_clusters):
            cluster_label = 'CJK char'
        elif not any(cjk_clusters) and all(
            all(ord(ch) < 128 for ch in cluster)
            for cluster in clusters
        ):
            cluster_label = 'Latin char'
        else:
            cluster_label = 'mixed char'

        font_size = (
            f'{rendered_font_size:.0f}'
            if math.isclose(rendered_font_size, round(rendered_font_size), abs_tol=0.05)
            else f'{rendered_font_size:.1f}'
        )
        width = (
            f'{container_width:.0f}'
            if math.isclose(container_width, round(container_width), abs_tol=0.05)
            else f'{container_width:.1f}'
        )
        headroom = 'incl. headroom' if include_headroom else 'without headroom'
        fits = max(0, math.floor(container_width / per_cluster))
        return (
            f'≈{per_cluster:.1f} px per {cluster_label} at {font_size}px '
            f'{headroom}; ≈{fits} chars fit in {width} px'
        )

    @staticmethod
    def _resolved_root_module_bounds(
        group: ET.Element,
    ) -> Tuple[str, Tuple[float, float, float, float]] | None:
        """Return one root module's explicit boundary in root coordinates."""
        raw = group.get(_BOUNDS_ATTR)
        if raw is None:
            return None
        try:
            x, y, width, height = _parse_positive_bounds(raw)
        except ValueError:
            return None
        return _BOUNDS_ATTR, (x, y, x + width, y + height)

    @staticmethod
    def _bounds_overflow_metrics(
        inner: Tuple[float, float, float, float],
        outer: Tuple[float, float, float, float],
        *,
        tolerance: float = _BOUNDS_OVERFLOW_TOLERANCE,
    ) -> Tuple[str, float, float] | None:
        """Return overflow axes and ratios relative to the outer dimensions."""
        left, top, right, bottom = inner
        outer_left, outer_top, outer_right, outer_bottom = outer
        left_overflow = max(outer_left - left, 0.0)
        right_overflow = max(right - outer_right, 0.0)
        top_overflow = max(outer_top - top, 0.0)
        bottom_overflow = max(bottom - outer_bottom, 0.0)
        horizontal = (
            left_overflow > tolerance
            or right_overflow > tolerance
        )
        vertical = (
            top_overflow > tolerance
            or bottom_overflow > tolerance
        )
        if not horizontal and not vertical:
            return None

        outer_width = outer_right - outer_left
        outer_height = outer_bottom - outer_top
        if outer_width <= 0.0 or outer_height <= 0.0:
            return None
        horizontal_ratio = (
            max(left_overflow, right_overflow) / outer_width
            if horizontal else 0.0
        )
        vertical_ratio = (
            max(top_overflow, bottom_overflow) / outer_height
            if vertical else 0.0
        )
        if horizontal and vertical:
            axes = 'horizontal and vertical'
        elif horizontal:
            axes = 'horizontal'
        else:
            axes = 'vertical'
        return axes, horizontal_ratio, vertical_ratio

    @staticmethod
    def _bounds_are_disjoint(
        first: Tuple[float, float, float, float],
        second: Tuple[float, float, float, float],
    ) -> bool:
        """Return whether two root-coordinate rectangles do not intersect."""
        left, top, right, bottom = first
        other_left, other_top, other_right, other_bottom = second
        return (
            right <= other_left
            or left >= other_right
            or bottom <= other_top
            or top >= other_bottom
        )

    @staticmethod
    def _bounds_overlap_dimensions(
        first: Tuple[float, float, float, float],
        second: Tuple[float, float, float, float],
    ) -> Tuple[float, float]:
        """Return positive intersection width and height for two bounds."""
        left, top, right, bottom = first
        other_left, other_top, other_right, other_bottom = second
        return (
            max(min(right, other_right) - max(left, other_left), 0.0),
            max(min(bottom, other_bottom) - max(top, other_top), 0.0),
        )

    @classmethod
    def _is_off_canvas_morph_group(
        cls,
        group: ET.Element,
        canvas: Tuple[float, float, float, float],
    ) -> bool:
        """Return whether a group declares one wholly off-canvas Morph state."""
        if group.get(_MORPH_STAGING_ATTR) != 'true':
            return False
        resolved = cls._resolved_root_module_bounds(group)
        return (
            resolved is not None
            and cls._bounds_are_disjoint(resolved[1], canvas)
        )

    @classmethod
    def _root_module_overlap_exempt(
        cls,
        group: ET.Element,
        *,
        structured_page: bool,
        canvas: Tuple[float, float, float, float] | None,
        text_collision: bool = False,
    ) -> bool:
        """Allow structural layers to overlap while protecting visible running text."""
        role = (group.get('data-pptx-role') or '').strip().lower()
        running_text = text_collision and role in {'header', 'footer', 'page-number'}
        if role in _STRUCTURAL_ROLES and not running_text:
            return True
        if structured_page and group.get('data-pptx-placeholder') is not None:
            return True
        return (
            canvas is not None
            and cls._is_off_canvas_morph_group(group, canvas)
        )

    @classmethod
    def _record_bounds_overflow(
        cls,
        result: Dict,
        *,
        subject: str,
        inner: Tuple[float, float, float, float],
        container: str,
        outer: Tuple[float, float, float, float],
        module: ET.Element,
        text: ET.Element | None = None,
        repair: str,
        width_diagnostic: str | None = None,
    ) -> None:
        """Record a warning through 5% overflow and an error above it."""
        metrics = cls._bounds_overflow_metrics(inner, outer)
        if metrics is None:
            return
        axes, horizontal_ratio, vertical_ratio = metrics
        overflow_ratio = max(horizontal_ratio, vertical_ratio)
        exceeds_error_ratio = (
            overflow_ratio > _BOUNDS_OVERFLOW_ERROR_RATIO
            and not math.isclose(
                overflow_ratio,
                _BOUNDS_OVERFLOW_ERROR_RATIO,
                rel_tol=0.0,
                abs_tol=1e-9,
            )
        )
        left, top, right, bottom = inner
        outer_left, outer_top, outer_right, outer_bottom = outer
        width_suffix = (
            f'; {width_diagnostic}'
            if horizontal_ratio > 0 and width_diagnostic
            else ''
        )
        message = (
            f'{subject} exceeds {container} on the {axes} axis: '
            f'content ({left:.1f}, {top:.1f})-({right:.1f}, '
            f'{bottom:.1f}), container ({outer_left:.1f}, '
            f'{outer_top:.1f})-({outer_right:.1f}, '
            f'{outer_bottom:.1f}), overflow horizontal '
            f'{horizontal_ratio:.1%}, vertical {vertical_ratio:.1%} '
            f'(error above {_BOUNDS_OVERFLOW_ERROR_RATIO:.0%}); '
            f'{repair}{width_suffix}'
        )
        measured = diagnostics.bounds_metrics(inner, outer)
        if text is None:
            hint = 'Move the group and its data-pptx-bounds inside the root viewBox.'
        elif module.get('data-pptx-placeholder') is not None:
            hint = 'Reflow <tspan> lines or select a larger Layout slot. Keep the prototype bounds.'
        elif left < outer_left or top < outer_top:
            hint = 'Move text x/y inside data-pptx-bounds or reflow its <tspan> lines.'
        else:
            hint = (
                f"Allow at least {measured['minimum_required_width']}×{measured['minimum_required_height']}px "
                "in data-pptx-bounds if space permits, or reflow <tspan> lines."
            )
        diagnostics.record(
            result, 'error' if exceeds_error_ratio else 'warning', message,
            rule='text_bounds_overflow' if text is not None else 'module_canvas_overflow',
            repair_kind='layout_decision', fix_hint=hint, metrics=measured,
            element_id=text.get('id') if text is not None else module.get('id'),
            group_id=module.get('id'),
        )

    @classmethod
    def _record_canvas_text_overflow(
        cls,
        result: Dict,
        *,
        subject: str,
        inner: Tuple[float, float, float, float],
        canvas: Tuple[float, float, float, float],
        text: ET.Element,
        owner: ET.Element,
        width_diagnostic: str | None = None,
    ) -> bool:
        """Record one page-boundary error and return whether it overflowed."""
        metrics = cls._bounds_overflow_metrics(inner, canvas)
        if metrics is None:
            return False
        axes, horizontal_ratio, vertical_ratio = metrics
        left, top, right, bottom = inner
        canvas_left, canvas_top, canvas_right, canvas_bottom = canvas
        width_suffix = (
            f'; {width_diagnostic}'
            if horizontal_ratio > 0 and width_diagnostic
            else ''
        )
        diagnostics.record(
            result, 'error',
            f'{subject} exceeds the root viewBox on the {axes} axis: '
            f'content ({left:.1f}, {top:.1f})-({right:.1f}, '
            f'{bottom:.1f}), canvas ({canvas_left:.1f}, '
            f'{canvas_top:.1f})-({canvas_right:.1f}, '
            f'{canvas_bottom:.1f}), overflow horizontal '
            f'{horizontal_ratio:.1%}, vertical {vertical_ratio:.1%}; '
            'move or reflow the text until its estimated bounds stay on-page'
            f'{width_suffix}',
            rule='text_canvas_overflow', repair_kind='layout_decision',
            element_id=text.get('id'), group_id=owner.get('id') if _local_name(owner) == 'g' else None,
            metrics=diagnostics.bounds_metrics(inner, canvas),
            fix_hint='Move text x/y or reflow <tspan> lines inside the fixed viewBox.',
        )
        return True

    @staticmethod
    def _text_diagnostic_label(text_element: ET.Element) -> str:
        """Return a locatable label for one SVG text carrier."""
        label = _element_label(text_element)
        if (text_element.get('id') or '').strip():
            return label

        details: List[str] = []
        raw_x = (text_element.get('x') or '').strip()
        raw_y = (text_element.get('y') or '').strip()
        if raw_x or raw_y:
            details.append(f'x={raw_x or "?"}, y={raw_y or "?"}')
        snippet = re.sub(r'\s+', ' ', ''.join(text_element.itertext())).strip()
        if snippet:
            preview = snippet[:20] + ('…' if len(snippet) > 20 else '')
            details.append(f'text={preview!r}')
        return f'{label} ({"; ".join(details)})' if details else label

    _is_hidden_element = staticmethod(image_references.is_hidden_element)
    _has_zero_opacity = staticmethod(image_references.has_zero_opacity)
    _expanded_svg_tree = staticmethod(image_references.expanded_svg_tree)
    _visible_image_elements = staticmethod(image_references.visible_image_elements)
    _has_non_visual_ancestor = staticmethod(image_references.has_non_visual_ancestor)
    _text_image_fill_images = staticmethod(image_references.text_image_fill_images)
    _external_image_reference_basename = staticmethod(image_references.external_image_reference_basename)

    def _check_hidden_elements(self, root: ET.Element, result: Dict) -> None:
        """Advise which hidden SVG objects will be omitted during native export."""
        if _collect_hidden_visuals is None:
            return
        for element, reason in _collect_hidden_visuals(root):
            result['warnings'].append(
                f'Hidden element {_element_label(element)} will not be exported '
                f'({reason}, including inherited state); advisory only'
            )

    def _check_shape_coordinate_ranges(self, root: ET.Element, result: Dict) -> None:
        """Check ordinary shape frames with the exporter's OOXML range validator."""
        if _rect_to_dml_xfrm is None or _parse_project_geometry_length is None:
            return
        parents = {id(child): parent for parent in root.iter() for child in parent}

        def visit(element: ET.Element) -> None:
            tag = _local_name(element)
            if tag in {'defs', 'metadata', 'title', 'desc', 'style'}:
                return
            if (
                tag in {'rect', 'image', 'circle', 'ellipse'}
                and element.get('data-pptx-frame') is None
                and not self._is_hidden_element(element, parents)
            ):
                styles = _parse_inline_style(element.get('style')) if _parse_inline_style else {}

                def length(name: str) -> float:
                    return _parse_project_geometry_length(styles.get(name, element.get(name, '0')), name)

                try:
                    if tag in {'rect', 'image'}:
                        frame = (length('x'), length('y'), length('width'), length('height'))
                    else:
                        if tag == 'circle':
                            rx = ry = length('r')
                        else:
                            rx, ry = _resolve_project_radii(element)
                        frame = (length('cx') - rx, length('cy') - ry, rx * 2, ry * 2)
                    matrix = self._accumulated_transform_matrix(element, parents)
                    if matrix is not None and frame[2] > 0 and frame[3] > 0:
                        _rect_to_dml_xfrm(*frame, matrix)
                    elif tag != 'image' and 0 in frame[2:]:
                        # Report ordinary SVG primitives without hard-failing
                        # imported previews or treating a line as an area.
                        result['warnings'].append(
                            f'{_element_label(element)} has zero area and will not render. '
                            'Use positive dimensions or a line for a stroked segment.'
                        )
                except ValueError as exc:
                    # Other geometry/transform grammar errors have their own checks.
                    if 'OOXML' in str(exc):
                        result['errors'].append(
                            f'{_element_label(element)}: {exc}; reduce the shape '
                            'coordinates or dimensions before export'
                        )
            for child in element:
                visit(child)

        visit(root)

    def _check_module_bounds_contract(
        self,
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Validate ordinary direct-root module boundaries in the SVG canvas."""
        parent_by_id = {
            id(child): parent
            for parent in root.iter()
            for child in list(parent)
        }
        viewbox = _parse_viewbox_values(root.get('viewBox') or '')
        canvas = None
        if viewbox is not None:
            x, y, width, height = viewbox
            canvas = (x, y, x + width, y + height)

        for element in root.iter():
            if element.get(_BOUNDS_ATTR) is None:
                continue
            if _local_name(element) != 'g':
                result['errors'].append(
                    f'{_element_label(element)} {_BOUNDS_ATTR} is valid '
                    'only on <g> layout modules'
                )

        root_groups = [unit for unit in map(_effective_top_level, root) if _local_name(unit) == 'g']
        for element in root.iter():
            raw_staging = element.get(_MORPH_STAGING_ATTR)
            if raw_staging is None:
                continue
            label = _element_label(element)
            if raw_staging != 'true':
                result['errors'].append(
                    f'{label} {_MORPH_STAGING_ATTR} must equal "true"; '
                    'set the exact value or remove the marker'
                )
                continue
            if _local_name(element) != 'g':
                result['errors'].append(
                    f'{label} {_MORPH_STAGING_ATTR} is valid only on <g>; '
                    'move it to the enclosing ordinary direct-root group'
                )
                continue
            if element not in root_groups:
                result['errors'].append(
                    f'{label} {_MORPH_STAGING_ATTR} requires a direct-root '
                    '<g>; move the marked group directly under <svg> or remove '
                    'the marker'
                )
                continue
            if not (element.get('id') or '').strip():
                result['errors'].append(
                    f'{label} {_MORPH_STAGING_ATTR} requires a stable non-empty '
                    'id; add an id to the marked direct-root group'
                )
                continue
            incompatible = [
                attribute
                for attribute in (
                    'data-pptx-layer',
                    'data-pptx-placeholder',
                )
                if element.get(attribute) is not None
            ]
            if incompatible:
                result['errors'].append(
                    f'{label} {_MORPH_STAGING_ATTR} cannot be combined with '
                    f'{", ".join(incompatible)}; use an ordinary Slide-local '
                    'group or remove the marker'
                )
                continue
            resolved = self._resolved_root_module_bounds(element)
            if resolved is None:
                result['errors'].append(
                    f'{label} {_MORPH_STAGING_ATTR} requires valid '
                    f'{_BOUNDS_ATTR}; add or fix positive root-coordinate '
                    'x y width height bounds'
                )
                continue
            if canvas is None:
                result['errors'].append(
                    f'{label} {_MORPH_STAGING_ATTR} cannot verify an off-canvas '
                    'endpoint without a valid root viewBox; fix the root viewBox'
                )
                continue
            if not self._bounds_are_disjoint(resolved[1], canvas):
                result['errors'].append(
                    f'{label} {_MORPH_STAGING_ATTR} requires wholly off-canvas '
                    f'{_BOUNDS_ATTR}; move the full bounds outside the root '
                    'viewBox or remove the marker from partially visible content'
                )

        missing: List[str] = []
        bounded_root_groups: List[
            Tuple[ET.Element, Tuple[float, float, float, float]]
        ] = []
        require_bounds = (
            self.canonical_authoring
            or self.template_mode
            or root.get('data-pptx-page-role') is not None
            or any(
                root.get(attribute) is not None
                for attribute in _PPTX_ROOT_STRUCTURE_ATTRS
            )
        )
        for group in root_groups:
            if self._is_hidden_element(group, parent_by_id):
                continue
            if (
                _authored_preset_encoding is not None
                and _authored_preset_encoding(group) == 'compact'
            ):
                continue
            raw_bounds = group.get(_BOUNDS_ATTR)
            if raw_bounds is None:
                missing.append(_element_label(group))
                continue
            try:
                _parse_positive_bounds(raw_bounds)
            except ValueError as exc:
                result['errors'].append(
                    f'{_element_label(group)} {_BOUNDS_ATTR} {exc}'
                )
                continue

            resolved = self._resolved_root_module_bounds(group)
            if resolved is None:
                continue
            bounded_root_groups.append((group, resolved[1]))
            if canvas is None:
                continue
            if self._is_off_canvas_morph_group(group, canvas):
                continue
            attribute, bounds = resolved
            self._record_bounds_overflow(
                result,
                subject=f'{_element_label(group)} {attribute}',
                module=group,
                inner=bounds,
                container='canvas viewBox',
                outer=canvas,
                repair=(
                    'keep the root module subcanvas inside the SVG viewBox'
                ),
            )

        structured_page = all(
            (root.get(attribute) or '').strip()
            for attribute in _PPTX_ROOT_STRUCTURE_ATTRS
        )
        for index, (first_group, first_bounds) in enumerate(
            bounded_root_groups,
        ):
            if self._root_module_overlap_exempt(
                first_group,
                structured_page=structured_page,
                canvas=canvas,
            ):
                continue
            for second_group, second_bounds in bounded_root_groups[index + 1:]:
                if self._root_module_overlap_exempt(
                    second_group,
                    structured_page=structured_page,
                    canvas=canvas,
                ):
                    continue
                overlap_width, overlap_height = self._bounds_overlap_dimensions(
                    first_bounds,
                    second_bounds,
                )
                if (
                    overlap_width <= _BOUNDS_OVERFLOW_TOLERANCE
                    or overlap_height <= _BOUNDS_OVERFLOW_TOLERANCE
                ):
                    continue
                result.setdefault('info', {}).setdefault(
                    'overlapping_root_bounds',
                    [],
                ).append(
                    f'{_element_label(first_group)} {_BOUNDS_ATTR} overlaps '
                    f'{_element_label(second_group)} {_BOUNDS_ATTR} by '
                    f'{overlap_width:.1f}px x {overlap_height:.1f}px'
                )

        if missing:
            sample = '; '.join(missing[:3])
            suffix = '' if len(missing) <= 3 else f'; +{len(missing) - 3} more'
            bucket = result['errors'] if require_bounds else result['warnings']
            prefix = 'Detected' if require_bounds else 'Reference SVG: detected'
            bucket.append(
                f'{prefix} {len(missing)} visible root-level <g> '
                f'module(s) without explicit {_BOUNDS_ATTR} '
                f'({sample}{suffix}); every final-page/template root <g> other '
                'than a compact authored-preset atom declares its root-coordinate '
                'layout subcanvas even when it also carries native coordinates'
            )

    @classmethod
    def _container_exempt(
        cls,
        node: ET.Element,
        *,
        native_frame: bool = False,
        include_background: bool = True,
    ) -> bool:
        """Exclude structural or clipped panels and the internals of data visuals."""
        role = (node.get('data-pptx-role') or node.get('role') or '').strip().lower()
        if not native_frame and (
            role in {'chart', 'table'}
            or node.get(SEMANTIC_OBJECT_ATTRIBUTE) == SEMANTIC_TABLE_KIND
            or cls._carrier_native_replacement_kind(node) in {'chart', 'table'}
        ):
            return True
        structural_roles = (
            _STRUCTURAL_ROLES if include_background else (_STRUCTURAL_ROLES - {'background'})
        )
        if (
            role in structural_roles
            or node.get('data-pptx-placeholder') is not None
            or node.get('data-pptx-carrier') == 'true'
            or node.get(_MORPH_STAGING_ATTR) == 'true'
        ):
            return True
        style = _parse_inline_style(node.get('style')) if _parse_inline_style is not None else {}
        return any(
            (style.get(name) or node.get(name) or 'none').strip().lower() != 'none'
            for name in ('clip-path', 'mask')
        )

    @classmethod
    def _visible_panel_frame(cls, node, parents) -> bool:
        """Keep measurable frames without rotation, skew, reflection or suppression."""
        matrix = cls._accumulated_transform_matrix(node, parents)
        return (
            matrix is not None and matrix[0] > 0 and matrix[3] > 0
            and abs(matrix[1]) + abs(matrix[2]) <= 1e-9
            and not cls._is_hidden_element(node, parents)
            and not cls._has_zero_opacity(node, parents)
        )

    @classmethod
    def _rect_paint(cls, rect, parents, definitions, channel: str) -> tuple[bool, bool]:
        """Return paint visibility and whether its gradient includes transparency."""
        from svg_to_pptx.drawingml.styles import extract_gradient_stop_paints

        default = '#000000' if channel == 'fill' else 'none'
        paint = _effective_presentation_value(rect, channel, parents) or default
        opacity = _effective_presentation_value(rect, f'{channel}-opacity', parents) or '1'
        kind, value, alpha = _parse_project_paint(paint, channel)
        alpha *= _parse_project_opacity(opacity)
        if kind == 'none' or alpha <= 0:
            return False, False
        if channel == 'stroke':
            width = _effective_presentation_value(rect, 'stroke-width', parents) or '1'
            if _parse_project_geometry_length(width, 'stroke-width') <= 0:
                return False, False
        if kind == 'color':
            return True, False
        gradient = definitions.get(value)
        if gradient is None or _local_name(gradient) not in {'linearGradient', 'radialGradient'}:
            return False, False
        stops = extract_gradient_stop_paints(gradient, alpha * cls._accumulated_opacity(rect, parents))
        return any(a > 0 for _, a in stops), any(a < 100000 for _, a in stops)

    @classmethod
    def _container_shape_bounds(
        cls, rect, parents, definitions, *, include_stroke: bool = False,
    ) -> text_containers.Bounds | None:
        """Resolve filled label backplates. Outlines also define panel gaps."""
        if cls._container_exempt(rect) or not cls._visible_panel_frame(rect, parents):
            return None
        try:
            if not cls._rect_paint(rect, parents, definitions, 'fill')[0] and not (
                include_stroke and cls._rect_paint(rect, parents, definitions, 'stroke')[0]
            ):
                return None
            if _local_name(rect) == 'circle':
                cx = _parse_project_geometry_length(rect.get('cx', '0'), 'cx')
                cy = _parse_project_geometry_length(rect.get('cy', '0'), 'cy')
                radius = _parse_project_geometry_length(rect.get('r'), 'r')
                if radius <= 0:
                    return None
                bounds = (cx - radius, cy - radius, 2 * radius, 2 * radius)
            else:
                bounds = cls._rect_geometry(rect)
        except (TypeError, ValueError):
            return None
        return cls._transformed_rect_bounds(rect, bounds, parents)

    @classmethod
    def _native_panel_bounds(cls, node, kind, parents) -> text_containers.Bounds | None:
        """Trust root bounds only. Resolve nested markers using the exporter's geometry."""
        parent = parents.get(id(node))
        if parent is not None and _local_name(parent) == 'svg':
            declared = cls._resolved_root_module_bounds(node)
            if declared is not None:
                return declared[1]
        if kind not in {'chart', 'table'} or _native_replacement_kind is None:
            return None
        from svg_to_pptx.native_objects.marker_common import (
            _load_payload,
            _native_marker_validation_context,
            _resolved_bounds,
        )

        ancestors = []
        while parent is not None:
            ancestors.append(parent)
            parent = parents.get(id(parent))
        try:
            ctx = _native_marker_validation_context(node, reversed(ancestors))
            x, y, w, h, _ = _resolved_bounds(node, _load_payload(node, kind), ctx)
        except (RuntimeError, TypeError, ValueError, OverflowError):
            return None  # The native marker validator owns malformed payloads.
        return x, y, x + w, y + h

    @classmethod
    def _check_panel_spacing(cls, root, result, parents, definitions, canvas, panels):
        """Collect painted panels without expanding native replacements into their marks."""
        photos = set()

        def visit(node: ET.Element, group_id: str | None = None) -> None:
            tag = _local_name(node)
            graphic_id = None
            if tag == 'rect':
                bounds = cls._container_shape_bounds(node, parents, definitions, include_stroke=True)
                parent = parents.get(id(node))
                if parent is not None and not node.get('id') and parent.get('data-pptx-alt', '').strip():
                    graphic_id = id(parent)
            elif tag == 'image':
                if cls._visible_panel_frame(node, parents):
                    try:
                        frame = cls._rect_geometry(node)
                    except (TypeError, ValueError):
                        return
                    photos.add(cls._transformed_rect_bounds(node, frame, parents))
                return
            elif node is root or tag in {'g', 'a'}:
                # SVG-only charts use this scoped plot group without a native marker.
                if group_id and node.get('id') == f'{group_id}-chartArea':
                    return
                kind = cls._carrier_native_replacement_kind(node)
                native = kind in {'chart', 'table'}
                if cls._container_exempt(node, native_frame=native) or node.get('data-pptx-prst'):
                    return
                if tag == 'g':
                    group_id = node.get('id') or group_id
                if not native:
                    for child in node:
                        visit(child, group_id)
                    return
                if not cls._visible_panel_frame(node, parents):
                    return
                bounds = cls._native_panel_bounds(node, kind, parents)
            else:
                return
            if bounds is not None:
                panels.append(panel_spacing.Panel(bounds, group_id, node.get('id'), graphic_id))

        visit(root)
        panel_spacing.check_gaps(result, [p for p in panels if p.bounds not in photos], canvas)

    @classmethod
    def _line_geometry_exempt(
        cls,
        node: ET.Element,
        parents: dict[int, ET.Element],
        *,
        include_background: bool = True,
    ) -> bool:
        """Exclude charts, tables, diagrams, icons, connectors, presets and non-visual subtrees."""
        exempt_attrs = (
            'data-pptx-visual-spec',
            'data-pptx-mermaid',
            DIAGRAM_ATTR,
            DIAGRAM_ATTR + '-expanded',
            'data-pptx-connector',
            'data-pptx-component',
            'data-pptx-icon',
            'data-pptx-prst',
            'data-pptx-boolean',
        )
        cur: ET.Element | None = node
        while cur is not None:
            tag = _local_name(cur)
            if tag in _NON_VISUAL_SVG_TAGS or cls._container_exempt(cur, include_background=include_background):
                return True
            if any(cur.get(attr) is not None for attr in exempt_attrs):
                return True
            if (cur.get('id') or '').endswith('-chartArea'):
                return True
            cur = parents.get(id(cur))
        return False

    @classmethod
    def _accumulated_opacity(cls, node: ET.Element, parents: dict[int, ET.Element]) -> float:
        """Multiply object and ancestor opacity independently of paint channels."""
        op = 1.0
        cur: ET.Element | None = node
        while cur is not None:
            style = _parse_inline_style(cur.get('style')) if _parse_inline_style is not None else {}
            raw = style.get('opacity') or cur.get('opacity')
            if raw is not None:
                op *= _parse_project_opacity(raw)
            cur = parents.get(id(cur))
        return op

    def _check_line_geometry(
        self,
        root: ET.Element,
        result: dict,
        collision_candidates: list,
        parents: dict[int, ET.Element],
        canvas: text_containers.Bounds,
    ) -> None:
        """Check visible text lines against standalone rules and foreground pictures."""
        if _parse_project_geometry_length is None or _parse_project_paint is None or _transform_point is None:
            return

        rules: list[line_geometry.RuleSegment] = []
        for node in root.iter(f'{{{SVG_NS}}}line'):
            if node.get('marker-start') or node.get('marker-end') or node.get('marker-mid'):
                continue
            if (
                self._line_geometry_exempt(node, parents)
                or self._is_hidden_element(node, parents)
                or self._has_zero_opacity(node, parents)
            ):
                continue
            paint = _effective_presentation_value(node, 'stroke', parents) or 'none'
            kind, _val, alpha = _parse_project_paint(paint, 'stroke')
            if kind == 'none':
                continue
            sw_raw = _effective_presentation_value(node, 'stroke-width', parents) or '1'
            try:
                if _parse_project_geometry_length(sw_raw, 'stroke-width') <= 0:
                    continue
                x1 = _parse_project_geometry_length(node.get('x1') or '0', 'x1')
                y1 = _parse_project_geometry_length(node.get('y1') or '0', 'y1')
                x2 = _parse_project_geometry_length(node.get('x2') or '0', 'x2')
                y2 = _parse_project_geometry_length(node.get('y2') or '0', 'y2')
            except (TypeError, ValueError):
                continue
            matrix = self._accumulated_transform_matrix(node, parents)
            if matrix is None:
                continue
            rx1, ry1 = _transform_point(matrix, x1, y1)
            rx2, ry2 = _transform_point(matrix, x2, y2)
            opacity = self._accumulated_opacity(node, parents) * alpha
            stroke_op = _effective_presentation_value(node, 'stroke-opacity', parents)
            if stroke_op is not None:
                opacity *= _parse_project_opacity(stroke_op)
            if opacity <= 0:
                continue
            group_id = None
            cur = parents.get(id(node))
            while cur is not None:
                if _local_name(cur) == 'g' and cur.get('id'):
                    group_id = cur.get('id')
                    break
                cur = parents.get(id(cur))
            rules.append(line_geometry.RuleSegment(
                x1=rx1, y1=ry1, x2=rx2, y2=ry2,
                opacity=opacity,
                decoration=(node.get('data-pptx-role') or '').strip().lower() == 'decoration',
                group_id=group_id,
                element_id=node.get('id'),
            ))

        pictures = bool(result.get('path') and root.find(f'.//{{{SVG_NS}}}image') is not None)
        if not rules and not pictures:
            return

        spans: dict[ET.Element, list[line_geometry.TextSpan]] = {}
        for owner, text_el, polys in collision_candidates:
            if self._line_geometry_exempt(text_el, parents):
                continue
            raw_text = ' '.join(''.join(text_el.itertext()).split())
            if not raw_text:
                continue
            group_id = owner.get('id') if _local_name(owner) == 'g' else None
            for quad, font_size, axis_aligned in polys:
                if not axis_aligned:
                    continue
                xs = [pt[0] for pt in quad]
                ys = [pt[1] for pt in quad]
                spans.setdefault(text_el, []).append(line_geometry.TextSpan(
                    left=min(xs), top=min(ys), right=max(xs), bottom=max(ys),
                    font_size=font_size, text=raw_text,
                    group_id=group_id, element_id=text_el.get('id'),
                ))

        if rules:
            line_geometry.check_lines(result, rules, [s for lines in spans.values() for s in lines], canvas)
        if pictures and spans:
            self._check_foreground_images(root, result, parents, spans)
            if root.find(f'.//{{{SVG_NS}}}circle') is not None:
                self._check_map_callouts(root, result, parents, rules, spans)

    def _registered_geo_map_names(self, svg_path: Path | None) -> frozenset[str]:
        if svg_path is None:
            return frozenset()
        manifest, _, _ = self._load_image_sources_manifest(svg_path)
        return frozenset(
            item['filename'] for item in manifest.get('items', [])
            if item.get('provider') == 'geo_map' and item.get('generated_by') == 'geo_map.py'
        )

    @classmethod
    def _map_owner_exempt(cls, node: ET.Element, parents: dict[int, ET.Element]) -> bool:
        """Exclude structural, non-visual, and chart/table containers without rejecting image clips."""
        exempt_attrs = (
            'data-pptx-visual-spec',
            'data-pptx-mermaid',
            DIAGRAM_ATTR,
            DIAGRAM_ATTR + '-expanded',
            'data-pptx-connector',
            'data-pptx-component',
            'data-pptx-icon',
            'data-pptx-prst',
            'data-pptx-boolean',
        )
        cur: ET.Element | None = node
        while cur is not None:
            tag = _local_name(cur)
            if tag in _NON_VISUAL_SVG_TAGS or tag in {'clipPath', 'mask', 'filter', 'pattern', 'symbol', 'marker'}:
                return True
            role = (cur.get('data-pptx-role') or cur.get('role') or '').strip().lower()
            if (
                role in _STRUCTURAL_ROLES
                or role in {'chart', 'table'}
                or cur.get(SEMANTIC_OBJECT_ATTRIBUTE) == SEMANTIC_TABLE_KIND
                or cls._carrier_native_replacement_kind(cur) in {'chart', 'table'}
                or cur.get('data-pptx-placeholder') is not None
                or cur.get('data-pptx-carrier') == 'true'
                or cur.get(_MORPH_STAGING_ATTR) == 'true'
            ):
                return True
            if any(cur.get(attr) is not None for attr in exempt_attrs):
                return True
            if (cur.get('id') or '').endswith('-chartArea'):
                return True
            cur = parents.get(id(cur))
        return False

    @classmethod
    def _clipped_map_region(cls, owner, parents, frame, clip, inner_crop) -> _MapRegion | None:
        """Project one supported convex clip through the same axis-aligned placement as its map."""
        from svg_to_pptx.drawingml.elements import _effective_clip_geometry_length, _rect_corner_radii

        if clip is None or len(clip) != 1:
            return None
        shape = clip[0]
        tag = _local_name(shape)

        def length(key):
            return _effective_clip_geometry_length(shape, key, default=0.0)

        if tag == 'rect':
            x, y, w, h = (length(key) for key in ('x', 'y', 'width', 'height'))
            rx, ry = _rect_corner_radii(shape, w, h)
        elif tag in {'circle', 'ellipse'}:
            rx, ry = (length('r'),) * 2 if tag == 'circle' else (length('rx'), length('ry'))
            x, y, w, h = length('cx') - rx, length('cy') - ry, 2 * rx, 2 * ry
        else:
            return None  # A complex contour's bounding box cannot prove containment.
        if w <= 0 or h <= 0:
            return None
        if inner_crop is not None:
            crop = inner_crop
            sx, sy = crop.width / crop.view_box_width, crop.height / crop.view_box_height
            x = crop.x + (x - crop.view_box_x) * sx
            y = crop.y + (y - crop.view_box_y) * sy
        elif clip.get('clipPathUnits') == 'objectBoundingBox':
            left, top, sx, sy = cls._rect_geometry(owner)
            x, y = left + x * sx, top + y * sy
        else:
            sx = sy = 1
        outline = cls._transformed_rect_bounds(owner, (x, y, w * sx, h * sy), parents)
        if not outline:
            return None
        left, top, right, bottom = outline
        visible = (max(frame[0], left), max(frame[1], top), min(frame[2], right), min(frame[3], bottom))
        if visible[2] <= visible[0] or visible[3] <= visible[1]:
            return None
        return _MapRegion(visible, outline, rx * (right - left) / w, ry * (bottom - top) / h)

    @classmethod
    def _geo_map_placements(
        cls,
        root: ET.Element,
        parents: dict[int, ET.Element],
        names: frozenset[str] | set[str],
        svg_path: Path | None = None,
    ) -> tuple[list[_MapRegion], set[int], set[str]]:
        """Resolve rendered basemap bounds, owning map containers, and linked legend IDs."""
        if not names:
            return [], set(), set()
        frames: list[_MapRegion] = []
        map_containers: set[int] = set()
        map_legend_ids: set[str] = set()
        definitions = None
        for image in root.iter(f'{{{SVG_NS}}}image'):
            href = image.get('href') or image.get('{http://www.w3.org/1999/xlink}href')
            if image_references.external_image_reference_basename(href) not in names:
                continue
            parent = parents.get(id(image))
            nested = parent is not None and parent is not root and _local_name(parent) == 'svg'
            owner = parent if nested else image
            if (
                cls._map_owner_exempt(owner, parents)
                or cls._is_hidden_element(image, parents)
                or cls._has_zero_opacity(image, parents)
                or not cls._visible_panel_frame(owner, parents)
            ):
                continue
            try:
                crop = None
                if nested:
                    crop = (
                        _parse_project_nested_svg_crop(owner, parents)
                        if _parse_project_nested_svg_crop is not None
                        else None
                    )
                    if crop is not None:
                        l, t, r, b = (
                            v / 100000.0
                            for v in (crop.src_l, crop.src_t, crop.src_r, crop.src_b)
                        )
                        span_x, span_y = 1.0 - l - r, 1.0 - t - b
                        if span_x <= 0 or span_y <= 0:
                            continue
                        u0 = max(0.0, -l / span_x)
                        u1 = min(1.0, (1.0 - l) / span_x)
                        v0 = max(0.0, -t / span_y)
                        v1 = min(1.0, (1.0 - t) / span_y)
                        if u1 <= u0 or v1 <= v0:
                            continue
                        rx0 = crop.x + u0 * crop.width
                        ry0 = crop.y + v0 * crop.height
                        rx1 = crop.x + u1 * crop.width
                        ry1 = crop.y + v1 * crop.height
                        local_rect = (rx0, ry0, rx1 - rx0, ry1 - ry0)
                    else:
                        local_rect = cls._rect_geometry(owner)
                else:
                    x, y, w, h = cls._rect_geometry(image)
                    rx, ry, rw, rh = x, y, w, h
                    if svg_path is not None:
                        try:
                            from svg_to_pptx.drawingml.elements import (
                                _resolve_image_meet_fit,
                                load_project_image_source,
                            )
                            source = load_project_image_source(image, svg_path.parent)
                            if source.is_raster:
                                meet = _resolve_image_meet_fit(image, source.img_data, w, h)
                                if meet is not None:
                                    dx, dy, fw, fh = meet
                                    rx, ry, rw, rh = x + dx, y + dy, fw, fh
                        except (OSError, ValueError, SyntaxError, ImportError):
                            pass
                    local_rect = (rx, ry, rw, rh)
                if local_rect[2] <= 0 or local_rect[3] <= 0:
                    continue
                frame = cls._transformed_rect_bounds(owner, local_rect, parents)
                if not frame:
                    continue
                target = image if image.get('clip-path') else owner
                if (target.get('clip-path') or 'none').strip().lower() != 'none':
                    if definitions is None:
                        definitions = _project_definition_index(root)
                    clip = cls._resolved_image_clip(owner, target, *definitions, parents)
                    region = cls._clipped_map_region(owner, parents, frame, clip, crop if target is image else None)
                    if region is None:
                        continue
                else:
                    region = _MapRegion(frame)
            except (TypeError, ValueError, ArithmeticError):
                continue
            frames.append(region)
            container_g = None
            cur = parents.get(id(owner))
            while cur is not None and cur is not root:
                if _local_name(cur) == 'g':
                    if container_g is None:
                        container_g = cur
                    if cur.get('id'):
                        container_g = cur
                        break
                cur = parents.get(id(cur))
            if container_g is not None:
                map_containers.add(id(container_g))
            for candidate in (image, owner, container_g):
                if candidate is None:
                    continue
                cid = (candidate.get('id') or '').strip().lower()
                if cid:
                    map_legend_ids.add(f'{cid}-legend')
                    map_legend_ids.add(f'{cid}_legend')
        return frames, map_containers, map_legend_ids

    def _check_map_callouts(self, root, result, parents, rules, spans) -> None:
        """Limit overlay checks to the footprint of a registered local basemap."""
        svg_path = Path(result['path'])
        names = self._registered_geo_map_names(svg_path)
        frames, _, _ = self._geo_map_placements(root, parents, names, svg_path)
        if not frames:
            return

        pins = []
        labels = []
        for node in root.iter():
            if node in spans and not self._is_invisible_text_paint(node, parents, check_color_alpha=True):
                labels.extend(spans[node])
            if node.tag != f'{{{SVG_NS}}}circle' or self._line_geometry_exempt(node, parents):
                continue
            _, alpha = self._resolve_solid_rgb_and_alpha(
                _effective_presentation_value(node, 'fill', parents) or '#000000',
                _effective_presentation_value(node, 'fill-opacity', parents),
                self._accumulated_opacity(node, parents),
            )
            if alpha < 1:
                continue
            bounds = self._container_shape_bounds(node, parents, {})
            if not bounds:
                continue
            left, top, right, bottom = bounds
            x, y = (left + right) / 2, (top + bottom) / 2
            if any(region.contains((x, y, x, y)) for region in frames):
                pins.append(line_geometry.MapPin(x, y, min(right - left, bottom - top) / 2, len(labels)))
        if pins and labels:
            line_geometry.check_map_callouts(result, pins, labels, rules)

    @classmethod
    def _check_foreground_images(cls, root, result, parents, spans) -> None:
        """Only an image later in SVG paint order can obscure an earlier text line."""
        earlier: list[line_geometry.TextSpan] = []
        definitions = None
        for node in root.iter():
            if node in spans and not cls._is_invisible_text_paint(node, parents, check_color_alpha=True):
                earlier.extend(spans[node])
            if not earlier or node.tag != f'{{{SVG_NS}}}image':
                continue
            parent = parents.get(id(node))
            nested = parent is not None and parent is not root and _local_name(parent) == 'svg'
            owner = parent if nested else node
            if cls._line_geometry_exempt(owner, parents, include_background=False) or cls._is_hidden_element(node, parents):
                continue
            if (_effective_presentation_value(node, 'filter', parents) or 'none') != 'none':
                continue
            crop = clip = None
            try:
                opacity = cls._accumulated_opacity(node, parents)
                if nested:
                    if _parse_project_nested_svg_crop is None:
                        continue
                    crop = _parse_project_nested_svg_crop(owner, parents)
                    frame = crop.x, crop.y, crop.width, crop.height
                    if node.get('clip-path'):
                        if definitions is None:
                            definitions = _project_definition_index(root)
                        clip = cls._resolved_image_clip(owner, node, *definitions, parents)
                        if clip is None:
                            continue
                else:
                    frame = cls._rect_geometry(node)
            except (TypeError, ValueError, ArithmeticError):
                continue
            if opacity < 0.9:
                continue
            bounds = cls._transformed_rect_bounds(owner, frame, parents)
            matrix = cls._accumulated_transform_matrix(owner, parents)
            if bounds and matrix:
                image_occlusion.check_picture(result, owner, earlier, bounds, matrix, frame, opacity,
                                              crop=crop, clip=clip)

    @classmethod
    def _alignment_shape(cls, node, parents, definitions, tag, preset, filled):
        """Resolve one painted shape, folding a preset's fallback into its frame."""
        from svg_to_pptx.native_objects.marker_common import _apply_matrix_bbox, _element_local_bbox

        if tag in {'image', 'svg'}:
            return cls._transformed_rect_bounds(node, cls._rect_geometry(node), parents), 'graphic'
        if not filled and not cls._rect_paint(node, parents, definitions, 'stroke')[0]:
            return None, None
        if tag == 'use' and node.get('size'):
            size = _parse_project_geometry_length(node.get('size'), 'size')
            x = _parse_project_geometry_length(node.get('x', '0'), 'x')
            y = _parse_project_geometry_length(node.get('y', '0'), 'y')
            return cls._transformed_rect_bounds(node, (x, y, size, size), parents), 'mark'
        matrix = cls._accumulated_transform_matrix(node, parents)
        if preset and node.get('data-pptx-frame'):
            frame = _parse_positive_bounds(node.get('data-pptx-frame'))
            bounds = cls._transformed_rect_bounds(node, frame, parents)
        else:
            local = _element_local_bbox(node)
            bounds = _apply_matrix_bbox(local, matrix) if local else None
        if bounds is None:
            return None, None
        x, y, right, bottom = bounds
        w, h = right - x, bottom - y
        if tag == 'line' or (tag in {'path', 'polyline'} and min(w, h) == 0):
            if filled and not cls._rect_paint(node, parents, definitions, 'stroke')[0]:
                return None, None
            raw = _effective_presentation_value(node, 'stroke-width', parents) or '1'
            stroke = _parse_project_geometry_length(raw, 'stroke-width')
            if w <= 0.05 * h:
                thickness = stroke * matrix[0]
                bounds = (x - thickness / 2, y, right + thickness / 2, bottom)
                markers = any(node.get(f'marker-{end}') for end in ('start', 'mid', 'end'))
                if tag == 'line' and 2 <= thickness <= 14 and not markers:
                    color = _effective_presentation_value(node, 'stroke', parents)
                    rgb, _ = cls._resolve_solid_rgb_and_alpha(color, None, 1)
                    if rgb and max(rgb) - min(rgb) > 20:
                        return bounds, 'bar' if thickness >= 4 else 'thin_bar'
            elif h <= 0.05 * w:
                pad = stroke * matrix[3] / 2
                bounds = (x, y - pad, right, bottom + pad)
                if tag == 'line' and h == 0 and not (node.get('marker-start') or node.get('marker-end')):
                    return bounds, 'rule'
        if tag == 'rect' and filled and 2 <= w <= 14:
            return bounds, 'bar' if w >= 3 else 'thin_bar'
        if w >= 80 and h >= 36 and vertical_alignment.box_like(node, tag, preset):
            return bounds, 'box'
        return bounds, 'mark'

    @classmethod
    def _check_vertical_alignment(cls, root, result, parents, definitions, canvas, text_layouts):
        """Keep native objects as obstacles and reuse measured ink for visible copy."""
        from svg_to_pptx.native_objects.marker_common import _fallback_bbox

        items = []

        def visit(node, group_id=None):
            tag = _local_name(node)
            name = node.get('id', '').lower()
            if tag in _NON_VISUAL_SVG_TAGS or 'footer' in name:
                return
            if tag in {'image', 'svg'}:
                if cls._is_hidden_element(node, parents) or cls._has_zero_opacity(node, parents):
                    return
            elif not cls._visible_panel_frame(node, parents):
                return
            preset = node.get('data-pptx-prst') or node.get('data-pptx-preset')
            native = cls._carrier_native_replacement_kind(node)
            role = (node.get('data-pptx-role') or node.get('role') or '').lower()
            # Expanded diagram_layout fragments keep numbered node groups under their own ID.
            diagram = tag == 'g' and name and node.get(_BOUNDS_ATTR) and any(
                child.get('id', '').startswith(node.get('id') + '--node-') for child in node
            )
            graphic = (
                native or diagram or role in {'chart', 'table', 'diagram'} or name.endswith('-chartarea')
                or node.get(SEMANTIC_OBJECT_ATTRIBUTE) == SEMANTIC_TABLE_KIND
                or any(key in node.attrib for key in ('data-pptx-visual-spec', DIAGRAM_ATTR,
                                                      DIAGRAM_ATTR + '-expanded', MERMAID_ATTR, COMPONENT_ATTR))
            )
            decoration = role == 'decoration' and (tag in {'rect', 'line', 'path', 'polyline'} or bool(preset))
            if not graphic and not decoration and tag != 'image' and cls._container_exempt(node):
                return
            if not graphic and tag in {'g', 'a'} and not preset:
                for child in node:
                    visit(child, node.get('id') or group_id)
                return
            lines = 0
            text_size = 0.0
            top_cuts = (0.0, 0.0)
            is_rect = is_scrim = False
            try:
                if graphic:
                    kind = 'graphic'
                    bounds = cls._native_panel_bounds(node, native, parents)
                    if bounds is None:
                        parent = parents.get(id(node))
                        bounds = _fallback_bbox(node, cls._accumulated_transform_matrix(parent, parents))
                elif tag == 'text':
                    if node not in text_layouts or cls._is_invisible_text_paint(node, parents, check_color_alpha=True):
                        return
                    kind = 'text'
                    frame, rows = text_layouts[node]
                    # Only replace the descent tail. Keep each line's actual transformed baseline.
                    ink_bottom = frame[1]
                    for row, x, y, _, size in rows:
                        matrix = cls._accumulated_transform_matrix(row, parents)
                        ink_bottom = max(ink_bottom, _transform_point(matrix, x, y + VISUAL_DESCENT_EM * size)[1])
                        text_size = max(text_size, abs(matrix[3]) * size)
                    bounds, lines = (*frame[:3], ink_bottom), len(rows)
                else:
                    filled = translucent = False
                    if tag not in {'line', 'image', 'svg'}:
                        filled, translucent = cls._rect_paint(node, parents, definitions, 'fill')
                    bounds, kind = cls._alignment_shape(node, parents, definitions, tag, preset, filled)
                    if bounds and (preset or tag in {'path', 'polygon'}):
                        top_cuts = vertical_alignment.top_cuts(
                            node, tag, preset, bounds, cls._accumulated_transform_matrix(node, parents),
                        )
                    if bounds and (preset == 'rect' or (tag == 'rect' and not preset)):
                        is_rect = filled and not all(_resolve_project_radii(node))
                        is_scrim = filled and decoration and translucent
            except (RuntimeError, TypeError, ValueError, OverflowError):
                return  # Geometry and paint validators own malformed inputs.
            if bounds and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
                items.append(vertical_alignment.Item(
                    bounds, kind, group_id, node.get('id'), lines, text_size,
                    preset=preset, is_rect=is_rect, is_scrim=is_scrim, top_cuts=top_cuts,
                ))

        panels = []
        for child in root:
            start = len(items)
            visit(child)
            group = _effective_top_level(child)
            if _local_name(group) != 'g' or not group.get('id'):
                continue
            members = items[start:]
            if sum(i.lines for i in members) < 2 or any(i.kind in {'graphic', 'box'} for i in members):
                continue  # Framed panels and native objects already supply their own bounds.
            parts = tuple(i.bounds for i in members if i.lines or i.kind == 'rule')
            left, top, right, bottom = zip(*parts)
            bounds = min(left), min(top), max(right), max(bottom)
            panels.append(panel_spacing.Panel(bounds, group.get('id'), None, parts=parts))
        vertical_alignment.check_alignment(result, items, canvas)
        cls._check_panel_spacing(root, result, parents, definitions, canvas, panels)

    def _check_text_container(
        self, result, text, parents, canvas, lines, polygons, text_bounds, rect_bounds,
    ) -> None:
        """Use the first positioned line for ownership and all lines for fit."""
        group = parents.get(id(text))
        if group is None or _local_name(group) != 'g' or len(lines) != len(polygons):
            return
        node = group
        group_id = None
        while node is not None:
            if self._container_exempt(node):
                return
            if not group_id and _local_name(node) == 'g':
                group_id = node.get('id')
            node = parents.get(id(node))
        if any(
            self._container_exempt(node) or (node is not text and node.get('transform'))
            for node in text.iter()
        ):
            return
        if self._is_invisible_text_paint(text, parents, check_color_alpha=True):
            return
        corners, size, aligned = polygons[0]
        matrix = self._accumulated_transform_matrix(text, parents)
        if not aligned or matrix is None or matrix[0] <= 0 or matrix[3] <= 0:
            return
        rects = []
        previous = None
        for child in group:
            if child is text:
                break
            previous = child
            if _local_name(child) != 'rect':
                continue
            bounds = rect_bounds(child)
            if bounds is not None:
                rects.append(bounds)
        size *= matrix[3]
        anchor_x, baseline = _transform_point(matrix, lines[0][1], lines[0][2])
        circle = None
        if (previous is not None and _local_name(previous) == 'circle' and len(lines) == 1
                and _effective_presentation_value(text, 'text-anchor', parents) == 'middle'):
            plate = rect_bounds(previous)
            if plate and text_containers.matches_badge(plate, text_bounds, anchor_x, size):
                circle = plate
        host = circle or text_containers.infer_host(
            rects, canvas, anchor_x=anchor_x, baseline=baseline,
            center_x=(corners[0][0] + corners[1][0]) / 2, font_size=size,
        )
        if host is None:
            return
        _, last_baseline = _transform_point(matrix, lines[-1][1], lines[-1][2])
        metrics = text_containers.overflow_metrics(
            host, text_bounds, font_size=size, line_count=len(lines), last_baseline=last_baseline,
        )
        if metrics:
            if circle:
                metrics['host_kind'] = 'circle'
            diagnostics.text_container_issue(
                result, text, group_id, self._text_diagnostic_label(text), metrics,
            )

    def _check_text_bounds(
        self,
        root: ET.Element,
        result: Dict,
        *,
        included_text_ids: set[int] | None = None,
    ) -> None:
        """Validate visible text against page, root-module and local container bounds."""
        helpers = (
            _estimate_single_line_text_frame_width,
            _parse_project_font_weight,
            _parse_project_geometry_length,
            _parse_project_text_anchor,
            _resolve_project_font_sizes,
            _resolve_project_letter_spacings,
        )
        if any(helper is None for helper in helpers):
            return
        try:
            font_sizes = _resolve_project_font_sizes(root)
            letter_spacings = _resolve_project_letter_spacings(
                root,
                font_sizes,
            )
        except ValueError:
            return

        parent_by_id = {
            id(child): parent
            for parent in root.iter()
            for child in list(parent)
        }
        unchanged_groups = self._unchanged_txbody_group_ids(root)
        viewbox = _parse_viewbox_values(root.get('viewBox') or '')
        canvas = None
        if viewbox is not None:
            x, y, width, height = viewbox
            canvas = (x, y, x + width, y + height)

        estimated_by_id: Dict[
            int,
            Tuple[float, float, float, float],
        ] = {}
        definitions, _ = _direct_defs_index(root)

        @cache
        def rect_bounds(rect: ET.Element) -> text_containers.Bounds | None:
            return self._container_shape_bounds(rect, parent_by_id, definitions)

        collision_candidates: List[
            Tuple[ET.Element, ET.Element, List[Tuple[Tuple[Tuple[float, float], ...], float, bool]]]
        ] = []
        page_overflow_text_ids: set[int] = set()
        text_layouts = {}
        unverified: List[str] = []
        structured_page = all(
            (root.get(attribute) or '').strip()
            for attribute in _PPTX_ROOT_STRUCTURE_ATTRS
        )
        for text_element in root.iter(f'{{{SVG_NS}}}text'):
            if self._has_non_visual_ancestor(
                text_element,
                root,
                parent_by_id,
            ):
                continue
            if self._is_hidden_element(text_element, parent_by_id):
                continue
            visible_text = ''.join(text_element.itertext())
            marker_text = '{{' in visible_text and '}}' in visible_text
            slot = parent_by_id.get(id(text_element))
            template_carrier = (
                self.template_mode
                and text_element.get('data-pptx-carrier') == 'true'
                and slot is not None
                and slot.get('data-pptx-placeholder') is not None
            )
            if not visible_text.strip() or (marker_text and not template_carrier):
                continue

            direct_child = text_element
            parent = parent_by_id.get(id(direct_child))
            while parent is not None and parent is not root:
                direct_child = parent
                parent = parent_by_id.get(id(direct_child))
            direct_child = _effective_top_level(direct_child)

            lines = self._resolved_text_lines(
                text_element, parent_by_id, font_sizes, letter_spacings,
            ) or []
            line_polys = None
            if (
                not marker_text
                and not self._has_zero_opacity(text_element, parent_by_id)
                and not self._is_invisible_text_paint(text_element, parent_by_id)
            ):
                exempt_owner = (
                    parent is root
                    and _local_name(direct_child) == 'g'
                    and self._root_module_overlap_exempt(
                        direct_child,
                        structured_page=structured_page,
                        canvas=canvas,
                        text_collision=True,
                    )
                )
                if not exempt_owner:
                    line_polys = self._estimated_text_line_polygons(
                        lines, parent_by_id, include_headroom=False,
                    )
                    if line_polys:
                        collision_candidates.append(
                            (direct_child, text_element, line_polys)
                        )

            if (
                included_text_ids is not None
                and id(text_element) not in included_text_ids
            ):
                continue
            if self._has_ancestor_id(
                text_element,
                parent_by_id,
                unchanged_groups,
            ):
                continue

            estimated = self._estimated_text_bounds(
                text_element,
                parent_by_id,
                font_sizes,
                letter_spacings,
                include_headroom=True,
                lines=lines,
            )
            if estimated is not None and marker_text:
                # A token has no content-width contract, but its carrier still
                # has the same baseline/line-box contract as a generated page.
                resolved_slot = self._resolved_root_module_bounds(slot)
                if resolved_slot is not None:
                    boundary = resolved_slot[1]
                    estimated = (boundary[0], estimated[1], boundary[2], estimated[3])
            if estimated is not None:
                estimated_by_id[id(text_element)] = estimated

            if (
                marker_text
                or self._has_zero_opacity(text_element, parent_by_id)
            ):
                continue

            page_estimated = self._estimated_text_bounds(
                text_element,
                parent_by_id,
                font_sizes,
                letter_spacings,
                include_headroom=False,
                lines=lines,
                polygons=line_polys,
            )
            if canvas is None:
                continue
            if page_estimated is None:
                unverified.append(self._text_diagnostic_label(text_element))
                continue
            morph_staging = (
                parent is root
                and _local_name(direct_child) == 'g'
                and self._is_off_canvas_morph_group(
                    direct_child,
                    canvas,
                )
                and self._bounds_are_disjoint(page_estimated, canvas)
            )
            if not morph_staging and line_polys:
                self._check_text_container(
                    result, text_element, parent_by_id, canvas,
                    lines, line_polys, page_estimated, rect_bounds,
                )
                if len(lines) == len(line_polys) and all(aligned for _, _, aligned in line_polys):
                    text_layouts[text_element] = page_estimated, lines
            if (
                not morph_staging
                and self._record_canvas_text_overflow(
                    result,
                    subject=self._text_diagnostic_label(text_element),
                    text=text_element,
                    owner=direct_child,
                    inner=page_estimated,
                    canvas=canvas,
                    width_diagnostic=self._text_width_diagnostic(
                        text_element,
                        parent_by_id,
                        font_sizes,
                        letter_spacings,
                        container_width=canvas[2] - canvas[0],
                        include_headroom=False,
                    ),
                )
            ):
                page_overflow_text_ids.add(id(text_element))

        if unverified:
            sample = ', '.join(unverified[:3])
            suffix = (
                ''
                if len(unverified) <= 3
                else f', +{len(unverified) - 3} more'
            )
            result['warnings'].append(
                'Cannot verify root viewBox bounds for visible text with '
                f'unsupported or unresolved geometry: {sample}{suffix}; use '
                'supported explicit text positioning when page fit matters '
                '(continuation <tspan> lines repeat the parent x; a hanging '
                'indent needs its own <text>)'
            )

        root_groups = [unit for unit in map(_effective_top_level, root) if _local_name(unit) == 'g']
        for module in root_groups:
            if self._is_hidden_element(module, parent_by_id):
                continue
            resolved_module = self._resolved_root_module_bounds(module)
            if resolved_module is None:
                continue
            boundary_attribute, boundary = resolved_module
            for text_element in module.iter(f'{{{SVG_NS}}}text'):
                if id(text_element) in page_overflow_text_ids:
                    continue
                estimated = estimated_by_id.get(id(text_element))
                if estimated is None:
                    continue
                self._record_bounds_overflow(
                    result,
                    subject=self._text_diagnostic_label(text_element),
                    module=module,
                    text=text_element,
                    inner=estimated,
                    container=(
                        f'{_element_label(module)} {boundary_attribute}'
                    ),
                    outer=boundary,
                    repair=(
                        # A Layout slot's bounds are its contract on every page.
                        'reflow the text, or map the page to a Layout whose '
                        'slot is larger; slot bounds stay as the prototype '
                        'declares them'
                        if module.get('data-pptx-placeholder') is not None
                        else 'expand the root module bounds into available '
                        'non-overlapping space; otherwise reflow the text'
                    ),
                    width_diagnostic=self._text_width_diagnostic(
                        text_element,
                        parent_by_id,
                        font_sizes,
                        letter_spacings,
                        container_width=boundary[2] - boundary[0],
                        include_headroom=True,
                    ),
                )

        for index, (first_owner, first_text, first_polys) in enumerate(
            collision_candidates
        ):
            first_unchanged = self._has_ancestor_id(
                first_text,
                parent_by_id,
                unchanged_groups,
            )
            for second_owner, second_text, second_polys in collision_candidates[
                index + 1:
            ]:
                if included_text_ids is not None and (
                    id(first_text) not in included_text_ids
                    and id(second_text) not in included_text_ids
                ):
                    continue
                if first_unchanged and self._has_ancestor_id(
                    second_text,
                    parent_by_id,
                    unchanged_groups,
                ):
                    continue
                same_owner = (
                    first_owner is second_owner
                    and first_owner is not first_text
                )
                worst_overlap: Tuple[float, float] | None = None
                for quad_a, size_a, axis_a in first_polys:
                    for quad_b, size_b, axis_b in second_polys:
                        depth = self._quads_overlap_depth(
                            quad_a,
                            axis_a,
                            quad_b,
                            axis_b,
                        )
                        if depth is None:
                            continue
                        ow, oh = depth
                        threshold = (
                            max(4.0, 0.35 * min(size_a, size_b))
                            if same_owner
                            else _BOUNDS_OVERFLOW_TOLERANCE
                        )
                        if ow <= threshold or oh <= threshold:
                            continue
                        if worst_overlap is None or (ow * oh) > (
                            worst_overlap[0] * worst_overlap[1]
                        ):
                            worst_overlap = (ow, oh)
                if worst_overlap is None:
                    continue
                ow, oh = worst_overlap
                if same_owner:
                    message = (
                        f'{self._text_diagnostic_label(first_text)} overlaps '
                        f'{self._text_diagnostic_label(second_text)} inside '
                        f'{_element_label(first_owner)} by '
                        f'{ow:.1f}px x {oh:.1f}px; separate colliding text'
                    )
                else:
                    message = (
                        f'{self._text_diagnostic_label(first_text)} in '
                        f'{_element_label(first_owner)} overlaps '
                        f'{self._text_diagnostic_label(second_text)} in '
                        f'{_element_label(second_owner)} by '
                        f'{ow:.1f}px x {oh:.1f}px; '
                        'separate colliding text across root modules'
                    )
                diagnostics.record(
                    result, 'error', message, rule='text_overlap', repair_kind='layout_decision',
                    element_id=first_text.get('id'),
                    group_id=first_owner.get('id') if _local_name(first_owner) == 'g' else None,
                    metrics={
                        'overlap_px': min(ow, oh),
                        'overlap_width_px': ow,
                        'overlap_height_px': oh,
                    },
                    fix_hint='Separate the two text runs using x/y or reflow their <tspan> lines.',
                )

        if not self.template_mode and included_text_ids is None and canvas is not None:
            self._check_line_geometry(root, result, collision_candidates, parent_by_id, canvas)
            self._check_vertical_alignment(root, result, parent_by_id, definitions, canvas, text_layouts)

    def _check_unmergeable_leading_text(self, root: ET.Element, result: Dict) -> None:
        """Warn when leading text cannot be normalized into one PPT text frame."""
        risky = []
        for text_el in root.iter(f'{{{SVG_NS}}}text'):
            if not (text_el.text or "").strip():
                continue
            children = list(text_el)
            if not any(self._is_line_tspan(child) for child in children):
                continue

            reason = self._leading_text_normalizer_reject_reason(text_el)
            if reason is not None:
                risky.append(reason)

        if risky:
            sample = '; '.join(risky[:3])
            suffix = '' if len(risky) <= 3 else f"; +{len(risky) - 3} more"
            result['warnings'].append(
                "Detected multi-line <text> with leading direct text that cannot "
                f"be normalized into one PPT text frame ({sample}{suffix})"
            )

    def _check_fragmented_paragraph_text(
        self,
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Warn on high-confidence prose lines split into sibling text frames."""
        helpers = (
            _parse_project_geometry_length,
            _resolve_project_font_sizes,
        )
        if any(helper is None for helper in helpers):
            return
        try:
            font_sizes = _resolve_project_font_sizes(root)
        except ValueError:
            return

        parent_by_id = {
            id(child): parent
            for parent in root.iter()
            for child in list(parent)
        }
        unchanged_groups = self._unchanged_txbody_group_ids(root)
        style_properties = (
            'fill',
            'fill-opacity',
            'font-family',
            'font-style',
            'font-weight',
            'letter-spacing',
            'opacity',
            'stroke',
            'stroke-opacity',
            'stroke-width',
            'text-decoration',
        )

        def line_record(element: ET.Element) -> Dict | None:
            if (
                _local_name(element) != 'text'
                or list(element)
                or element.get('x') is None
                or element.get('y') is None
                or any(element.get(name) is not None for name in ('dx', 'dy'))
                or element.get('transform') is not None
                or self._is_hidden_element(element, parent_by_id)
                or self._has_ancestor_id(
                    element,
                    parent_by_id,
                    unchanged_groups,
                )
            ):
                return None
            text = (element.text or '').strip()
            compact_text = re.sub(r'\s+', '', text)
            if (
                not compact_text
                or ('{{' in text and '}}' in text)
                or _PARAGRAPH_LIST_MARKER_RE.match(text)
            ):
                return None
            anchor = (
                _effective_presentation_value(
                    element,
                    'text-anchor',
                    parent_by_id,
                )
                or 'start'
            ).strip().lower()
            if anchor != 'start':
                return None
            try:
                x = _parse_project_geometry_length(element.get('x'), 'x')
                y = _parse_project_geometry_length(element.get('y'), 'y')
                font_size = float(font_sizes[id(element)])
            except (KeyError, TypeError, ValueError):
                return None
            if font_size <= 0:
                return None
            style = tuple(
                (
                    _effective_presentation_value(
                        element,
                        name,
                        parent_by_id,
                    )
                    or ''
                ).strip().lower()
                for name in style_properties
            )
            return {
                'chars': len(compact_text),
                'font_size': font_size,
                'style': style,
                'text': text,
                'x': x,
                'y': y,
            }

        suspects: List[str] = []
        for group in map(_effective_top_level, root):
            if (
                _local_name(group) != 'g'
                or self._is_hidden_element(group, parent_by_id)
                or self._carrier_native_replacement_kind(group) == 'table'
                or group.get(SEMANTIC_OBJECT_ATTRIBUTE) == SEMANTIC_TABLE_KIND
            ):
                continue
            current_run: List[Dict] = []

            def flush_run() -> None:
                if len(current_run) < 2:
                    return
                total_chars = sum(line['chars'] for line in current_run)
                longest_line = max(line['chars'] for line in current_run)
                if (
                    total_chars < _PARAGRAPH_LINE_MIN_TOTAL_CHARS
                    or longest_line < _PARAGRAPH_LINE_MIN_LONGEST_CHARS
                ):
                    return
                first = current_run[0]
                last = current_run[-1]
                suspects.append(
                    f'{_element_label(group)} x={first["x"]:.1f}, '
                    f'y={first["y"]:.1f}..{last["y"]:.1f}, '
                    f'{len(current_run)} lines'
                )

            for child in list(group):
                line = line_record(child)
                if line is None:
                    flush_run()
                    current_run = []
                    continue
                if current_run:
                    previous = current_run[-1]
                    line_gap = line['y'] - previous['y']
                    same_frame = (
                        abs(line['x'] - previous['x'])
                        <= _PARAGRAPH_LINE_X_TOLERANCE
                        and line['style'] == previous['style']
                        and math.isclose(
                            line['font_size'],
                            previous['font_size'],
                            rel_tol=0.0,
                            abs_tol=1e-6,
                        )
                        and line_gap
                        >= line['font_size'] * _PARAGRAPH_LINE_GAP_MIN_RATIO
                        and line_gap
                        <= line['font_size'] * _PARAGRAPH_LINE_GAP_MAX_RATIO
                        and not _PARAGRAPH_LINE_TERMINATOR_RE.search(
                            previous['text']
                        )
                    )
                    if not same_frame:
                        flush_run()
                        current_run = []
                current_run.append(line)
            flush_run()

        if not suspects:
            return
        sample = '; '.join(suspects[:3])
        suffix = '' if len(suspects) <= 3 else f'; +{len(suspects) - 3} more'
        result['warnings'].append(
            f'Detected {len(suspects)} paragraph-like line run(s) split '
            f'across sibling <text> elements ({sample}{suffix}). If each run '
            'is one prose paragraph, combine it into one <text>: keep its '
            'first line as direct text and use direct <tspan> children with '
            'the parent x and positive relative dy values for later lines. '
            'An all-<tspan> form may start with dy="0". Keep semantically '
            'independent text frames separate.'
        )

    @staticmethod
    def _is_tspan(elem: ET.Element) -> bool:
        return elem.tag == f'{{{SVG_NS}}}tspan'

    @classmethod
    def _is_line_tspan(cls, elem: ET.Element) -> bool:
        if not cls._is_tspan(elem):
            return False
        if elem.get('x') is not None or elem.get('y') is not None:
            return True
        dy = elem.get('dy')
        if dy is None:
            return False
        try:
            return float(re.match(r'^[\s,]*([+-]?(?:\d+\.?\d*|\d*\.\d+))', dy).group(1)) != 0
        except (AttributeError, ValueError):
            return True

    @classmethod
    def _leading_text_normalizer_reject_reason(cls, text_el: ET.Element) -> str | None:
        if text_el.get('x') is None:
            return '<text> has no x anchor'

        children = list(text_el)
        if any(not cls._is_tspan(child) for child in children):
            return '<text> has non-tspan child'

        # Mirror svg_finalize.flatten_tspan: tail text after an inline run
        # stays on its line, but a line made of one positioned <tspan> has
        # nowhere to keep a tail.
        groups: list[list[ET.Element]] = [[]]
        for child in children:
            if cls._is_line_tspan(child):
                groups.append([child])
            else:
                groups[-1].append(child)
        for group in groups[1:]:
            if len(group) == 1 and (group[0].tail or "").strip():
                return (
                    'text follows a positioned line <tspan> directly; '
                    'nest it inside that <tspan>'
                )

        return None

    def _check_image_references(self, root: ET.Element, svg_path: Path, result: Dict):
        """Check image file existence, clipped-meet stretch fidelity, and rendered resolution."""
        import base64
        import io
        from urllib.parse import unquote_to_bytes

        svg_dir = svg_path.parent
        working_root, parent_by_id, images = self._visible_image_elements(root)

        def _parse_len(raw: str | None, field: str, default: float | None = None) -> float | None:
            if raw is None or not raw.strip():
                return default
            if _parse_project_geometry_length is not None:
                try:
                    return float(_parse_project_geometry_length(raw, field))
                except ValueError:
                    return None
            try:
                return float(raw)
            except (ValueError, TypeError):
                return None

        def _read_image_size(
            image_elem: ET.Element,
            href_val: str,
        ) -> tuple[float, float, int | None] | None:
            if _load_project_image_source is not None and _dml_read_image_size is not None:
                try:
                    source = _load_project_image_source(image_elem, svg_dir)
                except ValueError:
                    source = None
                if source is not None:
                    dim_w, dim_h = _dml_read_image_size(source.img_data)
                    if dim_w is not None and dim_h is not None and dim_w > 0 and dim_h > 0:
                        raster_bytes = (
                            len(source.img_data)
                            if source.is_raster and not href_val.startswith('data:') else None
                        )
                        return float(dim_w), float(dim_h), raster_bytes
            from PIL import Image as PILImage, ImageOps

            if href_val.startswith('data:'):
                header, sep, payload = href_val.partition(',')
                if not sep:
                    return None
                is_b64 = any(
                    part.strip().lower() == 'base64'
                    for part in header.split(';')[1:]
                )
                raw_bytes = base64.b64decode(payload) if is_b64 else unquote_to_bytes(payload)
                with PILImage.open(io.BytesIO(raw_bytes)) as img:
                    actual_w, actual_h = ImageOps.exif_transpose(img).size
                return float(actual_w), float(actual_h), None
            if _resolve_external_image_reference is None:
                return None
            resolved = _resolve_external_image_reference(svg_dir, href_val)
            if resolved is None:
                return None
            with PILImage.open(resolved) as img:
                actual_w, actual_h = ImageOps.exif_transpose(img).size
            return float(actual_w), float(actual_h), resolved.stat().st_size

        warned_missing_resolver = False
        for image in images:
            href = image.get('href') or image.get(f'{{{XLINK_NS}}}href')
            if not href:
                continue
            is_data_uri = href.startswith('data:')
            if not is_data_uri and self.template_mode and '{{' in href and '}}' in href:
                continue
            if not is_data_uri and _resolve_external_image_reference is None:
                if not warned_missing_resolver:
                    result['warnings'].append(
                        "Detected image references, but shared image resolver could not be imported; "
                        "export will still validate them."
                    )
                    warned_missing_resolver = True
                continue

            # Check resolution vs display size
            display_owner = image
            parent = parent_by_id.get(id(image))
            if (
                parent is not None
                and parent is not working_root
                and parent.tag == f'{{{SVG_NS}}}svg'
            ):
                # Imported crops use a unit-frame inner image. Quality advice
                # must compare the source against the visible outer frame.
                display_owner = parent
            display_w_str = display_owner.get('width')
            display_h_str = display_owner.get('height')
            if not display_w_str or not display_h_str:
                continue

            display_x = _parse_len(display_owner.get('x'), 'x', default=0.0)
            display_y = _parse_len(display_owner.get('y'), 'y', default=0.0)
            local_display_w = _parse_len(display_w_str, 'width')
            local_display_h = _parse_len(display_h_str, 'height')
            if (
                display_x is None
                or display_y is None
                or local_display_w is None
                or local_display_h is None
                or local_display_w <= 0
                or local_display_h <= 0
            ):
                continue
            display_w = local_display_w
            display_h = local_display_h
            transformed_size = self._transformed_rect_edge_lengths(
                display_owner,
                (display_x, display_y, local_display_w, local_display_h),
                parent_by_id,
            )
            if transformed_size is not None:
                display_w, display_h = transformed_size
            axis_scale_x = display_w / local_display_w
            axis_scale_y = display_h / local_display_h

            try:
                dims = _read_image_size(image, href)
                if dims is None:
                    continue
                actual_w, actual_h, raster_bytes = dims
                actual_w_label = int(round(actual_w))
                actual_h_label = int(round(actual_h))

                visible_w = float(actual_w)
                visible_h = float(actual_h)
                fit_owner = image
                if display_owner is not image:
                    fit_owner = display_owner
                    viewbox = (display_owner.get('viewBox') or '').split()
                    if len(viewbox) == 4:
                        try:
                            viewbox_w = float(viewbox[2])
                            viewbox_h = float(viewbox[3])
                        except ValueError:
                            pass
                        else:
                            if 0 < viewbox_w <= 1 and 0 < viewbox_h <= 1:
                                visible_w *= viewbox_w
                                visible_h *= viewbox_h

                raw_aspect = fit_owner.get('preserveAspectRatio')
                try:
                    align, mode = (
                        _parse_project_image_aspect_ratio(raw_aspect)
                        if _parse_project_image_aspect_ratio is not None
                        else ('xMidYMid', 'meet')
                    )
                except ValueError:
                    continue

                local_scale_x = local_display_w / visible_w
                local_scale_y = local_display_h / visible_h
                if align == 'none':
                    render_scale = max(
                        local_scale_x * axis_scale_x,
                        local_scale_y * axis_scale_y,
                    )
                    fit_label = 'none'
                elif mode == 'slice':
                    render_scale = (
                        max(local_scale_x, local_scale_y)
                        * max(axis_scale_x, axis_scale_y)
                    )
                    fit_label = 'slice'
                else:
                    render_scale = (
                        min(local_scale_x, local_scale_y)
                        * max(axis_scale_x, axis_scale_y)
                    )
                    fit_label = 'meet'

                raw_clip = (image.get('clip-path') or '').strip()
                if not raw_clip:
                    style_str = image.get('style') or ''
                    for decl in style_str.split(';'):
                        if ':' not in decl:
                            continue
                        prop, val = decl.split(':', 1)
                        if prop.strip().lower() == 'clip-path':
                            raw_clip = val.strip()
                            break
                if (
                    display_owner is image
                    and fit_label == 'meet'
                    and raw_clip
                    and raw_clip.lower() != 'none'
                    and visible_h > 0
                    and local_display_h > 0
                ):
                    is_plain_rect_clip = False
                    clip_match = re.fullmatch(
                        r"""url\(\s*['"]?#([^)'"]+)['"]?\s*\)""",
                        raw_clip,
                    )
                    if clip_match is not None and _project_definition_index is not None:
                        defs_map, _dups = _project_definition_index(working_root)
                        clip_def = defs_map.get(clip_match.group(1))
                        if clip_def is not None and _clip_path_is_noop_plain_rect is not None:
                            is_plain_rect_clip = _clip_path_is_noop_plain_rect(
                                clip_def,
                                display_x,
                                display_y,
                                local_display_w,
                                local_display_h,
                                parent_by_id,
                            )
                    if not is_plain_rect_clip and _clipped_meet_error is not None:
                        mismatch = _clipped_meet_error(
                            image, visible_w, visible_h, local_display_w, local_display_h,
                        )
                        if mismatch:
                            result['errors'].append(mismatch)

                if raster_bytes is None:
                    continue
                image_metrics = {
                    'source_width': actual_w, 'source_height': actual_h,
                    'frame_width': display_w, 'frame_height': display_h, 'render_scale': render_scale,
                }
                if (self.canonical_authoring and not self.template_mode
                        and align == 'none' and min(display_w, display_h) > 0):
                    # An explicit crop selects a fraction of the raster. Compare
                    # that region with the painted frame, never the full original.
                    drift = self._stretch_deviation((display_w, display_h, 1, 1), (visible_w, visible_h))
                    if drift is not None and drift > .02 + 1e-9:
                        diagnostics.record(
                            result, 'warning',
                            f"Image {href} changes the selected aspect by {drift:.1%} "
                            f"({visible_w:.1f}x{visible_h:.1f} into {display_w:.1f}x{display_h:.1f}). "
                            "Use cover, contain or a crop matching the frame.",
                            rule='image_stretch', repair_kind='layout_decision',
                            element_id=display_owner.get('id') or image.get('id'),
                            metrics=dict(image_metrics, visible_width=visible_w, visible_height=visible_h,
                                         aspect_deviation=drift),
                            fix_hint='Fit the selected region with photo_view or keep a subject visible with keep.',
                        )
                if render_scale > IMAGE_UPSCALE_WARN_RATIO:
                    diagnostics.record(
                        result, 'warning',
                        f"Image {href} is {actual_w_label}x{actual_h_label} and renders at "
                        f"{render_scale:.2f}x scale in a "
                        f"{int(display_w)}x{int(display_h)} {fit_label} frame "
                        f"— about {render_scale * 1.5:.1f}x on a 1080p projector, "
                        "visibly soft; use a larger source or a smaller frame",
                        rule='image_upscale', repair_kind='layout_decision',
                        element_id=image.get('id'), metrics=image_metrics,
                        fix_hint='Reduce the display frame or request a higher-resolution source.',
                    )
                elif (
                    render_scale < 1.0 / IMAGE_DOWNSIZE_WARN_RATIO
                    and raster_bytes >= IMAGE_DOWNSIZE_WARN_MIN_BYTES
                ):
                    source_mib = raster_bytes / (1024 * 1024)
                    diagnostics.record(
                        result, 'warning',
                        f"Image {href} is {actual_w_label}x{actual_h_label} and renders at "
                        f"{render_scale:.2f}x scale in a "
                        f"{int(display_w)}x{int(display_h)} {fit_label} frame; "
                        f"the source is {source_mib:.1f} MiB — file-size "
                        "advisory only, not an aspect-ratio warning; consider "
                        "a smaller source asset, or export with "
                        "svg_to_pptx.py --image-sizing display to downsize "
                        "at export time",
                        rule='image_downsize', element_id=image.get('id'), metrics=image_metrics,
                        fix_hint='If file size matters, add --image-sizing display to svg_to_pptx.py.',
                    )
            except ImportError:
                pass  # PIL not available, skip resolution check
            except Exception:
                pass  # Image unreadable, skip resolution check

    def _check_icon_placeholders(self, root: ET.Element, svg_path: Path, result: Dict) -> None:
        """Check that <use data-icon="..."> placeholders resolve."""
        placeholders = icon_placeholders(root)
        if not placeholders:
            return

        if _resolve_icon_path is None:
            result['warnings'].append(
                "Detected data-icon placeholders, but icon resolver could not be imported; "
                "post-processing/export will still validate them."
            )
            return
        if _icon_dir_for_svg is None:
            result['warnings'].append(
                "Detected data-icon placeholders, but the project icon helper could not be imported; "
                "post-processing/export will still validate them."
            )
            return

        icons_dir = _icon_dir_for_svg(svg_path)
        lock = None if self.template_mode else self._get_spec_lock(svg_path)
        locked_outline_sw: float | None = None
        locked_outline_sw_label: str | None = None
        if lock is not None:
            icons_lock = lock.get('icons', {})
            if (icons_lock.get('library') or '').strip() == 'tabler-outline':
                raw_locked_sw = (icons_lock.get('stroke_width') or '').strip()
                if raw_locked_sw:
                    try:
                        locked_outline_sw = float(raw_locked_sw)
                        locked_outline_sw_label = raw_locked_sw
                    except ValueError:
                        locked_outline_sw = None

        seen = set()
        missing_sw_count = 0
        mismatched_sw_labels: list[str] = []
        for elem in placeholders:
            icon_name = (elem.get('data-icon') or '').strip()
            if not icon_name:
                result['errors'].append("Icon placeholder has empty data-icon value")
                continue

            if (
                locked_outline_sw is not None
                and icon_name.startswith('tabler-outline/')
            ):
                inline_style = (
                    _parse_inline_style(elem.get('style'))
                    if _parse_inline_style is not None
                    else {}
                )
                raw_instance_sw = (
                    inline_style.get('stroke-width')
                    or elem.get('stroke-width')
                    or ''
                ).strip()
                if not raw_instance_sw:
                    missing_sw_count += 1
                else:
                    try:
                        instance_sw = float(raw_instance_sw.rstrip('px'))
                    except ValueError:
                        instance_sw = None
                    if (
                        instance_sw is not None
                        and abs(instance_sw - locked_outline_sw) > 1e-6
                    ):
                        mismatched_sw_labels.append(
                            f"{icon_name}={raw_instance_sw}"
                        )

            try:
                _parse_icon_use(elem)
            except ValueError as exc:
                result['errors'].append(f'Icon {icon_name}: {exc}')
                continue

            # One local drawing can be used both as original artwork and as
            # a recolored glyph. Validate the geometry in each requested mode.
            key = (icon_name, preserves_icon_color(elem))
            if key in seen:
                continue
            seen.add(key)

            try:
                icon_path, _ = _resolve_icon_path(icon_name, icons_dir)
            except ValueError as exc:
                result['errors'].append(str(exc))
                continue
            if not icon_path.is_file():
                suggestion = (
                    _suggest_icon_name(icon_name, icons_dir)
                    if _suggest_icon_name is not None else None
                )
                hint = (
                    f"; identifiers are case-sensitive; use '{suggestion}'"
                    if suggestion else ""
                )
                result['errors'].append(
                    f"Project-local icon not found: {icon_name} "
                    f"(expected under {icons_dir}){hint}"
                )
                continue
            try:
                icon_root = ET.parse(icon_path).getroot()
                reject_icon_presets(icon_root, source=str(icon_path))
                hydrated = hydrate_native_payload_refs(icon_root, icon_path)
            except (OSError, ET.ParseError) as exc:
                result['errors'].append(f'Icon {icon_name}: cannot read SVG: {exc}')
                continue
            except NativePayloadError as exc:
                result['errors'].append(
                    f"Icon {icon_name} has invalid native payload metadata: {exc}"
                )
                continue
            except ValueError as exc:
                result['errors'].append(str(exc))
                continue
            if _project_mask_errors is not None:
                result['errors'].extend(
                    f'Icon {icon_name}: {error}'
                    for error in _project_mask_errors(icon_root)
                )
            # Instance declarations were checked on the page. Check each
            # asset's actual expanded strokes once, including root defaults.
            if _expand_use_data_icons is not None:
                expanded = ET.Element('svg')
                ET.SubElement(expanded, 'use', elem.attrib)
                try:
                    _expand_use_data_icons(expanded, icons_dir)
                except (OSError, ValueError) as exc:
                    result['errors'].append(f'Icon {icon_name}: {exc}')
                else:
                    icon_result = {'errors': [], 'warnings': []}
                    svg_contracts.check_stroke_style_values(expanded, icon_result)
                    for key, messages in icon_result.items():
                        result[key].extend(f'Icon {icon_name}: {message}' for message in messages)
            if hydrated:
                result['info']['native_icon_payload_refs'] = (
                    result['info'].get('native_icon_payload_refs', 0) + hydrated
                )

        if missing_sw_count > 0 and locked_outline_sw_label is not None:
            result['warnings'].append(
                f"{missing_sw_count} tabler-outline icon instance(s) omit explicit "
                f"stroke-width (spec_lock icons.stroke_width={locked_outline_sw_label}; "
                "omitted values default to 2 at expansion)"
            )
        if mismatched_sw_labels and locked_outline_sw_label is not None:
            shown = ', '.join(mismatched_sw_labels[:4])
            more = len(mismatched_sw_labels) - 4
            suffix = f" (+{more} more)" if more > 0 else ""
            result['warnings'].append(
                f"tabler-outline icon stroke-width differs from spec_lock "
                f"icons.stroke_width={locked_outline_sw_label}: {shown}{suffix}"
            )

    def _check_unsupported_visual_elements(
        self,
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Reject authored visual elements with no native converter dispatch."""
        if _collect_unsupported_visuals is None:
            result['errors'].append(
                "Unable to import native visual-element preflight; "
                "cannot verify SVG element support"
            )
            return
        if _expand_local_use_references is None or _UseExpansionError is None:
            result['errors'].append(
                "Unable to import local <use> expansion; "
                "cannot verify SVG element support"
            )
            return

        expanded_root = copy.deepcopy(root)
        try:
            _expand_local_use_references(expanded_root)
        except _UseExpansionError:
            # _check_forbidden_elements already reports the actionable
            # local-reference validation error.
            return

        unsupported = _collect_unsupported_visuals(
            expanded_root,
            allow_data_icon_use=True,
        )
        if not unsupported:
            return

        preview = '; '.join(unsupported[:8])
        suffix = '' if len(unsupported) <= 8 else f'; +{len(unsupported) - 8} more'
        result['errors'].append(
            f"Unsupported visual SVG element(s) for native PPTX export: "
            f"{preview}{suffix}"
        )

    @staticmethod
    def _check_authoring_stubs(root: ET.Element, result: Dict) -> None:
        """Report unexpanded objects before validating native geometry or injecting icons."""
        for stubs, attr, rule, fix in (
            (component_stubs, COMPONENT_ATTR, 'unexpanded_component', COMPONENT_FIX),
            (mermaid_stubs, MERMAID_ATTR, 'unexpanded_mermaid', MERMAID_FIX),
            (diagram_stubs, DIAGRAM_ATTR, 'unexpanded_diagram', DIAGRAM_FIX),
            (boolean_stubs, BOOLEAN_ATTR, 'unexpanded_boolean', BOOLEAN_FIX),
        ):
            for elem in stubs(root):
                diagnostics.record(
                    result, 'error', f"Unexpanded {attr} on {_element_label(elem)}.",
                    rule=rule, fix_hint=fix, element_id=elem.get('id'),
                    group_id=elem.get('id') if _local_name(elem) == 'g' else None,
                )
        try:
            reject_preset_shorthands(root, source=result.get('file', ''))
        except ValueError as exc:
            result['errors'].append(str(exc))

    def _check_preset_geometry_metadata(
        self,
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Validate round-trip preset metadata with the exporter's parser."""
        self._check_authoring_stubs(root, result)
        if _resolve_connector_targets is not None:
            try:
                _resolve_connector_targets(root)
            except ValueError as exc:
                result['errors'].append(str(exc))
        marked = [
            elem
            for elem in root.iter()
            if is_svg_element(elem, root=root) and not is_preset_shorthand(elem, root=root) and (
                elem.get('data-pptx-prst') is not None
                or elem.get('data-pptx-frame') is not None
                or elem.get('data-pptx-geometry-status') is not None
                or elem.get('data-pptx-geometry-reason') is not None
                or elem.get('data-pptx-geometry-kind') is not None
                or elem.get('data-pptx-custgeom') is not None
                or elem.get('data-pptx-preview-sha256') is not None
                or elem.get('data-pptx-shape-id') is not None
                or elem.get('data-pptx-shape-scope') is not None
                or elem.get('data-pptx-shape-style') is not None
                or elem.get(_AUTHORING_ATTR) is not None
                or any(attr.startswith('data-pptx-av-') for attr in elem.attrib)
            )
        ]
        if not marked:
            return
        if _validate_preset_geometry_metadata is None:
            result['errors'].append(
                'Unable to import PPTX preset metadata validator; '
                'cannot verify native shape restoration'
            )
            return

        issues = set()
        geometry_context = _ConvertContext(defs={
            elem.get('id'): elem for elem in root.iter() if elem.get('id')
        })
        for elem in marked:
            tag = _local_name(elem)
            elem_id = elem.get('id')
            label = f'<{tag} id="{elem_id}">' if elem_id else f'<{tag}>'
            for error in _validate_preset_geometry_metadata(elem, geometry_context):
                issues.add(f'{label} has invalid PPTX shape metadata: {error}')
        if _validate_authored_preset_tree is None:
            if any(elem.get(_AUTHORING_ATTR) is not None for elem in marked):
                issues.add(
                    'Unable to import authored PPTX preset validator'
                )
        else:
            for error in _validate_authored_preset_tree(root):
                issues.add(f'Invalid authored PPTX preset: {error}')
        if _resolve_preset_preview_hash is None:
            issues.add('Unable to import PPTX preset preview fingerprint validator')
        else:
            for elem in marked:
                if (
                    _local_name(elem) != 'g'
                    or elem.get('data-pptx-object') not in {'shape', 'connector'}
                    or elem.get('data-pptx-prst') is None
                ):
                    continue
                try:
                    expected = _resolve_preset_preview_hash(elem)
                except ValueError as exc:
                    elem_id = elem.get('id') or '(no id)'
                    issues.add(
                        f'<g id="{elem_id}"> has an invalid PPTX preset '
                        f'preview contract: {exc}'
                    )
                    continue
                if expected is None:
                    continue
                if not preset_preview_matches_carrier(elem):
                    elem_id = elem.get('id') or '(no id)'
                    issues.add(
                        f'<g id="{elem_id}"> has a stale PPTX preset preview; '
                        'update the native carrier or restore the generated detail paths'
                    )
        result['errors'].extend(sorted(issues))
        if (
            _authored_preset_encoding is not None
            and _validate_authored_preset_group is not None
        ):
            expanded = [
                elem.get('id') or '(no id)'
                for elem in marked
                if _authored_preset_encoding(elem) == 'expanded'
                and not _validate_authored_preset_group(elem)
            ]
            if expanded:
                examples = ', '.join(expanded[:3])
                suffix = '' if len(expanded) <= 3 else f', +{len(expanded) - 3} more'
                result['warnings'].append(
                    'Compatible expanded authored-preset fragment(s) detected '
                    f'({len(expanded)}: {examples}{suffix}). New project-authored '
                    'pages and templates use the compact helper form; the '
                    'expanded carrier/preview form remains readable for compatibility. '
                    'No change is required while it remains ordinary Slide-local input.'
                )
        inherited_paint = _compact_preset_ancestor_paint(root)
        if inherited_paint:
            examples = ', '.join(
                f'{element_id} ({"/".join(properties)})'
                for element_id, properties in inherited_paint[:3]
            )
            suffix = (
                ''
                if len(inherited_paint) <= 3
                else f', +{len(inherited_paint) - 3} more'
            )
            result['warnings'].append(
                'Compact authored preset(s) use compatible ancestor paint or '
                f'opacity ({examples}{suffix}). Canonical page/template authoring '
                'keeps preset paint local and reruns the helper with channel alpha; '
                'export remains supported.'
            )

    def _check_preset_geometry_transforms(
        self,
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Reject preset transforms that DrawingML cannot represent exactly."""
        helpers = (
            _IDENTITY_MATRIX,
            _matrix_multiply,
            _parse_transform_matrix,
            _rect_to_dml_xfrm,
            _validate_dml_shape_matrix,
        )
        if any(helper is None for helper in helpers):
            return

        relevant: set[ET.Element] = set()

        def mark_relevant(element: ET.Element) -> bool:
            found = is_svg_element(element, root=root) and element.get('data-pptx-prst') is not None
            for child in element:
                found = mark_relevant(child) or found
            if found:
                relevant.add(element)
            return found

        mark_relevant(root)
        issues = set()

        def visit(element: ET.Element, parent_matrix) -> None:
            if element not in relevant:
                return
            matrix = parent_matrix
            transform = element.get('transform')
            if transform:
                try:
                    local_matrix = _parse_transform_matrix(transform)
                    matrix = _matrix_multiply(parent_matrix, local_matrix)
                except ValueError as exc:
                    issues.add(
                        f'<{_local_name(element)}> has invalid preset '
                        f'transform: {exc}'
                    )
                    return
            if element.get('data-pptx-prst') is not None:
                try:
                    raw_frame = element.get('data-pptx-frame')
                    if raw_frame:
                        frame = tuple(
                            float(part)
                            for part in re.split(r'[\s,]+', raw_frame.strip())
                        )
                        if len(frame) != 4:
                            raise ValueError(
                                'data-pptx-frame must contain four numbers'
                            )
                        preset = element.get('data-pptx-prst') or ''
                        _rect_to_dml_xfrm(
                            frame[0],
                            frame[1],
                            frame[2],
                            frame[3],
                            matrix,
                            preserve_degenerate_axes=(
                                element.get('data-pptx-object') == 'connector'
                                or preset in _CONNECTOR_PRESET_TYPES
                            ),
                        )
                    else:
                        _validate_dml_shape_matrix(matrix)
                    preset = element.get('data-pptx-prst') or ''
                    if (
                        element.get('data-pptx-part') != 'geometry'
                        and _is_nonuniform_scale_matrix is not None
                        and _preset_is_aspect_sensitive is not None
                        and _preset_is_aspect_sensitive(preset)
                        and _is_nonuniform_scale_matrix(matrix)
                    ):
                        raise ValueError(
                            f'non-uniform scale distorts aspect-sensitive '
                            f'preset {preset!r}; pass the target --frame to '
                            'preset_shape_svg.py instead of stretching with scale()'
                        )
                except ValueError as exc:
                    elem_id = element.get('id') or '(no id)'
                    issues.add(
                        f'<{_local_name(element)} id="{elem_id}"> has '
                        f'unsupported preset transform: {exc}'
                    )
            for child in element:
                visit(child, matrix)

        visit(root, _IDENTITY_MATRIX)
        result['errors'].extend(sorted(issues))

    @staticmethod
    def _is_full_canvas_root_rect(
        root: ET.Element,
        element: ET.Element,
    ) -> bool:
        """Return whether one direct rect is the ordinary full-page backdrop."""
        if (
            _local_name(element) != 'rect'
            or _parse_project_geometry_length is None
            or any(
                element.get(attribute)
                for attribute in ('transform', 'filter', 'clip-path')
            )
        ):
            return False
        viewbox = _parse_viewbox_values(root.get('viewBox') or '')
        if viewbox is None:
            return False

        parent_by_id = {id(element): root}

        def inherited(name: str, default: str) -> str:
            return _effective_presentation_value(
                element,
                name,
                parent_by_id,
            ) or default

        try:
            values = {
                name: _parse_project_geometry_length(
                    element.get(name) or '0',
                    name,
                )
                for name in ('x', 'y', 'width', 'height', 'rx', 'ry')
            }
            stroke_width = _parse_project_geometry_length(
                inherited('stroke-width', '1'),
                'stroke-width',
            )
            stroke_opacity = (
                _parse_project_opacity(inherited('stroke-opacity', '1'))
                if _parse_project_opacity is not None else 1.0
            )
        except ValueError:
            return False
        fill = inherited('fill', '#000000').strip().lower()
        stroke = inherited('stroke', 'none').strip().lower()
        if (
            fill == 'none'
            or (
                stroke != 'none'
                and stroke_width > 0
                and stroke_opacity > 0
            )
        ):
            return False

        view_x, view_y, view_width, view_height = viewbox
        tolerance = 0.5
        return (
            values['rx'] == 0
            and values['ry'] == 0
            and abs(values['x'] - view_x) <= tolerance
            and abs(values['y'] - view_y) <= tolerance
            and abs(values['width'] - view_width) <= tolerance
            and abs(values['height'] - view_height) <= tolerance
        )

    def _check_animation_group_ids(
        self,
        root: ET.Element,
        svg_path: Path,
        result: Dict,
    ):
        """Validate top-level animation anchors without policing inner groups."""
        non_visual = {'defs', 'title', 'desc', 'metadata', 'style'}
        group_indexes: Dict[str, List[int]] = defaultdict(list)
        ungrouped: List[str] = []
        ungrouped_signatures: List[Tuple[object, ...]] = []
        visual_index = 0

        for child in map(_effective_top_level, root):
            tag = _local_name(child)
            if tag in non_visual:
                continue
            visual_index += 1
            is_first_visual = visual_index == 1

            if tag == 'g':
                group_id = _usable_animation_group_id(child.get('id'))
                if group_id is None:
                    result['warnings'].append(
                        f"Top-level visible <g> #{visual_index} has no id; "
                        "object-level animation config cannot reference it"
                    )
                    continue
                group_indexes[group_id].append(visual_index)
                continue

            if svg_path.parent.name != 'svg_output':
                continue
            if child.get('data-pptx-layer') is not None:
                continue
            if (
                _is_static_page_frame is not None
                and _is_static_page_frame(
                    child.get('data-pptx-role'),
                    child.get('data-pptx-placeholder'),
                )
            ):
                continue
            if is_first_visual and self._is_full_canvas_root_rect(root, child):
                continue
            child_id = (child.get('id') or '').strip()
            ungrouped.append(
                f'<{tag} id="{child_id}">'
                if child_id else f'<{tag}> #{visual_index}'
            )
            ungrouped_signatures.append(
                self._prototype_element_signature(child)
            )

        for group_id, indexes in sorted(group_indexes.items()):
            if len(indexes) > 1:
                positions = ', '.join(str(item) for item in indexes)
                result['errors'].append(
                    f'Duplicate top-level group id {group_id!r} at visible '
                    f'positions {positions}; animation target ids must be unique'
                )

        if ungrouped:
            samples = ', '.join(ungrouped[:3])
            if len(ungrouped) > 3:
                samples += ', ...'
            message = (
                f'{len(ungrouped)} ungrouped top-level Slide-local element(s) '
                f'in svg_output ({samples}); group only logical content units '
                'in a top-level <g id="...">. Keep genuine static page framing '
                'as a root primitive and declare a supported data-pptx-role such '
                'as "background" or "decoration"'
            )
            prototype_root = self._active_prototype_root()
            prototype_ungrouped = (
                self._ungrouped_slide_local_facts(prototype_root)
                if prototype_root is not None
                else ([], [])
            )
            if (
                prototype_root is not None
                and ungrouped == prototype_ungrouped[0]
                and ungrouped_signatures == prototype_ungrouped[1]
            ):
                self._append_inherited_info(
                    result,
                    'animation_anchor',
                    message,
                )
            else:
                result['warnings'].append(message)

    @staticmethod
    def _prototype_element_signature(
        element: ET.Element,
    ) -> Tuple[object, ...]:
        """Compare warning-owned topology/style while ignoring visible text."""
        return (
            _local_name(element),
            tuple(sorted(element.attrib.items())),
            tuple(
                SVGQualityChecker._prototype_element_signature(child)
                for child in element
            ),
        )

    def _ungrouped_slide_local_facts(
        self,
        root: ET.Element,
    ) -> Tuple[List[str], List[Tuple[object, ...]]]:
        """Describe and fingerprint top-level non-group Slide-local atoms."""
        non_visual = {'defs', 'title', 'desc', 'metadata', 'style'}
        descriptors: List[str] = []
        signatures: List[Tuple[object, ...]] = []
        visual_index = 0
        for child in map(_effective_top_level, root):
            tag = _local_name(child)
            if tag in non_visual:
                continue
            visual_index += 1
            if tag == 'g' or child.get('data-pptx-layer') is not None:
                continue
            if (
                _is_static_page_frame is not None
                and _is_static_page_frame(
                    child.get('data-pptx-role'),
                    child.get('data-pptx-placeholder'),
                )
            ):
                continue
            if visual_index == 1 and self._is_full_canvas_root_rect(root, child):
                continue
            child_id = (child.get('id') or '').strip()
            descriptors.append(
                f'<{tag} id="{child_id}">'
                if child_id else f'<{tag}> #{visual_index}'
            )
            signatures.append(self._prototype_element_signature(child))
        return descriptors, signatures

    _OOXML_PATTERN_PRESETS = OOXML_PATTERN_PRESETS

    def _check_pattern_fills(self, root: ET.Element, result: Dict):
        """Audit <pattern> defs that drive PPTX <a:pattFill> output.

        svg_to_pptx maps <pattern fill> to native <a:pattFill prst="...">. The
        preset name comes from `data-pptx-pattern` (e.g. `lgGrid` / `smGrid` /
        `dkUpDiag`). Patterns marked with `data-pptx-text-image-fill` instead
        map to run-level <a:blipFill> and are validated by converter preflight.
        Two preset-pattern failure modes are worth catching pre-export:

        1. Missing annotation → the converter compatibility fallback chooses
           `ltUpDiag` (diagonal stripes), which is not an authoring contract.
        2. Invalid preset name → PPTX schema rejects the file; PowerPoint
           opens it with "needs to be repaired". OOXML
           `ST_PresetPatternVal` is a closed enum — only the names in
           `_OOXML_PATTERN_PRESETS` are legal. Inventing `ltGrid` (no such
           value) is the canonical mistake; the only grids are `smGrid` /
           `lgGrid` / `dotGrid`.
        """
        definitions, _duplicates = _direct_defs_index(root)
        referenced_patterns: set[str] = set()
        for elem in root.iter():
            style_values = (
                _parse_inline_style(elem.get('style'))
                if _parse_inline_style is not None else {}
            )
            fill = style_values.get('fill') or elem.get('fill')
            match = re.fullmatch(r'url\(#([^)]+)\)', (fill or '').strip())
            if match is None:
                continue
            definition = definitions.get(match.group(1))
            if definition is not None and _local_name(definition) == 'pattern':
                referenced_patterns.add(match.group(1))

        for pattern in (
            elem for elem in root.iter()
            if _local_name(elem) == 'pattern'
        ):
            pat_id = pattern.get('id', '<unnamed>')
            prst = pattern.get('data-pptx-pattern')
            if pattern.get(_TEXT_IMAGE_FILL_ATTR) is not None:
                continue
            if pat_id in referenced_patterns and not prst:
                result['warnings'].append(
                    f"Fidelity warning: <pattern id=\"{pat_id}\"> has no "
                    "data-pptx-pattern attribute, so the converter will use its "
                    "compatible `ltUpDiag` fallback. Generated SVG should declare a valid "
                    "data-pptx-pattern to make the intended preset explicit; "
                    "set data-pptx-fg/data-pptx-bg or matching child paints "
                    "when explicit pattern colors are required. No change is "
                    "required for export."
                )
            if _parse_pattern_preset is not None:
                try:
                    _parse_pattern_preset(pattern)
                    if prst:
                        _parse_pattern_colors(pattern)
                except ValueError as exc:
                    result['errors'].append(str(exc))

    @staticmethod
    def _check_table_alignment(marker: ET.Element, result: dict) -> None:
        """Review already expanded authoring tables without overriding explicit cell styles."""
        from semantic_table import expand_semantic_table_payload
        from svg_to_pptx.native_objects.marker_common import _load_payload
        from svg_to_pptx.native_objects.table import (
            _cell_payload,
            _table_cell_paragraphs,
            _table_header_rows,
            _table_rows,
        )

        payload = expand_semantic_table_payload(_load_payload(marker, 'table'))
        rows = _table_rows(payload)
        body = rows[_table_header_rows(payload, len(rows)):]
        for column, cells in enumerate(zip(*body), 1):
            alignments = set()
            for cell in cells:
                data = _cell_payload(cell)
                if data.get('merge_continuation') or data.get('col_span', 1) != 1:
                    continue
                align = str(data.get('align') or 'l')
                paragraphs = _table_cell_paragraphs(data)
                if paragraphs:
                    alignments.update(p.align or align for p in paragraphs if p.text.strip())
                elif data.get('text') is not None and str(data['text']).strip():
                    alignments.add(align)
            if len(alignments) > 1:
                hint = 'Choose one body alignment for this column and rebuild the table.'
                diagnostics.record(
                    result, 'warning', f'{_element_label(marker)} mixes alignment in body column {column}. {hint}',
                    rule='table_column_alignment', repair_kind='layout_decision', fix_hint=hint,
                    group_id=marker.get('id'), metrics=dict(column=column, alignments=sorted(alignments)),
                )

    def _check_native_object_markers(self, root: ET.Element, result: Dict) -> None:
        """Validate explicit native replacement markers before PPTX export."""
        inline_formula_markers = [
            elem for elem in root.iter()
            if elem.get(_INLINE_FORMULA_ATTR) is not None
        ]
        if inline_formula_markers and _inline_formula_marker_errors is None:
            result['errors'].append(
                "Unable to import inline-formula validator; cannot verify "
                f"{_INLINE_FORMULA_ATTR} markers"
            )
        elif _inline_formula_marker_errors is not None:
            for error in _inline_formula_marker_errors(root):
                result['errors'].append(f"Invalid inline formula marker: {error}")

        invalid_status_elements: set[ET.Element] = set()
        for elem in root.iter():
            marker_id = elem.get('id') or elem.get('data-name') or '<unnamed>'
            if elem.tag.rsplit('}', 1)[-1] == 'metadata' and 'data-pptx-visual-spec' not in elem.attrib:
                continue
            has_status = any(
                elem.get(name) is not None
                for name in (
                    'data-pptx-visual-spec',
                    'data-pptx-replace-with',
                    'data-pptx-native',
                    'data-pptx-fallback-kind',
                    'data-pptx-visual-status',
                    'data-pptx-route-status',
                    'data-pptx-replacement-status',
                    'data-pptx-native-status',
                    'data-pptx-native-authority',
                    'data-pptx-import-source',
                    'data-pptx-native-source',
                    *_PSEUDO_REPLACEMENT_ATTRS,
                )
            )
            if not has_status:
                continue
            if (
                _native_marker_status_errors is None
                or _native_marker_release_block_reason is None
            ):
                result['errors'].append(
                    "Unable to import native-object status validator; "
                    f"cannot verify PPTX graphic {marker_id}"
                )
                continue
            status_errors = _native_marker_status_errors(elem)
            for error in status_errors:
                result['errors'].append(
                    f"PPTX graphic {marker_id} has invalid status metadata: {error}"
                )
            if status_errors:
                invalid_status_elements.add(elem)
                continue
            if _native_marker_legacy_warnings is not None:
                for warning in _native_marker_legacy_warnings(elem):
                    result['warnings'].append(
                        f"PPTX replacement marker {marker_id}: {warning}"
                    )
            try:
                fallback_kind = (
                    _native_fallback_kind(elem)
                    if _native_fallback_kind is not None else None
                )
                replacement_kind = (
                    _native_replacement_kind(elem)
                    if _native_replacement_kind is not None else ''
                )
            except ValueError:
                # The shared status validator reported the alias conflict.
                continue
            if fallback_kind == 'placeholder':
                route = (
                    "the native Chart/Table route may reconstruct its active marker"
                    if replacement_kind
                    else "default export keeps the visible placeholder"
                )
                result['warnings'].append(
                    f"PPTX graphic {marker_id} is a reconstruction-only placeholder; "
                    f"it has no baked preview and {route}"
                )

        for elem in root.iter():
            if elem.tag.rsplit('}', 1)[-1] == 'metadata':
                continue
            if _native_replacement_status is None or _native_replacement_kind is None:
                continue
            try:
                status = _native_replacement_status(elem)
                replacement_kind = _native_replacement_kind(elem)
            except ValueError:
                continue
            if not status or replacement_kind:
                continue
            marker_id = elem.get('id') or elem.get('data-name') or '<unnamed>'
            result['warnings'].append(
                f"Native PPTX object {marker_id} is fallback-only: {status}"
            )

        markers = [
            elem for elem in root.iter()
            if (
                _native_replacement_kind is not None
                and elem.tag.rsplit('}', 1)[-1] != 'metadata'
                and elem not in invalid_status_elements
                and _native_replacement_kind(elem)
            )
        ]
        if not markers:
            return
        if _validate_native_object_marker is None:
            result['warnings'].append(
                "Detected data-pptx-replace-with markers, but replacement validator "
                "could not be imported; export-time validation will still run."
            )
            return

        parent_map = {
            child: parent
            for parent in root.iter()
            for child in parent
        }

        def append_metadata_legacy_warnings(marker: ET.Element) -> None:
            if _native_marker_legacy_warnings is None:
                return
            marker_id = marker.get('id') or '<unnamed>'
            for child in marker:
                if child.tag.rsplit('}', 1)[-1] != 'metadata':
                    continue
                for warning in _native_marker_legacy_warnings(child):
                    result['warnings'].append(
                        f"PPTX replacement marker {marker_id}: {warning}"
                    )

        for marker in markers:
            marker_id = marker.get('id') or '<unnamed>'
            replacement_kind = _native_replacement_kind(marker)
            if (
                self.canonical_authoring
                and replacement_kind in {'chart', 'table'}
            ):
                if _require_fresh_native_fallback is None:
                    result['errors'].append(
                        "Unable to import native fallback freshness validator; "
                        f"cannot verify canonical marker {marker_id}"
                    )
                else:
                    try:
                        _require_fresh_native_fallback(
                            marker,
                            document_root=root,
                        )
                    except RuntimeError as exc:
                        diagnostics.native_issue(
                            result, 'error', f"Canonical SVG-first native marker {marker_id}: {exc}",
                            marker, replacement_kind,
                        )
            ancestors = []
            parent = parent_map.get(marker)
            while parent is not None and parent is not root:
                if parent.tag.rsplit('}', 1)[-1] in {'g', 'a', 'svg'}:
                    ancestors.append(parent)
                parent = parent_map.get(parent)
            ancestors_tuple = tuple(reversed(ancestors))
            if _validate_native_object_marker_with_warnings is not None:
                try:
                    warnings = _validate_native_object_marker_with_warnings(
                        marker,
                        ancestors=ancestors_tuple,
                        document_root=root,
                    )
                except RuntimeError as exc:
                    diagnostics.native_issue(
                        result, 'error', f"Invalid data-pptx-replace-with marker {marker_id}: {exc}",
                        marker, replacement_kind,
                    )
                    continue
                for warning in warnings:
                    diagnostics.native_issue(
                        result, 'warning', f"data-pptx-replace-with marker {marker_id}: {warning}",
                        marker, replacement_kind,
                    )
                if self.canonical_authoring and replacement_kind == 'table':
                    self._check_table_alignment(marker, result)
                append_metadata_legacy_warnings(marker)
                continue

            try:
                _validate_native_object_marker(marker, ancestors=ancestors_tuple)
            except RuntimeError as exc:
                diagnostics.native_issue(
                    result, 'error', f"Invalid data-pptx-replace-with marker {marker_id}: {exc}",
                    marker, replacement_kind,
                )
                continue
            append_metadata_legacy_warnings(marker)
            if _native_object_marker_warnings is None:
                continue
            for warning in _native_object_marker_warnings(
                marker,
                ancestors=ancestors_tuple,
                document_root=root,
            ):
                diagnostics.native_issue(
                    result, 'warning', f"data-pptx-replace-with marker {marker_id}: {warning}",
                    marker, replacement_kind,
                )

    def _check_pptx_structure_metadata(
        self,
        root: ET.Element,
        svg_path: Path,
        result: Dict,
    ) -> None:
        """Validate the intrinsic structured Master/Layout SVG contract."""
        has_structure_metadata = any(
            elem.get(attr) is not None
            for elem in root.iter()
            for attr in _PPTX_STRUCTURE_ATTRS
        )
        if self.quick_generate and not has_structure_metadata:
            return
        if (
            not self.quick_generate
            and not self.template_mode
            and svg_path.parent.name == 'svg_output'
        ):
            declared_mode = _declared_pptx_structure_mode(
                self._resolve_project_path(svg_path)
            )
            if declared_mode == 'flat':
                forbidden_attrs = sorted({
                    attr
                    for elem in root.iter()
                    for attr in _PPTX_STRUCTURE_ATTRS
                    if elem.get(attr) is not None
                })
                if forbidden_attrs:
                    result['errors'].append(
                        f"{svg_path.name}: pptx_structure.mode: flat forbids "
                        "Master/Layout/layer/placeholder metadata; remove "
                        + ', '.join(forbidden_attrs)
                    )
                return
            if declared_mode != 'structured':
                # The project-level gate emits one actionable migration error.
                # Avoid burying it under repeated per-page structure failures.
                return
        require_structure = bool(
            self.template_mode
            or svg_path.parent.name == 'svg_output'
        )
        if not has_structure_metadata and not require_structure:
            return
        result['errors'].extend(_local_pptx_structure_errors(
            root,
            svg_path,
            require_structure=require_structure,
        ))
        self._check_placeholder_carrier_flattening(root, svg_path, result)
        if svg_path.parent.name == 'svg_output':
            self._append_structure_coverage_warnings(root, result)
        if _validate_template_structure_svg is None:
            result['errors'].append(
                "Structured PPTX metadata validator could not be imported; "
                "the quality gate cannot verify this SVG"
            )
            return
        result['errors'].extend(_validate_template_structure_svg(svg_path))
        result['errors'] = list(dict.fromkeys(result['errors']))

    @staticmethod
    def _check_placeholder_carrier_flattening(
        root: ET.Element,
        svg_path: Path,
        result: Dict,
    ) -> None:
        """Reject slot carriers that export as multiple native children.

        Default export flattens non-mergeable positional ``<tspan>`` lines
        before converting the surrounding slot group to DrawingML. Reuse that
        exact transform here so the quality gate fails before the later
        placeholder-unwrapping step does.
        """
        if _flatten_positional_tspans is None:
            return

        candidate_ids: List[str] = []
        for slot in root.iter(f'{{{SVG_NS}}}g'):
            if not (slot.get('data-pptx-placeholder') or '').strip():
                continue
            binding = (
                slot.get('data-pptx-binding') or 'carrier'
            ).strip().lower()
            if binding != 'carrier':
                continue
            visual_children = [
                child for child in list(slot)
                if _local_name(child) not in _NON_VISUAL_SVG_TAGS
            ]
            carriers = [
                child for child in visual_children
                if (child.get('data-pptx-carrier') or '')
                .strip()
                .lower()
                == 'true'
            ]
            slot_id = (slot.get('id') or '').strip()
            if not slot_id or len(visual_children) != 1 or len(carriers) != 1:
                continue
            if not any(
                _local_name(descendant) == 'tspan'
                and any(
                    descendant.get(name) is not None
                    for name in ('x', 'y', 'dy')
                )
                for descendant in carriers[0].iter()
            ):
                continue
            candidate_ids.append(slot_id)

        if not candidate_ids:
            return

        flattened_root = copy.deepcopy(root)
        try:
            _flatten_positional_tspans(
                ET.ElementTree(flattened_root),
                merge_paragraphs=True,
                preserve_line_breaks=True,
            )
        except ValueError:
            # The shared text check reports the unsupported nested-position
            # contract; avoid turning a quality result into a checker crash.
            return
        slots_by_id = {
            (slot.get('id') or '').strip(): slot
            for slot in flattened_root.iter(f'{{{SVG_NS}}}g')
            if (slot.get('id') or '').strip()
        }
        for slot_id in candidate_ids:
            slot = slots_by_id.get(slot_id)
            if slot is None:
                continue
            native_children = [
                child for child in list(slot)
                if _local_name(child) not in _NON_VISUAL_SVG_TAGS
            ]
            if len(native_children) == 1:
                continue
            result['errors'].append(
                f"{svg_path.name}: placeholder slot {slot_id} becomes "
                f"{len(native_children)} native children after positional "
                "<tspan> flattening; a carrier-bound slot must export as one "
                "text or picture carrier. Use one single-frame dy-stacked text "
                "frame, or move independently positioned lines outside the slot"
            )

    def _append_structure_coverage_warnings(
        self,
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Warn on mapped pages that compile to bare Masters / empty Layouts.

        Zero-slot and framing-only Layouts are legal contracts, so these stay
        advisory warnings. They neither fail the workflow gate nor require a
        per-warning disposition.
        """
        messages = self._structure_coverage_messages(root)
        if not messages:
            return
        prototype_root = self._active_prototype_root()
        if (
            prototype_root is not None
            and messages == self._structure_coverage_messages(prototype_root)
        ):
            for message in messages:
                self._append_inherited_info(
                    result,
                    'structure_coverage',
                    message,
                )
            return
        result['warnings'].extend(messages)

    @staticmethod
    def _structure_coverage_messages(root: ET.Element) -> List[str]:
        """Return advisory coverage messages for one structured page."""
        if not (root.get('data-pptx-layout') or '').strip():
            return []
        messages: List[str] = []
        has_layer_mark = any(
            elem.get('data-pptx-layer') is not None
            for elem in root.iter()
        )
        has_layout_atom = any(
            child.get('data-pptx-layer') == 'layout'
            for child in list(root)
        )
        has_placeholder = any(
            elem.get('data-pptx-placeholder') is not None
            for elem in root.iter()
        )
        if not has_layer_mark:
            messages.append(
                'Mapped page declares data-pptx-layout but no data-pptx-layer '
                'mark; the exported Master gets no shared background/chrome '
                'and the Layout gets no static framing. Generated templates '
                'should mark the deck-wide '
                'background data-pptx-layer="master" and this layout key\'s '
                'framing data-pptx-layer="layout". No change or disposition '
                'is required.'
            )
        if not has_placeholder and not has_layout_atom:
            messages.append(
                'Mapped page has no placeholder slot and no '
                'data-pptx-layer="layout" atom; its Layout exports empty. '
                'Generated templates should declare the slots the page actually '
                'has (title / subtitle / '
                'body / picture / slide-number / footer) and mark the layout '
                'key\'s static framing unless this is intentionally a fixed '
                'zero-slot composition. No change or disposition is required.'
            )
        elif not has_placeholder:
            messages.append(
                'Mapped Layout has static framing but no insertable '
                'placeholder slot. Generated templates should declare the '
                'slots the page actually has (title / subtitle / body / '
                'picture / slide-number / footer) unless zero-slot is the '
                'intended reusable contract. No change or disposition is required.'
            )
        return messages

    @staticmethod
    def _check_legacy_pptx_attributes(
        root: ET.Element,
        svg_path: Path,
        result: Dict,
    ) -> None:
        """Reject superseded long-form authoring attributes."""
        for element in root.iter():
            for legacy, canonical in _LEGACY_PPTX_ATTRIBUTE_RENAMES.items():
                if element.get(legacy) is None:
                    continue
                result['errors'].append(
                    f'{svg_path.name}: {_element_label(element)} uses legacy '
                    f'{legacy}; rename it to {canonical}'
                )

    def _check_semantic_markers(
        self,
        root: ET.Element,
        svg_path: Path,
        result: Dict,
    ) -> None:
        """Validate minimal compiler hints without changing SVG rendering."""
        has_semantics = any(
            elem.get(attr) is not None
            for elem in root.iter()
            for attr in _SEMANTIC_ATTRS
        )
        require_page_role = (
            svg_path.parent.name in {'svg_output', 'svg_final'}
            and root.get('data-pptx-layout') is None
        )
        if _validate_semantic_markers is None:
            if has_semantics:
                result['warnings'].append(
                    "Detected Semantic SVG markers, but their validator could "
                    "not be imported."
                )
            return
        for issue in _validate_semantic_markers(
            root,
            require_page_role=require_page_role,
        ):
            if issue.severity == 'error':
                result['errors'].append(issue.message)
            else:
                result['warnings'].append(issue.message)

    def _get_spec_lock(self, svg_path: Path):
        """Locate and parse spec_lock.md near the SVG. Returns dict or None.

        Looks in svg_path.parent and svg_path.parent.parent (covers the two
        common layouts: SVG directly under <project>/ or under
        <project>/svg_output/). Results are cached per lock path.
        """
        if self.quick_generate:
            return None
        if _parse_spec_lock is None:
            return None
        for candidate in (svg_path.parent / 'spec_lock.md',
                          svg_path.parent.parent / 'spec_lock.md'):
            if candidate in self._lock_cache:
                return self._lock_cache[candidate]
            if candidate.exists():
                try:
                    data = _parse_spec_lock(candidate)
                except Exception:
                    data = None
                self._lock_cache[candidate] = data
                return data
        return None

    def _readability_mode(self, svg_path: Path, root: ET.Element) -> str:
        """Honor the reading contract, defaulting portrait documents to close reading."""
        lock = self._get_spec_lock(svg_path) or {}
        communication = lock.get('communication', {})
        mode = (
            communication.get('consumption_mode') or communication.get('delivery_purpose', '')
        ).strip().lower()
        if mode in {'presentation', 'balanced', 'text', 'handout'}:
            return mode
        canvas = _parse_viewbox_values(root.get('viewBox', ''))
        return 'text' if canvas and canvas[3] > canvas[2] else 'balanced'

    @classmethod
    def _readability_runs(
        cls,
        root: ET.Element,
        content: str = '',
        *,
        geo_map_names: frozenset[str] = frozenset(),
        svg_path: Path | None = None,
        glyph_risks: dict[str, set[str]] | None = None,
    ):
        """Classify painted runs while retaining the table owner for advisory checks."""
        if not (_resolve_project_font_sizes and _font_px_to_hpt and _split_project_text_clusters):
            return
        root, parents = cls._expanded_svg_tree(root)
        try:
            sizes = _resolve_project_font_sizes(root)
        except ValueError:
            return  # Invalid sizes belong to the existing property checks.

        canvas = _parse_viewbox_values(root.get('viewBox', ''))
        vh = canvas[3] if canvas else 720.0
        _, is_slide_canvas = _canvas_surface_profile(canvas)
        strip_y = 0.89 * vh
        strip_size = 16 * vh / 720 if is_slide_canvas else min(16 * vh / 720, 22.0)
        # ElementTree drops plot comments. Match only the chart object named by each marker.
        chart_ids = set(re.findall(r'<!--\s*chart-plot-area:\s*object=([^\s|]+)', content))
        map_frames, map_containers, map_legend_ids = cls._geo_map_placements(
            root, parents, geo_map_names, svg_path
        )
        spacings = None
        try:
            if map_frames and _resolve_project_letter_spacings is not None:
                spacings = _resolve_project_letter_spacings(root, sizes)
        except ValueError:
            pass  # Unmeasurable labels cannot claim a map exemption.

        def line_position(node, x=0.0, y=0.0):
            """Accumulate line offsets in local coordinates before applying group transforms."""
            try:
                if 'x' in node.attrib:
                    x = _parse_project_geometry_length(node.get('x'), 'x')
                if 'y' in node.attrib:
                    y = _parse_project_geometry_length(node.get('y'), 'y')
                if 'dx' in node.attrib:
                    x += _parse_project_geometry_length(node.get('dx'), 'dx')
                if 'dy' in node.attrib:
                    y += _parse_project_geometry_length(node.get('dy'), 'dy')
            except ValueError:
                return 0.0, 0.0  # Geometry checks report unsupported coordinates.
            return x, y

        def inside_map(node, position):
            lines = cls._resolved_text_lines(node, parents, sizes, spacings) or []
            if 'dx' in node.attrib or 'dy' in node.attrib:
                # The single-line estimator starts at x/y without the root offsets.
                if len(lines) != 1 or lines[0][0] is not node:
                    return False
                lines = [(node, *position, *lines[0][3:])]
            polygons = cls._estimated_text_line_polygons(lines, parents) or []
            if not polygons or len(polygons) != len(lines):
                return False
            box = cls._estimated_text_bounds(node, parents, sizes, spacings, polygons=polygons)
            return box is not None and any(region.contains(box) for region in map_frames)

        def record_glyph_risk(node, raw, family):
            if glyph_risks is None or _HIGH_RISK_SYMBOLS.isdisjoint(raw):
                return
            from svg_to_pptx.drawingml.utils import get_font_advances, parse_font_family

            face = parse_font_family(family or '', root.get('lang'))['latin']
            weight = _effective_presentation_value(node, 'font-weight', parents) or 'normal'
            style = _effective_presentation_value(node, 'font-style', parents) or 'normal'
            try:
                weight = _parse_project_font_weight(weight.strip().lower()).canonical
            except ValueError:
                return  # Invalid weights belong to the text property checks.
            advances = get_font_advances(face, weight, style.strip().lower())
            # Leave unmeasured custom and symbol faces alone. Consolas and
            # some YaHei / Segoe UI styles have no bundled advance table.
            if advances is None and face.casefold() not in {'consolas', 'microsoft yahei', 'segoe ui'}:
                return
            uncovered = _HIGH_RISK_SYMBOLS.intersection(raw).difference(advances or ())
            if uncovered:
                glyph_risks.setdefault(face, set()).update(uncovered)

        def painted_run(node, raw, table, category, position):
            if (
                not raw or not raw.strip()
                or cls._is_hidden_element(node, parents)
                or cls._has_zero_opacity(node, parents)
                or cls._is_invisible_text_paint(node, parents, check_color_alpha=True)
            ):
                return
            size = sizes[id(node)]
            if category == 'body' and size <= strip_size:
                matrix = cls._accumulated_transform_matrix(node, parents)
                _, y = _transform_point(matrix, *position) if matrix is not None else position
                if y >= strip_y:
                    category = 'footer_source'
            family = cls._resolved_font_family(node, parents)
            record_glyph_risk(node, raw, family)
            yield size, raw, table, category, family

        def visit(node, table=None, category='body', position=None, in_map_container=False):
            tag = _local_name(node)
            if tag in _NON_VISUAL_SVG_TAGS or tag in {'clipPath', 'mask', 'filter', 'pattern', 'symbol', 'marker'}:
                return
            if canvas and cls._is_off_canvas_morph_group(node, canvas):
                return
            kind = cls._carrier_native_replacement_kind(node)
            role = node.get('data-pptx-role', '').lower()
            name = node.get('id', '').lower()
            is_map_container = in_map_container or (id(node) in map_containers)
            if (
                kind == 'table'
                or node.get(SEMANTIC_OBJECT_ATTRIBUTE) == SEMANTIC_TABLE_KIND
                or node.get('role') == 'table'
                or role == 'table'
                or tag == 'table'
            ):
                table = node
                category = 'table'
            elif category == 'body':
                if (
                    role in {'footer', 'page-number', 'source'}
                    or node.get('role', '').lower() == 'footer'
                    or node.get('data-pptx-placeholder') in {'footer', 'slide-number'}
                    or 'footer' in name
                    or re.search(r'(?:^|[-_.])(sources?|footnotes?)(?:$|[-_.])', name)
                ):
                    category = 'footer_source'
                elif (
                    kind == 'chart' or 'data-pptx-visual-spec' in node.attrib
                    or name.endswith('-chartarea') or name == 'chartarea'
                    or 'chart-plot-area' in name or node.get('id') in chart_ids
                    or (name and name in map_legend_ids)
                    or (in_map_container and re.search(r'(?:^|[-_.])legend(?:$|[-_.])', name))
                ):
                    category = 'chart'
                elif role == 'decoration':
                    category = 'decoration'
            if tag == 'text':
                position = line_position(node)
                if category == 'body' and spacings is not None and inside_map(node, position):
                    category = 'chart'
            if position is not None:
                yield from painted_run(node, node.text, table, category, position)
            for child in node:
                if position is not None and (
                    cls._is_line_tspan(child)
                    or (cls._is_tspan(child) and 'dx' in child.attrib)
                ):
                    position = line_position(child, *position)
                yield from visit(child, table, category, position, is_map_container)
                if position is not None and child.tail:
                    # A tail stays on the current line with its parent's formatting.
                    yield from painted_run(node, child.tail, table, category, position)

        yield from visit(root)

    @staticmethod
    def _weighted_median_pt(counts: Counter, total: int) -> float:
        """Average the middle character sizes without expanding the histogram."""
        cumulative = 0
        lower = None
        for size, count in sorted(counts.items()):
            cumulative += count
            if lower is None and cumulative * 2 >= total:
                lower = size
            if cumulative * 2 > total:
                return (lower + size) / 2

    def _record_typography(
        self, root: ET.Element, svg_path: Path, table_pt: float = 0.0, content: str = '',
        *, glyph_risks: dict[str, set[str]] | None = None,
    ):
        """Share the visible-run scan with readability checks where they apply."""
        groups = defaultdict(Counter)
        authored_body = Counter()
        small_runs = defaultdict(list)
        geo_map_names = self._registered_geo_map_names(svg_path)
        for size_px, raw, table, category, family in self._readability_runs(
            root, content, geo_map_names=geo_map_names, svg_path=svg_path, glyph_risks=glyph_risks,
        ):
            pt = _font_px_to_hpt(size_px) / 100
            chars = sum(not ch.isspace() for ch in _split_project_text_clusters(raw))
            groups[category][pt] += chars
            if category == 'body':
                # Export rounds to tenths of a point, turning 15 px (11.25 pt) into 11.2 pt.
                authored_body[size_px * 0.75] += chars
            if table is not None and pt < table_pt:
                small_runs[table].append(pt)
            if family:
                usage = self._font_usage.setdefault(self._normalize_font_stack(family), {
                    'family': family, 'language': root.get('lang'), 'slots': [], 'digits': False,
                })
                for ch in raw:
                    if ch.isspace():
                        continue
                    slot = 'ea' if _is_cjk_char(ch) else 'latin'
                    if slot not in usage['slots']:
                        usage['slots'].append(slot)
                    if ch in '0123456789':
                        usage['digits'] = True
        self._typography[self.typography_prefix + svg_path.name] = groups
        return sum(groups.values(), Counter()), groups.get('body', Counter()), authored_body, small_runs

    def _check_body_readability(
        self, body_counts: Counter, authored_body: Counter, svg_path: Path, result: Dict,
        mode: str, limits: _ReadingLimits,
        canvas: Optional[Tuple[float, float, float, float]] = None,
    ) -> None:
        """Apply one body finding per slide using unrounded character shares."""
        body_total = sum(body_counts.values())
        if self.template_mode or body_total < 40:
            return
        canvas_id, is_slide_canvas = _canvas_surface_profile(canvas)
        if not is_slide_canvas and canvas is not None:
            target_px = _non_slide_advisory_min_px(canvas_id, canvas)
            target_pt = round(target_px * 0.75, 2)
            median = round(self._weighted_median_pt(authored_body, body_total), 2)
            below = sum(n for pt, n in authored_body.items() if pt < target_pt)
            if median >= target_pt and below * 100 <= body_total * limits.body_limit_pct:
                return
            diagnostics.body_readability_issue(
                result, blocking=False, mode=mode, total=body_total, median=median,
                target_pt=target_pt, threshold_pt=target_pt, limit_pct=limits.body_limit_pct,
                below_pct=round(below * 100 / body_total, 2),
                canvas_size=(canvas[2], canvas[3]), is_slide=False, surface_id=canvas_id,
            )
            return

        median = round(self._weighted_median_pt(body_counts, body_total), 2)
        below_floor = sum(n for pt, n in body_counts.items() if pt < limits.body_floor_pt)
        lock = self._get_spec_lock(svg_path) or {}
        anchor = self._typography_anchor_px(lock.get('typography', {}).get('body', ''))
        locked_small = anchor is not None and anchor * 0.75 < limits.body_floor_pt
        blocking = not locked_small and (median < limits.body_floor_pt or below_floor * 2 >= body_total)
        if blocking:
            threshold, limit, below = limits.body_floor_pt, 50, below_floor
        else:
            # Compare quarter-point advisory bands before export rounding.
            if mode != 'presentation':
                body_counts = authored_body
                median = self._weighted_median_pt(body_counts, body_total)
            threshold, limit = limits.body_small_pt, limits.body_limit_pct
            below = sum(n for pt, n in body_counts.items() if pt < threshold)
            if median >= limits.body_target_pt and below * 100 <= body_total * limit:
                return

        diagnostics.body_readability_issue(
            result, blocking=blocking, mode=mode, total=body_total, median=median,
            target_pt=limits.body_target_pt, threshold_pt=threshold, limit_pct=limit,
            below_pct=round(below * 100 / body_total, 2),
        )

    def _check_readability(self, root: ET.Element, svg_path: Path, result: Dict, content: str = '') -> None:
        """Check prose separately from page-wide density and table labels."""
        canvas = _parse_viewbox_values(root.get('viewBox', ''))
        canvas_id, is_slide_canvas = _canvas_surface_profile(canvas)
        mode = self._readability_mode(svg_path, root)
        reading = mode in {'text', 'handout'}
        limits = _READING_LIMITS['text' if reading else mode]
        small_pt, limit_pct, table_pt = limits.small_pt, limits.limit_pct, limits.table_pt
        if not is_slide_canvas and canvas is not None:
            surface_min_pt = round(_non_slide_advisory_min_px(canvas_id, canvas) * 0.75 * 0.8, 2)
            small_pt = min(small_pt, max(7.5, surface_min_pt))
            table_pt = min(table_pt, small_pt)
        glyph_risks = {}
        counts, body_counts, authored_body, small_runs = self._record_typography(
            root, svg_path, table_pt, content, glyph_risks=glyph_risks,
        )
        if glyph_risks:
            symbols = sorted(set().union(*glyph_risks.values()))
            detail = ', '.join(f'{ch} (U+{ord(ch):04X})' for ch in symbols)
            hint = 'Use ASCII, standard arrows (→ ← ↑ ↓) or bundled SVG icons via g.icon(...).'
            diagnostics.record(
                result, 'warning', f'Missing glyph risk with {", ".join(glyph_risks)}: {detail}. {hint}',
                rule='missing_glyph_risk', repair_kind='layout_decision', fix_hint=hint,
                metrics={'symbols_by_font': {face: sorted(chars) for face, chars in glyph_risks.items()}},
            )
        self._check_body_readability(body_counts, authored_body, svg_path, result, mode, limits, canvas=canvas)
        total = sum(counts.values())
        small = sum(count for pt, count in counts.items() if pt < small_pt)
        if small * 100 > total * limit_pct:
            ratio = round(small * 100 / total, 2)
            diagnostics.record(
                result, 'warning',
                f'{ratio}% of visible characters are below {small_pt:g} pt ({mode}, advisory limit {limit_pct}%).',
                rule='readability_small_text_ratio', repair_kind='layout_decision',
                metrics=dict(
                    consumption_mode=mode, small_threshold_pt=small_pt, small_char_ratio_pct=ratio,
                    limit_pct=limit_pct, median_pt=round(self._weighted_median_pt(counts, total), 2),
                    min_pt=min(counts),
                ),
                fix_hint=(
                    'Enlarge text, rebalance layout, or tighten wording (1280x720 SVG px = 0.75 pt).'
                    + (' Ignore only for intentional dense reference pages.' if reading else '')
                ),
            )
        for table, runs in small_runs.items():
            diagnostics.record(
                result, 'warning',
                f'{_element_label(table)} has {len(runs)} table text run(s) below {table_pt:g} pt '
                f'({mode}, minimum {min(runs):g} pt).',
                rule='native_table_small_font', repair_kind='layout_decision',
                element_id=table.get('id'), group_id=table.get('id') if _local_name(table) == 'g' else None,
                metrics=dict(consumption_mode=mode, min_pt=min(runs), threshold_pt=table_pt, small_runs=len(runs)),
                fix_hint=(
                    'Enlarge table text, widen columns, or shorten cell copy.'
                    + (' Ignore only for intentional dense reference tables.' if reading else '')
                ),
            )

    @staticmethod
    def _extract_text_visual_lines(text_elem: ET.Element) -> list[str]:
        """Split a <text> element into rendered visual lines using positional <tspan> breaks."""
        lines: list[str] = []
        current: list[str] = [text_elem.text or '']
        for child in text_elem:
            if _local_name(child) == 'tspan':
                is_newline = child.get('y') is not None
                if not is_newline:
                    dy_raw = child.get('dy')
                    if dy_raw is not None:
                        try:
                            is_newline = float(re.sub(r'(px|pt|em)$', '', dy_raw.strip())) > 0
                        except ValueError:
                            is_newline = False
                inner = ''.join(child.itertext())
                if is_newline:
                    lines.append(''.join(current).strip())
                    current = [inner]
                else:
                    current.append(inner)
                if child.tail:
                    current.append(child.tail)
            elif child.tail:
                current.append(child.tail)
        lines.append(''.join(current).strip())
        return [line for line in lines if line]

    def _check_production_copy(self, root: ET.Element, result: Dict) -> None:
        """Ask about visible editing or fitting directions. Never rewrite source text or disclosures."""
        editing = re.compile(
            r'(?:文字|文本|箭头|图形|标注|标题|图表|图片|形状|元素)[^。！？；]{0,14}'
            r'(?:可(?:单独|独立|直接)?(?:编辑|修改|改动)|可改(?=$|[，。；）]))'
            r'|\b(?:keep|leave|make)\b[^.!?;]{0,36}\b(?:text|labels?|arrows?|shapes?|charts?)\b'
            r'[^.!?;]{0,24}\beditable\b', re.I,
        )
        # Require both a layout cue and a fitting direction, not a caption about the subject.
        placement = re.compile(r'顺序不限|排列顺序|横竖|排版要求|\bin any order\b|\blayout instructions?\b', re.I)
        fitting = re.compile(r'保持原样|完整展示|不(?:要|得)?裁[切剪]|不拉伸|保留原[始图]比例'
                             r'|\b(?:do not crop|uncropped|keep (?:the )?aspect ratio)\b', re.I)
        delivery = re.compile(
            r'(?:不要|请勿|别)(?:把[^。！？；，]{1,12})?(?:讲|解说|描述)成'
            r'|\b(?:do not|never)\s+(?:describe|introduce|present)\s+(?:it|this|the image)\s+as\b', re.I,
        )
        blocks = self._visible_svg_text_blocks(root)
        examples = []
        for block in blocks:
            normalized = re.sub(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])', '', block)
            cue = editing.search(normalized) or delivery.search(normalized)
            cue = cue or (placement.search(normalized) and fitting.search(normalized))
            if cue:
                examples.append(normalized[max(0, cue.start()-24):cue.end()+24])
        if examples:
            diagnostics.record(
                result, 'warning',
                f'Possible production note in audience copy: "{examples[0]}". '
                'Review the wording. Keep audience requirements, caveats and required quotes.',
                rule='production_copy', metrics=dict(count=len(examples), samples=examples[:3]),
                fix_hint='Apply production instructions in the layout. Keep the visible line if readers need it.',
            )

    def _check_cjk_orphan_wraps(self, root: ET.Element, result: Dict) -> None:
        """Flag CJK wrapped prose/title blocks that strand 1-2 hanzi alone on the final line."""
        skip_roles = frozenset({'footer', 'page-number', 'slide-number', 'watermark', 'chrome'})
        parents = {id(child): node for node in root.iter() for child in node}

        def is_exempt(node: ET.Element) -> bool:
            cur = node
            while cur is not None:
                if cur.get('data-pptx-replace-with') in {'chart', 'table', 'formula'}:
                    return True
                role = (cur.get('data-pptx-role') or '').strip().lower()
                if role in skip_roles:
                    return True
                elem_id = cur.get('id') or ''
                if elem_id.endswith('-chartArea'):
                    return True
                cur = parents.get(id(cur))
            return False

        # A short cover title can wrap with fewer characters than ordinary prose.
        cover_sizes = {}
        canvas = _parse_viewbox_values(root.get('viewBox', ''))
        if root.get('data-pptx-page-role') == 'cover' and canvas and _resolve_project_font_sizes:
            try:
                cover_sizes = _resolve_project_font_sizes(root)
            except ValueError:
                pass  # Font validation reports invalid sizes.
        orphans: list[str] = []
        for elem in root.iter():
            if _local_name(elem) != 'text' or is_exempt(elem):
                continue
            lines = self._extract_text_visual_lines(elem)
            if len(lines) < 2:
                continue
            prev_line, last_line = lines[-2], lines[-1]
            display_title = (
                canvas is not None and len(lines) == 2 and cover_sizes.get(id(elem), 0) >= canvas[3] / 15
                and not self._is_hidden_element(elem, parents) and not self._has_zero_opacity(elem, parents)
            )
            if cjk_orphan_length(prev_line, last_line, display_title=display_title):
                orphans.append(last_line)

        if orphans:
            samples = ', '.join(f'"{item}"' for item in orphans[:3])
            more = f' (+{len(orphans) - 3} more)' if len(orphans) > 3 else ''
            diagnostics.record(
                result, 'warning',
                f'Slide has {len(orphans)} CJK orphan line wrap(s) stranding 1-2 characters on the final line ({samples}{more}).',
                rule='cjk_orphan_wrap', repair_kind='layout_decision',
                metrics=dict(orphan_count=len(orphans), samples=orphans[:3]),
                fix_hint='Widen the text box slightly or tighten 1-2 characters so wrapped CJK lines do not strand a lone character.',
            )

    def _check_opaque_pattern_overlay(self, root: ET.Element, result: Dict) -> None:
        """Block full-canvas pattern overlays whose opaque bg hides the slide background in PowerPoint."""
        canvas = _parse_viewbox_values(root.get('viewBox', ''))
        if canvas is None:
            return
        _vx, _vy, vw, vh = canvas
        if vw <= 0 or vh <= 0:
            return
        definitions, _ = _direct_defs_index(root)
        if not definitions:
            return
        parent_by_id = {id(child): node for node in root.iter() for child in node}

        def _pattern_opaque_bg(pat: ET.Element, elem_opacity: float) -> Tuple[str, float] | None:
            first_rect = next((c for c in pat if _local_name(c) == 'rect'), None)
            if first_rect is None:
                return None
            bg_fill = (first_rect.get('fill') or '').strip()
            if not bg_fill or bg_fill.lower() in {'none', 'transparent'}:
                return None
            try:
                bg_op = float((first_rect.get('fill-opacity') or '1').strip())
            except ValueError:
                bg_op = 1.0
            eff = bg_op * elem_opacity
            if eff < 0.85:
                return None
            return bg_fill, eff

        def _rel_luminance(color_str: str) -> float | None:
            rgb, _a = self._resolve_solid_rgb_and_alpha(color_str, None, 1.0)
            if rgb is None:
                return None
            def _lin(ch: int) -> float:
                c = ch / 255.0
                return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])

        base_bg_fill: str | None = None
        base_bg_is_gradient = False
        first_visual_seen = False

        for elem in root.iter():
            tag = _local_name(elem)
            if tag in {'svg', 'defs', 'g', 'a', 'title', 'desc', 'metadata'}:
                continue
            # Skip elements inside <defs>
            anc = parent_by_id.get(id(elem))
            in_defs = False
            eff_op = 1.0
            cur = elem
            while cur is not None:
                if _local_name(cur) in {'defs', 'pattern', 'clipPath', 'mask', 'symbol', 'marker'}:
                    in_defs = True
                    break
                raw_op = cur.get('opacity')
                if raw_op is not None:
                    try:
                        eff_op *= max(0.0, min(1.0, float(raw_op.strip())))
                    except ValueError:
                        pass
                cur = parent_by_id.get(id(cur))
            if in_defs:
                continue

            if tag == 'rect':
                try:
                    rw = float((elem.get('width') or '0').strip())
                    rh = float((elem.get('height') or '0').strip())
                except ValueError:
                    rw = rh = 0.0
                fill_raw = (_effective_presentation_value(elem, 'fill', parent_by_id) or '').strip()
                is_full = rw >= 0.95 * vw and rh >= 0.95 * vh
                if not first_visual_seen:
                    first_visual_seen = True
                    if is_full:
                        base_bg_fill = fill_raw
                        m_grad = re.fullmatch(r'url\(#([^)]+)\)', fill_raw)
                        if m_grad and m_grad.group(1) in definitions:
                            base_bg_is_gradient = _local_name(definitions[m_grad.group(1)]) in {
                                'linearGradient', 'radialGradient'
                            }
                    continue
                if is_full and base_bg_fill:
                    m_pat = re.fullmatch(r'url\(#([^)]+)\)', fill_raw)
                    if m_pat and m_pat.group(1) in definitions:
                        pat = definitions[m_pat.group(1)]
                        if _local_name(pat) == 'pattern':
                            fill_op_raw = _effective_presentation_value(elem, 'fill-opacity', parent_by_id)
                            try:
                                fill_op = float(fill_op_raw.strip()) if fill_op_raw else 1.0
                            except ValueError:
                                fill_op = 1.0
                            opaque = _pattern_opaque_bg(pat, eff_op * fill_op)
                            if opaque is not None:
                                pat_bg, pat_eff = opaque
                                pat_lum = _rel_luminance(pat_bg)
                                base_lum = _rel_luminance(base_bg_fill)
                                occludes = base_bg_is_gradient or (
                                    pat_lum is not None and base_lum is not None
                                    and abs(pat_lum - base_lum) > 0.25
                                )
                                severity = 'error' if occludes else 'warning'
                                diagnostics.record(
                                    result, severity,
                                    f'Full-canvas <pattern id="{m_pat.group(1)}"> overlay has opaque background '
                                    f'{pat_bg} (opacity {pat_eff:.2f}), which covers the slide background in PowerPoint '
                                    '(even if LibreOffice previews omit it).',
                                    rule='opaque_pattern_occludes_background',
                                    repair_kind='layout_decision',
                                    element_id=elem.get('id') or m_pat.group(1),
                                    fix_hint='Pass bg="none" (or bg_opacity=0) to s.pattern() for a transparent overlay over a slide background, or use s.background(pattern) for a pattern-only background.',
                                )
            elif not first_visual_seen:
                first_visual_seen = True

    def _record_craft_page(self, root: ET.Element, svg_path: Path) -> None:
        """Record reading mode and table coverage for the deck-level check."""
        canvas = _parse_viewbox_values(root.get('viewBox', ''))
        vw = canvas[2] if canvas and canvas[2] > 0 else 1280.0
        vh = canvas[3] if canvas and canvas[3] > 0 else 720.0
        mode = self._readability_mode(svg_path, root)
        has_table = False
        dominant_table = False
        for elem in root.iter():
            if elem.get('data-pptx-replace-with') == 'table':
                has_table = True
                tw = th = None
                raw_w, raw_h = elem.get('data-pptx-width'), elem.get('data-pptx-height')
                if raw_w and raw_h:
                    try:
                        tw, th = float(raw_w), float(raw_h)
                    except ValueError:
                        tw = th = None
                if tw is None and elem.get('data-pptx-bounds'):
                    parts = elem.get('data-pptx-bounds', '').split()
                    if len(parts) == 4:
                        try:
                            tw, th = float(parts[2]), float(parts[3])
                        except ValueError:
                            tw = th = None
                if tw is None:
                    meta = next((c for c in elem if _local_name(c) == 'metadata'), None)
                    if meta is not None and meta.text:
                        try:
                            payload = json.loads(meta.text)
                            if isinstance(payload, dict) and payload.get('width') and payload.get('height'):
                                tw, th = float(payload['width']), float(payload['height'])
                        except (ValueError, TypeError):
                            pass
                if tw is not None and th is not None and tw >= 0.65 * vw and th >= 0.36 * vh:
                    dominant_table = True
        _, is_slide_canvas = _canvas_surface_profile(canvas)
        self._craft_pages.append({
            'mode': mode,
            'is_slide': is_slide_canvas,
            'has_table': has_table,
            'dominant_table': dominant_table,
        })

    def _check_deck_visual_craft(self) -> None:
        """Warn about table overuse in presentation decks."""
        if self.template_mode or self.partial_roster or len(self._craft_pages) < 6:
            return
        total = len(self._craft_pages)
        non_handout = sum(
            1 for p in self._craft_pages
            if p.get('is_slide', True) and p['mode'] not in {'text', 'handout'}
        )
        if non_handout * 2 >= total:
            table_pages = sum(1 for p in self._craft_pages if p['has_table'])
            dominant_tables = sum(1 for p in self._craft_pages if p['dominant_table'])
            dominant_limit = max(2, (total - 1) // 5)
            if dominant_tables > dominant_limit or (table_pages >= 5 and table_pages * 5 >= total * 2):
                self._visual_craft_issues.append((
                    'warning',
                    'deck_table_overuse',
                    f'{table_pages}/{total} slides contain tables ({dominant_tables} full-width table slide(s)). '
                    f'Limit full-page tables to at most {dominant_limit} slides.',
                ))

    def _prototype_drift_allowances(
        self,
    ) -> Tuple[set[str], set[str], set[str]]:
        """Return color/font/size values owned by the selected mirror page."""
        prototype_root = self._active_prototype_root()
        if prototype_root is None:
            return set(), set(), set()
        try:
            content = self._active_prototype_path.read_text(encoding='utf-8')
        except (AttributeError, OSError):
            return set(), set(), set()

        colors: set[str] = set()
        for attribute in _PAINT_PROPERTIES or ():
            for raw_value in self._svg_property_values(content, attribute):
                normalized = raw_value.strip()
                if normalized.lower() in {'none', 'transparent'} or re.fullmatch(
                    r'url\(#[^)]+\)', normalized
                ):
                    continue
                if _parse_export_color is not None:
                    color, _alpha = _parse_export_color(normalized)
                else:
                    color = _normalize_hex_rgb(normalized)
                if color:
                    colors.add(color)
        fonts = {
            self._normalize_font_stack(value)
            for value in self._font_family_values(content)
            if self._normalize_font_stack(value)
        }
        sizes = set(self._effective_text_size_counts(prototype_root))
        return colors, fonts, sizes

    @staticmethod
    def _typography_anchor_px(raw_value: str) -> float | None:
        """Accept only positive finite unitless sizes declared in the lock."""
        value = raw_value.strip()
        if not re.fullmatch(r'(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)', value):
            return None
        anchor = float(value)
        return anchor if math.isfinite(anchor) and anchor > 0 else None

    def _declared_typography_size_anchors(
        self,
        lock: Dict,
    ) -> Tuple[Dict, set[str], List[float], List[str]]:
        """Return valid declared size anchors and malformed lock rows."""
        typography = lock.get('typography', {})
        locked_sizes: set[str] = set()
        anchor_sizes: List[float] = []
        invalid_sizes: List[str] = []
        for key, raw_value in typography.items():
            if key == 'font_family' or key.endswith('_family'):
                continue
            anchor = self._typography_anchor_px(raw_value)
            if anchor is None:
                invalid_sizes.append(f"{key}: {raw_value}")
                continue
            locked_sizes.add(self._canonical_font_size_key(anchor))
            anchor_sizes.append(anchor)
        return typography, locked_sizes, anchor_sizes, invalid_sizes

    def _count_undeclared_size_occurrences(
        self,
        root: ET.Element,
        *,
        locked_sizes: set[str],
        anchor_sizes: List[float],
        prototype_sizes: set[str],
    ) -> Counter[str]:
        """Count text objects using valid sizes outside all declared bands."""
        counts: Counter[str] = Counter()
        if not locked_sizes:
            return counts
        for value, occurrence_count in self._effective_text_size_counts(root).items():
            if value in prototype_sizes and value not in locked_sizes:
                continue
            if value in locked_sizes:
                continue
            try:
                used_px = float(value)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(used_px) or used_px < 0:
                continue
            if any(
                abs(used_px - anchor_px) <= FONT_SIZE_ANCHOR_TOLERANCE_PX
                for anchor_px in anchor_sizes
            ):
                continue
            counts[value] += occurrence_count
        return counts

    def _effective_text_size_counts(self, root: ET.Element) -> Counter[str]:
        """Count each effective size once per non-empty SVG text object."""
        counts: Counter[str] = Counter()
        if _resolve_project_font_sizes is None:
            return counts
        working_root = root
        if (
            _expand_local_use_references is not None
            and _UseExpansionError is not None
        ):
            expanded_root = copy.deepcopy(root)
            try:
                _expand_local_use_references(expanded_root)
            except _UseExpansionError:
                pass
            else:
                working_root = expanded_root
        try:
            effective_sizes = _resolve_project_font_sizes(working_root)
        except ValueError:
            return counts

        def collect_text_object_sizes(element: ET.Element) -> set[str]:
            values: set[str] = set()

            def visit(node: ET.Element) -> None:
                if (node.text or '').strip():
                    values.add(
                        self._canonical_font_size_key(effective_sizes[id(node)])
                    )
                for child in node:
                    visit(child)
                    if (child.tail or '').strip():
                        values.add(
                            self._canonical_font_size_key(
                                effective_sizes[id(node)]
                            )
                        )

            visit(element)
            return values

        definition_containers = {
            'clippath',
            'defs',
            'marker',
            'mask',
            'pattern',
            'symbol',
        }

        def visit_visible(element: ET.Element) -> None:
            local_name = _local_name(element).casefold()
            if local_name in definition_containers:
                return
            if (element.get('data-pptx-replace-with') or '').strip().casefold() == 'formula':
                return
            if local_name == 'text':
                if element.get('data-pptx-layer') in {'master', 'layout'}:
                    return
                counts.update(collect_text_object_sizes(element))
                return
            for child in element:
                visit_visible(child)

        visit_visible(working_root)
        return counts

    @staticmethod
    def _canonical_font_size_key(value: float) -> str:
        """Canonicalize equivalent numeric spellings for deck-wide counting."""
        return format(value, '.12g')

    def _prepare_undeclared_size_occurrences(
        self,
        svg_files: List[Path],
    ) -> None:
        """Pre-count sparse undeclared sizes before per-file diagnostics."""
        previous_prototype = self._active_prototype_path
        try:
            for svg_path in svg_files:
                lock = self._get_spec_lock(svg_path)
                if lock is None:
                    continue
                _typography, locked_sizes, anchor_sizes, _invalid = (
                    self._declared_typography_size_anchors(lock)
                )
                if not locked_sizes:
                    continue
                self._active_prototype_path = self._prototype_by_output.get(
                    svg_path.resolve()
                )
                _colors, _fonts, prototype_sizes = (
                    self._prototype_drift_allowances()
                )
                try:
                    content = svg_path.read_text(encoding='utf-8')
                except OSError:
                    continue
                try:
                    root = ET.fromstring(content)
                except ET.ParseError:
                    continue
                self._undeclared_size_occurrences.update(
                    self._count_undeclared_size_occurrences(
                        root,
                        locked_sizes=locked_sizes,
                        anchor_sizes=anchor_sizes,
                        prototype_sizes=prototype_sizes,
                    )
                )
        finally:
            self._active_prototype_path = previous_prototype
            self._undeclared_size_counts_ready = True

    def _check_spec_lock_alignment(
        self,
        content: str,
        svg_path: Path,
        result: Dict,
        *,
        root: ET.Element,
    ):
        """Compare SVG values with reusable anchors in spec_lock.md.

        Covers colors (fill / stroke / stop-color / flood-color / pattern
        metadata), font-family, and font-size.
        Additional colors and font families are valid contextual authoring and
        are recorded as information. A valid undeclared display size may occur
        at most twice across generated pages; its third occurrence makes it a
        recurring role and blocks ``svg_output`` until the role is declared.
        Structural text still maps to declared role bands. Exact mirror-
        prototype values remain inherited information. Exact values are
        accumulated in self._anchor_value_summary for end-of-run aggregation.
        When spec_lock.md is missing, silently skip this local comparison; the
        Generate route's required-artifact gate owns whether execution may begin.
        """
        lock = self._get_spec_lock(svg_path)
        if not lock or not (lock.get('colors') or lock.get('typography')):
            return
        prototype_colors, prototype_fonts, prototype_sizes = (
            self._prototype_drift_allowances()
        )

        # Build allow-sets from the lock
        allowed_colors = set()
        for key, v in lock.get('colors', {}).items():
            if key.startswith('image_rendering'):
                continue
            if _parse_export_color is not None:
                color, _alpha = _parse_export_color(v)
                if color:
                    allowed_colors.add(color)
            else:
                color = _normalize_hex_rgb(v)
                if color:
                    allowed_colors.add(color)

        has_palette = bool(allowed_colors)
        if has_palette or lock.get('typography'):
            self._lock_seen = True
        # A validated compact preset may contain registry-derived darken/lighten
        # layer colors.  Their base paint still comes from spec_lock; the exact
        # child HEX values are deterministic compiler evidence, not color drift.
        if (
            has_palette
            and _authored_preset_encoding is not None
            and _validate_authored_preset_group is not None
        ):
            for group in root.iter():
                if (
                    not is_svg_element(group, root=root)
                    or _authored_preset_encoding(group) != 'compact'
                    or _validate_authored_preset_group(group)
                ):
                    continue
                for child in group:
                    for attribute in ('fill', 'stroke'):
                        raw_value = child.get(attribute)
                        if raw_value is None:
                            continue
                        if _parse_export_color is not None:
                            color, _alpha = _parse_export_color(raw_value)
                        else:
                            color = _normalize_hex_rgb(raw_value)
                        if color:
                            allowed_colors.add(color)
        locked_colors = set(allowed_colors)
        allowed_colors.update(prototype_colors)

        typo, locked_sizes, anchor_sizes, invalid_lock_sizes = (
            self._declared_typography_size_anchors(lock)
        )
        if invalid_lock_sizes:
            shown = ', '.join(invalid_lock_sizes[:5])
            more = len(invalid_lock_sizes) - 5
            suffix = f" (+{more} more)" if more > 0 else ""
            result['errors'].append(
                f"spec_lock typography sizes must be positive finite unitless px values; "
                f"found {shown}{suffix}."
            )

        # Font families: default `font_family` plus any per-role `*_family`
        # override (title_family / body_family / emphasis_family / code_family,
        # per templates/schemas/spec_lock.schema.json). Any of these is a legitimate declared
        # value; an SVG that uses any one of them is not drifting.
        allowed_fonts = set()
        if typo:
            default_font = typo.get('font_family', '').strip()
            if default_font:
                allowed_fonts.add(self._normalize_font_stack(default_font))
            for k, v in typo.items():
                if k == 'font_family' or not k.endswith('_family'):
                    continue
                v_clean = v.strip()
                # Skip placeholder text like "same as body (omit if identical)"
                if not v_clean or v_clean.lower().startswith('same as'):
                    continue
                allowed_fonts.add(self._normalize_font_stack(v_clean))
        locked_fonts = set(allowed_fonts)
        allowed_fonts.update(prototype_fonts)

        # Sizes: declared slots are anchors. Checker cannot infer which role a
        # text node carries, so it uses the union of their ±2px bands as a cheap
        # numeric safety net; prompt rules own semantic role mapping.
        # Scan SVG for used values
        color_drifts = set()
        inherited_colors = set()
        for attr in (_PAINT_PROPERTIES or ()) if has_palette else ():
            for raw_value in self._svg_property_values(content, attr):
                normalized = raw_value.strip()
                if normalized.lower() in {'none', 'transparent'} or re.fullmatch(
                    r'url\(#[^)]+\)', normalized
                ):
                    continue
                if _BARE_HEX_VALUE_RE.fullmatch(normalized):
                    continue
                if _parse_export_color is not None:
                    val, _alpha = _parse_export_color(normalized)
                    if val is None:
                        continue
                else:
                    val = _normalize_hex_rgb(normalized)
                    if val is None:
                        continue
                if val not in allowed_colors:
                    color_drifts.add(f'#{val}')
                elif val in prototype_colors and val not in locked_colors:
                    inherited_colors.add(f'#{val}')

        font_drifts = set()
        inherited_fonts = set()
        for val in self._font_family_values(content) if locked_fonts else ():
            normalized_font = self._normalize_font_stack(val)
            if allowed_fonts and normalized_font not in allowed_fonts:
                font_drifts.add(val)
            elif (
                normalized_font in prototype_fonts
                and normalized_font not in locked_fonts
            ):
                inherited_fonts.add(val)

        size_drift_counts = self._count_undeclared_size_occurrences(
            root,
            locked_sizes=locked_sizes,
            anchor_sizes=anchor_sizes,
            prototype_sizes=prototype_sizes,
        )
        size_drifts = set(size_drift_counts)
        inherited_sizes = set()
        for val in self._effective_text_size_counts(root) if locked_sizes else ():
            if val in prototype_sizes and val not in locked_sizes:
                inherited_sizes.add(val)

        # Record in run-wide aggregation. Colors/fonts beyond the anchor set are
        # contextual values, not release issues. Generated-page sizes enforce
        # role-anchor ownership; other spec-backed locations retain review.
        fname = svg_path.name
        for v in color_drifts:
            self._anchor_value_summary['colors'][v].add(fname)
        for v in font_drifts:
            self._anchor_value_summary['fonts'][v].add(fname)
        for v in size_drifts:
            self._anchor_value_summary['sizes'][v].add(fname)

        contextual_values = {}
        if color_drifts:
            contextual_values['colors'] = sorted(color_drifts)
        if font_drifts:
            contextual_values['font_families'] = sorted(font_drifts)
        if contextual_values:
            result['info']['contextual_values'] = contextual_values

        sparse_sizes = {}
        recurring_sizes = {}
        for value, local_count in size_drift_counts.items():
            total_count = (
                self._undeclared_size_occurrences.get(value, local_count)
                if self._undeclared_size_counts_ready
                else local_count
            )
            target = (
                sparse_sizes
                if total_count <= SPARSE_UNDECLARED_FONT_SIZE_MAX_OCCURRENCES
                else recurring_sizes
            )
            target[value] = total_count

        if sparse_sizes:
            result['info']['sparse_typography_sizes'] = {
                value: count for value, count in sorted(sparse_sizes.items())
            }

        if recurring_sizes:
            shown = ', '.join(
                f"{value} ({count} occurrences)"
                for value, count in sorted(recurring_sizes.items())
            )
            size_issue = (
                f"undeclared font-size {shown} exceeds the sparse-display limit "
                f"of {SPARSE_UNDECLARED_FONT_SIZE_MAX_OCCURRENCES} occurrences"
            )
            diagnostics.record(
                result, 'warning', f"spec_lock typography-size recurrence review: {size_issue}",
                rule='typography_size_recurrence', repair_kind='layout_decision',
                metrics={
                    'occurrences_by_size': recurring_sizes,
                    'sparse_limit': SPARSE_UNDECLARED_FONT_SIZE_MAX_OCCURRENCES,
                },
                fix_hint='Compare structural text to spec_lock.md typography roles. Display accents may stay.',
            )
        inherited_parts = []
        if inherited_colors:
            inherited_parts.append(f"{len(inherited_colors)} color(s)")
        if inherited_fonts:
            inherited_parts.append(f"{len(inherited_fonts)} font-family value(s)")
        if inherited_sizes:
            inherited_parts.append(f"{len(inherited_sizes)} font-size value(s)")
        if inherited_parts:
            self._append_inherited_info(
                result,
                'spec_lock_alignment',
                f"{', '.join(inherited_parts)} come unchanged from mirror "
                "prototype and are accepted without expanding spec_lock.md",
            )

    def _find_image_sources_manifest(self, svg_path: Path) -> Path | None:
        """Locate image_sources.json for a project SVG.

        Quality checks run primarily on <project>/svg_output/*.svg, but this
        also supports SVGs checked from project root or svg_final.
        """
        # Use the same manifest as project closure, even if svg_output/images exists.
        if svg_path.parent.name in _SVG_WORK_DIR_NAMES:
            bases = (svg_path.parent.parent,)
        else:
            bases = (svg_path.parent, svg_path.parent.parent, svg_path.parent.parent.parent)
        for base in bases:
            candidate = base / 'images' / 'image_sources.json'
            if candidate.exists() or candidate.is_symlink():
                return candidate
        return None

    def _load_image_sources_manifest(
        self,
        svg_path: Path,
    ) -> Tuple[Dict, str | None, Path | None]:
        manifest_path = self._find_image_sources_manifest(svg_path)
        if manifest_path is None:
            return {}, None, None
        payload, error = self._read_image_sources_manifest(manifest_path)
        return payload, error, manifest_path

    def _read_image_sources_manifest(
        self,
        manifest_path: Path,
    ) -> Tuple[Dict, str | None]:
        """Read one provenance manifest without accepting damaged state."""
        if manifest_path in self._source_manifest_cache:
            return self._source_manifest_cache[manifest_path]
        payload, error = image_references.read_image_sources_manifest(manifest_path)
        if not error or image_references.is_regular_image_manifest(manifest_path):
            self._source_manifest_cache[manifest_path] = (payload, error)
        return payload, error

    @classmethod
    def _referenced_image_basenames(cls, root: ET.Element) -> set[str]:
        """Return external image basenames rendered by one parsed SVG."""
        filenames = set()
        working_root, _parent_by_id, images = cls._visible_image_elements(root)
        for elem in (*images, *cls._text_image_fill_images(working_root)):
            href = elem.get('href') or elem.get(f'{{{XLINK_NS}}}href')
            filename = cls._external_image_reference_basename(href or '')
            if filename:
                filenames.add(filename)
        return filenames

    @staticmethod
    def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int] | None:
        raw = hex_color.strip().lstrip('#')
        if len(raw) == 3:
            raw = ''.join(ch * 2 for ch in raw)
        if len(raw) != 6:
            return None
        try:
            return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
        except ValueError:
            return None

    @staticmethod
    def _wcag_contrast_ratio(
        rgb_a: Tuple[int, int, int],
        rgb_b: Tuple[int, int, int],
    ) -> float:
        def _rel_lum(rgb: Tuple[int, int, int]) -> float:
            channels = []
            for c in rgb:
                s = c / 255.0
                channels.append(s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4)
            return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

        la = _rel_lum(rgb_a)
        lb = _rel_lum(rgb_b)
        lighter, darker = (la, lb) if la >= lb else (lb, la)
        return (lighter + 0.05) / (darker + 0.05)

    @classmethod
    def _resolve_solid_rgb_and_alpha(
        cls,
        raw_paint: str | None,
        channel_opacity_raw: str | None,
        element_opacity: float,
    ) -> Tuple[Tuple[int, int, int] | None, float]:
        if not raw_paint:
            return None, 0.0
        paint = raw_paint.strip()
        if not paint or paint.lower() in {'none', 'transparent'} or paint.lower().startswith('url('):
            return None, 0.0
        color_alpha = 1.0
        rgb: Tuple[int, int, int] | None = None
        if _parse_export_color is not None:
            parsed_hex, parsed_alpha = _parse_export_color(paint)
            if parsed_hex:
                rgb = cls._hex_to_rgb(parsed_hex)
                color_alpha = 1.0 if parsed_alpha is None else float(parsed_alpha)
        else:
            norm = _normalize_hex_rgb(paint)
            if norm:
                rgb = cls._hex_to_rgb(norm)
        if rgb is None:
            return None, 0.0
        ch_alpha = 1.0
        if channel_opacity_raw is not None:
            try:
                val = channel_opacity_raw.strip()
                ch_alpha = float(val[:-1]) / 100.0 if val.endswith('%') else float(val)
            except ValueError:
                ch_alpha = 1.0
        eff_alpha = max(0.0, min(1.0, color_alpha * ch_alpha * element_opacity))
        return rgb, eff_alpha

    def _check_solid_background_contrast(
        self,
        root: ET.Element,
        result: Dict,
    ) -> None:
        """Emit advisory warnings when text or icons have low contrast over a deterministic solid background."""
        vb_raw = (root.get('viewBox') or '').strip()
        vb_parts = re.split(r'[\s,]+', vb_raw)
        if len(vb_parts) != 4:
            return
        try:
            vx, vy, vw, vh = (float(p) for p in vb_parts)
        except ValueError:
            return
        if vw <= 0 or vh <= 0:
            return

        canvas_box = (vx, vy, vx + vw, vy + vh)
        parent_by_id = {id(child): parent for parent in root.iter() for child in parent}
        raw_defs, dup_defs = _direct_defs_index(root)
        usable_defs = {k: v for k, v in raw_defs.items() if k not in dup_defs}
        svg_dir = Path(result['path']).parent if result.get('path') else None
        raster_cache: Dict = {}
        skip_containers = {
            'defs', 'clipPath', 'mask', 'filter', 'pattern', 'symbol',
            'metadata', 'title', 'desc', 'style', 'marker',
        }
        # Paint order. Each layer holds an opaque RGB tuple, a composite sampler, or None (unknown).
        layers: list[tuple[Callable[[float, float], bool] | None, text_containers.Bounds,
                           object]] = []
        reported_pairs: set[Tuple[str, str, str]] = set()
        warnings_added = 0
        checked_samples = 0
        skipped_unknown_bg = 0

        def _parse_translate_only(transform_str: str | None) -> Tuple[bool, float, float]:
            if not transform_str or not transform_str.strip():
                return True, 0.0, 0.0
            tx, ty = 0.0, 0.0
            rest = transform_str.strip()
            for m in re.finditer(r'translate\(\s*([^)]+)\)', rest):
                nums = re.split(r'[\s,]+', m.group(1).strip())
                if len(nums) not in {1, 2}:
                    return False, 0.0, 0.0
                try:
                    tx += float(nums[0])
                    ty += float(nums[1]) if len(nums) == 2 else 0.0
                except ValueError:
                    return False, 0.0, 0.0
            stripped = re.sub(r'translate\(\s*[^)]+\)', '', rest).strip()
            if stripped:
                return False, 0.0, 0.0
            return True, tx, ty

        def _parse_float(raw: str | None, default: float = 0.0) -> float | None:
            if raw is None or not raw.strip():
                return default
            try:
                return float(raw.strip().rstrip('px'))
            except ValueError:
                return None

        def _resolve_layer(
            index: int,
            px: float,
            py: float,
        ) -> Tuple[Tuple[int, int, int] | None, bool]:
            for idx in range(index, -1, -1):
                contains, (x1, y1, x2, y2), painter = layers[idx]
                if not (x1 <= px <= x2 and y1 <= py <= y2 and (contains is None or contains(px, py))):
                    continue
                if painter is None:
                    return None, False
                if isinstance(painter, tuple):
                    return painter, False
                return painter(px, py, lambda i=idx - 1: _resolve_layer(i, px, py))
            return None, False

        def _bg_at_point(px: float, py: float) -> Tuple[Tuple[int, int, int] | None, bool]:
            return _resolve_layer(len(layers) - 1, px, py)

        def _make_translucent_solid(
            color: Tuple[int, int, int],
            alpha: float,
        ):
            def _sample(_px: float, _py: float, resolve_below):
                below, is_bd = resolve_below()
                return (
                    (backdrop_contrast.blend_rgb(color, below, alpha), is_bd)
                    if below is not None else (None, False)
                )
            return _sample

        def _parse_opacity_factor(raw: str | None) -> float:
            if raw is None or not raw.strip():
                return 1.0
            try:
                val = raw.strip()
                parsed = float(val[:-1]) / 100.0 if val.endswith('%') else float(val)
                return max(0.0, min(1.0, parsed))
            except ValueError:
                return 1.0

        def _blend(fg: Tuple[int, int, int], bg: Tuple[int, int, int], alpha: float) -> Tuple[int, int, int]:
            return (
                int(round(alpha * fg[0] + (1.0 - alpha) * bg[0])),
                int(round(alpha * fg[1] + (1.0 - alpha) * bg[1])),
                int(round(alpha * fg[2] + (1.0 - alpha) * bg[2])),
            )

        def _rgb_hex(rgb: Tuple[int, int, int]) -> str:
            return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"

        def _walk(
            elem: ET.Element,
            tx: float,
            ty: float,
            group_opacity: float,
            in_special: bool,
            parent_bounds: Tuple[float, float, float, float] | None,
        ) -> None:
            nonlocal warnings_added, checked_samples, skipped_unknown_bg
            tag = _local_name(elem)
            if tag in skip_containers:
                return
            inline = (
                _parse_inline_style(elem.get('style'))
                if _parse_inline_style is not None
                else {}
            )
            if (inline.get('display') or elem.get('display') or '').strip().lower() == 'none':
                return
            if (inline.get('visibility') or elem.get('visibility') or '').strip().lower() == 'hidden':
                return
            op_raw = inline.get('opacity') or elem.get('opacity')
            elem_op = 1.0
            if op_raw is not None:
                try:
                    elem_op = max(0.0, min(1.0, float(op_raw.strip())))
                except ValueError:
                    elem_op = 1.0
            eff_op = group_opacity * elem_op
            if eff_op <= 0.0:
                return

            ok_tf, dtx, dty = _parse_translate_only(elem.get('transform'))
            if not ok_tf:
                if tag in {'rect', 'image', 'svg', 'circle', 'ellipse', 'path', 'polygon', 'g'}:
                    layers.append((None, parent_bounds or canvas_box, None))
                return
            ntx, nty = tx + dtx, ty + dty

            role = (elem.get('data-pptx-role') or '').strip().lower()
            # A decorative plate still changes the background of subsequent text.
            next_special = in_special or role in {'watermark', 'decoration'} or (
                elem.get('data-pptx-replace-with') is not None
                or elem.get('data-pptx-authoring') == 'preset'
            )
            next_bounds = parent_bounds
            raw_bounds = (elem.get('data-pptx-bounds') or '').strip()
            if raw_bounds:
                parts = re.split(r'[\s,]+', raw_bounds)
                if len(parts) == 4:
                    try:
                        bx, by, bw, bh = (float(p) for p in parts)
                        next_bounds = (bx, by, bx + bw, by + bh)
                    except ValueError:
                        pass

            if tag == 'rect':
                rx = _parse_float(inline.get('x') or elem.get('x'), 0.0)
                ry = _parse_float(inline.get('y') or elem.get('y'), 0.0)
                rw = _parse_float(inline.get('width') or elem.get('width'), 0.0)
                rh = _parse_float(inline.get('height') or elem.get('height'), 0.0)
                if rx is not None and ry is not None and rw and rh and rw > 0 and rh > 0:
                    box = (rx + ntx, ry + nty, rx + ntx + rw, ry + nty + rh)
                    fill_raw = _effective_presentation_value(elem, 'fill', parent_by_id) or '#000000'
                    fill_op_raw = _effective_presentation_value(elem, 'fill-opacity', parent_by_id)
                    if fill_raw.strip().lower() in {'none', 'transparent'}:
                        return
                    rgb, alpha = self._resolve_solid_rgb_and_alpha(fill_raw, fill_op_raw, eff_op)
                    if not elem.get('clip-path'):
                        if rgb is not None:
                            if alpha <= 0.01:
                                return
                            if alpha >= 0.99:
                                layers.append((None, box, rgb))
                            else:
                                layers.append((None, box, _make_translucent_solid(rgb, alpha)))
                            return
                        rect_op = eff_op * _parse_opacity_factor(fill_op_raw)
                        grad_sampler = backdrop_contrast.parse_gradient_sampler(
                            fill_raw, rect_op, box, usable_defs, self._resolve_solid_rgb_and_alpha,
                        )
                        if grad_sampler is not None:
                            layers.append((None, box, grad_sampler))
                            return
                    layers.append((None, box, None))
                return

            if tag in {'image', 'svg'} and elem is not root:
                ix = _parse_float(inline.get('x') or elem.get('x'), 0.0)
                iy = _parse_float(inline.get('y') or elem.get('y'), 0.0)
                iw = _parse_float(inline.get('width') or elem.get('width'), 0.0)
                ih = _parse_float(inline.get('height') or elem.get('height'), 0.0)
                if ix is not None and iy is not None and iw and ih and iw > 0 and ih > 0:
                    box = (ix + ntx, iy + nty, ix + ntx + iw, iy + nty + ih)
                    if (
                        tag == 'image'
                        and not elem.get('clip-path')
                        and self._has_background_role(elem, parent_by_id, root)
                    ):
                        img_sampler = backdrop_contrast.build_raster_backdrop_sampler(
                            elem, box, eff_op, svg_dir, raster_cache,
                        )
                        layers.append((None, box, img_sampler))
                    else:
                        layers.append((None, box, None))
                return

            if tag == 'circle':
                cx = _parse_float(inline.get('cx') or elem.get('cx'), 0.0)
                cy = _parse_float(inline.get('cy') or elem.get('cy'), 0.0)
                r = _parse_float(inline.get('r') or elem.get('r'), 0.0)
                if cx is not None and cy is not None and r and r > 0:
                    fill_raw = (_effective_presentation_value(elem, 'fill', parent_by_id) or '#000000').strip().lower()
                    if fill_raw not in {'none', 'transparent'}:
                        layers.append((None, (cx + ntx - r, cy + nty - r, cx + ntx + r, cy + nty + r), None))
                return

            if tag == 'ellipse':
                cx = _parse_float(inline.get('cx') or elem.get('cx'), 0.0)
                cy = _parse_float(inline.get('cy') or elem.get('cy'), 0.0)
                rx = _parse_float(inline.get('rx') or elem.get('rx'), 0.0)
                ry = _parse_float(inline.get('ry') or elem.get('ry'), 0.0)
                if cx is not None and cy is not None and rx and ry and rx > 0 and ry > 0:
                    fill_raw = (_effective_presentation_value(elem, 'fill', parent_by_id) or '#000000').strip().lower()
                    if fill_raw not in {'none', 'transparent'}:
                        layers.append((None, (cx + ntx - rx, cy + nty - ry, cx + ntx + rx, cy + nty + ry), None))
                return

            if tag in {'path', 'polygon'}:
                fill_raw = (_effective_presentation_value(elem, 'fill', parent_by_id) or '#000000').strip().lower()
                if fill_raw not in {'none', 'transparent'}:
                    if tag == 'polygon':
                        nums = [float(n) for n in re.findall(r'-?\d+(?:\.\d+)?', elem.get('points') or '')]
                        if len(nums) >= 6:
                            xs = [nums[i] + ntx for i in range(0, len(nums) - 1, 2)]
                            ys = [nums[i + 1] + nty for i in range(0, len(nums) - 1, 2)]
                            layers.append((None, (min(xs), min(ys), max(xs), max(ys)), None))
                        else:
                            layers.append((None, next_bounds or canvas_box, None))
                    else:
                        fill_op = _effective_presentation_value(elem, 'fill-opacity', parent_by_id)
                        rgb, alpha = self._resolve_solid_rgb_and_alpha(fill_raw, fill_op, eff_op)
                        if rgb is None or alpha < 0.99 or any(
                            (_effective_presentation_value(elem, attr, parent_by_id) or 'none') != 'none'
                            for attr in ('clip-path', 'mask', 'filter')
                        ):
                            layers.append((None, next_bounds or canvas_box, None))
                            return
                        try:
                            import pathops
                            from svg_to_pptx.drawingml.paths import (
                                normalize_path_commands,
                                parse_svg_path,
                                path_commands_to_pathops,
                                svg_path_to_absolute,
                            )

                            commands = svg_path_to_absolute(parse_svg_path(elem.get('d', '')))
                            path = path_commands_to_pathops(normalize_path_commands(commands), pathops)
                            if _effective_presentation_value(elem, 'fill-rule', parent_by_id) == 'evenodd':
                                path.fillType = pathops.FillType.EVEN_ODD
                            x0, y0, x1, y1 = path.bounds
                        except (ImportError, TypeError, ValueError, OverflowError):
                            layers.append((None, next_bounds or canvas_box, None))
                            return
                        bounds = (x0 + ntx, y0 + nty, x1 + ntx, y1 + nty)
                        layers.append((lambda x, y: path.contains((x - ntx, y - nty)), bounds, rgb))
                return

            if tag == 'use' and elem.get('data-icon') is not None:
                if next_special or warnings_added >= 5:
                    return
                if preserves_icon_color(elem):
                    return
                ux = _parse_float(elem.get('x'), 0.0)
                uy = _parse_float(elem.get('y'), 0.0)
                size = _parse_float(elem.get('size'), 24.0)
                uw = _parse_float(elem.get('width'), size)
                uh = _parse_float(elem.get('height'), size)
                if ux is None or uy is None or not uw or not uh:
                    return
                bg, is_bd = _bg_at_point(ux + ntx + uw / 2.0, uy + nty + uh / 2.0)
                if bg is None:
                    skipped_unknown_bg += 1
                    return
                checked_samples += 1
                fill_raw = inline.get('fill') or elem.get('fill') or _effective_presentation_value(elem, 'fill', parent_by_id)
                fill_op_raw = inline.get('fill-opacity') or elem.get('fill-opacity')
                fg, alpha = self._resolve_solid_rgb_and_alpha(fill_raw, fill_op_raw, eff_op)
                if fg is None or alpha < 0.35:
                    return
                eff_fg = _blend(fg, bg, alpha) if alpha < 0.99 else fg
                ratio = self._wcag_contrast_ratio(eff_fg, bg)
                if round(ratio, 2) < 3.0:
                    key = ('icon', _rgb_hex(eff_fg), _rgb_hex(bg))
                    if key not in reported_pairs:
                        reported_pairs.add(key)
                        warnings_added += 1
                        surface = 'backdrop' if is_bd else 'solid background'
                        result['warnings'].append(
                            f"Low contrast on {surface} for icon {elem.get('data-icon')}: "
                            f"fg {_rgb_hex(eff_fg)} on bg {_rgb_hex(bg)} ({ratio:.2f}:1 < 3.0:1)"
                        )
                return

            if tag == 'text':
                if next_special or warnings_added >= 5:
                    return
                text_content = ''.join(elem.itertext()).strip()
                if not text_content:
                    return
                tx_pos = _parse_float(elem.get('x'), 0.0)
                ty_pos = _parse_float(elem.get('y'), 0.0)
                fs_raw = _effective_presentation_value(elem, 'font-size', parent_by_id) or '16'
                fs = _parse_float(fs_raw, 16.0)
                if tx_pos is None or ty_pos is None or not fs or fs <= 0:
                    return
                bg, is_bd = _bg_at_point(tx_pos + ntx, ty_pos + nty - 0.35 * fs)
                if bg is None:
                    skipped_unknown_bg += 1
                    return
                checked_samples += 1
                surface = 'backdrop' if is_bd else 'solid background'
                fw_raw = (_effective_presentation_value(elem, 'font-weight', parent_by_id) or 'normal').strip().lower()
                is_bold = fw_raw == 'bold' or (fw_raw.isdigit() and int(fw_raw) >= 600)
                min_ratio = 3.0 if (fs >= 24.0 or (is_bold and fs >= 18.66)) else 4.5

                def _uses_parent_fill(node: ET.Element, *, is_root: bool = True) -> bool:
                    if not is_root:
                        node_inline = (
                            _parse_inline_style(node.get('style'))
                            if _parse_inline_style is not None
                            else {}
                        )
                        if 'fill' in node_inline or node.get('fill') is not None:
                            return False
                    if (node.text or '').strip():
                        return True
                    for sub in node:
                        if _uses_parent_fill(sub, is_root=False):
                            return True
                        if (sub.tail or '').strip():
                            return True
                    return False

                if _uses_parent_fill(elem):
                    fill_raw = _effective_presentation_value(elem, 'fill', parent_by_id) or '#000000'
                    fill_op_raw = _effective_presentation_value(elem, 'fill-opacity', parent_by_id)
                    fg, alpha = self._resolve_solid_rgb_and_alpha(fill_raw, fill_op_raw, eff_op)
                    if fg is not None and alpha >= 0.35:
                        eff_fg = _blend(fg, bg, alpha) if alpha < 0.99 else fg
                        ratio = self._wcag_contrast_ratio(eff_fg, bg)
                        if round(ratio, 2) < min_ratio:
                            key = ('text', _rgb_hex(eff_fg), _rgb_hex(bg))
                            if key not in reported_pairs:
                                reported_pairs.add(key)
                                warnings_added += 1
                                snippet = text_content[:24] + ('…' if len(text_content) > 24 else '')
                                result['warnings'].append(
                                    f"Low contrast on {surface} for text \"{snippet}\" "
                                    f"({fs:g}px): fg {_rgb_hex(eff_fg)} on bg {_rgb_hex(bg)} "
                                    f"({ratio:.2f}:1 < {min_ratio:.1f}:1)"
                                )
                for child in elem.iter():
                    if child is elem or _local_name(child) != 'tspan' or warnings_added >= 5:
                        continue
                    child_text = ''.join(child.itertext()).strip()
                    if not child_text:
                        continue
                    child_inline = (
                        _parse_inline_style(child.get('style'))
                        if _parse_inline_style is not None
                        else {}
                    )
                    if 'fill' not in child_inline and child.get('fill') is None:
                        continue
                    c_fs = _parse_float(
                        _effective_presentation_value(child, 'font-size', parent_by_id) or str(fs),
                        fs,
                    ) or fs
                    c_fw = (_effective_presentation_value(child, 'font-weight', parent_by_id) or fw_raw).strip().lower()
                    c_bold = c_fw == 'bold' or (c_fw.isdigit() and int(c_fw) >= 600)
                    c_min = 3.0 if (c_fs >= 24.0 or (c_bold and c_fs >= 18.66)) else 4.5
                    c_fill = _effective_presentation_value(child, 'fill', parent_by_id)
                    c_op = _effective_presentation_value(child, 'fill-opacity', parent_by_id)
                    c_fg, c_alpha = self._resolve_solid_rgb_and_alpha(c_fill, c_op, eff_op)
                    if c_fg is not None and c_alpha >= 0.35:
                        eff_cfg = _blend(c_fg, bg, c_alpha) if c_alpha < 0.99 else c_fg
                        c_ratio = self._wcag_contrast_ratio(eff_cfg, bg)
                        if round(c_ratio, 2) < c_min:
                            key = ('text', _rgb_hex(eff_cfg), _rgb_hex(bg))
                            if key not in reported_pairs:
                                reported_pairs.add(key)
                                warnings_added += 1
                                snippet = child_text[:24] + ('…' if len(child_text) > 24 else '')
                                result['warnings'].append(
                                    f"Low contrast on {surface} for text \"{snippet}\" "
                                    f"({c_fs:g}px): fg {_rgb_hex(eff_cfg)} on bg {_rgb_hex(bg)} "
                                    f"({c_ratio:.2f}:1 < {c_min:.1f}:1)"
                                )
                return

            for child in elem:
                _walk(child, ntx, nty, eff_op, next_special, next_bounds)

        for child in root:
            _walk(child, 0.0, 0.0, 1.0, False, None)
        result.setdefault('info', {})['contrast_coverage'] = {
            'checked': checked_samples,
            'skipped_unknown_bg': skipped_unknown_bg,
        }

    def _check_sourced_image_attribution(
        self,
        root: ET.Element,
        svg_path: Path,
        result: Dict,
    ):
        """Require visible credit text for attribution-required web images.

        image_search.py records the legal tier in images/image_sources.json;
        Executor must render compact credit text into the SVG. This check
        binds each credit to the referenced image's author and license instead
        of accepting one generic deck-level CC token.
        """
        manifest, error, manifest_path = self._load_image_sources_manifest(svg_path)
        if error:
            if (
                manifest_path is not None
                and manifest_path not in self._source_manifest_errors_reported
            ):
                result['errors'].append(
                    f"Invalid image source manifest: {error}"
                )
                self._source_manifest_errors_reported.add(manifest_path)
            return

        items = manifest.get('items') or []
        if not items:
            return

        credit_blocks = self._visible_svg_text_blocks(root)
        referenced_filenames = self._referenced_image_basenames(root)

        for item in items:
            if not item.get('attribution_required') and item.get('license_tier') != 'attribution-required':
                continue

            filename = str(item.get('filename') or '')
            if not filename or filename not in referenced_filenames:
                continue

            license_name = str(item.get('license_name') or '').upper()
            # Only a Creative Commons licence has a token the credit must
            # repeat; a publisher's own source-credit terms bind the credit to
            # the author/source name alone.
            if 'CC' in license_name or 'CREATIVE COMMONS' in license_name:
                license_token = 'CC BY-SA' if 'BY-SA' in license_name else 'CC BY'
            else:
                license_token = None
            author = str(item.get('author') or '').strip()
            has_credit = bool(author) and any(
                author.casefold() in block.casefold()
                and (license_token is None or license_token in block.upper())
                for block in credit_blocks
            )
            if not has_credit:
                expected = f"{author or 'unknown author'}"
                if license_token:
                    expected += f"; {license_token}"
                result['errors'].append(
                    f"Missing image-specific inline attribution for sourced "
                    f"image {filename} ({expected}). Add compact author + "
                    f"license credit per references/image-searcher.md §7."
                )

    @classmethod
    def _visible_svg_text_blocks(cls, root: ET.Element, *, preserve_lines: bool = False) -> List[str]:
        """Return rendered text blocks, excluding hidden/non-visual content."""
        working_root, parent_by_id = cls._expanded_svg_tree(root)

        def fragments(node: ET.Element):
            if cls._is_hidden_element(node, parent_by_id) or cls._has_zero_opacity(node, parent_by_id):
                return
            painted = not cls._is_invisible_text_paint(node, parent_by_id, check_color_alpha=True)
            if painted and node.text:
                yield node.text
            rows = node.get('data-pptx-text-model') in {'lines', 'paragraphs'}
            for child in node:
                if _local_name(child) in {'tspan', 'a'}:
                    if rows or cls._is_line_tspan(child):
                        yield '\n'
                    yield from fragments(child)
                if painted and child.tail:
                    yield child.tail

        blocks: List[str] = []
        for element in working_root.iter(f'{{{SVG_NS}}}text'):
            if cls._has_non_visual_ancestor(element, working_root, parent_by_id):
                continue
            if preserve_lines:
                text = ''.join(fragments(element)).strip()
            else:
                text = re.sub(r'\s+', ' ', ' '.join(fragments(element))).strip()
            if text:
                blocks.append(text)
        return blocks

    @staticmethod
    def _normalize_size(value: str) -> str:
        """Normalize a font-size value for drift comparison.

        Unit-bearing SVG values are reported as errors before drift checking.
        The legacy `px` strip remains to avoid a duplicate drift warning after
        the hard error has already identified the unit problem.
        """
        v = value.strip().lower()
        if v.endswith('px'):
            v = v[:-2].strip()
        return v

    @staticmethod
    def _normalize_font_stack(stack: str) -> str:
        """Normalize a font-family stack for comparison: split on commas, strip
        quotes / whitespace, lowercase, rejoin. Collapses cosmetic differences
        (comma spacing, single vs double quotes, case) so that
        `Consolas,'Courier New',monospace` matches `Consolas, "Courier New", monospace`."""
        parts = [p.strip().strip('"\'').lower() for p in stack.split(',')]
        return ','.join(p for p in parts if p)

    def _categorize_issue(self, error_msg: str) -> str:
        """Categorize issue type"""
        if 'Invalid XML' in error_msg:
            return 'XML well-formedness'
        elif 'viewBox' in error_msg:
            return 'viewBox issues'
        elif 'foreignObject' in error_msg:
            return 'foreignObject'
        elif 'paint' in error_msg.lower() or 'color value' in error_msg.lower():
            return 'Paint issues'
        elif 'font' in error_msg.lower():
            return 'Font issues'
        else:
            return 'Other'

    def _configure_prototype_context(
        self,
        target_path: Path,
        svg_files: List[Path],
    ) -> None:
        """Map generated pages to selected prototypes for inherited diagnostics."""
        self._prototype_by_output = {}
        self._active_prototype_path = None
        self._active_template_reuse_scope = None
        self._source_import_summary = {
            'warning_count': 0,
            'by_code': {},
        }
        if (
            self.template_mode
            or self.quick_generate
            or _load_pptx_structure_lock is None
        ):
            return
        project_path = self._resolve_project_path(target_path)
        try:
            structure_lock = _load_pptx_structure_lock(project_path)
        except (_TemplateStructureError, OSError):
            # The project-level structure gate reports the actionable parser
            # error. Inherited classification is optional and stays silent.
            return
        if structure_lock is None:
            return
        self._active_template_reuse_scope = getattr(
            structure_lock,
            'template_reuse_scope',
            None,
        )
        references = {
            reference.slide_num: reference.svg_path
            for reference in structure_lock.prototypes
        }
        if target_path.is_file():
            sibling_files = discover_slide_svgs(target_path.parent)
            resolved_target = target_path.resolve()
            slide_num = next(
                (
                    index
                    for index, sibling in enumerate(sibling_files, start=1)
                    if sibling.resolve() == resolved_target
                ),
                1,
            )
            prototype = references.get(slide_num)
            if prototype is not None:
                self._prototype_by_output[resolved_target] = prototype.resolve()
        else:
            for slide_num, svg_path in enumerate(svg_files, start=1):
                prototype = references.get(slide_num)
                if prototype is not None:
                    self._prototype_by_output[svg_path.resolve()] = prototype.resolve()

        if self._active_template_reuse_scope not in {'mirror', 'layout'}:
            return
        manifest_path = (
            project_path / 'templates' / 'template_execution_manifest.json'
        )
        try:
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return
        if manifest.get('schema') != 'ppt-master.template-execution-manifest.v1':
            return
        source_import = manifest.get('source_import')
        if isinstance(source_import, dict):
            self._source_import_summary = source_import

    def check_directory(self, directory: str, expected_format: str = None) -> List[Dict]:
        """
        Check all SVG files in a directory

        Args:
            directory: Directory path
            expected_format: Expected canvas format

        Returns:
            List of check results
        """
        dir_path = Path(directory)
        self._has_incomplete_page_roster = False
        self._structured_native_slots: list[str] = []
        self._undeclared_size_occurrences = Counter()
        self._undeclared_size_counts_ready = False

        if not dir_path.exists():
            self.input_error(f"Directory does not exist: {directory}")
            return []

        # Brand and Style workspaces have no SVG roster. Validate their
        # portable contracts through the same authority used by library
        # registration, while keeping project scope independent of global
        # indexes and directory names.
        if self.template_mode and dir_path.is_dir():
            nested = dir_path / 'templates'
            spec_dir = nested if _template_spec_paths(nested) else dir_path
            specs = _template_spec_paths(spec_dir)
            bare = [spec for spec in specs if spec.name == 'design_spec.md']
            qualified = [spec for spec in specs if spec.name != 'design_spec.md']
            if bare and qualified:
                self._template_issues.append((
                    'error',
                    'spec_naming',
                    'design_spec.md and design_spec.<kind>.<id>.md cannot share '
                    f'{spec_dir}; rename the bare spec to its kind-qualified name',
                ))
                return self.results
            try:
                from register_template import (
                    SpecParseError,
                    _read_spec,
                    validate_deck_sections,
                    validate_qualified_spec_identity,
                )
                for spec in qualified:
                    validate_qualified_spec_identity(spec)
            except ImportError as exc:
                self._template_issues.append((
                    'error',
                    'spec_naming',
                    f'Qualified Design Spec validator could not be imported: {exc}',
                ))
                return self.results
            except (OSError, SpecParseError) as exc:
                self._template_issues.append((
                    'error',
                    'spec_naming',
                    str(exc),
                ))
                return self.results
            declared_kinds = [
                kind
                for spec in qualified
                for kind in [_spec_declared_kind(spec)]
                if kind is not None
            ]
            duplicate_kinds = sorted({
                kind for kind in declared_kinds
                if declared_kinds.count(kind) > 1
            })
            if duplicate_kinds:
                self._template_issues.append((
                    'error',
                    'spec_naming',
                    f'{spec_dir} declares the same kind more than once: '
                    + ', '.join(duplicate_kinds),
                ))
                return self.results
            active_roster_spec = _roster_spec_path(spec_dir)
            if active_roster_spec and _spec_declared_kind(active_roster_spec) == 'deck':
                try:
                    metadata, body = _read_spec(active_roster_spec)
                    validate_deck_sections(metadata or {}, body, allow_skeleton=True)
                except (OSError, SpecParseError) as exc:
                    self._template_issues.append(('error', 'deck_contract', str(exc)))
            shadowed_deck_specs = [
                spec
                for spec in _roster_spec_paths(spec_dir)
                if spec != active_roster_spec
                and _spec_declared_kind(spec) == 'deck'
            ]
            for spec in shadowed_deck_specs:
                try:
                    from register_template import (
                        SpecParseError,
                        validate_shadowed_deck_spec,
                    )
                    declared_pages = self._extract_spec_roster(
                        spec.read_text(encoding='utf-8')
                    )
                    validate_shadowed_deck_spec(spec, declared_pages)
                except ImportError as exc:
                    self._template_issues.append((
                        'error',
                        'deck_contract',
                        f'Shadowed Deck validator could not be imported: {exc}',
                    ))
                    return self.results
                except (OSError, SpecParseError) as exc:
                    self._template_issues.append((
                        'error',
                        'deck_contract',
                        str(exc),
                    ))
                    return self.results
            roster_free = [
                (spec, kind)
                for spec in _template_spec_paths(spec_dir)
                for kind in [_spec_declared_kind(spec)]
                if kind in {'brand', 'style'}
            ]
            for spec, spec_kind in roster_free:
                self._spec_only_template_kind = spec_kind
                self.summary['total'] += 1
                spec_valid = True
                pretty_kind = spec_kind.title()
                print(
                    f"[INFO] {pretty_kind} spec detected "
                    f"({spec.name}) — "
                    f"validating its portable workspace contract."
                )
                workspace_root = (
                    spec.parent.parent
                    if spec.parent.name == 'templates'
                    else spec.parent
                )
                try:
                    from register_template import (
                        SpecParseError,
                        validate_brand_workspace,
                        validate_style_workspace,
                    )
                    validator = {
                        'brand': validate_brand_workspace,
                        'style': validate_style_workspace,
                    }[spec_kind]
                    validator(workspace_root)
                except ImportError as exc:
                    spec_valid = False
                    self._template_issues.append((
                        'error',
                        f'{spec_kind}_contract',
                        f"{pretty_kind} schema validator could not be imported: {exc}",
                    ))
                except (OSError, SpecParseError) as exc:
                    spec_valid = False
                    self._template_issues.append((
                        'error',
                        f'{spec_kind}_contract',
                        str(exc),
                    ))
                if spec_valid:
                    self.summary['passed'] += 1
            # A roster-bearing Layout/Deck spec may sit beside those in one
            # project workspace; only then does SVG validation still apply.
            if roster_free and _roster_spec_path(spec_dir) is None:
                return self.results

        # Find all SVG files
        if dir_path.is_file():
            svg_files = [dir_path]
        else:
            if self.template_mode:
                # Template directories live at templates/{layouts,decks}/<id>/.
                svg_files = discover_slide_svgs(dir_path)
            else:
                svg_output = dir_path / \
                    'svg_output' if (
                        dir_path / 'svg_output').exists() else dir_path
                svg_files = discover_slide_svgs(svg_output)

        if not svg_files:
            self.input_error(f"No SVG files found in: {directory}")
            return []

        self._active_slide_count = len(svg_files)

        self._configure_prototype_context(dir_path, svg_files)
        if not self.template_mode:
            self._prepare_undeclared_size_occurrences(svg_files)

        directory_expected_viewbox: str | None = None
        directory_expected_label = "the first SVG canvas"
        directory_lock_has_canvas = False
        if self.template_mode:
            template_viewbox = _declared_template_canvas_viewbox(dir_path)
            if template_viewbox:
                directory_expected_viewbox = template_viewbox
                directory_expected_label = "design_spec canvas_viewbox"
            else:
                directory_expected_viewbox = ""
                directory_expected_label = "design_spec canvas_viewbox"
        if expected_format is None and directory_expected_viewbox is None:
            lock = (
                None
                if self.template_mode
                else self._get_spec_lock(svg_files[0])
            )
            if lock is not None:
                if 'canvas' in lock:
                    directory_lock_has_canvas = True
                    locked_viewbox = lock.get('canvas', {}).get('viewBox')
                    if locked_viewbox:
                        directory_expected_viewbox = locked_viewbox
                        directory_expected_label = "spec_lock canvas"
                else:
                    directory_expected_viewbox = ""
                    directory_expected_label = "spec_lock canvas"
            if (
                directory_expected_viewbox is None
                and not directory_lock_has_canvas
            ):
                for svg_file in svg_files:
                    try:
                        root = ET.parse(svg_file).getroot()
                        first_canvas = parse_project_viewbox(
                            root.get('viewBox'),
                            context=f"{svg_file.name} root viewBox",
                        )
                    except (OSError, ET.ParseError, CanvasContractError):
                        continue
                    directory_expected_viewbox = first_canvas.canonical
                    directory_expected_label = f"first SVG {svg_file.name}"
                    break

        if self.scan_banner:
            print(f"\n[SCAN] Checking {len(svg_files)} SVG file(s)...\n")

        for svg_file in svg_files:
            self._active_prototype_path = self._prototype_by_output.get(
                svg_file.resolve()
            )
            result = self.check_file(
                str(svg_file),
                expected_format,
                expected_viewbox=directory_expected_viewbox,
                expected_viewbox_label=directory_expected_label,
            )
            self._print_result(result)

        if self.template_mode:
            check_structure = _template_structure_checks_enabled(dir_path)
            if check_structure:
                self._check_pptx_structure_contract(dir_path, svg_files)
            if dir_path.is_dir():
                self._check_template_contract(
                    dir_path,
                    svg_files,
                    check_structure=check_structure,
                )
        elif _CHECK_PPTX_STRUCTURED_PROJECT:
            self._check_pptx_structure_contract(dir_path, svg_files)
        if not self.template_mode and dir_path.is_dir():
            if not self.quick_generate:
                self._check_animation_config_contract(dir_path)
            self._check_illustration_resource_contract(dir_path)
        if self.quick_generate and validate_slide_numbers is not None:
            project = self._resolve_project_path(dir_path)
            if project not in self._communication_traced_projects and (dir_path.is_dir() or self.partial_roster):
                self._communication_traced_projects.add(project)
                roster = svg_files if dir_path.is_dir() else discover_slide_svgs(dir_path.parent)
                self._communication_trace_issues.extend(
                    ('error', message)
                    for message in validate_slide_numbers(roster, partial_roster=self.partial_roster)
                )
        if (
            not self.template_mode
            and not self.quick_generate
            and validate_communication_trace is not None
        ):
            project_path = self._resolve_project_path(dir_path)
            if project_path not in self._communication_traced_projects:
                self._communication_traced_projects.add(project_path)
                spec = project_path / 'design_spec.md'
                try:
                    if not self.partial_roster and spec.is_file() and uses_compiled_lock(
                        project_path, spec.read_text(encoding='utf-8-sig')
                    ):
                        errors, _ = validate_project_artifacts(project_path)
                    else:
                        errors = validate_communication_trace(project_path)
                except (OSError, UnicodeError) as exc:
                    errors = [f"Cannot read {spec}: {exc}"]
                self._communication_trace_issues.extend(('error', message) for message in errors)
                if validate_outline_roster is not None:
                    self._communication_trace_issues.extend(
                        ('error', message)
                        for message in validate_outline_roster(project_path, partial_roster=self.partial_roster)
                    )
                if not self.partial_roster and validate_outline_hyperlinks is not None:
                    self._communication_trace_issues.extend(
                        ('error', message)
                        for message in validate_outline_hyperlinks(project_path)
                    )
                if (
                    not self.partial_roster
                    and _reconcile_design_spec_native_ready is not None
                ):
                    spec_path = project_path / 'design_spec.md'
                    if spec_path.is_file():
                        try:
                            spec_text = spec_path.read_text(encoding='utf-8')
                        except OSError:
                            spec_text = ''
                        self._communication_trace_issues.extend(
                            ('error', message)
                            for message in _reconcile_design_spec_native_ready(
                                spec_text,
                                svg_files,
                                require_declared_slides=True,
                            )
                        )
                        if _design_spec_missing_native_ready_warnings is not None:
                            self._communication_trace_issues.extend(
                                ('warning', message)
                                for message in _design_spec_missing_native_ready_warnings(
                                    spec_text,
                                )
                            )
        if not self.template_mode and dir_path.is_dir():
            self._check_deck_visual_craft()
        return self.results

    def _check_pptx_structure_contract(
        self,
        target_path: Path,
        svg_files: List[Path],
    ) -> None:
        """Validate the all-page structured lock and reusable contracts."""
        if self.quick_generate:
            if (
                _parse_optional_layout_slides is None
                or _TemplateStructureError is None
            ):
                self._pptx_structure_issues.append((
                    'error',
                    'Quick Mode PPTX structure inference is unavailable because '
                    'the template_structure module could not be imported.',
                ))
                return
            try:
                specs = _parse_optional_layout_slides(svg_files)
            except _TemplateStructureError as exc:
                self._pptx_structure_issues.append(('error', str(exc)))
                return
            if specs is None:
                project_path = self._resolve_project_path(target_path)
                install_path = project_path / 'template_install.json'
                if install_path.is_file():
                    try:
                        install_data = json.loads(install_path.read_text(encoding='utf-8'))
                    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                        install_data = None
                    roster = install_data.get('active_roster') if isinstance(install_data, dict) else None
                    if (
                        isinstance(roster, dict)
                        and isinstance(roster.get('kind'), str)
                        and roster.get('kind') in {'layout', 'deck'}
                        and isinstance(roster.get('files'), list)
                        and roster.get('files')
                    ):
                        self._pptx_structure_issues.append((
                            'warning',
                            f"Unless visual-only reuse was explicitly requested, use the structured {roster['kind']} "
                            "template roster from template_install.json. All Quick Mode SVGs omit Master/Layout "
                            "metadata and will export flat (1 layout).",
                        ))
                return
            self._structured_native_slots = sorted({
                str(item.placeholder) for spec in specs for item in spec.placeholders
                if item.placeholder in {'chart', 'table'}
            })
            self._pptx_structure_issues.extend(
                ('error', message)
                for message in self._shared_fixed_layer_errors(specs)
            )
            self._pptx_structure_issues.extend(
                ('warning', message)
                for message in self._duplicate_layout_key_warnings(specs)
            )
            return
        project_path = self._resolve_project_path(target_path)
        standard_project = bool(
            not self.template_mode
            and (project_path / 'svg_output').is_dir()
        )
        declared_mode = (
            _declared_pptx_structure_mode(project_path)
            if standard_project
            else None
        )
        implicit_flat = bool(standard_project) and not declared_mode
        if implicit_flat:
            self._pptx_structure_issues.append((
                'warning',
                'spec_lock.md declares no pptx_structure.mode; the project is '
                'treated as mode: flat, matching the exporter default. Declare '
                'mode: flat explicitly, or mode: structured for a deck/layout '
                'template.',
            ))
            declared_mode = 'flat'
        if (
            standard_project and declared_mode in {'flat', 'structured'}
            and project_path not in self._theme_checked_projects
        ):
            self._theme_checked_projects.add(project_path)
            self._pptx_structure_issues.extend(
                ('error', message)
                for message in _generated_theme_contract_errors(project_path)
            )
        if standard_project and declared_mode == 'flat':
            if (
                _load_pptx_structure_lock is None
                or _TemplateStructureError is None
            ):
                self._pptx_structure_issues.append((
                    'error',
                    'Flat PPTX project validation is unavailable because the '
                    'template_structure module could not be imported.',
                ))
                return
            try:
                structure_lock = _load_pptx_structure_lock(project_path)
            except _TemplateStructureError as exc:
                self._pptx_structure_issues.append(('error', str(exc)))
                return
            if structure_lock is None and implicit_flat:
                return
            if structure_lock is None or structure_lock.mode != 'flat':
                self._pptx_structure_issues.append((
                    'error',
                    'spec_lock.md must contain one complete '
                    'pptx_structure.mode: flat contract.',
                ))
            return
        has_metadata = False
        for svg_path in svg_files:
            try:
                root = ET.parse(svg_path).getroot()
            except (OSError, ET.ParseError):
                continue
            if any(
                elem.get(attr) is not None
                for elem in root.iter()
                for attr in _PPTX_STRUCTURE_ATTRS
            ):
                has_metadata = True
                break

        if not standard_project and not self.template_mode and not has_metadata:
            return
        if (
            _load_pptx_structure_lock is None
            or _parse_template_structure_slide is None
            or _parse_template_structure_slides is None
            or _structure_subtree_signature is None
            or _template_lock_errors is None
            or _TemplateStructureError is None
        ):
            self._pptx_structure_issues.append((
                'error',
                'Structured PPTX project validation is unavailable because the '
                'template_structure module could not be imported.',
            ))
            return

        if self.template_mode:
            try:
                specs = _parse_template_structure_slides(svg_files)
            except _TemplateStructureError as exc:
                self._pptx_structure_issues.append(('error', str(exc)))
                return
            self._pptx_structure_issues.extend(
                ('error', message)
                for message in self._shared_fixed_layer_errors(specs)
            )
            self._pptx_structure_issues.extend(
                ('warning', message)
                for message in self._duplicate_layout_key_warnings(specs)
            )
            return

        if standard_project and declared_mode != 'structured':
            self._pptx_structure_issues.append((
                'error',
                'release SVG projects require spec_lock.md pptx_structure.mode: '
                'flat (free design / brand-only) or structured (deck/layout '
                f'template); found {declared_mode!r}. Create a template '
                'workspace through skills/ppt-master/workflows/create-template.md '
                'before generating structured SVG pages. Existing PPTX/SVG files '
                'are not upgraded in place.',
            ))
            return

        try:
            structure_lock = _load_pptx_structure_lock(project_path)
        except _TemplateStructureError as exc:
            self._pptx_structure_issues.append(('error', str(exc)))
            return
        if structure_lock is None or structure_lock.mode != 'structured':
            self._pptx_structure_issues.append((
                'error',
                'spec_lock.md must contain one complete '
                'pptx_structure.mode: structured contract.',
            ))
            return
        complete_roster = target_path.is_dir()
        try:
            if not complete_roster and target_path.is_file():
                sibling_files = discover_slide_svgs(target_path.parent)
                resolved_target = target_path.resolve()
                slide_num = next(
                    (
                        index
                        for index, sibling in enumerate(sibling_files, start=1)
                        if sibling.resolve() == resolved_target
                    ),
                    1,
                )
                specs = [
                    _parse_template_structure_slide(target_path, slide_num)
                ]
            else:
                specs = _parse_template_structure_slides(svg_files)
        except _TemplateStructureError as exc:
            self._pptx_structure_issues.append(('error', str(exc)))
            return

        dependency_specs = list(specs)
        try:
            # Use the exporter's registered dependencies, including explicitly
            # retained prototypes which have no public page in this deck.
            definition_files = _structured_layout_definition_files(specs, structure_lock)
            dependency_specs.extend(
                _parse_template_structure_slide(path, len(specs) + index)
                for index, path in enumerate(definition_files, start=1)
            )
        except _TemplateStructureError as exc:
            if complete_roster:
                self._pptx_structure_issues.append(('error', str(exc)))
        self._structured_native_slots = sorted({
            str(item.placeholder)
            for spec in dependency_specs
            for item in spec.placeholders
            if item.placeholder in {'chart', 'table'}
        })
        if complete_roster:
            actual_slides = {spec.slide_num for spec in specs}
            expected_slides = {
                reference.slide_num
                for reference in structure_lock.layouts
            }
            expected_slides.update(
                reference.slide_num
                for reference in structure_lock.prototypes
            )
            self._has_incomplete_page_roster = bool(
                expected_slides - actual_slides
            )
            self._pptx_structure_issues.extend(
                ('error', message)
                for message in _template_lock_errors(specs, structure_lock)
            )
        else:
            self._pptx_structure_issues.extend(
                ('error', message)
                for message in self._partial_structure_lock_errors(
                    specs,
                    structure_lock,
                )
            )
        if _template_prototype_errors is not None:
            self._pptx_structure_issues.extend(
                ('error', message)
                for message in _template_prototype_errors(
                    specs,
                    structure_lock,
                    require_complete_roster=complete_roster,
                )
            )
        self._pptx_structure_issues.extend(
            ('error', message)
            for message in self._shared_fixed_layer_errors(specs)
        )
        self._pptx_structure_issues.extend(
            ('warning', message)
            for message in self._duplicate_layout_key_warnings(specs)
        )

    @staticmethod
    def _partial_structure_lock_errors(specs, structure_lock) -> List[str]:
        """Compare explicitly checked pages without requiring the full roster."""
        references = {
            reference.slide_num: reference
            for reference in structure_lock.layouts
        }
        master_names = {
            master.master_key: master.master_name
            for master in structure_lock.masters
        }
        definitions = {
            definition.layout_key: definition
            for definition in structure_lock.layout_definitions
        }
        errors: List[str] = []
        for spec in specs:
            page = f"P{spec.slide_num:02d}"
            reference = references.get(spec.slide_num)
            if reference is None:
                errors.append(
                    f"spec_lock.md page_pptx_layouts is missing {page}"
                )
                continue
            definition = definitions.get(reference.layout_key)
            if definition is None:
                errors.append(
                    f"spec_lock.md pptx_layouts is missing Layout "
                    f"{reference.layout_key!r}"
                )
                continue
            if spec.master_key != definition.master_key:
                errors.append(
                    f"{spec.svg_path.name}: data-pptx-master={spec.master_key!r} "
                    f"does not match spec_lock Layout {reference.layout_key!r} "
                    f"Master key {definition.master_key!r}"
                )
            if spec.layout_key != reference.layout_key:
                errors.append(
                    f"{spec.svg_path.name}: data-pptx-layout={spec.layout_key!r} "
                    f"does not match spec_lock {page} layout key "
                    f"{reference.layout_key!r}"
                )
            if spec.layout_name != definition.layout_name:
                errors.append(
                    f"{spec.svg_path.name}: data-pptx-layout-name="
                    f"{spec.layout_name!r} does not match spec_lock Layout "
                    f"{reference.layout_key!r} name {definition.layout_name!r}"
                )
            expected_master_name = master_names.get(spec.master_key)
            if expected_master_name != spec.master_name:
                errors.append(
                    f"{spec.svg_path.name}: data-pptx-master-name="
                    f"{spec.master_name!r} does not match spec_lock Master "
                    f"{spec.master_key!r} name {expected_master_name!r}"
                )
        return errors

    def _duplicate_layout_key_warnings(self, specs) -> List[str]:
        """Flag distinct layout keys whose static contracts are identical.

        Keys split by page topic over one shared skeleton compile into
        duplicate PowerPoint Layouts; the fingerprint compares the
        id-insensitive layout-layer drawing plus the placeholder contract.
        """
        prototypes: Dict[Tuple[str, str], Path] = {}
        for spec in specs:
            prototypes.setdefault(
                (getattr(spec, 'master_key', ''), spec.layout_key),
                spec.svg_path,
            )
        if len(prototypes) < 2:
            return []
        fingerprint_keys: Dict[tuple, List[str]] = {}
        for (master_key, layout_key), svg_path in prototypes.items():
            fingerprint = self._layout_contract_fingerprint(svg_path)
            if fingerprint is None:
                continue
            fingerprint_keys.setdefault(
                (master_key, fingerprint),
                [],
            ).append(layout_key)
        messages = []
        for keys in fingerprint_keys.values():
            if len(keys) < 2:
                continue
            joined = ', '.join(sorted(keys))
            messages.append(
                f"layout keys {joined} declare identical static Layout framing "
                "and placeholder contracts; they compile to duplicate Layouts. "
                "Either merge them into one reusable key (spec_lock.md "
                "pptx_layouts + each SVG root), or — when their reusable "
                "contracts genuinely differ — assign distinct explicit default "
                "placeholder bounds and/or mark only truly stable framing as "
                'data-pptx-layer="layout". Slide-local content geometry does not '
                "define a Layout. This recommendation is advisory; no change or "
                "disposition is required."
            )
        return messages

    @classmethod
    def _shared_fixed_layer_errors(cls, specs) -> List[str]:
        """Reject fixed atoms whose payload varies inside one reuse scope."""
        master_groups = defaultdict(list)
        layout_groups = defaultdict(list)
        for spec in specs:
            master_groups[spec.master_key].append(spec)
            layout_groups[(spec.master_key, spec.layout_key)].append(spec)

        try:
            errors = cls._fixed_layer_group_errors(master_groups, 'master')
            errors.extend(cls._fixed_layer_group_errors(layout_groups, 'layout'))
        except _TemplateStructureError as exc:
            return [str(exc)]
        return errors

    @classmethod
    def _fixed_layer_group_errors(cls, groups, layer: str) -> List[str]:
        """Compare fixed atom payloads across grouped slide specifications."""
        errors = []
        for scope_key, group_specs in groups.items():
            if len(group_specs) < 2:
                continue
            variants = defaultdict(lambda: defaultdict(list))
            for spec in group_specs:
                payloads = cls._fixed_layer_payloads(spec, layer)
                for element_id, payload in payloads.items():
                    variants[element_id][payload].append(spec)
            for element_id, payload_specs in variants.items():
                if len(payload_specs) < 2:
                    continue
                slide_names = ', '.join(
                    spec.svg_path.name
                    for spec in sorted(group_specs, key=lambda item: item.slide_num)
                )
                if layer == 'master':
                    scope = f"Master {scope_key!r}"
                else:
                    master_key, layout_key = scope_key
                    scope = (
                        f"Layout {layout_key!r} under Master {master_key!r}"
                    )
                if element_id is None:
                    subject = "fixed visual resources"
                    verb = "differ"
                else:
                    subject = f"fixed element {element_id!r}"
                    verb = "differs"
                errors.append(
                    f"{scope} {subject} {verb} across slides: "
                    f"{slide_names}. Values marked data-pptx-layer={layer!r} must "
                    "remain identical throughout their reuse scope; move variable "
                    "text or images into a placeholder slot or keep them Slide-local."
                )
        return errors

    @staticmethod
    def _fixed_layer_payloads(spec, layer: str) -> Dict[object, tuple]:
        """Return resolved fixed-layer visual payloads keyed by SVG id."""
        elements = (
            spec.master_elements if layer == 'master' else spec.layout_elements
        )
        if not elements:
            return {}
        signature = _structure_subtree_signature(
            spec.svg_path,
            elements,
            include_skin=True,
            include_text=True,
            asset_identity=True,
        )
        return {
            None if element_id == '__visual_resources__' else element_id: payload
            for element_id, payload in signature
        }

    @staticmethod
    def _layout_contract_fingerprint(svg_path: Path):
        """Id-insensitive static contract: layout-layer XML + placeholder slots."""
        try:
            root = ET.parse(str(svg_path)).getroot()
        except (OSError, ET.ParseError):
            return None
        layout_parts = []
        placeholder_parts = []
        for child in list(root):
            if child.get('data-pptx-layer') == 'layout':
                clone = copy.deepcopy(child)
                for elem in clone.iter():
                    elem.attrib.pop('id', None)
                xml = ET.tostring(clone, encoding='unicode')
                layout_parts.append(re.sub(r'\s+', ' ', xml).strip())
            placeholder = child.get('data-pptx-placeholder')
            if placeholder is not None:
                carrier_tags = tuple(
                    grandchild.tag.rsplit('}', 1)[-1]
                    for grandchild in list(child)
                    if (
                        grandchild.get('data-pptx-carrier') or ''
                    ).strip().lower() == 'true'
                )
                placeholder_parts.append((
                    placeholder,
                    child.tag.rsplit('}', 1)[-1],
                    child.get('data-pptx-bounds') or '',
                    child.get('data-pptx-idx') or '',
                    (
                        child.get('data-pptx-binding') or 'carrier'
                    ).strip().lower(),
                    carrier_tags,
                ))
        return (
            tuple(layout_parts),
            tuple(sorted(placeholder_parts)),
        )

    def _check_illustration_resource_contract(self, dir_path: Path) -> None:
        """Project-level planned-image and illustration resource checks."""
        project_path = self._resolve_project_path(dir_path)
        if self.quick_generate:
            if not self.partial_roster:
                self._illustration_issues.extend(
                    ('error', 'quick_image_task', error) for error in quick_image_task_errors(project_path)
                )
            return
        spec_path = project_path / 'design_spec.md'
        if not spec_path.exists():
            return

        try:
            spec_text = spec_path.read_text(encoding='utf-8')
        except OSError as exc:
            self._illustration_issues.append((
                'warning',
                'spec_unreadable',
                f"could not read {spec_path}: {exc}",
            ))
            return

        info = project_information(spec_text)
        current_contract = '<!-- ppt-master-schema: design-spec/v1 -->' in spec_text
        rows = self._extract_image_resource_rows(spec_text)
        if not rows and not current_contract and 'Image Usage' not in info:
            return
        try:
            sources = design_image_sources(info)
        except ValueError as exc:
            self._illustration_issues.append(('error', 'image_usage_invalid', str(exc)))
            return

        lock_entries, lock_error = self._load_project_lock_image_entries(
            project_path
        )
        lock_images = set(lock_entries)
        svg_references, inline_image_counts, image_placements = (
            self._load_project_svg_image_references(project_path)
        )
        all_svg_references = (
            set().union(*(
                set(references)
                for references in svg_references.values()
            ))
            if svg_references
            else set()
        )

        if sources == ['none'] and (rows or all_svg_references or inline_image_counts):
            self._illustration_issues.append((
                'error', 'image_usage_conflict',
                '§I Image Usage none forbids §VIII rows and image placements, including generated maps.',
            ))
            return

        sheet_rows = [
            row
            for row in rows
            if self._row_type(row).lower() == 'illustration sheet'
        ]
        slice_rows = [row for row in rows if self._row_acquire(row) == 'slice']
        for row in sheet_rows:
            filename = self._row_filename(row)
            if not filename:
                continue
            if filename in lock_images:
                self._illustration_issues.append((
                    'error',
                    'sheet_in_lock',
                    f"{filename} is an Illustration Sheet but is listed in spec_lock.md images; "
                    "only sliced element rows may be listed.",
                ))
            if filename in all_svg_references:
                self._illustration_issues.append((
                    'error',
                    'sheet_referenced',
                    f"{filename} is an Illustration Sheet but is referenced by an SVG; "
                    "generate it only as a slice source, never place it.",
                ))
            if (
                self._row_status(row) == 'generated'
                and not (project_path / 'images' / filename).is_file()
            ):
                self._illustration_issues.append((
                    'error',
                    'sheet_file_missing',
                    f"{filename} is a Generated Illustration Sheet but "
                    f"images/{filename} does not exist.",
                ))

        # Only a declared derivative or a validated placement can consume a Source.
        derived_parents = {self._row_derived_from(row) for row in rows}
        if current_contract:
            unregistered: dict[int, set[str]] = {}
            binding_images = self._extract_binding_outline_images(
                spec_text, rows, unregistered=unregistered,
            )
            for number, filenames in unregistered.items():
                for filename in sorted(filenames):
                    self._illustration_issues.append((
                        'error', 'binding_image_unregistered',
                        f"§IX Slide {number:02d} names {filename} in Images (binding). "
                        "Correct the filename or register it in §VIII.",
                    ))
            derived_parents.update(self._check_planned_image_closure(
                rows,
                project_path,
                lock_entries,
                lock_error,
                svg_references,
                inline_image_counts,
                image_placements,
                binding_images=binding_images,
                sources=sources,
            ))
        for row in rows:
            if self._row_type(row).lower() != 'source':
                continue
            filename = self._row_filename(row)
            if not filename:
                continue
            if filename in lock_images:
                self._illustration_issues.append((
                    'error',
                    'source_in_lock',
                    f"{filename} is a Source row (unplaced derivation parent) "
                    "but is listed in spec_lock.md images; lock only its "
                    "placed derivatives.",
                ))
            if filename in all_svg_references:
                self._illustration_issues.append((
                    'error',
                    'source_referenced',
                    f"{filename} is a Source row but is referenced by an SVG; "
                    "give the row a placed Type or place a derivative instead.",
                ))
            if filename not in derived_parents:
                self._illustration_issues.append((
                    'error',
                    'source_without_derivative',
                    f"{filename} is a Source row without a declared "
                    f"`Derived from {filename}` row or a placed image_treat.py derivative.",
                ))

        if not current_contract:
            for row in slice_rows:
                filename = self._row_filename(row)
                if not filename:
                    continue
                if filename not in lock_images:
                    self._illustration_issues.append((
                        'error',
                        'slice_missing_lock',
                        f"{filename} is a slice row but is absent from spec_lock.md images.",
                    ))
                if (
                    self._row_status(row) == 'generated'
                    and not (project_path / 'images' / filename).exists()
                ):
                    self._illustration_issues.append((
                        'error',
                        'slice_file_missing',
                        f"{filename} is a Generated slice row but "
                        f"images/{filename} does not exist.",
                    ))

    @staticmethod
    def _resolve_project_path(dir_path: Path) -> Path:
        """Resolve a checker target directory to its project root."""
        candidate = dir_path.parent if dir_path.is_file() else dir_path
        if (
            _project_root_for_svg_path is not None
            and candidate.name in _SVG_WORK_DIR_NAMES
        ):
            return _project_root_for_svg_path(candidate)
        if (
            (candidate / 'svg_output').exists()
            or (candidate / 'design_spec.md').exists()
        ):
            return candidate
        return candidate.parent

    @staticmethod
    def _unregistered_binding_filenames(line: str, registered: re.Pattern | None) -> set[str]:
        """Scan only the text left after removing whole registered names, including spaces."""
        if registered is not None:
            line = registered.sub(' ', line)
        return set(re.findall(
            r'(?<![\w.-])[\w.@+-]+(?:[ \t]*\(\d+\))?'
            r'\.(?:png|jpe?g|webp|svg|gif|bmp|emf|wmf)(?![\w-]|\.\w)',
            line, re.IGNORECASE,
        ))

    @classmethod
    def _extract_binding_outline_images(
        cls, spec_text: str, rows: list[dict[str, str]] | None = None,
        *, unregistered: dict[int, set[str]] | None = None,
    ) -> dict[int, set[str]]:
        """Extract §IX bindings and optionally collect unregistered names separately."""
        if rows is None:
            rows = cls._extract_image_resource_rows(spec_text)
        names = {cls._row_filename(row) for row in rows} - {''}
        file_re = None
        if names:
            choices = '|'.join(re.escape(name) for name in sorted(names, key=len, reverse=True))
            file_re = re.compile(rf'(?<![\w.-])(?:images/)?({choices})(?![\w-]|\.\w)')
        elif unregistered is None:
            # Standalone extraction without a pool accepts all workspace image extensions.
            exts = '|'.join(re.escape(ext.lstrip('.')) for ext in sorted(IMAGE_EXTENSIONS))
            file_re = re.compile(rf'([\w.-]+\.(?:{exts}))(?![\w-]|\.\w)', re.IGNORECASE)
        binding_re = re.compile(
            r'^[ \t]*[-*+][ \t]+(?:\*\*|__)?Images?[ \t]*\(binding\)(?:\*\*|__)?[ \t]*[:：](.+)$',
            re.IGNORECASE | re.MULTILINE,
        )
        if outline_mode(spec_text) == 'unrestricted':
            return {}
        bound: dict[int, set[str]] = {}
        outline_is_reference = False
        for block in split_spec_blocks(spec_text).blocks:
            if block.kind == 'outline':
                outline_is_reference = is_reference_heading(block.title)
                continue
            if block.kind != 'slide' or outline_is_reference:
                continue
            number = int(block.key.split(':')[1].partition('~')[0])
            for _, line in markdown_lines(spec_text[block.start:block.end]):
                match = binding_re.fullmatch(line)
                if not match:
                    continue
                if file_re is not None:
                    bound.setdefault(number, set()).update(file_re.findall(match[1]))
                if unregistered is not None:
                    missing = cls._unregistered_binding_filenames(match[1], file_re)
                    if missing:
                        unregistered.setdefault(number, set()).update(missing)
        return bound

    @staticmethod
    def _extract_image_resource_rows(spec_text: str) -> List[Dict[str, str]]:
        """Read all compact and extended tables in the image resource section."""
        for block in split_spec_blocks(spec_text).blocks:
            if block.section == 'VIII':
                return list(image_resource_rows(spec_text[block.start:block.end]))
        return []

    @staticmethod
    def _row_filename(row: Dict[str, str]) -> str:
        return Path(row.get('Filename', '').strip()).name

    @staticmethod
    def _row_raw_filename(row: Dict[str, str]) -> str:
        return row.get('Filename', '').strip()

    @staticmethod
    def _row_type(row: Dict[str, str]) -> str:
        return row.get('Type', '').strip()

    @staticmethod
    def _row_derived_from(row: Dict[str, str]) -> str:
        match = re.search(
            r'derived\s+from\s+`?([^;|`]+?)`?\s*(?:;|$)',
            row.get('Reference', ''),
            re.IGNORECASE,
        )
        return Path(match.group(1).strip()).name if match else ''

    @staticmethod
    def _row_acquire(row: Dict[str, str]) -> str:
        return row.get('Acquire Via', '').strip().lower()

    @staticmethod
    def _row_status(row: Dict[str, str]) -> str:
        return row.get('Status', '').strip().lower()

    @staticmethod
    def _row_layout(row: Dict[str, str]) -> str:
        # ``Image pattern`` is the current §VIII column; ``Layout pattern`` is
        # the pre-rename spelling still present in older Design Specs.
        value = row.get('Image pattern', '').strip()
        if value:
            return value
        return row.get('Layout pattern', '').strip()

    @staticmethod
    def _row_crop(row: Dict[str, str]) -> str:
        return row.get('Crop Policy', '').strip().lower()

    @staticmethod
    def _layout_projection_matches(left: str, right: str) -> bool:
        """Compare one Strategist recommendation without locking its wording."""
        left_ids = re.findall(r'#([0-9]+)(?![0-9])', left)
        right_ids = re.findall(r'#([0-9]+)(?![0-9])', right)
        if left_ids or right_ids:
            return left_ids == right_ids

        def normalize(value: str) -> str:
            return re.sub(r'\s+', ' ', value.replace('`', '')).strip()

        return normalize(left) == normalize(right)

    def _load_project_lock_image_entries(
        self,
        project_path: Path,
    ) -> Tuple[Dict[str, List[Dict[str, str]]], str | None]:
        """Return parsed image-lock rows keyed by basename."""
        lock_path = project_path / 'spec_lock.md'
        if not lock_path.exists():
            return {}, f"{lock_path} does not exist"
        if _parse_spec_lock is None:
            return {}, "spec_lock parser is unavailable"
        if _parse_spec_lock_image_value is None:
            return {}, "spec_lock image parser is unavailable"
        try:
            lock = _parse_spec_lock(lock_path)
        except Exception as exc:
            return {}, f"cannot parse {lock_path}: {exc}"

        entries: Dict[str, List[Dict[str, str]]] = defaultdict(list)
        legacy_metadata_keys = {
            'image_rendering',
            'image_rendering_references',
            'image_rendering_behavior',
        }
        errors: List[str] = []
        for key, value in lock.get('images', {}).items():
            if str(key).strip().lower() in legacy_metadata_keys:
                continue
            try:
                parsed = _parse_spec_lock_image_value(str(key), str(value))
            except ValueError as exc:
                errors.append(f"images row {key!r} {exc}")
                continue
            path_part = parsed['path']
            filename = Path(path_part).name
            if not filename:
                continue
            entries[filename].append({
                'key': str(key),
                'path': path_part,
                'source': parsed['source'],
                'pattern': parsed['pattern'],
                'crop': parsed['crop'],
                'legacy': parsed['legacy'],
            })
        error = (
            f"{lock_path}: " + "; ".join(errors)
            if errors
            else None
        )
        return dict(entries), error

    def _load_project_lock_images(self, project_path: Path) -> set[str]:
        """Return filenames listed under spec_lock.md images."""
        entries, _error = self._load_project_lock_image_entries(project_path)
        return set(entries)

    @classmethod
    def _load_project_svg_image_references(
        cls,
        project_path: Path,
    ) -> Tuple[
        Dict[Path, _ImageReferences],
        Dict[Path, int],
        Dict[str, List[_ImagePlacement]],
    ]:
        """Parse rendered image instances, paths, and crop mechanisms."""
        svg_dir = project_path / 'svg_output'
        if not svg_dir.exists():
            return {}, {}, {}
        out: Dict[Path, _ImageReferences] = {}
        inline_counts: Dict[Path, int] = {}
        placements: Dict[str, List[_ImagePlacement]] = defaultdict(list)
        for svg_path in discover_slide_svgs(svg_dir):
            try:
                root = ET.parse(svg_path).getroot()
            except (OSError, ET.ParseError):
                continue
            references: _ImageReferences = defaultdict(set)
            inline_count = 0
            for ref in image_references.visible_image_references(root, svg_path):
                if ref.inline:
                    inline_count += 1
                    continue
                filename = ref.filename
                if not filename:
                    continue
                # Retain failed resolutions so one good href cannot authorize a
                # second reference with the same basename but a different path.
                references[filename].add(ref.resolved)
                element = ref.element
                if ref.text_fill:
                    mechanisms, geometry = ('text picture fill',), None
                else:
                    working_root, parent_by_id = ref.root, ref.parent_by_id
                    mechanisms = (
                        cls._image_crop_mechanisms(element, working_root, parent_by_id)
                        or cls._incomplete_meet_reasons(element, working_root, parent_by_id, svg_dir)
                    )
                    geometry = cls._image_frame_geometry(element, working_root, parent_by_id)
                placements[filename].append((
                    svg_path,
                    element.get('preserveAspectRatio') or '',
                    mechanisms,
                    geometry,
                ))
            out[svg_path] = dict(references)
            if inline_count:
                inline_counts[svg_path] = inline_count
        return out, inline_counts, dict(placements)

    @staticmethod
    def _image_frame_geometry(
        image: ET.Element,
        root: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> Tuple[float, float, float, float] | None:
        """Return (frame width, frame height, source fraction w, h) of one instance.

        Inside the nested-``<svg>`` crop transport the frame is the wrapper and
        the ``viewBox`` selects a unit-coordinate fraction of the source; a
        plain ``<image>`` shows the whole source in its own box.
        """
        def _number(raw: str | None) -> float | None:
            if raw is None:
                return None
            try:
                value = float(raw.strip().removesuffix('px'))
            except (TypeError, ValueError):
                return None
            return value if math.isfinite(value) and value > 0 else None

        parent = parent_by_id.get(id(image))
        if (
            parent is not None
            and parent is not root
            and _local_name(parent) == 'svg'
            and parent.get('viewBox')
        ):
            parts = [
                part for part in re.split(r'[\s,]+', parent.get('viewBox', '').strip())
                if part
            ]
            if len(parts) != 4:
                return None
            width = _number(parent.get('width'))
            height = _number(parent.get('height'))
            fraction_width = _number(parts[2])
            fraction_height = _number(parts[3])
            if None in (width, height, fraction_width, fraction_height):
                return None
            return (width, height, fraction_width, fraction_height)
        width = _number(image.get('width'))
        height = _number(image.get('height'))
        if width is None or height is None:
            return None
        return (width, height, 1.0, 1.0)

    def _measure_image_pixels(
        self,
        paths: set[Path] | None,
    ) -> Tuple[float, float] | None:
        """Return the SVG viewport or EXIF-oriented raster size used at export."""
        for path in sorted(paths or ()):
            cached = self._image_pixel_sizes.get(path)
            if cached is not None:
                return cached
            try:
                if path.suffix.lower() == '.svg' and _dml_read_image_size is not None:
                    width, height = _dml_read_image_size(path.read_bytes())
                    if width is None or height is None:
                        continue
                    size = (width, height)
                else:
                    from PIL import Image, ImageOps  # type: ignore
                    with Image.open(path) as image:
                        size = ImageOps.exif_transpose(image).size
            except Exception:  # noqa: BLE001 - unreadable files are reported elsewhere
                continue
            if size[0] > 0 and size[1] > 0:
                self._image_pixel_sizes[path] = size
                return size
        return None

    @staticmethod
    def _stretch_deviation(
        geometry: Tuple[float, float, float, float] | None,
        source_size: Tuple[float, float] | None,
    ) -> float | None:
        """Return how far a ``none`` placement departs from the source aspect."""
        if geometry is None or source_size is None:
            return None
        frame_width, frame_height, fraction_width, fraction_height = geometry
        expected = (fraction_width * source_size[0]) / (fraction_height * source_size[1])
        if expected <= 0:
            return None
        return abs((frame_width / frame_height) / expected - 1.0)

    @classmethod
    def _incomplete_meet_reasons(
        cls,
        image: ET.Element,
        root: ET.Element,
        parent_by_id: Dict[int, ET.Element],
        svg_dir: Path,
    ) -> Tuple[str, ...]:
        """Require the fitted source, including every transformed corner, on the page."""
        if _parse_project_image_aspect_ratio is None or _resolve_image_meet_fit is None:
            return ('unresolved image fit',)
        try:
            align, mode = _parse_project_image_aspect_ratio(image.get('preserveAspectRatio'))
            if align == 'none' or mode != 'meet':
                return ()
            x, y, w, h = (
                _parse_project_geometry_length(image.get(key, '0'), key)
                for key in ('x', 'y', 'width', 'height')
            )
        except ValueError:
            return ('invalid image geometry',)
        canvas = _parse_viewbox_values(root.get('viewBox', ''))
        matrix = cls._accumulated_transform_matrix(image, parent_by_id)
        if matrix is None or canvas is None or w <= 0 or h <= 0:
            return ('unresolved image geometry',)
        a, b, c, d, _, _ = matrix
        sx, sy = math.hypot(a, b), math.hypot(c, d)
        if not sx or not sy or not math.isclose(sx, sy) or abs(a * c + b * d) > 1e-9 * sx * sy:
            return ('non-uniform or degenerate transform',)

        def contained(bounds: Tuple[float, float, float, float]) -> bool:
            left, top, width, height = canvas
            rect = cls._transformed_rect_bounds(image, bounds, parent_by_id)
            if rect is None:
                return False
            # Compare at the same coordinate precision as DrawingML.
            x0, y0, x1, y1 = rect
            return (
                all(math.isfinite(value) for value in rect)
                and _px_to_emu(x0 - left) >= 0 and _px_to_emu(y0 - top) >= 0
                and _px_to_emu(x1 - left - width) <= 0 and _px_to_emu(y1 - top - height) <= 0
            )

        if contained((x, y, w, h)):
            return ()
        # A letterboxed frame can extend off-slide while every pixel stays visible.
        try:
            source = _load_project_image_source(image, svg_dir)
            fit = _resolve_image_meet_fit(image, source.img_data, w, h)
        except (OSError, ValueError):
            fit = None
        if fit and contained((x + fit[0], y + fit[1], fit[2], fit[3])):
            return ()
        return ('image content outside the slide',)

    @staticmethod
    def _image_crop_mechanisms(
        image: ET.Element,
        root: ET.Element,
        parent_by_id: Dict[int, ET.Element],
    ) -> Tuple[str, ...]:
        """Return objective clipping mechanisms affecting one image instance."""
        mechanisms: List[str] = []
        current: ET.Element | None = image
        while current is not None:
            tag = _local_name(current)
            style_values = (
                _parse_inline_style(current.get('style'))
                if _parse_inline_style is not None
                else {}
            )
            for property_name in ('clip-path', 'mask'):
                value = style_values.get(property_name)
                if value is None:
                    value = current.get(property_name)
                if value and value.strip().lower() != 'none':
                    mechanisms.append(f"<{tag}> {property_name}")
            overflow = style_values.get('overflow')
            if overflow is None:
                overflow = current.get('overflow')
            if overflow and overflow.strip().lower() in {'hidden', 'clip'}:
                mechanisms.append(f"<{tag}> overflow={overflow.strip()!r}")
            if current is not root and tag == 'svg':
                mechanisms.append('nested <svg> viewport')
            current = parent_by_id.get(id(current))
        return tuple(dict.fromkeys(mechanisms))

    def _placed_image_derivatives(
        self,
        project_root: Path,
        planned: Dict[str, Dict[str, str]],
        lock_entries: Dict[str, List[Dict[str, str]]],
        referenced_paths: _ImageReferences,
    ) -> Dict[str, dict]:
        """Recognize only direct image_treat outputs of approved, original bitmaps."""
        candidates = referenced_paths.keys() - planned.keys() - lock_entries.keys()
        images = project_root / 'images'
        manifest = images / 'image_sources.json'
        if not candidates or images.is_symlink() or not manifest.is_file():
            return {}
        payload, error = self._read_image_sources_manifest(manifest)
        if error:
            return {}
        items = {item['filename'].casefold(): item for item in payload['items']}
        operations = (
            'crop_aspect', 'brightness', 'contrast', 'warmth', 'tint', 'desaturate',
            'grayscale', 'duotone', 'blur', 'canvas_extend', 'edge_fade', 'vignette', 'fit',
        )
        derivatives = {}
        for filename in sorted(candidates):
            item = items.get(filename.casefold())
            if not item or item['filename'] != filename:
                continue
            output = images / filename
            if (
                output.suffix.lower() not in {'.png', '.jpg', '.jpeg'}
                or output.is_symlink() or not output.is_file()
                or referenced_paths[filename] != {output}
            ):
                continue
            treatments = item.get('treatments')
            if not isinstance(treatments, list) or not treatments or any(
                not isinstance(step, dict) or step.get('operation') not in operations
                for step in treatments
            ):
                continue
            parent = item.get('derived_from')
            if not isinstance(parent, str) or parent not in planned:
                continue
            row = planned[parent]
            acquire = self._row_acquire(row)
            kind = self._row_type(row).lower()
            source = images / parent
            if (
                parent.casefold() == filename.casefold()
                or source.suffix.lower() not in IMAGE_EXTENSIONS - {'.svg', '.emf', '.wmf'}
                or source.is_symlink() or not source.is_file()
                or kind == 'illustration sheet' or self._row_derived_from(row)
                or acquire not in {'user', 'ai', 'web', 'slice', 'script'}
                or self._row_status(row) not in IMAGE_TERMINAL_STATUSES[acquire]
                or (kind != 'source' and not lock_entries.get(parent))
            ):
                continue
            original = items.get(parent.casefold(), {})
            if 'derived_from' in original or original.get('filename', parent) != parent:
                continue
            # A derivative cannot drop or weaken its parent's credit requirements.
            if any(
                item.get(key) != original[key]
                for key in ('license_tier', 'license_name', 'license_url', 'author', 'attribution_required')
                if key in original
            ):
                continue
            derivatives[filename] = item
        return derivatives

    def _placed_geo_maps(
        self,
        project_root: Path,
        planned: Dict[str, Dict[str, str]],
        lock_entries: Dict[str, List[Dict[str, str]]],
        referenced_paths: _ImageReferences,
    ) -> set[str]:
        """Recognize verified local geo_map.py assets recorded in images/image_sources.json."""
        candidates = referenced_paths.keys() - planned.keys() - lock_entries.keys()
        images = project_root / 'images'
        manifest = images / 'image_sources.json'
        if not candidates or images.is_symlink() or not manifest.is_file():
            return set()
        payload, error = self._read_image_sources_manifest(manifest)
        if error:
            return set()
        items = {item['filename'].casefold(): item for item in payload['items']}
        verified: set[str] = set()
        for filename in sorted(candidates):
            item = items.get(filename.casefold())
            if not item or item['filename'] != filename:
                continue
            output = images / filename
            if (
                output.suffix.lower() not in {'.png', '.svg'}
                or output.is_symlink() or not output.is_file()
                or referenced_paths[filename] != {output}
            ):
                continue
            if item.get('provider') == 'geo_map' and item.get('generated_by') == 'geo_map.py':
                verified.add(filename)
        return verified

    def _check_planned_image_closure(
        self,
        rows: List[Dict[str, str]],
        project_path: Path,
        lock_entries: Dict[str, List[Dict[str, str]]],
        lock_error: str | None,
        svg_references: Dict[Path, _ImageReferences],
        inline_image_counts: Dict[Path, int],
        image_placements: Dict[str, List[_ImagePlacement]],
        *,
        binding_images: dict[int, set[str]] | None = None,
        sources: list[str] | None = None,
    ) -> set[str]:
        """Close planned images and return parents consumed by unplanned derivatives."""
        project_root = project_path.resolve()
        if inline_image_counts:
            total = sum(inline_image_counts.values())
            shown = ', '.join(
                f"{path.name} ({count})"
                for path, count in sorted(inline_image_counts.items())
            )
            self._illustration_issues.append((
                'error',
                'svg_inline_image_untracked',
                f"svg_output contains {total} inline data-URI image(s): "
                f"{shown}. Current projects must keep external project-local "
                "image hrefs so every placement closes through Design Spec "
                "§VIII and spec_lock.md.",
            ))
        non_terminal = {'pending', 'failed'}
        valid_statuses = non_terminal.union(*IMAGE_TERMINAL_STATUSES.values())
        current_image_contract = (
            any('Crop Policy' in row for row in rows)
            or any(
                entry.get('legacy') == 'false'
                for entries in lock_entries.values()
                for entry in entries
            )
        )
        planned: Dict[str, Dict[str, str]] = {}
        for row in rows:
            raw_filename = self._row_raw_filename(row)
            filename = self._row_filename(row)
            acquire = self._row_acquire(row)
            status = self._row_status(row)
            crop = self._row_crop(row)
            if sources is not None and not image_source_allowed(acquire, sources):
                self._illustration_issues.append((
                    'error', 'image_usage_conflict',
                    f"{filename}: Acquire Via {acquire} conflicts with §I Image Usage {', '.join(sources)}.",
                ))
            filename_is_bare = bool(filename) and (
                filename not in {'.', '..'}
                and '/' not in filename
                and '\\' not in filename
                and ':' not in filename
            )
            filename_is_canonical = raw_filename in {
                filename,
                f"images/{filename}",
            }
            if not filename_is_bare or not filename_is_canonical:
                self._illustration_issues.append((
                    'error',
                    'planned_image_invalid_filename',
                    f"Design Spec §VIII Filename {raw_filename!r} must be "
                    "a non-empty bare filename or canonical "
                    "images/<filename> path.",
                ))
            elif filename in planned:
                self._illustration_issues.append((
                    'error',
                    'planned_image_duplicate_filename',
                    f"Design Spec §VIII repeats Filename {filename!r}; "
                    "one resource must have one authoritative row.",
                ))
            else:
                planned[filename] = row

            if current_image_contract and crop not in {'adaptive', 'no-crop'}:
                self._illustration_issues.append((
                    'error',
                    'planned_image_invalid_crop_policy',
                    f"{filename or '(missing filename)'} has invalid Design "
                    f"Spec §VIII Crop Policy "
                    f"{row.get('Crop Policy', '').strip()!r}; use adaptive "
                    "or no-crop.",
                ))

            if acquire not in IMAGE_TERMINAL_STATUSES:
                self._illustration_issues.append((
                    'error',
                    'planned_image_invalid_acquisition',
                    f"{filename or '(missing filename)'} has invalid "
                    f"Acquire Via {row.get('Acquire Via', '').strip()!r}.",
                ))
                continue
            if status not in valid_statuses:
                self._illustration_issues.append((
                    'error',
                    'planned_image_invalid_status',
                    f"{filename or '(missing filename)'} has invalid "
                    f"Status {row.get('Status', '').strip()!r}.",
                ))
                continue
            if status in non_terminal:
                self._illustration_issues.append((
                    'error',
                    'planned_image_not_terminal',
                    f"{filename or '(missing filename)'} has non-terminal "
                    f"Status {row.get('Status', '').strip()!r}; finish the "
                    "owning acquisition or mark it Needs-Manual before export.",
                ))
            elif status not in IMAGE_TERMINAL_STATUSES[acquire]:
                expected = ', '.join(sorted(IMAGE_TERMINAL_STATUSES[acquire]))
                self._illustration_issues.append((
                    'error',
                    'planned_image_status_mismatch',
                    f"{filename or '(missing filename)'} uses Acquire Via "
                    f"{acquire!r} but Status {status!r}; terminal status must "
                    f"be one of: {expected}.",
                ))

        if lock_error:
            self._illustration_issues.append((
                'error',
                'image_lock_unreadable',
                lock_error,
            ))
            return set()

        rows_by_filename = {
            filename: row for filename, row in planned.items()
            if self._row_type(row).lower() not in {'illustration sheet', 'source'}
            and self._row_acquire(row) in IMAGE_TERMINAL_STATUSES
        }
        referenced_paths: _ImageReferences = defaultdict(set)
        referenced_by_slide: dict[int, set[str]] = defaultdict(set)
        for path, references in svg_references.items():
            if match := re.match(r'[0-9]+', path.stem):
                referenced_by_slide[int(match[0])].update(references)
            for filename, paths in references.items():
                referenced_paths[filename].update(paths)
        for number, required in (binding_images or {}).items():
            for filename in sorted(required - referenced_by_slide[number]):
                self._illustration_issues.append((
                    'error',
                    'locked_image_unreferenced',
                    f"§IX Slide {number:02d} requires {filename} in Images (binding), "
                    "but that page has no visible reference to it.",
                ))
        derivatives = self._placed_image_derivatives(
            project_root, planned, lock_entries, referenced_paths,
        )
        geo_maps = self._placed_geo_maps(
            project_root, planned, lock_entries, referenced_paths,
        )
        if sources is not None and not image_source_allowed('script', sources):
            for filename in sorted(geo_maps):
                self._illustration_issues.append((
                    'error', 'image_usage_conflict',
                    f"{filename}: geo_map.py requires provided or unrestricted Image Usage.",
                ))
        used_parents = {item['derived_from'] for item in derivatives.values()}

        for filename, row in rows_by_filename.items():
            if filename not in lock_entries:
                self._illustration_issues.append((
                    'error',
                    'planned_image_missing_lock',
                    f"{filename} is a placed Design Spec image row but is "
                    "absent from spec_lock.md images.",
                ))
                continue
            if current_image_contract and any(
                entry.get('legacy') != 'false'
                for entry in lock_entries[filename]
            ):
                self._illustration_issues.append((
                    'error',
                    'planned_image_legacy_lock_projection',
                    f"{filename} uses the current Design Spec image contract "
                    "but its spec_lock.md row does not provide complete "
                    "source=... and crop=... metadata.",
                ))

        for filename in sorted(referenced_paths.keys() - rows_by_filename.keys() - derivatives.keys() - geo_maps):
            lock_note = (
                ""
                if filename in lock_entries
                else " and is absent from spec_lock.md images"
            )
            self._illustration_issues.append((
                'error',
                'svg_image_missing_spec',
                f"svg_output references {filename}, but it has no placed "
                f"Design Spec §VIII row{lock_note} and no valid image_treat.py "
                "or geo_map.py lineage.",
            ))

        for filename, entries in lock_entries.items():
            row = rows_by_filename.get(filename)
            if row is None:
                self._illustration_issues.append((
                    'error',
                    'locked_image_missing_spec',
                    f"{filename} is listed in spec_lock.md images but has no "
                    "placed row in Design Spec §VIII.",
                ))
                continue

            acquire = self._row_acquire(row)
            status = self._row_status(row)
            layout_pattern = self._row_layout(row)
            crop_policy = self._row_crop(row)
            if len(entries) > 1:
                keys = ', '.join(repr(entry.get('key', '')) for entry in entries)
                self._illustration_issues.append((
                    'error',
                    'locked_image_duplicate_entries',
                    f"{filename} appears in multiple spec_lock.md image rows "
                    f"({keys}); one resource must have one authoritative row.",
                ))
            for entry in entries:
                if entry.get('legacy') != 'false':
                    continue
                if entry.get('source') != acquire:
                    self._illustration_issues.append((
                        'error',
                        'locked_image_source_mismatch',
                        f"{filename} spec_lock source={entry.get('source')!r} "
                        f"does not match Design Spec §VIII Acquire Via "
                        f"{acquire!r}.",
                    ))
                if entry.get('crop') != crop_policy:
                    self._illustration_issues.append((
                        'error',
                        'locked_image_crop_mismatch',
                        f"{filename} spec_lock crop={entry.get('crop')!r} "
                        f"does not match Design Spec §VIII Crop Policy "
                        f"{crop_policy!r}.",
                    ))
                locked_pattern = entry.get('pattern', '')
                if locked_pattern and not self._layout_projection_matches(
                    locked_pattern,
                    layout_pattern,
                ):
                    self._illustration_issues.append((
                        'error',
                        'locked_image_pattern_mismatch',
                        f"{filename} spec_lock pattern="
                        f"{entry.get('pattern')!r} does not preserve the "
                        "Design Spec §VIII Image pattern recommendation "
                        f"{layout_pattern!r}. This Design Spec-to-spec_lock "
                        "projection check compares ordered catalog ids when "
                        "present, otherwise normalized text; it does not "
                        "compare SVG geometry or restrict the Executor's "
                        "realization.",
                    ))
            candidate_paths: List[Path] = []
            for entry in entries:
                raw_path = entry.get('path', '')
                if not raw_path:
                    continue
                lock_path = Path(raw_path)
                legacy_bare_filename = (
                    not lock_path.is_absolute()
                    and raw_path not in {'.', '..'}
                    and '/' not in raw_path
                    and '\\' not in raw_path
                    and ':' not in raw_path
                )
                if lock_path.is_absolute():
                    path = lock_path
                elif legacy_bare_filename:
                    path = project_path / 'images' / raw_path
                else:
                    path = project_path / raw_path
                resolved_path = path.resolve()
                try:
                    resolved_path.relative_to(project_root)
                except ValueError:
                    self._illustration_issues.append((
                        'error',
                        'locked_image_path_outside_project',
                        f"{filename} lock path {entry['path']!r} resolves "
                        "outside the project workspace.",
                    ))
                    continue
                candidate_paths.append(resolved_path)

            distinct_candidate_paths = set(candidate_paths)
            if len(distinct_candidate_paths) > 1:
                shown = ', '.join(
                    str(path.relative_to(project_root))
                    for path in sorted(distinct_candidate_paths)
                )
                self._illustration_issues.append((
                    'error',
                    'locked_image_ambiguous_paths',
                    f"{filename} resolves to multiple locked project paths: "
                    f"{shown}. One resource must have one authoritative asset.",
                ))

            expected_paths = {
                path
                for path in distinct_candidate_paths
                if path.is_file()
            }
            asset_exists = bool(expected_paths)
            file_required = status in {
                'existing',
                'generated',
                'sourced',
                'rendered',
            } or (status == 'needs-manual' and not self.partial_roster)
            if not asset_exists and file_required:
                expected = entries[0].get('path') or f"images/{filename}"
                self._illustration_issues.append((
                    'error',
                    'locked_image_file_missing',
                    f"{filename} is locked and has terminal Status "
                    f"{row.get('Status', '').strip()!r}, but {expected} "
                    "does not exist.",
                ))

            actual_paths = referenced_paths.get(filename, set()) - {None}
            unexpected_paths = actual_paths - expected_paths
            if unexpected_paths:
                shown = ', '.join(
                    str(path.relative_to(project_root))
                    if path.is_relative_to(project_root)
                    else str(path)
                    for path in sorted(unexpected_paths)
                )
                self._illustration_issues.append((
                    'error',
                    'locked_image_reference_mismatch',
                    f"{filename} is referenced from {shown}, not exclusively "
                    "from its locked project path.",
                ))

            should_be_referenced = (
                acquire not in {'placeholder', 'user'}
                and asset_exists
                and status in {'generated', 'sourced', 'rendered', 'needs-manual'}
            )
            if should_be_referenced and filename not in used_parents and not (actual_paths & expected_paths):
                self._illustration_issues.append((
                    'error',
                    'locked_image_unreferenced',
                    f"{filename} has usable terminal content but its locked "
                    "file is not referenced by any svg_output <image> element.",
                ))

        # Keep placements separate: a complete original must not mask a clipped
        # derivative, and stretch checks need the derivative's actual pixel size.
        provenance_rows = dict(rows_by_filename)
        for filename, item in derivatives.items():
            parent = item['derived_from']
            provenance_rows[parent] = provenance_rows[filename] = planned[parent]

        for filename in sorted(referenced_paths.keys() & provenance_rows.keys()):
            row = provenance_rows[filename]
            derivative = derivatives.get(filename)
            parent = derivative['derived_from'] if derivative else filename
            effective_no_crop = (
                self._row_crop(row) == 'no-crop'
                or self._row_acquire(row) == 'formula'
                or any(entry.get('crop') == 'no-crop' for entry in lock_entries.get(parent, []))
            )
            if effective_no_crop:
                if derivative and any(step['operation'] == 'crop_aspect' for step in derivative['treatments']):
                    self._illustration_issues.append((
                        'error',
                        'planned_image_no_crop_violation',
                        f"{filename} applied --crop-aspect to no-crop parent {parent}. "
                        "Regenerate from the original without cropping.",
                    ))
                placements_by_svg: Dict[
                    Path,
                    List[Tuple[
                        str,
                        Tuple[str, ...],
                        Tuple[float, float, float, float] | None,
                    ]],
                ] = defaultdict(list)
                for svg_path, raw_aspect, mechanisms, geometry in (
                    image_placements.get(filename, [])
                ):
                    placements_by_svg[svg_path].append((
                        raw_aspect,
                        mechanisms,
                        geometry,
                    ))
                source_size = self._measure_image_pixels(referenced_paths[filename] - {None})

                for svg_path, placements in placements_by_svg.items():
                    parsed_placements = []
                    for raw_aspect, mechanisms, geometry in placements:
                        try:
                            align, mode = (
                                _parse_project_image_aspect_ratio(raw_aspect or None)
                                if _parse_project_image_aspect_ratio is not None
                                else ('', '')
                            )
                        except ValueError:
                            # The per-SVG aspect-ratio validator owns malformed syntax.
                            continue
                        parsed_placements.append((
                            raw_aspect,
                            mechanisms,
                            align,
                            mode,
                            geometry,
                        ))

                    has_complete_placement = any(
                        align != 'none'
                        and mode == 'meet'
                        and not mechanisms
                        for _raw_aspect, mechanisms, align, mode, _geometry
                        in parsed_placements
                    )

                    for raw_aspect, _mechanisms, align, _mode, geometry in (
                        parsed_placements
                    ):
                        if align != 'none':
                            continue
                        # ``none`` is the mandated form inside the nested crop
                        # transport and is harmless on a frame that keeps the
                        # source aspect; only measured distortion is a stretch.
                        deviation = self._stretch_deviation(geometry, source_size)
                        if deviation is not None and deviation <= 0.02:
                            continue
                        actual = raw_aspect or '(implicit xMidYMid meet)'
                        if deviation is None:
                            detail = (
                                "its frame cannot be checked against the source "
                                "pixel aspect"
                            )
                        else:
                            detail = (
                                f"its frame distorts the source aspect by "
                                f"{deviation * 100:.1f}%"
                            )
                        self._illustration_issues.append((
                            'error',
                            'no_crop_image_fit_mismatch',
                            f"{svg_path.name}: {filename} is no-crop but its "
                            f"rendered placement uses "
                            f"preserveAspectRatio={actual!r} and {detail}; "
                            "stretching is not a detail crop and remains "
                            "forbidden.",
                        ))

                    if has_complete_placement:
                        continue

                    for raw_aspect, mechanisms, align, mode, _geometry in (
                        parsed_placements
                    ):
                        if align != 'none' and mode != 'meet':
                            actual = raw_aspect or '(implicit xMidYMid meet)'
                            self._illustration_issues.append((
                                'error',
                                'no_crop_image_fit_mismatch',
                                f"{svg_path.name}: {filename} is no-crop but "
                                "this page has no complete placement and uses "
                                f"preserveAspectRatio={actual!r}; keep at least "
                                "one unclipped placement with a legal alignment "
                                "anchor and meet.",
                            ))
                        if mechanisms:
                            self._illustration_issues.append((
                                'error',
                                'no_crop_image_clipped',
                                f"{svg_path.name}: {filename} is no-crop but "
                                "this page has no complete placement; its "
                                "rendered placement is affected by "
                                f"{', '.join(mechanisms)}. Keep at least one "
                                "unclipped meet placement so every source pixel "
                                "remains visible.",
                            ))

        self._check_sourced_image_provenance(provenance_rows, project_path)
        return used_parents

    def _check_sourced_image_provenance(
        self,
        rows_by_filename: Dict[str, Dict[str, str]],
        project_path: Path,
    ) -> None:
        """Require one valid provenance item for every Sourced web row."""
        sourced = {
            filename: row
            for filename, row in rows_by_filename.items()
            if self._row_acquire(row) == 'web'
            and self._row_status(row) == 'sourced'
        }
        if not sourced:
            return

        manifest_path = project_path / 'images' / 'image_sources.json'
        if not manifest_path.exists():
            self._illustration_issues.append((
                'error',
                'image_sources_missing',
                "Sourced web images are used, but "
                "images/image_sources.json does not exist.",
            ))
            return

        payload, error = self._read_image_sources_manifest(manifest_path)
        if error:
            if manifest_path not in self._source_manifest_errors_reported:
                self._illustration_issues.append((
                    'error',
                    'image_sources_invalid',
                    error,
                ))
                self._source_manifest_errors_reported.add(manifest_path)
            return

        manifest_items = {
            str(item.get('filename') or ''): item
            for item in payload['items']
            if item.get('filename')
        }
        valid_tiers = {
            'no-attribution',
            'attribution-required',
            'manual',
        }
        for filename in sourced:
            item = manifest_items.get(filename)
            if item is None:
                self._illustration_issues.append((
                    'error',
                    'sourced_image_missing_provenance',
                    f"{filename} is Sourced but has no matching entry in "
                    "images/image_sources.json.",
                ))
                continue

            tier = str(item.get('license_tier') or '').strip()
            if tier not in valid_tiers:
                self._illustration_issues.append((
                    'error',
                    'sourced_image_invalid_license_tier',
                    f"{filename} has invalid license_tier {tier!r} in "
                    "images/image_sources.json.",
                ))
            if tier != 'manual' and not str(
                item.get('attribution_text') or ''
            ).strip():
                self._illustration_issues.append((
                    'error',
                    'sourced_image_missing_attribution_text',
                    f"{filename} has license_tier {tier!r} but no "
                    "attribution_text in images/image_sources.json.",
                ))
            if tier == 'attribution-required' and not str(
                item.get('author') or ''
            ).strip():
                self._illustration_issues.append((
                    'error',
                    'sourced_image_missing_author',
                    f"{filename} requires attribution but has no author in "
                    "images/image_sources.json.",
                ))

    def _check_animation_config_contract(self, dir_path: Path) -> None:
        """Project-level animations.json reference checks."""
        project_path = self._resolve_project_path(dir_path)
        config_path = project_path / (self.animation_config or 'animations.json')
        if (
            _load_animation_config is None
            or _validate_animation_config is None
            or _validate_animation_config_errors is None
            or _validate_transition_config is None
        ):
            if config_path.is_file():
                detail = _animation_config_import_error or 'unknown import error'
                self._animation_issues.append((
                    'error',
                    f'animations.json validation is unavailable: {detail}',
                ))
            return
        try:
            config = _load_animation_config(project_path, self.animation_config)
            if self.no_animations and config:
                config = advance_only_config(config)
        except Exception as exc:
            self._animation_issues.append(('error', f"{config_path.name} is invalid: {exc}"))
            return
        if not config:
            return
        fatal_errors = list(dict.fromkeys(
            _validate_transition_config(config)
            + _validate_animation_config_errors(config)
        ))
        for error in fatal_errors:
            self._animation_issues.append(('error', error))
        for message in _validate_animation_config(project_path, config):
            severity = (
                'warning'
                if ' has no id and cannot be customized in animations.json' in message
                else 'error'
            )
            self._animation_issues.append((severity, message))

    def _check_template_contract(
        self,
        dir_path: Path,
        svg_files: List[Path],
        *,
        check_structure: bool,
    ) -> None:
        """Check reusable-template structure, roster, and placeholder hints.

        - **Roster mismatch (orphan / missing)** is reported as an *error*: a
          stale roster will produce a wrong ``layouts_index.json`` entry.
        - **Explicit structure gaps** are errors when positive structure checks
          are enabled: every current reusable SVG declares its Master and Layout
          identity. Zero-placeholder Layouts are valid. Legacy template-mode
          packages fail and must be replaced by a new create-template workspace.
        - **Placeholder gaps** are reported as *warnings*. Templates may
          legitimately omit conventional placeholders or swap them out (e.g.
          ``{{CLOSING_MESSAGE}}`` instead of ``{{THANK_YOU}}``), and a content
          variant may use a bespoke slot vocabulary. Designers can declare
          their own per-stem expectations via ``placeholders:`` frontmatter
          in ``design_spec.md`` to suppress these warnings explicitly.

        Issues are aggregated and printed in :py:meth:`print_summary` so the
        per-file report stays focused on intrinsic SVG validity.
        """
        spec_path = _roster_spec_path(dir_path)
        spec_text = (
            spec_path.read_text(encoding='utf-8')
            if spec_path is not None and spec_path.exists()
            else ""
        )
        declared_structure_mode = _declared_template_structure_mode(dir_path)
        mode_error_recorded = False
        if declared_structure_mode != 'structured':
            mode_error_recorded = True
            self._template_issues.append((
                'error',
                'explicit_structure_mode',
                "design_spec.md frontmatter must declare "
                "native_structure_mode: structured; legacy template-mode "
                "workspaces must be re-created through create-template",
            ))
        if check_structure:
            native_contract_path = dir_path / NATIVE_STRUCTURE_PATH
            source_template_path = dir_path / SOURCE_PPTX_PATH
            legacy_structure_detected = False
            for svg_file in svg_files:
                try:
                    root = ET.parse(svg_file).getroot()
                except (OSError, ET.ParseError):
                    continue
                if not root.get('data-pptx-master'):
                    legacy_structure_detected = True
                    self._template_issues.append((
                        'error',
                        'explicit_master_missing',
                        f"{svg_file.name}: reusable templates require root "
                        "data-pptx-master metadata",
                    ))
                if not root.get('data-pptx-master-name'):
                    legacy_structure_detected = True
                    self._template_issues.append((
                        'error',
                        'explicit_master_name_missing',
                        f"{svg_file.name}: reusable templates require root "
                        "data-pptx-master-name metadata",
                    ))
                if not root.get('data-pptx-layout'):
                    self._template_issues.append((
                        'error',
                        'explicit_structure_missing',
                        f"{svg_file.name}: reusable templates require root "
                        "data-pptx-layout metadata",
                    ))
                if not root.get('data-pptx-layout-name'):
                    self._template_issues.append((
                        'error',
                        'explicit_structure_name_missing',
                        f"{svg_file.name}: reusable templates require root "
                        "data-pptx-layout-name metadata",
                    ))
                if root.get('data-pptx-layout-kind') is not None:
                    legacy_structure_detected = True
                    self._template_issues.append((
                        'error',
                        'deck_instance_layout_kind',
                        f"{svg_file.name}: reusable template prototypes must omit "
                        "legacy data-pptx-layout-kind metadata",
                    ))
                if any(
                    child.get('data-pptx-placeholder') is not None
                    and child.tag.rsplit('}', 1)[-1] != 'g'
                    for child in list(root)
                ):
                    legacy_structure_detected = True
                missing_bounds = [
                    child.get('id') or child.tag.rsplit('}', 1)[-1]
                    for child in list(root)
                    if child.get('data-pptx-placeholder') is not None
                    and child.get('data-pptx-bounds') is None
                ]
                if missing_bounds:
                    legacy_structure_detected = True
                    self._template_issues.append((
                        'error',
                        'placeholder_bounds_missing',
                        f"{svg_file.name}: reusable templates require "
                        "explicit design-zone data-pptx-bounds; missing: "
                        + ', '.join(missing_bounds),
                    ))
            if native_contract_path.exists() or source_template_path.exists():
                legacy_structure_detected = True
                self._template_issues.append((
                    'error',
                    'legacy_native_structure_pair',
                    "source-analysis native_structure/source.pptx contracts "
                    "must not be packaged as reusable template inputs; rebuild "
                    "through "
                    "skills/ppt-master/workflows/create-template.md",
                ))

            if declared_structure_mode != 'structured':
                legacy_structure_detected = True
                if not mode_error_recorded:
                    self._template_issues.append((
                        'error',
                        'explicit_structure_mode',
                        "design_spec.md frontmatter must declare "
                        "native_structure_mode: structured",
                    ))
            if legacy_structure_detected:
                self._template_issues.append((
                    'error',
                    'legacy_structure_contract',
                    "legacy template structure detected; create a new current "
                    "workspace through skills/ppt-master/workflows/"
                    "create-template.md before Step 3 consumption",
                ))
        spec_pages = self._extract_spec_roster(spec_text) if spec_text else []
        custom_contract = self._extract_frontmatter_placeholders(spec_text) if spec_text else {}

        on_disk = {p.stem for p in svg_files}
        self._template_roster_pages = len(spec_pages)

        if spec_pages:
            spec_set = set(spec_pages)
            orphan = sorted(on_disk - spec_set)
            missing = sorted(spec_set - on_disk)
            for page in orphan:
                self._template_issues.append((
                    'error',
                    'roster_orphan',
                    f"{page}.svg exists on disk but is not listed in design_spec.md Page Roster",
                ))
            for page in missing:
                self._template_issues.append((
                    'error',
                    'roster_missing',
                    f"design_spec.md Page Roster lists {page} but {page}.svg is missing on disk",
                ))
        elif spec_path is not None and spec_path.exists():
            # design_spec.md is present but the roster parser found nothing —
            # reusable template workspaces always fail closed.
            self._template_issues.append((
                'error',
                'roster_unknown',
                f"could not extract page roster from {spec_path.name}; "
                "skipping orphan/missing checks",
            ))
        else:
            self._template_issues.append((
                'error',
                'spec_missing',
                "one Layout or Deck Design Spec is required for every SVG roster",
            ))

        # Per-file placeholder coverage. Variants reuse the parent type's set
        # (e.g. 03a_content_two_col.svg ↔ 03_content rules) unless the spec
        # frontmatter overrides that page (custom_contract takes precedence).
        for svg_file in svg_files:
            expected = self._lookup_template_contract(
                svg_file.stem, overrides=custom_contract,
            )
            if expected is None:
                continue  # extension pages or stems with no convention
            try:
                content = svg_file.read_text(encoding='utf-8')
            except OSError:
                continue
            for placeholder in expected:
                if placeholder not in content:
                    self._template_issues.append((
                        'warning',
                        'placeholder_hint',
                        f"{svg_file.name}: missing conventional placeholder {placeholder} "
                        "(declare 'placeholders:' frontmatter in design_spec.md to silence)",
                    ))

    @staticmethod
    def _extract_frontmatter_placeholders(spec_text: str) -> Dict[str, Tuple[str, ...]]:
        """Read the optional ``placeholders:`` map from design_spec.md frontmatter.

        Shape:

        .. code-block:: yaml

            placeholders:
              01_cover: ["{{TITLE}}", "{{BRAND_LOGO}}"]
              03_content: []        # explicitly assert "no expectation"
              03a_content_two_col:  # variant-specific override
                - "{{LEFT_TITLE}}"
                - "{{RIGHT_TITLE}}"

        Each key is a stem (full filename without ``.svg``) or page-type prefix
        (``01_cover``). An empty list silences the default convention for that
        stem; a populated list replaces the default. Stems / prefixes not
        listed fall back to ``DEFAULT_PLACEHOLDER_CONVENTION``.

        We parse with PyYAML when available; otherwise we fall back to a
        minimal regex that handles the documented shape.
        """
        if not spec_text.startswith("---\n"):
            return {}
        end = spec_text.find("\n---\n", 4)
        if end == -1:
            return {}
        block = spec_text[4:end]

        try:
            import yaml  # type: ignore
        except ImportError:
            return _parse_placeholders_fallback(block)

        try:
            data = yaml.safe_load(block) or {}
        except yaml.YAMLError:
            return {}
        if not isinstance(data, dict):
            return {}
        raw = data.get("placeholders")
        if not isinstance(raw, dict):
            return {}

        out: Dict[str, Tuple[str, ...]] = {}
        for stem, value in raw.items():
            if not isinstance(stem, str):
                continue
            if isinstance(value, list):
                out[stem] = tuple(str(v) for v in value)
            elif value is None:
                out[stem] = ()
        return out

    @staticmethod
    def _extract_spec_roster(spec_text: str) -> List[str]:
        """Best-effort: extract the page roster from design_spec.md.

        Templates do not share a uniform section index for the roster — the
        personality-only skeleton puts it at §V "Page Roster"; legacy specs use
        §VI "Page Roster" or bury filenames under §VII "Page Types" as
        ``### N. Cover Page (01_cover.svg)``. We match by title (any roman
        index), then fall back to scanning the whole document for any
        backtick-wrapped ``<stem>.svg`` reference.

        Returns the deduplicated stem list in document order. Empty result
        means we can't determine the roster confidently — caller should treat
        that as "skip orphan/missing checks", not as "no pages declared".
        """
        # Pass 1: explicit roster section, any roman numeral.
        sections = list(re.finditer(
            r"^##\s+[IVX]+\.\s+(?:(?:SVG\s+)?Page Roster|Page Structure|Pages|Page Types)\b.*?(?=^##\s+|\Z)",
            spec_text,
            re.MULTILINE | re.DOTALL | re.IGNORECASE,
        ))
        roster_scope = next(
            (
                section.group(0)
                for section in sections
                if re.match(
                    r"^##\s+[IVX]+\.\s+(?:SVG\s+)?Page Roster\b",
                    section.group(0),
                    re.IGNORECASE,
                )
            ),
            None,
        )
        scope = roster_scope or next(
            (
                section.group(0)
                for section in sections
                if re.search(r"[`\(][0-9A-Za-z_]+\.svg[`\)]", section.group(0))
            ),
            sections[0].group(0) if sections else None,
        )

        # Pass 2: full document. We *only* trust this scan when the explicit
        # roster scan came up empty (no `<stem>.svg` references inside it) —
        # otherwise the explicit section's deliberate roster wins over loose
        # mentions elsewhere.
        explicit_scope = bool(
            scope and re.search(r"[`\(][0-9A-Za-z_]+\.svg[`\)]", scope)
        )
        if explicit_scope:
            text = scope
        else:
            text = spec_text

        stems: List[str] = []
        seen: set = set()
        # Accept backtick-quoted (`01_cover.svg`) and parenthesized
        # (01_cover.svg) forms — existing specs use either.
        svg_ref_re = re.compile(r"[`\(]([0-9A-Za-z_]+\.svg)[`\)]")
        for match in svg_ref_re.finditer(text):
            stem = match.group(1)[:-4]
            if stem in seen or (not explicit_scope and not re.match(r"^\d", stem)):
                continue
            seen.add(stem)
            stems.append(stem)

        # If the explicit §VI scan listed bare stems (without .svg), accept
        # those as fallback — but only when they were inside that section.
        if not stems and scope:
            for match in re.finditer(r"`([0-9]{2}[a-z]?_[A-Za-z0-9_]+)`", scope):
                stem = match.group(1)
                if stem in seen:
                    continue
                seen.add(stem)
                stems.append(stem)

        return stems

    @classmethod
    def _lookup_template_contract(
        cls, stem: str, *,
        overrides: Dict[str, Tuple[str, ...]] | None = None,
    ) -> Tuple[str, ...] | None:
        """Resolve a SVG stem to its expected placeholder set.

        Resolution order, first hit wins:
        1. ``overrides[stem]`` — frontmatter entry for the exact filename
        2. ``overrides[<page_type_prefix>]`` — frontmatter entry for the
           variant's parent type (e.g. ``03_content`` for
           ``03a_content_two_col``)
        3. ``DEFAULT_PLACEHOLDER_CONVENTION[<page_type>]`` — keyed by the
           type token alone, so it applies regardless of where the type
           lands in the template's presentation-order numbering

        Returns ``None`` for stems with no matching convention or override —
        e.g. extension pages like ``05_section_break``. ``()`` (empty tuple)
        is a valid value meaning "no expected placeholders" — used to
        explicitly silence the default convention.
        """
        overrides = overrides or {}
        if stem in overrides:
            return overrides[stem]

        # Variant convention: <NN><letter>?_<rest>; strip the letter to find
        # the parent type prefix, e.g. "03a_content_two_col" -> "03_content".
        match = re.match(r"^(\d{2})([a-z])?_([a-z]+)", stem)
        if not match:
            return None
        num, _letter, kind = match.groups()
        key = f"{num}_{kind}"
        if key in overrides:
            return overrides[key]
        return cls.DEFAULT_PLACEHOLDER_CONVENTION.get(kind)

    def _print_result(self, result: Dict):
        """Print check result for a single file"""
        if result['passed']:
            if result['warnings']:
                icon = "[WARN]"
                status = "Passed (with warnings)"
            else:
                icon = "[OK]"
                status = "Passed"
        else:
            icon = "[ERROR]"
            status = "Failed"

        print(f"{icon} {result['file']} - {status}")

        # Display basic info
        if result['info']:
            info_items = []
            if 'viewbox' in result['info']:
                info_items.append(f"viewBox: {result['info']['viewbox']}")
            calibration = result['info'].get(
                'roundtrip_text_calibration'
            )
            if isinstance(calibration, dict):
                factor = calibration.get('factor')
                measured = calibration.get('measured_unchanged')
                positive = calibration.get('positive_unchanged')
                if (
                    isinstance(factor, (int, float))
                    and isinstance(measured, int)
                    and isinstance(positive, int)
                ):
                    info_items.append(
                        f'text calibration: {factor:.1%} '
                        f'({positive}/{measured} unchanged source texts)'
                    )
            if info_items:
                print(f"   {' | '.join(info_items)}")

        # Diagnostics preserve error-first ordering and the complete warning set.
        shown = set()
        for finding in result['diagnostics']:
            if finding['severity'] == 'error':
                print(f"   [ERROR] {finding['message']}")
            else:
                print(f"   [WARN] {finding['message']}")
                if finding['rule'] != 'readability_body_small_text':
                    continue
            line = diagnostics.repair_line(finding)
            if line not in shown:
                print(f"     {line}")
                shown.add(line)

        print()

    def print_summary(self):
        """Print check summary"""
        self._apply_aggregated_issue_counts()

        print("=" * 80)
        print("[SUMMARY] Check Summary")
        print("=" * 80)

        print(f"\nTotal files: {self.summary['total']}")
        print(
            f"  [OK] Fully passed: {self.summary['passed']} ({self._percentage(self.summary['passed'])}%)")
        file_warnings = self.summary.get('file_warnings', self.summary['warnings'])
        project_warnings = self.summary.get('project_warnings', 0)
        file_errors = self.summary.get('file_errors', self.summary['errors'])
        project_errors = self.summary.get('project_errors', 0)
        warn_suffix = (
            f" | Project-level warnings: {project_warnings}"
            if project_warnings else ""
        )
        err_suffix = (
            f" | Project-level errors: {project_errors}"
            if project_errors else ""
        )
        print(
            f"  [WARN] Files with warnings: {file_warnings} ({self._percentage(file_warnings)}%){warn_suffix}")
        print(
            f"  [ERROR] Files with errors: {file_errors} ({self._percentage(file_errors)}%){err_suffix}")

        self._print_provenance_category_summary()
        print(format_typography(summarize_svg_typography(self._typography)))
        self._print_carrier_receipt_summary()

        if self.issue_types:
            print(f"\nIssue categories:")
            for issue_type, count in sorted(self.issue_types.items(), key=lambda x: x[1], reverse=True):
                print(f"  {issue_type}: {count}")

        # spec_lock anchor comparison (only printed when a lock was found)
        self._print_anchor_value_summary()

        # Template-mode aggregation (orphan/missing roster + placeholder hints)
        self._print_template_summary()

        # Animation config aggregation.
        self._print_animation_summary()

        # Illustration strategy aggregation.
        self._print_illustration_summary()

        # Communication contract and per-page audience movement.
        self._print_communication_trace_summary()

        # Explicit PowerPoint master/layout structure aggregation.
        self._print_pptx_structure_summary()

        # Deck-level visual craft advisories.
        self._print_visual_craft_summary()

        # Source-owned import recovery belongs to the template, not this run.
        self._print_source_import_summary()

        # Show each project-level repair once, even across many affected assets.
        for line in dict.fromkeys(
            diagnostics.repair_line(item) for item in self._project_diagnostics()
            if item['severity'] == 'error'
        ):
            print(f"  {line}")

    def _carrier_receipt_summary(self) -> Dict:
        """Aggregate factual per-page carrier receipts for compact review."""
        checked = [
            result
            for result in self.results
            if result.get('info', {}).get('carrier_receipt')
        ]
        totals = Counter({
            'text_elements': 0,
            'image_placements': 0,
            'background_images': 0,
            'shaped_clips': 0,
            'nested_crops': 0,
            'icons': 0,
            'svg_geometry_elements': 0,
            'preset_shapes': 0,
            'expressive_preset_shapes': 0,
            'page_frame_elements': 0,
            'marker_uses': 0,
            'inline_emphasis_runs': 0,
            'gradient_uses': 0,
            'filter_uses': 0,
            'text_effects': 0,
        })
        pages_with = Counter({
            'images': 0,
            'shaped_clips': 0,
            'icons': 0,
            'presets': 0,
            'expressive_presets': 0,
            'charts': 0,
            'tables': 0,
            'formulas': 0,
            'inline_emphasis_runs': 0,
            'gradient_uses': 0,
            'filter_uses': 0,
            'text_effects': 0,
        })
        geometry_counts: Counter[str] = Counter()
        preset_names: Counter[str] = Counter()
        native_objects: Counter[str] = Counter()
        image_fit_modes = Counter({'meet': 0, 'slice': 0, 'none': 0})
        image_frame_shares: List[float] = []

        basic_presets = _CONNECTOR_PRESET_TYPES | {'rect', 'roundRect', 'ellipse'}
        expressive_preset_names: Counter[str] = Counter()

        for result in checked:
            receipt = result['info']['carrier_receipt']
            images = receipt['images']
            geometry = receipt['geometry']
            native = receipt['native_objects']
            effects = receipt.get('effects', {})
            totals['text_elements'] += receipt['text_elements']
            totals['image_placements'] += images['placements']
            totals['background_images'] += images.get('background_placements', 0)
            totals['shaped_clips'] += images.get('shaped_clips', 0)
            totals['nested_crops'] += images.get('nested_crops', 0)
            image_fit_modes.update(images.get('fit_modes', {}))
            totals['icons'] += receipt['icons']
            totals['preset_shapes'] += geometry['preset_shapes']
            page_expressive = {
                name: count for name, count in geometry['preset_names'].items()
                if name not in basic_presets
            }
            totals['expressive_preset_shapes'] += sum(page_expressive.values())
            expressive_preset_names.update(page_expressive)
            totals['page_frame_elements'] += geometry['page_frame_elements']
            totals['marker_uses'] += sum(geometry['marker_uses'].values())
            geometry_counts.update(geometry['svg_elements'])
            preset_names.update(geometry['preset_names'])
            native_objects.update(native)

            if images['placements']:
                pages_with['images'] += 1
                image_frame_shares.append(images['max_frame_share'])
            if images.get('shaped_clips'):
                pages_with['shaped_clips'] += 1
            if receipt['icons']:
                pages_with['icons'] += 1
            if geometry['preset_shapes']:
                pages_with['presets'] += 1
            if page_expressive:
                pages_with['expressive_presets'] += 1
            if native.get('chart'):
                pages_with['charts'] += 1
            if native.get('table'):
                pages_with['tables'] += 1
            if native.get('formula_block') or native.get('formula_inline'):
                pages_with['formulas'] += 1
            for name in (
                'inline_emphasis_runs',
                'gradient_uses',
                'filter_uses',
                'text_effects',
            ):
                count = effects.get(name, 0)
                totals[name] += count
                if count > 0:
                    pages_with[name] += 1

        totals['svg_geometry_elements'] = sum(geometry_counts.values())
        frame_share_range = (
            [round(min(image_frame_shares), 4), round(max(image_frame_shares), 4)]
            if image_frame_shares
            else []
        )
        relationships = self._relationship_page_counts(checked)
        framing_entries = [
            (str(result.get('file') or ''), result['info']['carrier_receipt']['framing'])
            for result in checked
            if result['info']['carrier_receipt'].get('framing')
        ]
        framing_summary = frame_density.summarize_deck_framing(framing_entries)
        return {
            'scope': 'informational-not-a-quota',
            'pages': len(checked),
            'totals': dict(totals),
            'pages_with': dict(pages_with),
            'framing': framing_summary,
            'relationship_pages': relationships['named'] if relationships is not None else None,
            'relationship_none_pages': relationships['none'] if relationships is not None else None,
            'relationship_unparsed_pages': relationships['unparsed'] if relationships is not None else None,
            'geometry_elements': dict(sorted(geometry_counts.items())),
            'preset_names': dict(sorted(preset_names.items())),
            'expressive_preset_names': dict(sorted(expressive_preset_names.items())),
            'native_objects': dict(sorted(native_objects.items())),
            'image_fit_modes': dict(image_fit_modes),
            'image_page_max_frame_share_range': frame_share_range,
        }

    def _relationship_page_counts(self, checked: List[Dict]) -> Counter[str] | None:
        """Match checked SVG numbers to unique §IX slides, including partial rosters."""
        slide_keys = set()
        directory = None
        for result in checked:
            path = Path(result.get('path') or '')
            number = re.match(r'([0-9]+)', path.stem)
            if not number or (directory is not None and path.parent != directory):
                return None
            directory = path.parent
            key = f"slide:{int(number[1]):02d}"
            if key in slide_keys:
                return None
            slide_keys.add(key)
        if directory is None:
            return None
        spec_path = self._resolve_project_path(directory) / 'design_spec.md'
        if not spec_path.is_file():
            return None
        try:
            text = spec_path.read_text(encoding='utf-8-sig')
            if outline_mode(text) == 'unrestricted':
                return None
            blocks = split_spec_blocks(text).blocks
        except (OSError, ValueError):
            return None
        counts = Counter()
        for block in blocks:
            key = block.key.partition('~')[0]
            if block.kind != 'slide' or key not in slide_keys:
                continue
            if key != block.key:  # Duplicate slide number in the outline.
                return None
            counts[_slide_relationship_status(text[block.start:block.end])] += 1
        return counts if sum(counts.values()) == len(slide_keys) else None

    def _print_carrier_receipt_summary(self) -> None:
        """Print a compact actual-use receipt without a score or threshold."""
        if self.template_mode:
            return
        receipt = self._carrier_receipt_summary()
        if not receipt['pages']:
            return
        totals = receipt['totals']
        native = receipt['native_objects']
        print("\n[CARRIERS] Actual-use receipt (informational; not a quota)")
        print(
            f"  Pages: {receipt['pages']} | text: {totals['text_elements']} | "
            f"images: {totals['image_placements']} | icons: {totals['icons']}"
        )
        if receipt['relationship_pages'] is not None:
            print(
                f"  Relationship pages: {receipt['relationship_pages']} (checked §IX slides) | "
                f"none={receipt['relationship_none_pages']}, unparsed={receipt['relationship_unparsed_pages']}"
            )
        print(
            f"  Geometry: SVG elements {totals['svg_geometry_elements']} | "
            f"native presets {totals['preset_shapes']} | "
            f"page-frame elements {totals['page_frame_elements']} | "
            f"marker uses {totals['marker_uses']}"
        )
        framing = receipt.get('framing')
        if framing:
            rep = len(framing.get('repeated_panel_pages') or [])
            print(
                f"  Framing: content panels {framing['content_panels']} "
                f"({framing['content_per_slide']}/slide) | "
                f"stroked {framing['stroked_panels']} ({framing['stroked_per_slide']}/slide) | "
                f"enclosed text {framing['enclosed_text_pct']}% | "
                f"repeated-panel pages {rep} | "
                f"shared rules {framing['shared_rules']} | "
                f"edge-bleed photos {framing['edge_bleed_photos']} | "
                f"shared top header {framing['shared_top_header_pages']}/{framing['content_pages']} content pages | "
                f"non-rectangular visual pages {framing['non_rect_visual_pages']}"
            )
        pages_with = receipt['pages_with']
        if totals['image_placements']:
            fits = receipt['image_fit_modes']
            print(
                f"  Image treatments: shaped clips {totals['shaped_clips']} "
                f"(pages {pages_with['shaped_clips']}) | nested crops {totals['nested_crops']} | "
                f"fit meet={fits['meet']}, slice={fits['slice']}, none={fits['none']}"
            )
        print(
            f"  Effects: inline emphasis {totals['inline_emphasis_runs']} "
            f"(pages {pages_with['inline_emphasis_runs']}) | "
            f"gradients {totals['gradient_uses']} "
            f"(pages {pages_with['gradient_uses']}) | "
            f"filters {totals['filter_uses']} "
            f"(pages {pages_with['filter_uses']}) | "
            f"text effects {totals['text_effects']} "
            f"(pages {pages_with['text_effects']})"
        )
        print(
            f"  Native objects: charts {native.get('chart', 0)} | "
            f"tables {native.get('table', 0)} | formulas "
            f"{native.get('formula_block', 0) + native.get('formula_inline', 0)}"
        )
        presets = receipt['preset_names']
        preset_text = (
            ', '.join(f'{name} x{count}' for name, count in presets.items())
            if presets
            else '(none)'
        )
        print(f"  Presets: {preset_text} (expressive={totals['expressive_preset_shapes']})")
        print(f"  Pages carrying a preset or connector: {pages_with['presets']}")
        image_range = receipt['image_page_max_frame_share_range']
        if image_range:
            print(
                "  Largest image-frame share on image pages: "
                f"{image_range[0] * 100:.1f}%–{image_range[1] * 100:.1f}%"
            )

    def _print_provenance_category_summary(self):
        """Print compact JSON-equivalent counts for token-safe gate handling."""
        categories = self._provenance_categories()
        unchanged_mirror = self.template_mode and self.results and all(
            result.get('info', {}).get('mirror_source_unchanged')
            for result in self.results
        )
        rows = (
            (
                'blocking',
                len(categories['blocking']),
                'hard findings; gate also requires exit 0',
            ),
            (
                'introduced',
                len(categories['introduced']),
                ('advisory; mirror: source-authored spellings, workspace unmodified'
                 if unchanged_mirror else 'advisory; new or changed'),
            ),
            (
                'inherited',
                len(categories['inherited']),
                'informational; prototype-identical',
            ),
            (
                'source-import',
                _source_import_warning_count(categories['source_import']),
                'informational; source-conversion loss',
            ),
        )

        print("\nProvenance categories:")
        for name, count, note in rows:
            print(f"  {f'{name}: {count}':<20} {note}")

    def _print_animation_summary(self):
        """Print animations.json validation issues if present."""
        if not self._animation_issues:
            return

        errors = [item for item in self._animation_issues if item[0] == 'error']
        warnings = [item for item in self._animation_issues if item[0] == 'warning']

        print("\n[ANIMATION] animations.json checks")
        for _severity, msg in errors:
            print(f"  [ERROR] {msg}")
        for _severity, msg in warnings:
            print(f"  [WARN] {msg}")

    def _print_illustration_summary(self):
        """Print project-level illustration strategy issues if present."""
        if not self._illustration_issues:
            return

        errors = [item for item in self._illustration_issues if item[0] == 'error']
        warnings = [item for item in self._illustration_issues if item[0] == 'warning']

        print("\n[IMAGES] Image resource checks")
        if errors:
            print(f"  Errors ({len(errors)}):")
            for _severity, kind, msg in errors:
                print(f"    [{kind}] {msg}")
        if warnings:
            print(f"  Warnings ({len(warnings)}):")
            for _severity, kind, msg in warnings:
                print(f"    [{kind}] {msg}")

    def _print_pptx_structure_summary(self):
        """Print project-level PowerPoint structure contract issues."""
        if not self._pptx_structure_issues:
            return
        print("\n[PPTX STRUCTURE] Master/layout contract checks")
        for severity, message in self._pptx_structure_issues:
            print(f"  [{severity.upper()}] {message}")

    def _print_communication_trace_summary(self):
        """Print project-level communication trace issues."""
        if not self._communication_trace_issues:
            return
        print("\n[COMMUNICATION TRACE] Contract, Audience move, and outline roster checks")
        for severity, message in self._communication_trace_issues:
            print(f"  [{severity.upper()}] {message}")

    def _print_visual_craft_summary(self):
        """Print deck-level visual craft advisory warnings."""
        if not self._visual_craft_issues:
            return
        print("\n[VISUAL CRAFT] Deck-level visual variety and richness checks")
        for severity, kind, message in self._visual_craft_issues:
            print(f"  [{severity.upper()}] [{kind}] {message}")

    def _print_source_import_summary(self):
        """Print source-owned tolerant-import diagnostics as information."""
        warning_count = _source_import_warning_count(
            self._source_import_summary
        )
        if warning_count <= 0:
            return
        print("\n[SOURCE IMPORT] Template-owned compatibility diagnostics")
        print(
            f"  [INFO] {warning_count} source-import warning(s); unchanged "
            "template recovery is not attributed to generated content."
        )
        by_code = self._source_import_summary.get('by_code')
        if isinstance(by_code, dict):
            for code, count in sorted(by_code.items()):
                print(f"    {code}: {count}")

    def _print_template_summary(self):
        """Aggregate template-mode roster / placeholder issues at the bottom.

        Errors land under the ``errors`` summary count (so the exit signal
        from ``main`` agrees), warnings under ``warnings``. Both are listed
        per file so the user can act on them directly.
        """
        if not self._template_issues and self._spec_only_template_kind is None:
            return

        errors = [item for item in self._template_issues if item[0] == 'error']
        warnings = [item for item in self._template_issues if item[0] == 'warning']

        print("\n[TEMPLATE] Template mode checks")
        if errors:
            print(f"  Errors ({len(errors)}):")
            for _sev, kind, msg in errors:
                print(f"    [{kind}] {msg}")
        if warnings:
            print(f"  Warnings ({len(warnings)}):")
            for _sev, kind, msg in warnings:
                print(f"    [{kind}] {msg}")
        if self._spec_only_template_kind is not None and not errors:
            pretty_kind = self._spec_only_template_kind.title()
            print(f"  {pretty_kind} design_spec.md contract passed.")
        if not errors:
            if self._template_roster_pages:
                print(
                    f"  Roster contract passed "
                    f"({self._template_roster_pages} declared page(s) matched)."
                )
            if self._spec_only_template_kind is None:
                print("  No structural roster issues.")
                print("  Conventional placeholder-name hints may be declared through "
                      "'placeholders:' frontmatter. Placeholder bounds are mandatory "
                      "design-zone metadata.")

    def _apply_aggregated_issue_counts(self):
        """Mirror project-level aggregate issues into summary counters once."""
        if self._aggregate_counts_applied:
            return
        self._aggregate_counts_applied = True
        self.summary['file_errors'] = self.summary['errors']
        self.summary['file_warnings'] = self.summary['warnings']

        animation_errors = [item for item in self._animation_issues if item[0] == 'error']
        animation_warnings = [item for item in self._animation_issues if item[0] == 'warning']
        self.summary['errors'] += len(animation_errors)
        self.summary['warnings'] += len(animation_warnings)
        for severity, _msg in self._animation_issues:
            self.issue_types[f'animation_config_{severity}'] += 1

        template_errors = [item for item in self._template_issues if item[0] == 'error']
        template_warnings = [item for item in self._template_issues if item[0] == 'warning']
        self.summary['errors'] += len(template_errors)
        self.summary['warnings'] += len(template_warnings)
        for severity, kind, _msg in self._template_issues:
            self.issue_types[f'template_{kind}_{severity}'] += 1

        illustration_errors = [item for item in self._illustration_issues if item[0] == 'error']
        illustration_warnings = [item for item in self._illustration_issues if item[0] == 'warning']
        self.summary['errors'] += len(illustration_errors)
        self.summary['warnings'] += len(illustration_warnings)
        for severity, kind, _msg in self._illustration_issues:
            self.issue_types[f'illustration_{kind}_{severity}'] += 1

        communication_errors = [
            item for item in self._communication_trace_issues
            if item[0] == 'error'
        ]
        communication_warnings = [
            item for item in self._communication_trace_issues
            if item[0] == 'warning'
        ]
        self.summary['errors'] += len(communication_errors)
        self.summary['warnings'] += len(communication_warnings)
        for severity, _msg in self._communication_trace_issues:
            self.issue_types[f'communication_trace_{severity}'] += 1

        structure_errors = [item for item in self._pptx_structure_issues if item[0] == 'error']
        structure_warnings = [item for item in self._pptx_structure_issues if item[0] == 'warning']
        self.summary['errors'] += len(structure_errors)
        self.summary['warnings'] += len(structure_warnings)
        for severity, _msg in self._pptx_structure_issues:
            self.issue_types[f'pptx_structure_{severity}'] += 1

        craft_errors = [item for item in self._visual_craft_issues if item[0] == 'error']
        craft_warnings = [item for item in self._visual_craft_issues if item[0] == 'warning']
        self.summary['errors'] += len(craft_errors)
        self.summary['warnings'] += len(craft_warnings)
        for severity, kind, _msg in self._visual_craft_issues:
            self.issue_types[f'visual_craft_{kind}_{severity}'] += 1

        self.summary['project_errors'] = self.summary['errors'] - self.summary['file_errors']
        self.summary['project_warnings'] = self.summary['warnings'] - self.summary['file_warnings']

    def _print_anchor_value_summary(self):
        """Print anchor comparisons without treating contextual paint/type as drift."""
        if not self._lock_seen:
            return
        has_contextual = any(
            self._anchor_value_summary[category]
            for category in ('colors', 'fonts')
        )
        has_undeclared_sizes = bool(self._anchor_value_summary['sizes'])
        if not has_contextual and not has_undeclared_sizes:
            print(
                "\n[OK] spec_lock anchor comparison: no additional contextual "
                "colors/fonts or out-of-band font sizes"
            )
            return

        if has_contextual:
            print("\nContextual values beyond spec_lock anchors (informational):")
            for category, label in (
                ('colors', 'Colors'),
                ('fonts', 'Font families'),
            ):
                items = self._anchor_value_summary.get(category, {})
                if not items:
                    continue
                entries = sorted(
                    items.items(), key=lambda item: (-len(item[1]), item[0])
                )
                print(f"  {label}:")
                for val, files in entries:
                    count = len(files)
                    suffix = "file" if count == 1 else "files"
                    print(f"    {val}  ({count} {suffix})")
            print(
                "Note: contextual page paint, gradient/effect colors, and "
                "export-safe typefaces are allowed.\n"
                "      Add a spec_lock row only when a value becomes a "
                "recurring named semantic role."
            )

        if has_undeclared_sizes:
            print(
                "\nTypography sizes outside every declared role anchor ±2px "
                "(up to 2 occurrences are sparse; the 3rd is recurring):"
            )
            entries = sorted(
                self._anchor_value_summary['sizes'].items(),
                key=lambda item: (-len(item[1]), item[0]),
            )
            for val, files in entries:
                occurrences = self._undeclared_size_occurrences.get(
                    val,
                    len(files),
                )
                file_count = len(files)
                file_suffix = "file" if file_count == 1 else "files"
                policy = (
                    "sparse"
                    if occurrences <= SPARSE_UNDECLARED_FONT_SIZE_MAX_OCCURRENCES
                    else "recurring — declare a role"
                )
                print(
                    f"  {val}  ({occurrences} occurrences in {file_count} "
                    f"{file_suffix}; {policy})"
                )

    def _percentage(self, count: int) -> int:
        """Calculate percentage"""
        if self.summary['total'] == 0:
            return 0
        return min(100, int(count / self.summary['total'] * 100))

    def export_report(self, output_file: str = 'svg_quality_report.txt'):
        """Export check report"""
        self._apply_aggregated_issue_counts()
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write("PPT Master SVG Quality Check Report\n")
            f.write("=" * 80 + "\n\n")

            for result in self.results:
                status = "[OK] Passed" if result['passed'] else "[ERROR] Failed"
                f.write(f"{status} - {result['file']}\n")
                f.write(f"Path: {result.get('path', 'N/A')}\n")

                if result['info']:
                    f.write(f"Info: {result['info']}\n")

                if result['errors']:
                    f.write(f"\nErrors:\n")
                    for error in result['errors']:
                        f.write(f"  - {error}\n")

                if result['warnings']:
                    f.write(f"\nWarnings:\n")
                    for warning in result['warnings']:
                        f.write(f"  - {warning}\n")

                f.write("\n" + "-" * 80 + "\n\n")

            # Write summary
            f.write("\n" + "=" * 80 + "\n")
            f.write("Check Summary\n")
            f.write("=" * 80 + "\n\n")
            f.write(f"Total files: {self.summary['total']}\n")
            f.write(f"Fully passed: {self.summary['passed']}\n")
            f.write(f"Files with warnings: {self.summary.get('file_warnings', self.summary['warnings'])}\n")
            f.write(f"Files with errors: {self.summary.get('file_errors', self.summary['errors'])}\n")
            if self.summary.get('project_warnings', 0):
                f.write(f"Project-level warnings: {self.summary['project_warnings']}\n")
            if self.summary.get('project_errors', 0):
                f.write(f"Project-level errors: {self.summary['project_errors']}\n")

        print(f"\n[REPORT] Check report exported: {output_file}")

    def _project_issues(self) -> dict:
        """Expose the same project findings to provenance and repair reporting."""
        issues = {
            'template': [
                {'severity': severity, 'kind': kind, 'message': message}
                for severity, kind, message in self._template_issues
            ],
            'animation': [
                {'severity': severity, 'message': message}
                for severity, message in self._animation_issues
            ],
            'illustration': [
                {'severity': severity, 'kind': kind, 'message': message}
                for severity, kind, message in self._illustration_issues
            ],
            'communication_trace': [
                {'severity': severity, 'message': message}
                for severity, message in self._communication_trace_issues
            ],
            'pptx_structure': [
                {'severity': severity, 'message': message}
                for severity, message in self._pptx_structure_issues
            ],
            'visual_craft': [
                {'severity': severity, 'kind': kind, 'message': message}
                for severity, kind, message in self._visual_craft_issues
            ],
        }
        if self._input_issues:
            issues['input'] = [{'severity': 'error', 'message': msg} for msg in self._input_issues]
        return issues

    def _project_diagnostics(self) -> list[dict]:
        return [
            diagnostics.project_diagnostic(scope, **issue)
            for scope, issues in self._project_issues().items()
            for issue in issues
        ]

    def _provenance_categories(self) -> Dict[str, object]:
        """Classify every issue by provenance.

        Single source for the JSON report's ``categories`` block and the
        terminal summary, so the console and the report never disagree about
        what blocks a release export.
        """
        self._apply_aggregated_issue_counts()
        introduced: List[Dict[str, str]] = []
        blocking: List[Dict[str, str]] = []
        inherited: List[Dict[str, str]] = []
        for result in self.results:
            filename = str(result.get('file') or '')
            introduced.extend({
                'file': filename,
                'message': warning,
            } for warning in result.get('warnings', []))
            blocking.extend({
                'file': filename,
                'message': error,
            } for error in result.get('errors', []))
            info = result.get('info') or {}
            for item in info.get('inherited', []):
                if isinstance(item, dict):
                    inherited.append({
                        'file': filename,
                        'kind': str(item.get('kind') or 'prototype'),
                        'message': str(item.get('message') or ''),
                    })

        project_issues = self._project_issues()
        for group, issues in project_issues.items():
            for issue in issues:
                item = {
                    'scope': group,
                    'message': issue['message'],
                }
                if issue['severity'] == 'error':
                    blocking.append(item)
                else:
                    introduced.append(item)

        return {
            'blocking': blocking,
            'introduced': introduced,
            'inherited': inherited,
            'project_issues': project_issues,
            'source_import': dict(self._source_import_summary),
        }

    def export_json_report(
        self,
        output_file: str,
        *,
        target: str,
        stage: str,
    ) -> Dict:
        """Write and return the quality report so receipts use the same diagnostics."""
        categories = self._provenance_categories()
        blocking = categories['blocking']
        introduced = categories['introduced']
        inherited = categories['inherited']
        project_issues = categories['project_issues']

        # Keep the legacy `drift` JSON field for report compatibility. Its
        # colors/fonts entries are informational anchor comparisons; sparse
        # size entries are informational until their third occurrence.
        drift = {
            category: {
                value: sorted(files)
                for value, files in sorted(values.items())
            }
            for category, values in self._anchor_value_summary.items()
        }
        source_import = categories['source_import']
        payload = {
            'schema': 'ppt-master.svg-quality-report.v1',
            'stage': stage,
            'canonical_authoring': self.canonical_authoring,
            'target': str(Path(target).resolve()),
            'source_fingerprint': (
                self._roundtrip_source_fingerprint
                if self._roundtrip_source_fingerprint is not None
                else _quality_source_fingerprint(self.results)
            ),
            'summary': dict(self.summary),
            'issue_types': dict(sorted(self.issue_types.items())),
            'categories': {
                'blocking': {
                    'count': len(blocking),
                    'issues': blocking,
                },
                'introduced': {
                    'count': len(introduced),
                    'issues': introduced,
                },
                'inherited': {
                    'count': len(inherited),
                    'issues': inherited,
                },
                'source-import': {
                    'count': _source_import_warning_count(source_import),
                    'summary': source_import,
                },
            },
            'drift': drift,
            'carrier_receipt': self._carrier_receipt_summary(),
            'typography': summarize_svg_typography(self._typography),
            'font_usage': list(self._font_usage.values()),
            'project_issues': project_issues,
            'diagnostics': [
                item for result in self.results for item in result['diagnostics']
            ] + self._project_diagnostics(),
            'files': [
                {key: value for key, value in result.items() if key != 'diagnostics'}
                for result in self.results
            ],
        }
        report_path = Path(output_file)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
        print(f"\n[REPORT] JSON quality report exported: {report_path}")
        return payload


def _source_import_warning_count(summary: Dict[str, object]) -> int:
    """Return only a schema-compatible non-negative warning count."""
    value = summary.get('warning_count')
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _quality_source_fingerprint(results: List[Dict]) -> Dict[str, object]:
    """Bind a quality report to the exact SVG bytes that were checked."""
    files: List[Dict[str, object]] = []
    aggregate = hashlib.sha256()
    candidates = sorted(
        (
            result
            for result in results
            if result.get('exists') and result.get('path')
        ),
        key=lambda result: Path(str(result['path'])).name,
    )
    for result in candidates:
        path = Path(str(result['path']))
        file_sha256 = result.get('source_sha256')
        if not isinstance(file_sha256, str):
            files.append({
                'file': path.name,
                'sha256': None,
                'error': 'source bytes were not available during validation',
            })
            file_sha256 = 'unreadable'
        else:
            files.append({'file': path.name, 'sha256': file_sha256})
        aggregate.update(path.name.encode('utf-8'))
        aggregate.update(b'\0')
        aggregate.update(file_sha256.encode('ascii'))
        aggregate.update(b'\n')
    return {
        'algorithm': 'sha256',
        'digest': aggregate.hexdigest(),
        'file_count': len(files),
        'files': files,
    }
