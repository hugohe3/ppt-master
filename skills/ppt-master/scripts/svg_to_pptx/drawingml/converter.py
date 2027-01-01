"""Core SVG -> DrawingML dispatcher, group handling, and main entry point."""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import math
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from native_payloads import NativePayloadError, hydrate_native_payload_refs
from pptx_ooxml.ooxml import NS, SlideRef
from pptx_ooxml.package import PackagePartRegistry
from hyperlink_contract import (
    SHAPE_HYPERLINK_ATTR,
    project_hyperlink_errors,
    svg_hyperlink_href,
)
from pptx_shapes import (
    DRAWINGML_NS,
    UnknownPresetShapeError,
    has_relationship_attributes,
    resolve_preset_preview_hash,
    svg_text_fingerprint,
    validate_ooxml_xfrm,
)
from pptx_effects import project_effect_status_errors, txbody_has_run_effects
from pptx_to_svg.preset_authoring import (
    materialize_compact_authored_preset_tree,
    validate_authored_preset_tree,
)
from pptx_to_svg.preset_shorthand import reject_preset_shorthands
from resource_paths import icon_dir_for_project
from svg_authoring_view import (
    SEMANTIC_OBJECT_ATTRIBUTE,
    SEMANTIC_SHAPE_KIND,
    preset_preview_matches_carrier,
    semantic_geometry_carrier,
    semantic_shape_foreign_children,
    semantic_shape_text_component,
)
from svg_compatibility import normalize_single_child_group_filters
from svg_finalize.icon_contract import preset_markers, reject_icon_presets, require_inlined_icons
from svg_xml import is_svg_element, read_svg_root, reject_fragment_stubs

from .connectors import resolve_connector_targets
from .context import (
    TEXT_FLOW_PRESERVE,
    TEXT_FLOW_SPLIT,
    ConvertContext,
    RasterVariants,
    ShapeResult,
    resolve_text_flow,
)
from .hyperlinks import apply_shape_hyperlink
from .paths import (
    project_freeform_geometry_errors,
    project_gradient_geometry_errors,
)
from .theme_colors import ThemeColorSpec
from .theme_fonts import ThemeFontSpec
from .text_properties import (
    materialize_project_text_metrics,
    project_text_property_errors,
    resolve_project_font_sizes,
    resolve_project_letter_spacings,
)
from .utils import (
    ANGLE_UNIT,
    EMU_PER_PX,
    PROJECT_TEXT_IMAGE_FILL_ATTR,
    SVG_NS,
    _extract_inheritable_styles,
    _get_attr,
    _is_unit_axis_reflection,
    _rotate_matrix,
    _xml_escape,
    accumulated_transform_matrix,
    is_picture_effect_carrier,
    parse_svg_length,
    parse_transform_operations,
    parse_transform_matrix,
    rotation_pivot,
    project_definition_errors,
    project_definition_index,
    project_filter_errors,
    project_geometry_length_errors,
    project_gradient_errors,
    project_image_aspect_ratio_errors,
    project_mask_errors,
    project_marker_errors,
    project_opacity_errors,
    project_paint_errors,
    project_paint_reference_errors,
    project_stroke_style_errors,
    project_transform_errors,
    resolve_url_id,
    svg_hidden_reason,
    supports_full_project_transform,
    validate_dml_shape_matrix,
)
from .styles import (
    build_effect_xml, build_fill_xml,
    get_element_opacity, get_fill_opacity, get_stroke_opacity,
)
from .elements import (
    complete_preset_adjustments,
    shape_description_attr,
    shape_display_name,
    empty_clip_path_reason,
    convert_rect, convert_circle, convert_ellipse,
    convert_line, convert_path,
    convert_polygon, convert_polyline,
    convert_text, convert_image, convert_nested_svg,
    project_clip_path_errors,
    project_image_errors,
    project_nested_svg_crop_errors,
    register_text_image_fill,
)
from ..animation_config import (
    anchor_wrapped_group,
    effective_top_level,
    is_chrome_id,
    usable_animation_group_id,
)
from ..canvas_contract import (
    CanvasContractError,
    parse_project_svg_root,
    parse_project_viewbox,
)
from ..native_objects import (
    INLINE_FORMULA_ATTR,
    NativeMarkerAttributeError,
    convert_native_object,
    inline_formula_marker_errors,
    native_metadata_payload_matches,
    native_replacement_kind,
    native_marker_transform,
    require_fresh_native_fallback,
    reserve_source_chart_parts,
    snapshot_native_fallback_freshness,
)
from ..native_objects.formula import formula_fallback_xml
from ..native_objects.inline_formula import wrap_inline_formula_shape
from ..native_objects.marker_common import _apply_matrix_bbox
from ..native_objects.marker_status import native_marker_status_errors
from ..semantic_markers import is_static_page_frame


class SvgNativeConversionError(RuntimeError):
    """Raised when an SVG cannot be faithfully converted to native DrawingML."""


def _hydrate_native_payloads(root: ET.Element, svg_path: Path) -> int:
    """Resolve compressed workspace payload references for native conversion."""
    try:
        return hydrate_native_payload_refs(root, svg_path)
    except NativePayloadError as exc:
        raise SvgNativeConversionError(
            f"{svg_path.name}: invalid native payload reference: {exc}"
        ) from exc


def _require_native_marker_attributes(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject contradictory native marker aliases before conversion."""
    errors: list[str] = []
    for elem in root.iter():
        if elem.tag.rsplit('}', 1)[-1] == 'metadata' and 'data-pptx-visual-spec' not in elem.attrib:
            continue
        marker_errors = native_marker_status_errors(elem)
        if marker_errors:
            marker_id = elem.get('id') or elem.get('data-name') or '<unnamed>'
            errors.extend(f'{marker_id}: {error}' for error in marker_errors)
            continue
        marker_id = elem.get('id') or elem.get('data-name') or '<unnamed>'
        kind = native_replacement_kind(elem)
        if not kind:
            continue
        for child in elem:
            if child.tag.rsplit('}', 1)[-1] != 'metadata':
                continue
            try:
                native_metadata_payload_matches(child, kind)
            except NativeMarkerAttributeError as exc:
                errors.append(f'{marker_id}: {exc}')
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid native replacement metadata: '
        f'{preview}{suffix}'
    )


def _require_inline_formula_markers(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject malformed inline formula runs before text lowering."""
    errors = inline_formula_marker_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid {INLINE_FORMULA_ATTR} marker(s): '
        f'{preview}{suffix}'
    )


def _require_project_hyperlinks(
    root: ET.Element,
    svg_path: Path | str,
    *,
    slide_count: int | None,
) -> None:
    """Reject hyperlinks that cannot be represented faithfully in PPTX."""
    errors = project_hyperlink_errors(root, slide_count=slide_count)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid SVG hyperlink(s): {preview}{suffix}'
    )


def _native_replacement_enabled(elem: ET.Element, ctx: ConvertContext) -> bool:
    """Return whether this marker is active under the current export policy."""
    kind = native_replacement_kind(elem)
    if kind == 'formula':
        return True
    return ctx.native_objects_enabled and kind in {'chart', 'table'}


def _contains_enabled_native_replacement(
    elem: ET.Element,
    ctx: ConvertContext,
) -> bool:
    """Return whether one subtree contains an active native replacement."""
    return any(
        descendant.tag.replace(f'{{{SVG_NS}}}', '') != 'metadata'
        and _native_replacement_enabled(descendant, ctx)
        for descendant in elem.iter()
    )


def _require_project_freeform_geometry(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject malformed path and points values with one aggregated error."""
    errors = project_freeform_geometry_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project freeform geometry: '
        f'{preview}{suffix}'
    )


def _require_project_nested_svg_crops(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject nested SVG outside the imported picture-crop transport."""
    errors = project_nested_svg_crop_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid nested SVG crop wrapper(s): '
        f'{preview}{suffix}'
    )


def _require_expanded_objects(root: ET.Element, svg_path: Path) -> None:
    """Keep authoring stubs out of the native primitive dispatcher."""
    try:
        reject_fragment_stubs(root, source=svg_path.name)
        reject_preset_shorthands(root, source=svg_path.name)
    except ValueError as exc:
        raise SvgNativeConversionError(str(exc)) from exc


def _require_project_clip_paths(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject clip references that cannot produce native picture geometry."""
    errors = project_clip_path_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project clip-path(s): '
        f'{preview}{suffix}'
    )


def _require_project_images(
    root: ET.Element,
    svg_path: Path | str,
    resource_root: Path | None = None,
) -> None:
    """Reject invalid picture frames and unresolved or corrupt sources."""
    path = Path(svg_path)
    errors = project_image_errors(
        root,
        path.parent,
        resource_root=resource_root,
    )
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{path.name}: invalid project image(s): {preview}{suffix}'
    )


def _require_project_transforms(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject invalid project transform syntax and mappings before conversion."""
    errors = project_transform_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project transform(s): '
        f'{preview}{suffix}'
    )


def _require_project_stroke_styles(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject invalid project line-style syntax and mappings before conversion."""
    errors = project_stroke_style_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project line style(s): '
        f'{preview}{suffix}'
    )


def _require_project_image_aspect_ratios(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject ambiguous image fit/crop values before native conversion."""
    errors = project_image_aspect_ratio_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project image aspect ratio(s): '
        f'{preview}{suffix}'
    )


def _require_project_opacities(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject malformed opacity values before native conversion."""
    errors = project_opacity_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project opacity value(s): '
        f'{preview}{suffix}'
    )


def _require_project_paints(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject invalid paint values before native conversion."""
    errors = project_paint_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project paint value(s): '
        f'{preview}{suffix}'
    )


def _require_project_masks(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject SVG masks before native conversion can silently drop them."""
    errors = project_mask_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project mask(s): '
        f'{preview}{suffix}'
    )


def _require_project_definitions(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject definitions outside the direct, unique local-ref contract."""
    errors = project_definition_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project definition(s): '
        f'{preview}{suffix}'
    )


def _require_project_paint_references(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject unresolved or context-invalid local paint references."""
    errors = project_paint_reference_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project paint reference(s): '
        f'{preview}{suffix}'
    )


def _require_project_line_end_markers(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject markers outside the native line-end contract."""
    errors = project_marker_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project line-end marker(s): '
        f'{preview}{suffix}'
    )


def _require_project_gradients(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject gradients outside the normalized native interface."""
    errors = project_gradient_errors(root) + project_gradient_geometry_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project gradient(s): '
        f'{preview}{suffix}'
    )


def _require_project_filters(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject filters outside the native shadow/glow interface."""
    errors = project_filter_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project filter(s): '
        f'{preview}{suffix}'
    )


def _require_project_effect_status(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject source effects that the importer cannot map without distortion."""
    errors = project_effect_status_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: unsupported imported PPTX effect(s): '
        f'{preview}{suffix}'
    )


def _require_project_text_properties(
    root: ET.Element,
    svg_path: Path | str,
) -> None:
    """Reject text declarations outside the closed DrawingML mapping."""
    errors = project_text_property_errors(root)
    if not errors:
        return
    preview = '; '.join(errors[:8])
    suffix = '' if len(errors) <= 8 else f'; +{len(errors) - 8} more'
    raise SvgNativeConversionError(
        f'{Path(svg_path).name}: invalid project text property(s): '
        f'{preview}{suffix}'
    )


# ---------------------------------------------------------------------------
# Transform & layout helpers
# ---------------------------------------------------------------------------

def parse_transform(transform_str: str) -> tuple[float, float, float, float, float]:
    """Parse an SVG transform list into (dx, dy, sx, sy, angle_deg).

    Composes every translate/scale/rotate/matrix operation rather than picking
    the first occurrence — needed for idioms like
    ``translate(cx cy) scale(-1 -1) translate(-cx -cy)`` which encode a flip
    around a non-origin pivot.

    When the composed matrix has no rotation, the decomposition preserves
    signed scale for flips. With rotation, scale uses the column magnitudes and
    angle uses the first transformed axis. Zero or non-orthogonal axes fail
    before decomposition because this tuple cannot represent them faithfully.
    """
    if not transform_str:
        return 0.0, 0.0, 1.0, 1.0, 0.0

    matrix = parse_transform_matrix(transform_str)
    validate_dml_shape_matrix(matrix)
    a, b, c, d, e, f = matrix

    # No shear / rotation: direct decomposition preserves the original signs of
    # sx / sy. ctx_x / ctx_y use the simple ``val * sx + tx`` formula, so this
    # is the only form that survives flip-around-pivot composites without
    # collapsing them into a rotation that the consumer can't honour.
    if abs(b) < 1e-9 and abs(c) < 1e-9:
        sx = a if a != 0 else 1.0
        sy = d if d != 0 else 1.0
        return e, f, sx, sy, 0.0

    sx = math.hypot(a, b)
    sy = math.hypot(c, d)
    if sx == 0:
        sx = 1.0
    if sy == 0:
        sy = 1.0

    angle_deg = math.degrees(math.atan2(b, a))
    return e, f, sx, sy, angle_deg


# ``rotate(angle)`` defaults to pivot (0,0); ``rotate(angle, cx, cy)`` rotates
# around (cx, cy). DrawingML grpSp ``rot`` always rotates around the group's
# own bounding-box centre — we need the SVG pivot so ``convert_g`` can
# compensate for the offset between those two centres.
def _root_viewport_size(root: ET.Element) -> tuple[float, float]:
    """Return the SVG root viewport size in user units."""
    viewbox = parse_project_viewbox(root.get('viewBox'))
    return float(viewbox.width), float(viewbox.height)


def _extract_rotate_pivot(transform_str: str) -> tuple[float, float] | None:
    """Return the (cx, cy) pivot of a sole ``rotate(...)`` in *transform_str*.

    Returns ``None`` when the transform list contains anything other than one
    rotate (other ops compose with rotate in a way the pivot-compensation
    fallback can't express). A bare ``rotate(angle)`` returns (0, 0).
    """
    if not transform_str:
        return None
    operations = parse_transform_operations(transform_str)
    if len(operations) != 1 or operations[0][0] != 'rotate':
        return None
    return rotation_pivot(operations[0][1])


def _txbody_metadata(elem: ET.Element) -> ET.Element | None:
    for child in elem:
        if (
            child.tag.replace(f'{{{SVG_NS}}}', '') == 'metadata'
            and child.get('data-pptx-part') == 'txbody'
        ):
            return child
    return None


def _placeholder_sp_pr_metadata(elem: ET.Element) -> ET.Element | None:
    for child in elem:
        if (
            child.tag.replace(f'{{{SVG_NS}}}', '') == 'metadata'
            and child.get('data-pptx-part') == 'placeholder-sppr'
        ):
            return child
    return None


_TXBODY_UNCHANGED_ATTR = 'data-pptx-runtime-txbody-unchanged'
_PREVIEW_UNCHANGED_ATTR = 'data-pptx-runtime-preview-unchanged'


def _mark_unchanged_txbody_groups(root: ET.Element) -> None:
    """Snapshot author-visible text state before exporter preprocessing."""
    for group in root.iter():
        if group.tag.replace(f'{{{SVG_NS}}}', '') != 'g':
            continue
        metadata = _txbody_metadata(group)
        if metadata is None:
            continue
        expected = metadata.get('data-pptx-text-sha256')
        actual = svg_text_fingerprint(group)
        group.set(_TXBODY_UNCHANGED_ATTR, '1' if expected == actual else '0')


def _mark_unchanged_preset_previews(root: ET.Element) -> None:
    """Snapshot visible preset layers before exporter preprocessing."""
    for group in root.iter():
        if not is_svg_element(group, 'g', root=root):
            continue
        if (
            group.get('data-pptx-object') not in {'shape', 'connector'}
            or group.get('data-pptx-prst') is None
        ):
            continue
        try:
            expected = resolve_preset_preview_hash(group)
        except ValueError as exc:
            raise SvgNativeConversionError(
                f'Invalid preset preview fingerprint contract: {exc}'
            ) from exc
        if expected is None:
            continue
        matches = preset_preview_matches_carrier(group)
        group.set(_PREVIEW_UNCHANGED_ATTR, '1' if matches else '0')


def _require_unchanged_preset_preview(group: ET.Element) -> None:
    try:
        expected = resolve_preset_preview_hash(group)
    except ValueError as exc:
        raise SvgNativeConversionError(
            f'Invalid preset preview fingerprint contract: {exc}'
        ) from exc
    if expected is None:
        return
    snapshot = group.get(_PREVIEW_UNCHANGED_ATTR)
    if snapshot == '1':
        return
    if snapshot is None and preset_preview_matches_carrier(group):
        return
    raise SvgNativeConversionError(
        'Visible preset preview does not match its native geometry carrier. '
        'Restore the matching preset, frame, adjustments and paint before export.'
    )


def _bind_text_images(group: ET.Element, xml: str, ctx: ConvertContext) -> str:
    """Rebind only image patterns referenced by the fingerprinted visible runs."""
    if PROJECT_TEXT_IMAGE_FILL_ATTR not in xml:
        return xml
    body = ET.fromstring(xml)
    visible = {
        node.get('fill') for node in group.iter()
        if node.tag in {f'{{{SVG_NS}}}text', f'{{{SVG_NS}}}tspan'}
    }
    for fill in body.iter(f'{{{DRAWINGML_NS}}}blipFill'):
        ref = fill.attrib.pop(PROJECT_TEXT_IMAGE_FILL_ATTR, None)
        if ref is None:
            continue
        fill.attrib.pop('fill-opacity', None)
        blip = fill.find('a:blip', NS)
        pattern = ctx.defs.get(resolve_url_id(ref))
        if ref not in visible or pattern is None or blip is None:
            raise SvgNativeConversionError(
                f'Cannot restore run picture fill {ref!r}. Restore its visible text pattern and image.'
            )
        mode, rid = register_text_image_fill(pattern, ctx)
        blip.set(f'{{{NS["r"]}}}embed', rid)
        if fill.find(f'a:{mode}', NS) is None:
            for child in list(fill):
                if child.tag in {f'{{{DRAWINGML_NS}}}tile', f'{{{DRAWINGML_NS}}}stretch'}:
                    fill.remove(child)
            fit = ET.SubElement(fill, f'{{{DRAWINGML_NS}}}{mode}')
            if mode == 'stretch':
                ET.SubElement(fit, f'{{{DRAWINGML_NS}}}fillRect')
    return ET.tostring(body, encoding='unicode')


def _decode_unchanged_txbody(
    group: ET.Element,
    metadata: ET.Element,
    *,
    trust_runtime_snapshot: bool = True,
) -> tuple[str, bool] | None:
    expected_hash = metadata.get('data-pptx-text-sha256')
    if not expected_hash:
        raise SvgNativeConversionError('txbody metadata requires a text hash')
    snapshot = (
        group.get(_TXBODY_UNCHANGED_ATTR)
        if trust_runtime_snapshot else None
    )
    unchanged = snapshot == '1' or (
        snapshot != '0'
        and svg_text_fingerprint(group) == expected_hash
    )
    if metadata.get('data-pptx-encoding') != 'base64':
        raise SvgNativeConversionError('txbody metadata requires base64 encoding')
    try:
        raw = base64.b64decode((metadata.text or '').strip(), validate=True)
        txbody = ET.fromstring(raw)
        decoded = raw.decode('utf-8')
    except (ValueError, binascii.Error, UnicodeDecodeError, ET.ParseError) as exc:
        raise SvgNativeConversionError(f'Invalid txbody metadata: {exc}') from exc
    if txbody.tag != (
        '{http://schemas.openxmlformats.org/presentationml/2006/main}txBody'
    ):
        raise SvgNativeConversionError('txbody metadata payload must be p:txBody')
    if has_relationship_attributes(txbody):
        raise SvgNativeConversionError(
            'txbody metadata must not contain part-local relationship attributes'
        )
    if not unchanged:
        if txbody_has_run_effects(txbody):
            raise SvgNativeConversionError(
                'Visible text or typography was edited while the source '
                'txBody contains run-level effects; export stopped to avoid '
                'silently discarding those effects'
            )
        return None
    return decoded, txbody_has_run_effects(txbody)


def _append_shape_text(
    shape: ShapeResult,
    txbody_xml: str,
) -> ShapeResult:
    if not shape.xml.lstrip().startswith('<p:sp>') or not shape.xml.rstrip().endswith('</p:sp>'):
        raise SvgNativeConversionError('Native txBody can only attach to p:sp')
    closing = shape.xml.rfind('</p:sp>')
    return ShapeResult(
        xml=(
            shape.xml[:closing]
            + txbody_xml
            + '\n'
            + shape.xml[closing:]
        ),
        bounds_emu=shape.bounds_emu,
    )


_A14_NS = 'http://schemas.microsoft.com/office/drawing/2010/main'
_A14_MATH_TAG = f'{{{_A14_NS}}}m'
# Generated txBody fragments rely on the slide's prefixes; bind them to parse.
_TXBODY_PREFIXES = (
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    f'xmlns:a="{DRAWINGML_NS}" xmlns:a14="{_A14_NS}" '
    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
)


def _txbody_has_office_math(txbody_xml: str) -> bool:
    try:
        body = re.sub(r'^\s*<\?xml[^>]*\?>', '', txbody_xml)
        root = ET.fromstring(f'<root {_TXBODY_PREFIXES}>{body}</root>')
    except ET.ParseError:
        return False
    return any(node.tag == _A14_MATH_TAG for node in root.iter())


def _with_office_math_fallback(
    elem: ET.Element,
    restored: ShapeResult,
    geometry: ShapeResult,
    ctx: ConvertContext,
) -> ShapeResult:
    """Give a shape's Office Math text its visible SVG text as MCE Fallback."""
    # The copy is a plain picture of the shape: fresh id, no placeholder role.
    carrier_xml = re.sub(
        r'<p:cNvPr id="\d+"',
        f'<p:cNvPr id="{ctx.next_id()}"',
        geometry.xml,
        count=1,
    )
    carrier_xml = re.sub(r'<p:ph\b[^>]*/>', '', carrier_xml)
    results = [ShapeResult(xml=carrier_xml, bounds_emu=geometry.bounds_emu)]
    for child in elem:
        if (
            child.get('data-pptx-part') is None
            and child.tag.replace(f'{{{SVG_NS}}}', '') in {'text', 'g'}
        ):
            result = convert_element(child, ctx)
            if result:
                results.append(result)
    fallback_xml = formula_fallback_xml(
        results,
        ctx,
        _xml_escape(shape_display_name(elem, 'Formula')),
    )
    return ShapeResult(
        xml=wrap_inline_formula_shape(restored.xml, fallback_xml),
        bounds_emu=restored.bounds_emu,
    )


def _make_semantic_geometry_carrier_visible(element: ET.Element) -> None:
    """Remove authoring-only hiding from a semantic geometry carrier clone."""
    for name in ('visibility', 'display', 'pointer-events'):
        element.attrib.pop(name, None)
    style = element.get('style')
    if style is None:
        return
    declarations = [
        declaration.strip()
        for declaration in style.split(';')
        if declaration.strip()
    ]
    retained = [
        declaration
        for declaration in declarations
        if declaration.split(':', 1)[0].strip().lower()
        not in {'display', 'pointer-events', 'visibility'}
    ]
    if retained:
        element.set('style', '; '.join(retained))
    else:
        element.attrib.pop('style', None)


def _semantic_shape_text_body(
    shape: ET.Element,
    ctx: ConvertContext,
) -> str | None:
    metadata = _txbody_metadata(shape)
    if metadata is not None:
        preserved = _decode_unchanged_txbody(shape, metadata)
        if preserved is not None:
            return _bind_text_images(shape, preserved[0], ctx)
    try:
        component = semantic_shape_text_component(shape)
    except ValueError as exc:
        raise SvgNativeConversionError(str(exc)) from exc
    if component is None:
        return None
    frame = shape.get('data-pptx-frame')

    text = copy.deepcopy(component)
    text.set('data-pptx-frame', frame)
    for name in (
        'data-pptx-shape-id',
        'data-pptx-shape-name',
        'data-pptx-shape-scope',
    ):
        text.attrib.pop(name, None)
    result = convert_text(text, ctx)
    if result is None:
        raise SvgNativeConversionError(
            'Semantic shape text component produced no native text body'
        )
    match = re.search(r'(<p:txBody>.*?</p:txBody>)', result.xml, re.DOTALL)
    if match is None:
        raise SvgNativeConversionError(
            'Semantic shape text did not compile to a p:txBody'
        )
    return match.group(1)


def _convert_semantic_shape(
    shape: ET.Element,
    ctx: ConvertContext,
) -> ShapeResult | None:
    """Compile one normalized semantic SVG shape into one native PPT shape."""
    if shape.get(SEMANTIC_OBJECT_ATTRIBUTE) != SEMANTIC_SHAPE_KIND:
        return None
    carriers = [
        child
        for child in shape
        if child.get('data-pptx-part') == 'geometry'
        and child.tag.replace(f'{{{SVG_NS}}}', '')
        in {'circle', 'ellipse', 'line', 'path', 'polygon', 'polyline', 'rect'}
    ]
    if len(carriers) != 1:
        raise SvgNativeConversionError(
            'Semantic shape requires exactly one direct geometry carrier'
        )
    carrier = semantic_geometry_carrier(shape, carriers[0])
    _make_semantic_geometry_carrier_visible(carrier)
    for name in (
        'data-pptx-shape-id',
        'data-pptx-shape-name',
        'data-pptx-shape-scope',
        'data-name',
        'data-ph-type',
        'data-pptx-placeholder-index',
        'data-pptx-placeholder-size',
        'data-pptx-placeholder-orientation',
    ):
        if carrier.get(name) is None and shape.get(name) is not None:
            carrier.set(name, str(shape.get(name)))
    if carrier.get('data-name') is None and shape.get('id'):
        # The carrier path becomes the native object; keep the group's name.
        carrier.set('data-name', str(shape.get('id')))

    # Imported carriers retain their hash-guarded source geometry. Only a
    # semantic custom shape without a source payload compiles from SVG alone.
    if (
        shape.get('data-pptx-geometry-kind') == 'custom'
        and carrier.get('data-pptx-custgeom') is None
    ):
        for name in (
            'data-pptx-custgeom',
            'data-pptx-geometry-kind',
            'data-pptx-geometry-sha256',
        ):
            carrier.attrib.pop(name, None)

    geometry = convert_element(carrier, ctx)
    if geometry is None:
        raise SvgNativeConversionError(
            'Semantic shape geometry carrier produced no native shape'
        )
    text_body = _semantic_shape_text_body(shape, ctx)
    foreign_children = semantic_shape_foreign_children(shape)
    if foreign_children:
        tags = ', '.join(
            sorted({
                child.tag.replace(f'{{{SVG_NS}}}', '')
                for child in foreign_children
            })
        )
        raise SvgNativeConversionError(
            'Semantic shape contains extra child element(s) that single-shape '
            f'export would drop ({tags}); move extra shapes outside the '
            'semantic shape group or remove data-pptx-semantic-object="shape"'
        )
    if not text_body:
        return geometry
    restored = _append_shape_text(geometry, text_body)
    if _txbody_has_office_math(text_body):
        return _with_office_math_fallback(shape, restored, geometry, ctx)
    return restored


def _restore_placeholder_sp_pr(
    shape: ShapeResult,
    group: ET.Element,
) -> ShapeResult:
    """Restore an unchanged imported placeholder's local p:spPr container."""
    metadata = _placeholder_sp_pr_metadata(group)
    if metadata is None:
        return shape
    if metadata.get('data-pptx-encoding') != 'base64':
        raise SvgNativeConversionError(
            'placeholder spPr metadata requires base64 encoding'
        )
    expected_hash = metadata.get('data-pptx-ooxml-sha256')
    if not expected_hash or not re.fullmatch(r'[0-9a-f]{64}', expected_hash):
        raise SvgNativeConversionError(
            'placeholder spPr metadata requires a lowercase SHA-256 digest'
        )
    try:
        raw = base64.b64decode((metadata.text or '').strip(), validate=True)
        sp_pr = ET.fromstring(raw)
        decoded = raw.decode('utf-8')
    except (ValueError, binascii.Error, UnicodeDecodeError, ET.ParseError) as exc:
        raise SvgNativeConversionError(
            f'Invalid placeholder spPr metadata: {exc}'
        ) from exc
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise SvgNativeConversionError(
            'placeholder spPr metadata hash does not match its payload'
        )
    if sp_pr.tag != (
        '{http://schemas.openxmlformats.org/presentationml/2006/main}spPr'
    ):
        raise SvgNativeConversionError(
            'placeholder spPr metadata payload must be p:spPr'
        )
    if has_relationship_attributes(sp_pr):
        raise SvgNativeConversionError(
            'placeholder spPr metadata cannot contain relationships'
        )
    pattern = re.compile(r'<p:spPr>.*?</p:spPr>', re.DOTALL)
    if pattern.search(shape.xml) is None:
        raise SvgNativeConversionError(
            'placeholder spPr metadata can only attach to p:sp'
        )
    decoded = _complete_placeholder_preset_adjustments(decoded, sp_pr)
    return ShapeResult(
        xml=pattern.sub(lambda _match: decoded, shape.xml, count=1),
        bounds_emu=shape.bounds_emu,
    )


def _complete_placeholder_preset_adjustments(
    decoded: str,
    sp_pr: ET.Element,
) -> str:
    """Rewrite only a partially authored preset avLst in validated spPr XML."""
    prst_geom = sp_pr.find(f'{{{DRAWINGML_NS}}}prstGeom')
    if prst_geom is None:
        return decoded
    av_lst = prst_geom.find(f'{{{DRAWINGML_NS}}}avLst')
    prst = prst_geom.get('prst')
    if av_lst is None or not prst:
        return decoded

    authored: list[tuple[str, str]] = []
    for guide in av_lst:
        name = guide.get('name')
        formula = guide.get('fmla')
        if (
            guide.tag != f'{{{DRAWINGML_NS}}}gd'
            or name is None
            or formula is None
        ):
            return decoded
        authored.append((name, formula))

    try:
        completed = complete_preset_adjustments(prst, authored)
    except UnknownPresetShapeError:
        return decoded
    authored_names = [name for name, _formula in authored]
    defined_names = {name for name, _formula in completed}
    if (
        not 0 < len(authored) < len(completed)
        or len(set(authored_names)) != len(authored_names)
        or not set(authored_names).issubset(defined_names)
    ):
        return decoded

    av_lst_pattern = re.compile(
        r'(?P<open><(?P<qname>(?:[A-Za-z_][\w.-]*:)?avLst)\s*>)'
        r'.*?'
        r'(?P<close></(?P=qname)\s*>)',
        re.DOTALL,
    )
    matches = list(av_lst_pattern.finditer(decoded))
    if len(matches) != 1:
        return decoded
    match = matches[0]
    prefix = match.group('qname')[:-len('avLst')]
    guide_xml = ''.join(
        f'<{prefix}gd name="{_xml_escape(name)}" '
        f'fmla="{_xml_escape(formula)}"/>'
        for name, formula in completed
    )
    return (
        decoded[:match.end('open')]
        + guide_xml
        + decoded[match.start('close'):]
    )


def preserved_native_text_body(
    group: ET.Element,
    *,
    trust_runtime_snapshot: bool = True,
) -> tuple[ET.Element, str] | None:
    """Return the geometry carrier and unchanged native text body, if usable."""
    metadata = _txbody_metadata(group)
    logical_text_shape = (
        group.get('data-pptx-object') == 'shape'
        and (
            group.get('data-pptx-prst') is not None
            or group.get('data-pptx-geometry-kind') == 'custom'
        )
        and metadata is not None
    )
    if not logical_text_shape:
        return None
    decoded_text = _decode_unchanged_txbody(
        group,
        metadata,
        trust_runtime_snapshot=trust_runtime_snapshot,
    )
    carrier_children = [
        child for child in group
        if child.get('data-pptx-part') == 'geometry'
    ]
    allowed_parts = {
        'geometry',
        'geometry-detail',
        'geometry-preview',
        'txbody',
    }
    has_foreign_visual = any(
        child.tag.replace(f'{{{SVG_NS}}}', '') not in {'text', 'metadata'}
        and child.get('data-pptx-part') not in allowed_parts
        and not _is_import_text_flip_compensation(child)
        for child in group
    )
    if decoded_text is None:
        return None
    native_text, has_run_effects = decoded_text
    if len(carrier_children) != 1 or has_foreign_visual:
        if has_run_effects:
            raise SvgNativeConversionError(
                'The source txBody contains run-level effects but cannot be '
                'restored as one native text shape; export stopped to avoid '
                'silently discarding those effects'
            )
        return None
    return carrier_children[0], native_text


def _is_import_text_flip_compensation(elem: ET.Element) -> bool:
    """Recognize the importer-only wrapper that keeps flipped text upright."""
    if (
        elem.tag.replace(f'{{{SVG_NS}}}', '') != 'g'
        or elem.get('data-pptx-text-flip-compensation') != 'true'
    ):
        return False
    return all(
        child.tag.replace(f'{{{SVG_NS}}}', '') in {'g', 'text', 'tspan', 'a'}
        for child in elem.iter()
        if child is not elem
    )


def _roundtrip_graphic_frame(
    elem: ET.Element,
    ctx: ConvertContext,
) -> ShapeResult | None:
    """Restore an unchanged relationship-free imported graphicFrame."""
    if elem.get('data-pptx-roundtrip-object') != 'graphic-frame':
        return None
    if native_replacement_kind(elem) in {'chart', 'table'}:
        # Eligible data objects follow the public authority/activation route:
        # default export keeps their SVG fallback, while explicit native export
        # rebuilds them from inline JSON. The opaque round-trip payload must not
        # bypass either decision.
        return None
    if elem.get('data-pptx-object') != 'graphic-frame':
        raise SvgNativeConversionError(
            'round-trip graphic-frame metadata requires '
            'data-pptx-object="graphic-frame"'
        )
    require_fresh_native_fallback(
        elem,
        use_runtime_snapshot=True,
    )
    metadata = next(
        (
            child
            for child in elem
            if child.tag.replace(f'{{{SVG_NS}}}', '') == 'metadata'
            and child.get('data-pptx-part') == 'roundtrip-graphic-frame'
        ),
        None,
    )
    if metadata is None or metadata.get('data-pptx-encoding') != 'base64':
        raise SvgNativeConversionError(
            'round-trip graphic-frame metadata requires a base64 payload'
        )
    expected_hash = metadata.get('data-pptx-ooxml-sha256')
    if not expected_hash or not re.fullmatch(r'[0-9a-f]{64}', expected_hash):
        raise SvgNativeConversionError(
            'round-trip graphic-frame metadata requires a lowercase SHA-256'
        )
    try:
        raw = base64.b64decode((metadata.text or '').strip(), validate=True)
        frame = ET.fromstring(raw)
    except (ValueError, binascii.Error, ET.ParseError) as exc:
        raise SvgNativeConversionError(
            f'Invalid round-trip graphic-frame metadata: {exc}'
        ) from exc
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise SvgNativeConversionError(
            'round-trip graphic-frame metadata hash does not match its payload'
        )
    pml_namespace = (
        'http://schemas.openxmlformats.org/presentationml/2006/main'
    )
    if frame.tag != f'{{{pml_namespace}}}graphicFrame':
        raise SvgNativeConversionError(
            'round-trip graphic-frame payload must be p:graphicFrame'
        )
    if has_relationship_attributes(frame):
        raise SvgNativeConversionError(
            'round-trip graphic-frame payload cannot contain relationships'
        )
    shape_id = ctx.claim_shape_id(
        elem.get('data-pptx-shape-id'),
        elem.get('data-pptx-shape-scope'),
    )
    c_nv_pr = frame.find(
        f'{{{pml_namespace}}}nvGraphicFramePr/'
        f'{{{pml_namespace}}}cNvPr'
    )
    if c_nv_pr is None:
        raise SvgNativeConversionError(
            'round-trip graphic-frame payload has no p:cNvPr'
        )
    c_nv_pr.set('id', str(shape_id))
    if alt := elem.get('data-pptx-alt', '').strip():
        c_nv_pr.set('descr', alt)
    raw_frame = elem.get('data-pptx-frame')
    try:
        values = tuple(
            float(value)
            for value in re.split(r'[\s,]+', (raw_frame or '').strip())
        )
    except ValueError as exc:
        raise SvgNativeConversionError(
            f'Invalid round-trip graphic-frame bounds: {raw_frame!r}'
        ) from exc
    if (
        len(values) != 4
        or not all(math.isfinite(value) for value in values)
        or values[2] <= 0
        or values[3] <= 0
    ):
        raise SvgNativeConversionError(
            f'Invalid round-trip graphic-frame bounds: {raw_frame!r}'
        )
    bounds = (
        round(values[0] * EMU_PER_PX),
        round(values[1] * EMU_PER_PX),
        round((values[0] + values[2]) * EMU_PER_PX),
        round((values[1] + values[3]) * EMU_PER_PX),
    )
    return ShapeResult(
        xml=ET.tostring(frame, encoding='unicode'),
        bounds_emu=bounds,
    )


# ---------------------------------------------------------------------------
# Group handling
# ---------------------------------------------------------------------------

_CNVPR_START_RE = re.compile(r'<(?:[\w.-]+:)?cNvPr\b')
_CNVPR_ID_RE = re.compile(
    r'''(?:\s+[\w:.-]+\s*=\s*(?:"[^"]*"|'[^']*'))*?\s+id\s*=\s*["'](\d+)["']'''
)


def _first_shape_id(xml: str) -> int | None:
    """Read only the first cNvPr, skipping complete attributes before id."""
    tag = _CNVPR_START_RE.search(xml)
    match = _CNVPR_ID_RE.match(xml, tag.end()) if tag else None
    return int(match.group(1)) if match else None


def _set_first_cnvpr_descr(xml: str, description: str) -> str:
    """Replace or insert @descr on the first cNvPr tag regardless of attribute order."""
    def _rewrite_cnvpr(match: re.Match[str]) -> str:
        opening = re.sub(r'''\s+descr=(?:"[^"]*"|'[^']*')''', '', match.group(1))
        return opening + description + match.group(2)

    return re.sub(
        r'(<(?:[A-Za-z0-9_-]+:)?cNvPr\b[^>]*?)(\s*/?>)',
        _rewrite_cnvpr,
        xml,
        count=1,
    )


def convert_g(elem: ET.Element, ctx: ConvertContext) -> ShapeResult | None:
    """Convert SVG <g> to DrawingML group shape <p:grpSp>.

    Preserves group structure so elements can be selected and moved together
    in PowerPoint. Keep a described group separate from its sole child so
    both objects can carry independent alternative text.

    Uses identity coordinate mapping (chOff/chExt == off/ext) so child shapes
    keep their absolute slide coordinates unchanged.
    """
    ctx.parent_by_id.update({id(child): elem for child in elem})
    hidden_reason = svg_hidden_reason(elem, ctx.parent_by_id, preserve_native_carriers=True)
    if hidden_reason == 'display:none':
        return None

    elem_id = usable_animation_group_id(elem.get('id'))
    semantic_role = elem.get('data-pptx-role')
    placeholder = elem.get('data-pptx-placeholder')
    has_explicit_semantics = (
        semantic_role is not None or placeholder is not None
    )
    is_chrome = (
        is_static_page_frame(semantic_role, placeholder)
        if has_explicit_semantics
        else is_chrome_id(elem_id)
    )
    # Chrome — by name or by static role/placeholder marker — stays out of
    # automatic animation, but an explicit sidecar entry animates it: a
    # background field can pan, a cover band can slide. Only a structural
    # layer (master/layout) is beyond reach, because it is not on the slide.
    slide_group = (
        ctx.depth == 0
        and elem_id
        and elem.get('data-pptx-layer') is None
    )
    should_animate_group = slide_group and (not is_chrome or elem_id in ctx.animation_group_overrides)
    keep_group = should_animate_group or (slide_group and elem_id in ctx.identity_group_ids)
    description = shape_description_attr(elem)

    def record_carrier(result: ShapeResult) -> None:
        if should_animate_group and elem_id:
            shape_id = _first_shape_id(result.xml)
            if shape_id is not None:
                ctx.anim_targets.append((shape_id, elem_id))

    def finish_carrier(result: ShapeResult) -> ShapeResult:
        """Keep the group's semantics on its single native replacement."""
        record_carrier(result)
        if description:
            # Only the first cNvPr belongs to the replacement itself. A
            # picture-effect carrier and its image share this single owner.
            result.xml = _set_first_cnvpr_descr(result.xml, description)
        return result

    exact_graphic_frame = _roundtrip_graphic_frame(elem, ctx) if hidden_reason is None else None
    if exact_graphic_frame is not None:
        # Its description is already restored on the source frame.
        record_carrier(exact_graphic_frame)
        return exact_graphic_frame

    transform = elem.get('transform', '')
    native_subtree_active = _contains_enabled_native_replacement(elem, ctx)
    if native_subtree_active:
        dx, dy, sx, sy = native_marker_transform(transform)
        angle_deg = 0.0
    else:
        dx, dy, sx, sy, angle_deg = parse_transform(transform)

    filter_id = resolve_url_id(elem.get('filter', ''))
    style_overrides = _extract_inheritable_styles(elem)
    local_opacity = get_element_opacity(elem)
    if local_opacity is None:
        local_opacity = 1.0

    visual_children = [
        child for child in elem
        if child.tag.replace(f'{{{SVG_NS}}}', '') not in _NON_VISUAL_TAGS
    ]
    unit_axis_reflection = (
        bool(transform)
        and _is_unit_axis_reflection(parse_transform_operations(transform))
    )
    # A restored native sibling replaces its temporary geometry after conversion.
    # Preserve pure group rotation on the container, where restoration cannot
    # discard it. Other affine groups keep their existing matrix conversion.
    restore_group_rotation = (
        _extract_rotate_pivot(transform) is not None
        and any(child.get('data-pptx-roundtrip-object') == 'native-restore-placeholder'
                for child in elem.iter())
    )
    matrix_supported = (
        not native_subtree_active
        and not restore_group_rotation
        and bool(transform)
        and visual_children
        and (
            supports_full_project_transform(elem)
            or unit_axis_reflection
        )
    )
    # A pure ``rotate(angle [cx cy])`` falls through to the fallback path
    # below (children are rect/text/path/etc. that don't consume a full
    # matrix). Decomposing the matrix produces translation components
    # (e, f) that encode the pivot — handing those to children would
    # *double-translate* them because grpSp's own ``rot`` already
    # rotates around the group's bounding-box centre. Skip the child
    # translation here and apply pivot-centre compensation to ``a:off``
    # below instead.
    rotate_pivot = _extract_rotate_pivot(transform) if not matrix_supported else None
    if rotate_pivot is not None:
        # Preserve the sign at a half turn while keeping rot within ST_Angle.
        angle_deg = math.fmod(parse_transform_operations(transform)[0][1][0], 360.0)
    if matrix_supported:
        child_ctx = ctx.child(
            0, 0, 1.0, 1.0,
            transform_matrix=parse_transform_matrix(transform),
            filter_id=filter_id,
            style_overrides=style_overrides,
            opacity_multiplier=local_opacity,
        )
    elif rotate_pivot is not None:
        child_ctx = ctx.child(
            0, 0, 1.0, 1.0,
            filter_id=filter_id,
            style_overrides=style_overrides,
            opacity_multiplier=local_opacity,
        )
    else:
        child_ctx = ctx.child(
            ctx.scale_x * dx,
            ctx.scale_y * dy,
            sx,
            sy,
            filter_id=filter_id,
            style_overrides=style_overrides,
            opacity_multiplier=local_opacity,
        )

    if native_subtree_active and child_ctx.opacity_multiplier < 1.0:
        raise SvgNativeConversionError(
            "Group opacity cannot be applied to an active native replacement; "
            "remove the group opacity or remove data-pptx-replace-with to keep "
            "the subtree as ordinary SVG"
        )

    if hidden_reason is None and _native_replacement_enabled(elem, child_ctx):
        native_result = convert_native_object(elem, child_ctx)
        if native_result:
            ctx.sync_from_child(child_ctx)
            return finish_carrier(native_result)

    if hidden_reason is None and elem.get(SEMANTIC_OBJECT_ATTRIBUTE) == SEMANTIC_SHAPE_KIND:
        geometry_ctx = child_ctx
        if transform and not native_subtree_active:
            geometry_ctx = ctx.child(
                0, 0, 1.0, 1.0,
                transform_matrix=parse_transform_matrix(transform),
                filter_id=filter_id,
                style_overrides=style_overrides,
                opacity_multiplier=local_opacity,
            )
        semantic_result = _convert_semantic_shape(elem, geometry_ctx)
        ctx.sync_from_child(geometry_ctx)
        if semantic_result is None:
            raise SvgNativeConversionError(
                'Semantic shape marker did not produce a native shape'
            )
        return finish_carrier(semantic_result)

    if (
        hidden_reason is None
        and elem.get('data-pptx-object') in {'shape', 'connector'}
        and elem.get('data-pptx-prst') is not None
    ):
        _require_unchanged_preset_preview(elem)

    preserved_text = preserved_native_text_body(elem) if hidden_reason is None else None
    if preserved_text is not None:
        geometry_carrier, native_text = preserved_text
        geometry_ctx = child_ctx
        if transform and not native_subtree_active:
            geometry_ctx = ctx.child(
                0, 0, 1.0, 1.0,
                transform_matrix=parse_transform_matrix(transform),
                filter_id=filter_id,
                style_overrides=style_overrides,
                opacity_multiplier=local_opacity,
            )
        geometry_result = convert_element(geometry_carrier, geometry_ctx)
        ctx.sync_from_child(geometry_ctx)
        if geometry_result is None:
            raise SvgNativeConversionError(
                'Logical text shape has no convertible geometry carrier'
            )
        restored = _append_shape_text(
            geometry_result,
            _bind_text_images(elem, native_text, ctx),
        )
        restored = _restore_placeholder_sp_pr(restored, elem)
        if _txbody_has_office_math(native_text):
            restored = _with_office_math_fallback(
                elem, restored, geometry_result, geometry_ctx,
            )
            ctx.sync_from_child(geometry_ctx)
        return finish_carrier(restored)

    child_results: list[ShapeResult] = []
    for child in elem:
        result = convert_element(child, child_ctx)
        if result:
            child_results.append(result)

    ctx.sync_from_child(child_ctx)

    if not child_results:
        return None

    # A logical imported preset may contain several render-only SVG detail
    # paths, but after those are skipped it owns exactly one native object.
    # Flatten that carrier even at the top level; otherwise animation grouping
    # would turn one source ``p:sp`` into a ``p:grpSp`` wrapper. Retarget an
    # optional animation to the restored leaf shape ID.
    logical_native_shape_group = (
        elem.get('data-pptx-object') in {'shape', 'connector'}
        and (
            elem.get('data-pptx-prst') is not None
            or elem.get('data-pptx-geometry-kind') == 'custom'
        )
    )
    logical_picture_effect_group = (
        filter_id is not None
        and is_picture_effect_carrier(elem)
    )
    explicit_native_group = elem.get('data-pptx-object') == 'group'
    if (
        len(child_results) == 1
        # A fallback rotation still belongs to this group. Keep its container
        # so the pivot compensation below runs even for a single text child.
        and (matrix_supported or not angle_deg)
        and not explicit_native_group
        and (
            (not keep_group and not description)
            or logical_native_shape_group
            or logical_picture_effect_group
        )
    ):
        restored_child = _restore_placeholder_sp_pr(child_results[0], elem)
        return finish_carrier(restored_child)

    # Multiple children, or a top-level semantic one-child group: wrap in
    # <p:grpSp> so PowerPoint can animate the group as one unit.
    min_x = min_y = float('inf')
    max_x = max_y = float('-inf')

    for child_result in child_results:
        bounds = child_result.bounds_emu
        if bounds is None:
            continue
        min_x = min(min_x, bounds[0])
        min_y = min(min_y, bounds[1])
        max_x = max(max_x, bounds[2])
        max_y = max(max_y, bounds[3])

    if min_x == float('inf'):
        return ShapeResult(xml='\n'.join(result.xml for result in child_results))

    group_x = int(min_x)
    group_y = int(min_y)
    group_w = max(int(max_x - min_x), 1)
    group_h = max(int(max_y - min_y), 1)

    # ``rotate(angle, cx, cy)`` rotates around the SVG pivot, but DrawingML
    # grpSp ``rot`` always rotates around the group's own bbox centre. When
    # those centres differ, the visual position drifts by exactly the
    # translation a rotate-around-pivot equals. Compensate by offsetting the
    # outer <a:off> only; <a:chOff> stays on the unshifted bbox so children
    # (still at their original SVG positions because rotate_pivot suppressed
    # the dx/dy translation above) remain aligned inside the group.
    off_x = group_x
    off_y = group_y
    if rotate_pivot is not None and angle_deg:
        cx_svg, cy_svg = rotate_pivot
        pivot_ex = (cx_svg + ctx.translate_x) * EMU_PER_PX
        pivot_ey = (cy_svg + ctx.translate_y) * EMU_PER_PX
        bbox_cx = group_x + group_w / 2
        bbox_cy = group_y + group_h / 2
        theta = math.radians(angle_deg)
        cos_t = math.cos(theta)
        sin_t = math.sin(theta)
        # Where the bbox centre lands after rotating around the pivot, minus
        # where DrawingML's grpSp rot would leave it (i.e. unchanged).
        delta_x = (bbox_cx - pivot_ex) * cos_t - (bbox_cy - pivot_ey) * sin_t + pivot_ex - bbox_cx
        delta_y = (bbox_cx - pivot_ex) * sin_t + (bbox_cy - pivot_ey) * cos_t + pivot_ey - bbox_cy
        off_x = int(round(group_x + delta_x))
        off_y = int(round(group_y + delta_y))

    shapes_xml = '\n'.join(result.xml for result in child_results)
    group_id = (
        ctx.claim_shape_id(
            elem.get('data-pptx-shape-id'),
            elem.get('data-pptx-shape-scope'),
        )
        if elem.get('data-pptx-object') == 'group'
        else ctx.next_id()
    )

    # Record top-level semantic groups (e.g. <g id="p02-title">) so the
    # PPTX builder can emit per-element object timing. Only the outermost
    # multi-child wrapper qualifies — flattened single-child groups have no
    # <p:grpSp> to anchor a timing target on, and nested groups are
    # ignored to keep the animation budget at ~per-section granularity.
    if should_animate_group:
        ctx.anim_targets.append((group_id, elem_id))

    group_effect = ''
    if filter_id and filter_id in ctx.defs:
        group_effect = build_effect_xml(
            ctx.defs[filter_id],
            child_ctx.opacity_multiplier,
            matrix=accumulated_transform_matrix(elem, ctx.parent_by_id),
        )

    rot_emu = 0 if matrix_supported else int(angle_deg * ANGLE_UNIT)
    rot_attr = f' rot="{rot_emu}"' if rot_emu else ''
    validate_ooxml_xfrm(off_x, off_y, group_w, group_h)
    validate_ooxml_xfrm(group_x, group_y, group_w, group_h)
    # A parent encloses the displayed group, not its unrotated child coordinate space.
    bounds = (off_x, off_y, off_x + group_w, off_y + group_h)
    if rot_emu:
        rotation = _rotate_matrix(rot_emu / ANGLE_UNIT, off_x + group_w / 2, off_y + group_h / 2)
        bounds = tuple(round(v) for v in _apply_matrix_bbox(bounds, rotation))

    return ShapeResult(xml=f'''<p:grpSp>
<p:nvGrpSpPr>
<p:cNvPr id="{group_id}" name="{_xml_escape(shape_display_name(elem, f'Group {group_id}'))}"{description}/>
<p:cNvGrpSpPr/>
<p:nvPr/>
</p:nvGrpSpPr>
<p:grpSpPr>
<a:xfrm{rot_attr}>
<a:off x="{off_x}" y="{off_y}"/>
<a:ext cx="{group_w}" cy="{group_h}"/>
<a:chOff x="{group_x}" y="{group_y}"/>
<a:chExt cx="{group_w}" cy="{group_h}"/>
</a:xfrm>
{group_effect}
</p:grpSpPr>
{shapes_xml}
</p:grpSp>''', bounds_emu=bounds)


def convert_a(elem: ET.Element, ctx: ConvertContext) -> ShapeResult | None:
    """Convert one standard SVG anchor into a clickable DrawingML object."""
    # A bare anchor around one <g> is transparent: the group converts at the
    # anchor's own depth, so a top-level <a href><g id> stays an animation
    # anchor, and the click lands on its leaves.
    wrapped = anchor_wrapped_group(elem)
    result = convert_g(wrapped if wrapped is not None else elem, ctx)
    if result is None:
        return None
    return apply_shape_hyperlink(result, ctx, svg_hyperlink_href(elem))


# ---------------------------------------------------------------------------
# Defs collection & element dispatch
# ---------------------------------------------------------------------------

_NON_VISUAL_TAGS = frozenset(('defs', 'title', 'desc', 'metadata', 'style'))

_CONVERTERS = {
    'rect': convert_rect,
    'circle': convert_circle,
    'ellipse': convert_ellipse,
    'line': convert_line,
    'path': convert_path,
    'polygon': convert_polygon,
    'polyline': convert_polyline,
    'text': convert_text,
    'image': convert_image,
    'g': convert_g,
    'a': convert_a,
    'svg': convert_nested_svg,
}

_SUPPORTED_VISUAL_CHILD_TAGS = frozenset(('tspan',))


def _parse_svg_canvas(root: ET.Element) -> tuple[float, float, float, float]:
    """Return the SVG canvas as (x, y, width, height) in SVG units."""
    viewbox = parse_project_viewbox(root.get('viewBox'))
    return 0.0, 0.0, float(viewbox.width), float(viewbox.height)


def _is_full_canvas_rect(
    elem: ET.Element,
    ctx: ConvertContext,
    canvas: tuple[float, float, float, float],
) -> bool:
    """Return whether a rect is a safe candidate for native slide background."""
    if ('slide', elem.get('id')) in ctx.source_shape_id_map:
        return False
    if elem.get('transform') or elem.get('filter') or elem.get('clip-path'):
        return False
    if any(
        elem.get(attr) is not None
        for attr in (
            'data-pptx-object',
            'data-pptx-prst',
            'data-pptx-frame',
            'data-pptx-geometry-status',
        )
    ):
        return False
    if (
        parse_svg_length(elem.get('rx'), 0.0) > 0
        or parse_svg_length(elem.get('ry'), 0.0) > 0
    ):
        return False

    canvas_x, canvas_y, canvas_w, canvas_h = canvas
    if canvas_w <= 0 or canvas_h <= 0:
        return False

    tolerance = 0.5
    if abs(parse_svg_length(elem.get('x'), 0.0) - canvas_x) > tolerance:
        return False
    if abs(parse_svg_length(elem.get('y'), 0.0) - canvas_y) > tolerance:
        return False
    if abs(parse_svg_length(elem.get('width'), 0.0) - canvas_w) > tolerance:
        return False
    if abs(parse_svg_length(elem.get('height'), 0.0) - canvas_h) > tolerance:
        return False

    fill = _get_attr(elem, 'fill', ctx)
    if fill == 'none':
        return False

    stroke = _get_attr(elem, 'stroke', ctx)
    stroke_width = parse_svg_length(_get_attr(elem, 'stroke-width', ctx), 1.0)
    stroke_opacity = get_stroke_opacity(elem, ctx)
    if stroke and stroke != 'none' and stroke_width > 0 and stroke_opacity != 0:
        return False

    return True


def _background_xml_from_rect(
    elem: ET.Element,
    ctx: ConvertContext,
) -> str:
    """Build native ``p:bg`` XML from a full-slide SVG background rect."""
    fill_xml = build_fill_xml(
        elem,
        ctx,
        get_fill_opacity(elem, ctx),
        usage="background",
        gradient_size=(ctx.viewport_width, ctx.viewport_height),
    )
    if not fill_xml or '<a:noFill' in fill_xml:
        return ''
    return f'<p:bg><p:bgPr>{fill_xml}<a:effectLst/></p:bgPr></p:bg>'


def _extract_background_candidate(
    root: ET.Element,
    ctx: ConvertContext,
) -> tuple[str, int | None]:
    """Promote a first-layer SVG background rect to native PowerPoint bgPr.

    PowerPoint stores page background fills under ``p:cSld/p:bg/p:bgPr``.
    Keeping the full-canvas SVG rect in ``p:spTree`` makes it an ordinary
    selectable shape, so users hit it during bulk element selection. Only the
    first visual layer is considered, matching pptx_to_svg's round-trip output
    and avoiding accidental promotion of content panels.
    """
    canvas = _parse_svg_canvas(root)
    for child in root:
        tag = child.tag.replace(f'{{{SVG_NS}}}', '')
        if tag in _NON_VISUAL_TAGS:
            continue
        hidden_reason = svg_hidden_reason(child, ctx.parent_by_id, preserve_native_carriers=True)
        if hidden_reason and (tag != 'g' or hidden_reason == 'display:none'):
            continue

        if tag == 'rect' and _is_full_canvas_rect(child, ctx, canvas):
            bg_xml = _background_xml_from_rect(child, ctx)
            if bg_xml:
                return bg_xml, id(child)
            return '', None

        if tag != 'g':
            return '', None
        if child.get('transform') or child.get('filter') or child.get('clip-path'):
            return '', None
        if child.get('data-pptx-shape-id') is not None:
            # A source-identified object (including the round-trip
            # native-restore placeholder for an unchanged full-canvas picture)
            # must stay a shape so its native original can take its place.
            return '', None
        style_overrides = _extract_inheritable_styles(child)
        local_opacity = get_element_opacity(child)
        child_ctx = ctx.child(
            style_overrides=style_overrides,
            opacity_multiplier=1.0 if local_opacity is None else local_opacity,
        )
        visual_children = [
            grandchild for grandchild in child
            if grandchild.tag.replace(f'{{{SVG_NS}}}', '') not in _NON_VISUAL_TAGS
        ]
        if len(visual_children) != 1:
            return '', None
        only_child = visual_children[0]
        if svg_hidden_reason(only_child, ctx.parent_by_id, preserve_native_carriers=True):
            return '', None
        only_tag = only_child.tag.replace(f'{{{SVG_NS}}}', '')
        if only_tag == 'rect' and _is_full_canvas_rect(only_child, child_ctx, canvas):
            bg_xml = _background_xml_from_rect(only_child, child_ctx)
            if bg_xml:
                ctx.sync_from_child(child_ctx)
                return bg_xml, id(child)
            return '', None
        return '', None

    return '', None


def collect_defs(root: ET.Element) -> dict[str, ET.Element]:
    """Collect all <defs> children into an {id: element} dictionary."""
    definitions, _duplicates = project_definition_index(root)
    return definitions


def _build_source_shape_id_map(
    root: ET.Element, targets: dict[str, ET.Element],
) -> dict[tuple[str, str], int]:
    """Reserve imported ids first, then same-slide SVG connector targets."""
    source_entries: list[tuple[tuple[str, str], int]] = []
    seen_keys: set[tuple[str, str]] = set()
    for elem in root.iter():
        raw_id = elem.get('data-pptx-shape-id')
        if raw_id is None:
            continue
        scope = elem.get('data-pptx-shape-scope') or 'slide'
        if re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', scope) is None:
            raise SvgNativeConversionError(
                f'Invalid data-pptx-shape-scope {scope!r}'
            )
        try:
            shape_id = int(raw_id)
        except ValueError as exc:
            raise SvgNativeConversionError(
                f'Invalid data-pptx-shape-id {raw_id!r}'
            ) from exc
        if shape_id < 2 or shape_id > 0xFFFFFFFF:
            raise SvgNativeConversionError(
                f'data-pptx-shape-id must be between 2 and 4294967295, got {raw_id!r}'
            )
        key = (scope, raw_id)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        source_entries.append((key, shape_id))

    preferred_ids = {shape_id for _key, shape_id in source_entries}
    next_fresh = max(preferred_ids, default=1) + 1
    used: set[int] = set()
    mapping: dict[tuple[str, str], int] = {}
    for key, preferred in source_entries:
        output_id = preferred
        if output_id in used:
            while next_fresh in preferred_ids or next_fresh in used:
                next_fresh += 1
            if next_fresh > 0xFFFFFFFF:
                raise SvgNativeConversionError('Exhausted PowerPoint shape id range')
            output_id = next_fresh
            next_fresh += 1
        used.add(output_id)
        mapping[key] = output_id
    # SVG names start with a letter or underscore, disjoint from numeric
    # source ids. An existing source identity keeps its original allocation.
    candidate = 2
    for name, target in targets.items():
        source_id = target.get('data-pptx-shape-id')
        if source_id is not None:
            mapping['slide', name] = mapping[target.get('data-pptx-shape-scope', 'slide'), source_id]
            continue
        while candidate in used:
            candidate += 1
        mapping['slide', name] = candidate
        used.add(candidate)
    return mapping


def _geometry_trace_metadata(elem: ET.Element, result: ShapeResult) -> dict[str, Any]:
    """Describe the native geometry decision for conversion diagnostics."""
    xml = result.xml.lstrip()
    if xml.startswith('<p:grpSp>'):
        if native_replacement_kind(elem) == 'chart' and '<p:graphicFrame>' in xml:
            return {'output_geometry': 'native-object', 'fidelity': 'native-normalized'}
        return {'output_geometry': 'group', 'fidelity': 'visual-only'}
    if xml.startswith('<p:pic>'):
        return {'output_geometry': 'picture', 'fidelity': 'native-normalized'}
    if xml.startswith('<p:graphicFrame>'):
        return {'output_geometry': 'native-object', 'fidelity': 'native-normalized'}
    if xml.startswith('<mc:AlternateContent'):
        if elem.tag.replace(f'{{{SVG_NS}}}', '') == 'text':
            inline_formula_count = sum(
                1 for child in elem.iter()
                if child.get(INLINE_FORMULA_ATTR) is not None
            )
            return {
                'output_geometry': 'text',
                'inline_formula_count': inline_formula_count,
                'fidelity': 'native-normalized',
            }
        return {'output_geometry': 'native-formula', 'fidelity': 'exact'}

    preset_match = re.search(r'<a:prstGeom prst="([^"]+)"', xml)
    if preset_match is not None:
        preset = preset_match.group(1)
        source_preset = elem.get('data-pptx-prst')
        is_connector = xml.startswith('<p:cxnSp>')
        fidelity = (
            'exact'
            if source_preset == preset
            and elem.get('data-pptx-frame') is not None
            and not is_connector
            else 'native-normalized'
        )
        return {
            'output_geometry': 'preset',
            'preset': preset,
            'fidelity': fidelity,
        }
    if re.search(r'<a:custGeom(?:\s|>)', xml):
        carrier = next(
            (
                candidate
                for candidate in elem.iter()
                if candidate.get('data-pptx-part') == 'geometry'
            ),
            elem,
        )
        source_custom = (
            (
                carrier.get('data-pptx-geometry-kind')
                or elem.get('data-pptx-geometry-kind')
            ) == 'custom'
            and (
                carrier.get('data-pptx-frame')
                or elem.get('data-pptx-frame')
            ) is not None
        )
        expected_hash = carrier.get('data-pptx-geometry-sha256')
        actual_hash = hashlib.sha256(
            (carrier.get('d') or '').strip().encode('utf-8')
        ).hexdigest()
        unchanged = source_custom and expected_hash == actual_hash
        if unchanged:
            fidelity = 'exact'
            geometry_source = 'preserved-metadata'
        elif source_custom:
            fidelity = 'native-normalized'
            geometry_source = 'svg-recompiled'
        else:
            fidelity = 'visual-only'
            geometry_source = 'svg-authored'
        return {
            'output_geometry': 'custom',
            'fidelity': fidelity,
            'geometry_source': geometry_source,
        }
    return {'output_geometry': 'unknown', 'fidelity': 'visual-only'}


def collect_hidden_visuals(root: ET.Element) -> list[tuple[ET.Element, str]]:
    """List suppressed visual objects while preserving native transport carriers."""
    parents = {id(child): parent for parent in root.iter() for child in parent}
    definitions, _duplicates = project_definition_index(root)
    hidden: list[tuple[ET.Element, str]] = []

    def visit(element: ET.Element) -> bool:
        tag = _local_tag(element)
        if tag in _NON_VISUAL_TAGS:
            return False
        reason = svg_hidden_reason(element, parents, preserve_native_carriers=True)
        clip_reason = empty_clip_path_reason(element, definitions, parents)
        reason = reason or clip_reason
        hidden_before_children = len(hidden)
        children_visible = [visit(child) for child in element]
        container = tag in {'g', 'a', 'svg'}
        if container and reason != 'display:none' and clip_reason is None:
            if any(children_visible):
                return True
            if reason is None and tag != 'svg' and len(hidden) > hidden_before_children:
                reason = 'hidden descendants'
        if reason:
            hidden.append((element, reason))
        return reason is None and (not container or any(children_visible))

    visit(root)
    return hidden


def convert_element(elem: ET.Element, ctx: ConvertContext) -> ShapeResult | None:
    """Dispatch an SVG element to the appropriate converter."""
    tag = elem.tag.replace(f'{{{SVG_NS}}}', '')
    unit = effective_top_level(elem)
    elem_id = unit.get('id')

    def trace(decision: str, **metadata: Any) -> None:
        if ctx.trace_events is None:
            return
        event: dict[str, Any] = {
            'tag': _local_tag(unit),
            'decision': decision,
        }
        if elem_id:
            event['id'] = elem_id
        for attr in (
            'data-pptx-layer',
            'data-pptx-object',
            'data-pptx-shape-id',
            'data-pptx-frame',
            'data-pptx-prst',
            'data-pptx-part',
            'data-pptx-geometry-status',
            'data-pptx-geometry-reason',
            'data-pptx-placeholder',
            'data-pptx-bounds',
            'data-pptx-carrier',
            'data-pptx-idx',
            'data-pptx-role',
        ):
            value = unit.get(attr)
            if value is not None:
                event[attr] = value
        adjustments = {
            attr[len('data-pptx-av-'):]: value
            for attr, value in unit.attrib.items()
            if attr.startswith('data-pptx-av-')
        }
        if adjustments:
            event['adjustments'] = dict(sorted(adjustments.items()))
        event.update(metadata)
        if (
            ctx.depth == 0
            and elem_id
            and elem_id in ctx.animation_group_overrides
        ):
            # Chrome promotion into layouts/masters must leave an explicitly
            # animated group on its slide.
            event['animation_override'] = True
        if ctx.depth == 0 and elem_id in ctx.identity_group_ids:
            event['identity_required'] = True
        ctx.trace_events.append(event)

    if elem.get('data-pptx-part') == 'geometry-detail':
        trace('skip', reason='render-only-preset-geometry-detail')
        return None

    hidden_reason = svg_hidden_reason(elem, ctx.parent_by_id, preserve_native_carriers=True)
    clip_reason = empty_clip_path_reason(elem, ctx.defs, ctx.parent_by_id)
    if clip_reason:
        trace('skip', reason=clip_reason)
        return None
    if hidden_reason and (tag not in {'g', 'a'} or hidden_reason == 'display:none'):
        trace('skip', reason=hidden_reason)
        return None

    converter = _CONVERTERS.get(tag)
    if converter:
        try:
            result = converter(elem, ctx)
            shape_hyperlink = elem.get(SHAPE_HYPERLINK_ATTR)
            if result is not None and shape_hyperlink is not None:
                result = apply_shape_hyperlink(result, ctx, shape_hyperlink)
        except Exception as e:
            trace('error', error=str(e))
            label = f'<{tag} id="{elem_id}">' if elem_id else f'<{tag}>'
            raise SvgNativeConversionError(f'Failed to convert {label}: {e}') from e
        if result:
            shape_id = _first_shape_id(result.xml)
            metadata: dict[str, Any] = {}
            if shape_id is not None:
                metadata['shape_id'] = shape_id
            if result.bounds_emu is not None:
                metadata['bounds_emu'] = list(result.bounds_emu)
            metadata.update(_geometry_trace_metadata(unit, result))
            trace('native', **metadata)
        else:
            trace('skip', reason='empty-or-non-rendering')
        return result

    if tag in _NON_VISUAL_TAGS:
        trace('skip', reason='non-visual')
        return None

    trace('unsupported')
    raise SvgNativeConversionError(f'Unsupported visual SVG element <{tag}>')


def _local_tag(elem: ET.Element) -> str:
    if not isinstance(elem.tag, str):
        return str(elem.tag)
    prefix = f'{{{SVG_NS}}}'
    return elem.tag[len(prefix):] if elem.tag.startswith(prefix) else elem.tag


def collect_unsupported_visuals(
    root: ET.Element,
    *,
    allow_data_icon_use: bool = False,
) -> list[str]:
    """Return visual element paths that the native converter cannot dispatch."""
    issues: list[str] = []

    def walk(
        elem: ET.Element,
        path: str,
        in_defs: bool = False,
        parent_tag: str | None = None,
    ) -> None:
        tag = _local_tag(elem)
        current = f'{path}/{tag}'
        if in_defs:
            return
        if tag in _NON_VISUAL_TAGS:
            return
        is_supported_visual_child = (
            tag in _SUPPORTED_VISUAL_CHILD_TAGS
            and parent_tag in {'text', 'tspan', 'a'}
        )
        is_data_icon_placeholder = (
            allow_data_icon_use
            and tag == 'use'
            and elem.get('data-icon') is not None
        )
        if (tag not in _CONVERTERS
                and tag not in _NON_VISUAL_TAGS
                and not is_supported_visual_child
                and not is_data_icon_placeholder):
            issues.append(current)
        for idx, child in enumerate(list(elem), start=1):
            walk(
                child,
                f'{current}[{idx}]',
                in_defs=(tag == 'defs'),
                parent_tag=tag,
            )

    for idx, child in enumerate(list(root), start=1):
        walk(child, f'/svg[{idx}]', parent_tag='svg')
    return issues


def _apply_text_slot_frames(
    root: ET.Element,
    ctx: ConvertContext,
    slots: dict[str, tuple[float, float, float, float]],
) -> None:
    """Project root-coordinate Layout slots into the text carrier's local coordinate system."""
    for group in root:
        bounds = slots.get(group.get('id', ''))
        if bounds is None:
            continue
        for text in group.findall(f'{{{SVG_NS}}}text'):
            if text.get('data-pptx-carrier') != 'true' or text.get('data-pptx-frame') is not None:
                continue
            sx, b, c, sy, dx, dy = accumulated_transform_matrix(text, ctx.parent_by_id)
            if b or c or sx <= 0 or sy <= 0:
                # A rotated or reflected local frame cannot use the page-aligned rectangle.
                continue
            x, y, width, height = bounds
            frame = ((x - dx) / sx, (y - dy) / sy, width / sx, height / sy)
            # Reuse exact-frame inset reconstruction to keep the SVG anchor and baseline.
            text.set('data-pptx-frame', ' '.join(map(str, frame)))
            text.set('data-pptx-text-baseline', 'metrics-v1')


def convert_svg_to_slide_shapes(
    svg_path: str | Path,
    *,
    resource_root: Path,
    slide_num: int = 1,
    slide_count: int | None = None,
    slide_refs: dict[int, SlideRef] | None = None,
    verbose: bool = False,
    merge_paragraphs: bool | None = None,
    image_optimize: bool = True,
    image_max_dimension: int | None = 2560,
    image_sizing: str = 'cap',
    image_scale: float = 2.0,
    image_quality: int = 85,
    image_cache: dict[bytes, RasterVariants] | None = None,
    native_objects: bool = False,
    native_expectations: list[dict] | None = None,
    animation_group_overrides: frozenset[str] | None = None,
    group_shape_ids: dict[str, list[int]] | None = None,
    theme_font_spec: ThemeFontSpec | None = None,
    theme_color_spec: ThemeColorSpec | None = None,
    primary_language: str | None = None,
    trace_out: list[dict[str, Any]] | None = None,
    promote_background: bool = True,
    text_slot_bounds: dict[str, tuple[float, float, float, float]] | None = None,
    text_flow: str | None = None,
    dangerous_nonconforming_export: bool = False,
    package_parts: PackagePartRegistry | None = None,
) -> tuple[
    str,
    dict[str, bytes],
    list[dict[str, str]],
    list,
    dict[str, bytes],
    dict[str, str],
]:
    """Convert an SVG file to a complete DrawingML slide XML.

    Args:
        svg_path: Path to the SVG file.
        slide_num: Slide number (for naming).
        slide_count: Public deck size used to validate ``#slide-N`` targets.
        slide_refs: Actual output parts in presentation order for package exports.
        verbose: Print progress info.
        merge_paragraphs: Legacy compatibility option. True selects reflow;
            False selects split. Do not combine with ``text_flow``.
        text_flow: Positional-tspan policy. ``preserve`` keeps authored visual
            line breaks in one frame, ``reflow`` lets PowerPoint wrap the text,
            and ``split`` emits one text frame per visual line.
        image_optimize: Downsample oversized raster images for PPTX export.
        image_max_dimension: Maximum optimized image dimension in pixels.
        image_sizing: ``cap`` to only cap source dimensions, ``display`` to
            size from rendered SVG boxes.
        image_scale: Target image pixels per SVG display pixel.
        image_quality: JPEG quality used for opaque optimized rasters.
        image_cache: Optimized raster bytes shared by slides of this export only.
        native_objects: Convert opt-in ``data-pptx-replace-with`` chart/table
            markers to native PowerPoint Chart/Table objects. Formula markers
            remain intrinsically native; Chart/Table markers stay off otherwise.
        native_expectations: Optional output list for the slide's native source data.
        animation_group_overrides: Explicit animation targets that override chrome exclusions.
        group_shape_ids: Append the slide-local shape IDs of requested groups to
            their lists, independently of eligibility for automatic animation.
            Structural layers remain excluded.
        theme_font_spec: Optional major/minor theme-font contract. Matching SVG
            families emit DrawingML theme tokens instead of fixed typefaces.
        theme_color_spec: Optional context-aware theme-color contract. Exact
            locked colors emit DrawingML scheme tokens while local colors stay
            fixed.
        primary_language: Canonical BCP-47 project content language. ``None``
            keeps the legacy per-run script heuristic.
        trace_out: Optional list populated with one per-slide trace dictionary.
        text_slot_bounds: Reusable frames for bound text without an explicit local frame.
        promote_background: Promote the first eligible full-canvas rectangle
            into native ``p:bg``. Structured export disables this generic pass
            and applies its narrower explicit background contract later.
        dangerous_nonconforming_export: Apply narrowly defined compatibility
            normalizations before the ordinary strict project preflight.
            Parsing, resource, conversion, and package failures remain blocking.
        resource_root: Explicit project boundary for local images and icons.
            Omit only for direct library calls that require legacy inference.
        package_parts: Shared native-part registry for the complete export,
            including the template/source package and previously rebuilt slides.

    Returns:
        (slide_xml, media_files, rel_entries, anim_targets,
        package_files, content_type_overrides) where:
        - slide_xml: Complete slide XML string.
        - media_files: Dict of {filename: bytes} for media to write.
        - rel_entries: List of relationship entries to add.
        - anim_targets: List of (shape_id, svg_id) tuples for top-level
          semantic groups, in z-order; consumed by the builder's optional
          per-element object-animation timing emitter.
        - package_files: Dict of {pptx internal path: bytes} for non-media
          OOXML parts such as native chart XML and embedded workbooks.
        - content_type_overrides: Dict of {pptx internal path: content type}
          for package_files that require [Content_Types].xml overrides.
    """
    text_flow = resolve_text_flow(text_flow, merge_paragraphs)
    svg_path = Path(svg_path)
    if resource_root is not None:
        resource_root = Path(resource_root).resolve()
        try:
            svg_path.resolve().relative_to(resource_root)
        except ValueError as exc:
            raise SvgNativeConversionError(
                f'{svg_path.name}: SVG source is outside resource root '
                f'{resource_root}'
            ) from exc
    try:
        root = read_svg_root(svg_path)
    except ET.ParseError as exc:
        raise SvgNativeConversionError(f'{svg_path.name}: invalid SVG XML: {exc}') from exc
    tree = ET.ElementTree(root)
    _hydrate_native_payloads(root, svg_path)
    try:
        parse_project_svg_root(
            root,
            context=svg_path.name,
        )
    except CanvasContractError as exc:
        raise SvgNativeConversionError(str(exc)) from exc
    _require_native_marker_attributes(root, svg_path)
    # Match the stamp tool's source tree before normalizing filters, lowering
    # compact presets, or otherwise rewriting visible fallback geometry.
    if native_objects or any(elem.get('data-pptx-roundtrip-object') is not None for elem in root.iter()):
        try:
            snapshot_native_fallback_freshness(root)
        except NativeMarkerAttributeError as exc:
            raise SvgNativeConversionError(
                f'{svg_path.name}: conflicting chart/table replacement metadata: {exc}'
            ) from exc
    dangerous_normalizations = (
        normalize_single_child_group_filters(root)
        if dangerous_nonconforming_export
        else []
    )
    if dangerous_normalizations and verbose:
        print(
            '  [DANGEROUS][NORMALIZED] '
            f'{len(dangerous_normalizations)} single-child group filter(s)'
        )
    _require_inline_formula_markers(root, svg_path)
    _require_project_hyperlinks(
        root,
        svg_path,
        slide_count=slide_count,
    )
    _require_project_nested_svg_crops(root, svg_path)
    _require_expanded_objects(root, svg_path)
    _require_project_clip_paths(root, svg_path)
    authored_errors = validate_authored_preset_tree(root)
    if authored_errors:
        raise SvgNativeConversionError(
            'Invalid authored preset structure: ' + '; '.join(authored_errors)
        )
    # Validate the source contract once, then lower compact groups to the
    # established expanded transport IR.  Downstream conversion validates the
    # generated preview hash, not the source-format allowlist again.
    try:
        materialize_compact_authored_preset_tree(root)
    except ValueError as exc:
        raise SvgNativeConversionError(
            f'Invalid compact authored preset: {exc}'
        ) from exc
    _mark_unchanged_txbody_groups(root)
    _mark_unchanged_preset_previews(root)
    trace_events: list[dict[str, Any]] | None = [] if trace_out is not None else None
    trace_steps: list[dict[str, Any]] = []

    from ..geometry_properties import (
        GeometryStyleError,
        materialize_inline_geometry_properties,
    )

    try:
        geometry_count = materialize_inline_geometry_properties(root)
    except GeometryStyleError as exc:
        raise SvgNativeConversionError(
            f'{svg_path.name}: inline geometry materialization failed: {exc}'
        ) from exc
    geometry_trace = None
    if geometry_count:
        geometry_trace = {
            'action': 'materialize-inline-geometry',
            'count': geometry_count,
        }
        trace_steps.append(geometry_trace)
        if verbose:
            print(f'  Materialized {geometry_count} inline geometry declaration(s)')

    geometry_length_errors = project_geometry_length_errors(root)
    if geometry_length_errors:
        preview = '; '.join(geometry_length_errors[:8])
        suffix = (
            '' if len(geometry_length_errors) <= 8
            else f'; +{len(geometry_length_errors) - 8} more'
        )
        raise SvgNativeConversionError(
            f'{Path(svg_path).name}: invalid project geometry length(s): '
            f'{preview}{suffix}'
        )

    _require_project_text_properties(root, svg_path)
    _require_project_freeform_geometry(root, svg_path)
    _require_project_stroke_styles(root, svg_path)
    _require_project_opacities(root, svg_path)
    _require_project_paints(root, svg_path)
    _require_project_masks(root, svg_path)
    _require_project_definitions(root, svg_path)
    _require_project_paint_references(root, svg_path)
    _require_project_line_end_markers(root, svg_path)
    _require_project_gradients(root, svg_path)
    _require_project_effect_status(root, svg_path)
    _require_project_filters(root, svg_path)
    _require_project_image_aspect_ratios(root, svg_path)
    _require_project_transforms(root, svg_path)

    try:
        connector_targets = resolve_connector_targets(root)
    except ValueError as exc:
        raise SvgNativeConversionError(f'{svg_path.name}: {exc}') from exc

    viewport_width, viewport_height = _root_viewport_size(root)

    # Expand project icon placeholders and static same-document <use>
    # references before unsupported-element preflight.
    from ..use_expander import (
        UseExpansionError,
        expand_local_use_references,
        expand_use_data_icons,
    )

    icons_dir = icon_dir_for_project(resource_root)
    slide_presets = preset_markers(root)
    try:
        expanded = expand_use_data_icons(root, icons_dir)
        reject_icon_presets(root, source=svg_path.name, existing=slide_presets)
        require_inlined_icons(root, source=svg_path.name)
    except ValueError as exc:
        raise SvgNativeConversionError(
            f'{svg_path.name}: icon expansion failed: {exc}'
        ) from exc
    if expanded:
        trace_steps.append({'action': 'expand-use-data-icons', 'count': expanded})
    if verbose and expanded:
        print(f'  Expanded {expanded} <use data-icon="..."/> placeholder(s)')
    if expanded:
        hydrated = _hydrate_native_payloads(root, svg_path)
        if hydrated:
            trace_steps.append({
                'action': 'hydrate-native-payloads-from-icons',
                'count': hydrated,
            })
        _mark_unchanged_txbody_groups(root)
        _mark_unchanged_preset_previews(root)
        _require_project_freeform_geometry(root, svg_path)

    try:
        injected_geometry_count = materialize_inline_geometry_properties(root)
    except GeometryStyleError as exc:
        raise SvgNativeConversionError(
            f'{svg_path.name}: expanded icon geometry materialization failed: {exc}'
        ) from exc
    if injected_geometry_count:
        geometry_count += injected_geometry_count
        if geometry_trace is None:
            geometry_trace = {
                'action': 'materialize-inline-geometry',
                'count': geometry_count,
            }
            trace_steps.append(geometry_trace)
        else:
            geometry_trace['count'] = geometry_count
        if verbose:
            print(
                f'  Materialized {injected_geometry_count} inline geometry '
                'declaration(s) from expanded icons'
            )

    try:
        expanded_local = expand_local_use_references(root)
    except UseExpansionError as exc:
        raise SvgNativeConversionError(
            f'{svg_path.name}: local <use> expansion failed: {exc}'
        ) from exc
    if expanded_local:
        trace_steps.append({
            'action': 'expand-local-use-references',
            'count': expanded_local,
        })
        if verbose:
            print(f'  Expanded {expanded_local} local <use href="#..."/> instance(s)')

    if dangerous_nonconforming_export:
        expanded_normalizations = normalize_single_child_group_filters(root)
        if expanded_normalizations:
            dangerous_normalizations.extend(expanded_normalizations)
            if verbose:
                print(
                    '  [DANGEROUS][NORMALIZED] '
                    f'{len(expanded_normalizations)} expanded-resource '
                    'group filter(s)'
                )

    _require_inline_formula_markers(root, svg_path)
    _require_project_hyperlinks(
        root,
        svg_path,
        slide_count=slide_count,
    )

    # Recheck compiler-injected icon/use wrappers and cloned definition trees.
    _require_expanded_objects(root, svg_path)
    _require_project_nested_svg_crops(root, svg_path)
    _require_project_images(root, svg_path, resource_root)
    _require_project_clip_paths(root, svg_path)
    _require_project_text_properties(root, svg_path)
    _require_project_stroke_styles(root, svg_path)
    _require_project_opacities(root, svg_path)
    _require_project_paints(root, svg_path)
    _require_project_masks(root, svg_path)
    _require_project_definitions(root, svg_path)
    _require_project_paint_references(root, svg_path)
    _require_project_gradients(root, svg_path)
    _require_project_effect_status(root, svg_path)
    _require_project_filters(root, svg_path)
    _require_project_image_aspect_ratios(root, svg_path)
    _require_project_transforms(root, svg_path)

    try:
        materialize_project_text_metrics(root)
    except ValueError as exc:
        raise SvgNativeConversionError(
            f'{svg_path.name}: text-metric materialization failed: {exc}'
        ) from exc

    inline_formula_count_before_text_lowering = sum(
        1 for elem in root.iter()
        if elem.get(INLINE_FORMULA_ATTR) is not None
    )
    hyperlink_count_before_text_lowering = sum(
        1 for elem in root.iter()
        if (
            elem.tag == f'{{{SVG_NS}}}a'
            or elem.get(SHAPE_HYPERLINK_ATTR) is not None
        )
    )

    # Flatten positional <tspan> (those with x/y/non-zero dy) into independent
    # <text> elements. DrawingML runs cannot reposition mid-paragraph, so a
    # dy-stacked block of tspans would otherwise collapse onto one baseline,
    # and an x-anchored tspan would render in the wrong column. finalize_svg
    # does the same flattening on disk; doing it here keeps native pptx output
    # correct when reading raw svg_output/.
    # Preserve/reflow modes additionally fold conservative paragraph blocks
    # into one annotated <text>. Preserve keeps visual lines as DrawingML hard
    # breaks; reflow joins wrapping lines; split keeps one frame per line.
    from ..tspan_flattener import flatten_positional_tspans
    flattened = flatten_positional_tspans(
        tree,
        merge_paragraphs=text_flow != TEXT_FLOW_SPLIT,
        preserve_line_breaks=text_flow == TEXT_FLOW_PRESERVE,
    )
    if flattened:
        trace_steps.append({
            'action': 'flatten-positional-tspans',
            'text_flow': text_flow,
            # Compatibility field for older trace readers.
            'merge_paragraphs': text_flow != TEXT_FLOW_SPLIT,
        })
        if verbose:
            print(f'  Lowered positional <tspan> using {text_flow} text flow')

    inline_formula_count_after_text_lowering = sum(
        1 for elem in root.iter()
        if elem.get(INLINE_FORMULA_ATTR) is not None
    )
    hyperlink_count_after_text_lowering = sum(
        1 for elem in root.iter()
        if (
            elem.tag == f'{{{SVG_NS}}}a'
            or elem.get(SHAPE_HYPERLINK_ATTR) is not None
        )
    )
    if (
        inline_formula_count_after_text_lowering
        != inline_formula_count_before_text_lowering
    ):
        raise SvgNativeConversionError(
            f'{svg_path.name}: positional text lowering changed inline formula '
            f'marker count from {inline_formula_count_before_text_lowering} '
            f'to {inline_formula_count_after_text_lowering}'
        )
    if hyperlink_count_after_text_lowering != hyperlink_count_before_text_lowering:
        raise SvgNativeConversionError(
            f'{svg_path.name}: positional text lowering changed hyperlink '
            f'count from {hyperlink_count_before_text_lowering} '
            f'to {hyperlink_count_after_text_lowering}'
        )
    _require_inline_formula_markers(root, svg_path)
    _require_project_hyperlinks(
        root,
        svg_path,
        slide_count=slide_count,
    )
    _require_project_text_properties(root, svg_path)
    try:
        text_font_sizes = resolve_project_font_sizes(root)
        text_letter_spacings = resolve_project_letter_spacings(
            root,
            text_font_sizes,
        )
    except ValueError as exc:
        raise SvgNativeConversionError(
            f'{svg_path.name}: invalid project text-metric inheritance: {exc}'
        ) from exc

    unsupported = collect_unsupported_visuals(root)
    if unsupported:
        preview = '; '.join(unsupported[:8])
        suffix = '' if len(unsupported) <= 8 else f'; +{len(unsupported) - 8} more'
        raise SvgNativeConversionError(
            f'{svg_path.name}: unsupported visual SVG element(s): {preview}{suffix}'
        )

    defs = collect_defs(root)
    source_shape_id_map = _build_source_shape_id_map(root, connector_targets)
    root_opacity = get_element_opacity(root)
    ctx = ConvertContext(
        defs=defs,
        reserved_shape_ids=frozenset(source_shape_id_map.values()),
        source_shape_id_map=source_shape_id_map,
        slide_num=slide_num,
        slide_count=slide_count,
        slide_refs=slide_refs,
        viewport_width=viewport_width,
        viewport_height=viewport_height,
        svg_dir=Path(svg_path).parent,
        resource_root=resource_root,
        text_flow=text_flow,
        image_optimize=image_optimize,
        image_max_dimension=image_max_dimension,
        image_sizing=image_sizing,
        image_scale=image_scale,
        image_quality=image_quality,
        image_cache=image_cache if image_cache is not None else {},
        native_objects_enabled=native_objects,
        native_expectations=native_expectations,
        animation_group_overrides=animation_group_overrides or frozenset(),
        identity_group_ids=frozenset(group_shape_ids or ()),
        trace_events=trace_events,
        theme_font_spec=theme_font_spec,
        theme_color_spec=theme_color_spec,
        primary_language=primary_language,
        package_parts=package_parts if package_parts is not None else PackagePartRegistry(),
        inherited_styles=_extract_inheritable_styles(root),
        opacity_multiplier=1.0 if root_opacity is None else root_opacity,
        parent_by_id={id(child): parent for parent in root.iter() for child in parent},
        text_font_sizes=text_font_sizes,
        text_letter_spacings=text_letter_spacings,
    )
    if text_slot_bounds:
        _apply_text_slot_frames(root, ctx, text_slot_bounds)
    if native_objects:
        reserve_source_chart_parts(root, ctx)
    shapes: list[str] = []
    converted = 0
    skipped = 0
    has_top_level_group = any(
        effective_top_level(child).tag.replace(f'{{{SVG_NS}}}', '') == 'g'
        for child in root
    )
    background_xml, background_skip_id = (
        _extract_background_candidate(root, ctx)
        if promote_background
        else ('', None)
    )
    promoted_backgrounds = 1 if background_xml else 0
    if background_xml and trace_events is not None:
        trace_events.append({
            'tag': 'rect',
            'decision': 'native-background',
            'reason': 'promoted-full-canvas-rect-to-bgPr',
        })
    # Per-element shape ids of every top-level child, used as an animation
    # fallback when no <g id="..."> groups are present at the root.
    fallback_targets: list = []

    for child in root:
        tag = child.tag.replace(f'{{{SVG_NS}}}', '')
        if tag == 'defs':
            continue
        if id(child) == background_skip_id:
            continue
        try:
            result = convert_element(child, ctx)
        except SvgNativeConversionError as exc:
            raise SvgNativeConversionError(f'{svg_path.name}: {exc}') from exc
        if result:
            shapes.append(result.xml)
            converted += 1
            shape_id = _first_shape_id(result.xml)
            unit = effective_top_level(child)
            elem_id = unit.get('id')
            role = unit.get('data-pptx-role')
            placeholder = unit.get('data-pptx-placeholder')
            has_explicit_semantics = role is not None or placeholder is not None
            structurally_static = unit.get('data-pptx-layer') is not None
            if (shape_id is not None and not structurally_static and _local_tag(unit) == 'g'
                    and group_shape_ids is not None and elem_id in group_shape_ids):
                group_shape_ids[elem_id].append(shape_id)
            legacy_chrome = (
                is_static_page_frame(role, placeholder)
                if has_explicit_semantics
                else is_chrome_id(elem_id)
            )
            explicit_legacy_override = (
                elem_id is not None
                and elem_id in ctx.animation_group_overrides
            )
            if (
                shape_id is not None
                and not structurally_static
                and (not legacy_chrome or explicit_legacy_override)
            ):
                fallback_targets.append((shape_id, elem_id or tag))
        else:
            if tag not in _NON_VISUAL_TAGS:
                skipped += 1

    unresolved_connector_targets = sorted(
        ctx.referenced_shape_ids - ctx.claimed_shape_ids
    )
    if unresolved_connector_targets:
        raise SvgNativeConversionError(
            'Connector target shape ids were reserved but not restored: '
            + ', '.join(str(shape_id) for shape_id in unresolved_connector_targets)
        )

    # Animation target fallback. Semantic <g id="..."> groups are the
    # preferred anchors (set inside convert_g). When the SVG has none
    # at the root we fall back to top-level primitives, but only when
    # the count is reasonable. Presenter-click animation should reveal
    # semantic blocks, not atomized drawing primitives, so fallback is
    # intentionally capped at a low count.
    _ANIM_FALLBACK_CAP = 8
    if (
        not has_top_level_group
        and not ctx.anim_targets
        and 0 < len(fallback_targets) <= _ANIM_FALLBACK_CAP
    ):
        ctx.anim_targets = fallback_targets

    if verbose:
        promoted = (
            f', promoted {promoted_backgrounds} background'
            if promoted_backgrounds else ''
        )
        print(f'  Converted {converted} elements, skipped {skipped}{promoted}')

    if trace_out is not None:
        trace_entry = {
            'slide_num': slide_num,
            'svg': str(svg_path),
            'page_role': root.get('data-pptx-page-role'),
            'summary': {
                'converted': converted,
                'skipped': skipped,
                'promoted_backgrounds': promoted_backgrounds,
                'media_files': len(ctx.media_files),
                'package_files': len(ctx.package_files),
                'relationships': len(ctx.rel_entries),
                'animation_targets': len(ctx.anim_targets),
            },
            'preprocess': trace_steps,
            'events': trace_events or [],
        }
        if dangerous_nonconforming_export:
            trace_entry['dangerous_normalizations'] = dangerous_normalizations
        trace_out.append(trace_entry)

    shapes_xml = '\n'.join(shapes)

    slide_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
       xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
<p:cSld>
{background_xml}
<p:spTree>
<p:nvGrpSpPr>
<p:cNvPr id="1" name=""/>
<p:cNvGrpSpPr/><p:nvPr/>
</p:nvGrpSpPr>
<p:grpSpPr>
<a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>
<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm>
</p:grpSpPr>
{shapes_xml}
</p:spTree>
</p:cSld>
<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sld>'''

    if connector_targets:
        # A claimed id alone can belong to a group, image or replacement.
        slide = ET.fromstring(slide_xml)
        shape_ids = {
            shape.find('p:nvSpPr/p:cNvPr', NS).get('id')
            for shape in slide.iterfind('p:cSld/p:spTree//p:sp', NS)
            if shape.find('p:spPr/a:prstGeom', NS) is not None
        }
        for name in connector_targets:
            target_id = source_shape_id_map['slide', name]
            if target_id not in ctx.referenced_shape_ids or str(target_id) not in shape_ids:
                raise SvgNativeConversionError(
                    f'{svg_path.name}: connector target {name!r} must resolve to a live p:sp preset'
                )

    return (
        slide_xml,
        ctx.media_files,
        ctx.rel_entries,
        ctx.anim_targets,
        ctx.package_files,
        ctx.content_type_overrides,
    )
