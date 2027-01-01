"""Fill, stroke, and shadow XML builders for DrawingML conversion."""

from __future__ import annotations

import math
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from pptx_effects import SHADOW_ALPHA_ATTR
from pptx_gradients import preserved_native_gradient_xml
from pptx_patterns import OOXML_PATTERN_PRESETS
from pptx_shapes import validate_ooxml_line_width
from pptx_to_svg.ln_to_svg import FIXED_MARKER_SIZE_ATTR

from .context import AffineMatrix, ConvertContext, IDENTITY_MATRIX
from .paths import LineLengths
from .theme_colors import ThemeColorSpec, color_node_xml
from .utils import (
    SVG_NS, ANGLE_UNIT,
    px_to_emu, _f, _get_attr, parse_svg_length,
    combine_opacity, parse_inline_style, parse_opacity, parse_stop_style,
    classify_project_marker_shape,
    is_project_radial_focus_point,
    matrix_multiply, parse_svg_color, parse_transform_matrix, resolve_url_id,
    parse_project_filter_params, project_filter_drawingml_coordinates,
    parse_project_gradient_ratio, parse_project_linear_gradient_coordinate,
    parse_project_stroke_dasharray, parse_project_stroke_enum,
    parse_project_stroke_miterlimit,
    quantize_ooxml_alpha, quantize_ooxml_miterlimit, quantize_ooxml_unit_ratio,
)


def build_solid_fill(
    color: str,
    opacity: float | None = None,
    theme_color_spec: ThemeColorSpec | None = None,
    usage: str = "fill",
) -> str:
    """Build <a:solidFill> XML."""
    alpha = ''
    if opacity is not None and opacity < 1.0:
        alpha = f'<a:alpha val="{quantize_ooxml_alpha(opacity)}"/>'
    return (
        '<a:solidFill>'
        f'{color_node_xml(color, theme_color_spec, usage, alpha)}'
        '</a:solidFill>'
    )


_GradientStop = tuple[float, str, float]


def _project_linear_stops(
    stops: list[_GradientStop],
    x1: float,
    y1: float,
    dx: float,
    dy: float,
) -> list[_GradientStop]:
    """Project the authored axis onto DrawingML's full corner-to-corner ramp."""
    span = abs(dx) + abs(dy)
    if not span:
        raise ValueError('Linear gradient axis must not collapse to one point')
    start = (x1 * dx + y1 * dy - min(dx, 0) - min(dy, 0)) / span
    length = (dx * dx + dy * dy) / span
    projected = [(start + t * length, rgb, alpha) for t, rgb, alpha in stops]
    # Imported projections can extend past the unit box. Sample the visible
    # boundary in SVG sRGB space instead of snapping off-canvas stops to it.
    if projected[-1][0] < 0 or projected[0][0] > 1:
        _, rgb, alpha = projected[-1] if projected[-1][0] < 0 else projected[0]
        return [(0.0, rgb, alpha), (1.0, rgb, alpha)]
    visible = []
    for index, (t, color, alpha) in enumerate(projected):
        if index:
            previous, prev_color, prev_alpha = projected[index - 1]
            for edge in (0.0, 1.0):
                if previous < edge < t:
                    ratio = (edge - previous) / (t - previous)
                    rgb = ''.join(
                        f'{round(left + ratio * (right - left)):02X}'
                        for left, right in zip(bytes.fromhex(prev_color), bytes.fromhex(color))
                    )
                    visible.append((edge, rgb, prev_alpha + ratio * (alpha - prev_alpha)))
        if 0 <= t <= 1:
            visible.append((t, color, alpha))
    if len(visible) == 1:
        _, rgb, alpha = visible[0]
        return [(0.0, rgb, alpha), (1.0, rgb, alpha)]
    return visible


def parse_gradient_stop_paint(
    stop: ET.Element,
    opacity: float | None = None,
) -> tuple[str, float]:
    """Resolve one SVG gradient <stop>'s RGB hex and effective opacity."""
    style = stop.get('style', '')
    style_values = parse_inline_style(style)
    color, stop_opacity = parse_stop_style(style)
    if not color:
        color, color_alpha = parse_svg_color(stop.get('stop-color', '#000000'))
        stop_opacity *= color_alpha
    if color is None:
        color = '000000'

    direct_stop_op = stop.get('stop-opacity')
    if direct_stop_op is not None and 'stop-opacity' not in style_values:
        stop_opacity *= parse_opacity(
            direct_stop_op,
            allow_percentage=True,
        )

    alpha = combine_opacity(stop_opacity, opacity)
    return color, (1.0 if alpha is None else alpha)


def _projected_gradient_stops(
    grad_elem: ET.Element,
    opacity: float | None,
) -> tuple[list[_GradientStop], tuple[float, float] | None]:
    """Resolve the stops visible in DrawingML and the optional linear axis."""
    stops = []
    for child in grad_elem:
        if not isinstance(child.tag, str) or child.tag.replace(f'{{{SVG_NS}}}', '') != 'stop':
            continue
        offset_str = child.get('offset')
        if offset_str is None:
            raise ValueError('Gradient stop requires an explicit offset')
        offset = parse_project_gradient_ratio(offset_str)
        color, alpha = parse_gradient_stop_paint(child, opacity)
        stops.append((offset, color, alpha))
    if not stops or grad_elem.tag.replace(f'{{{SVG_NS}}}', '') != 'linearGradient':
        return stops, None
    x1, y1, x2, y2 = (
        parse_project_linear_gradient_coordinate(grad_elem.get(key, default))
        for key, default in (('x1', '0'), ('y1', '0'), ('x2', '1'), ('y2', '0'))
    )
    dx, dy = x2 - x1, y2 - y1
    return _project_linear_stops(stops, x1, y1, dx, dy), (dx, dy)


def extract_gradient_stop_paints(
    grad_elem: ET.Element,
    opacity: float | None = None,
) -> list[tuple[str | None, int]]:
    """Return ``(hex_or_none, ooxml_alpha)`` pairs matching ``build_gradient_fill``."""
    native = preserved_native_gradient_xml(grad_elem)
    if native is not None:
        try:
            gradient = ET.fromstring(native)
        except ET.ParseError:
            return []
        namespace = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
        scale = 1.0 if opacity is None else opacity
        result: list[tuple[str | None, int]] = []
        for stop in gradient.findall(f'{namespace}gsLst/{namespace}gs'):
            for color_node in stop:
                if not isinstance(color_node.tag, str):
                    continue
                srgb = color_node.get('val') if color_node.tag == f'{namespace}srgbClr' else None
                alpha_node = color_node.find(f'{namespace}alpha')
                existing = 1.0 if alpha_node is None else int(alpha_node.get('val')) / 100000
                result.append((srgb.upper() if srgb else None, quantize_ooxml_alpha(existing * scale)))
                break
        return result

    try:
        stops, _ = _projected_gradient_stops(grad_elem, opacity)
    except ValueError:
        # Invalid gradient syntax is reported by the SVG validator.
        return []
    return [(color, quantize_ooxml_alpha(alpha)) for _, color, alpha in stops]


def build_gradient_fill(
    grad_elem: ET.Element,
    opacity: float | None = None,
    theme_color_spec: ThemeColorSpec | None = None,
    usage: str = "fill",
    *,
    gradient_size: tuple[float, float] | None = None,
) -> str:
    """Build <a:gradFill> from SVG linearGradient or radialGradient element."""
    native = preserved_native_gradient_xml(grad_elem)
    if native is not None:
        if opacity is None or opacity == 1.0:
            return native
        # Parse a fresh copy; other shapes may reuse the same gradient payload.
        gradient = ET.fromstring(native)
        namespace = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
        for stop in gradient.findall(f'{namespace}gsLst/{namespace}gs'):
            for color in stop:
                alpha = color.find(f'{namespace}alpha')
                existing = 1.0 if alpha is None else int(alpha.get('val')) / 100000
                if alpha is None:
                    alpha = ET.SubElement(color, f'{namespace}alpha')
                alpha.set('val', str(quantize_ooxml_alpha(existing * opacity)))
        return ET.tostring(gradient, encoding='unicode')
    stops, axis = _projected_gradient_stops(grad_elem, opacity)
    if not stops:
        return ''

    stops_xml = []
    for offset, color, alpha in stops:
        pos = quantize_ooxml_unit_ratio(offset)
        alpha_val = quantize_ooxml_alpha(alpha)
        alpha_xml = f'<a:alpha val="{alpha_val}"/>' if alpha_val < 100000 else ''
        stops_xml.append(
            f'<a:gs pos="{pos}">'
            f'{color_node_xml(color, theme_color_spec, usage, alpha_xml)}'
            '</a:gs>'
        )
    gs_list = '\n'.join(stops_xml)

    if axis is not None:
        dx, dy = axis
        scaled = 1
        if dx and dy and gradient_size is not None:
            width, height = gradient_size
            if width > 0 and height > 0 and width != height:
                # The SVG color ramp is a scalar field in the unit box. Its
                # physical normal transforms by the inverse transpose.
                dx, dy = dx / width, dy / height
                scaled = 0
        angle_deg = math.degrees(math.atan2(dy, dx))
        dml_angle = round(angle_deg * ANGLE_UNIT) % (360 * ANGLE_UNIT)

        return f'''<a:gradFill rotWithShape="1">
<a:gsLst>{gs_list}</a:gsLst>
<a:lin ang="{dml_angle}" scaled="{scaled}"/>
</a:gradFill>'''

    elif grad_elem.tag.replace(f'{{{SVG_NS}}}', '') == 'radialGradient':
        focus_x = parse_project_gradient_ratio(
            grad_elem.get('fx', grad_elem.get('cx', '0.5'))
        )
        focus_y = parse_project_gradient_ratio(
            grad_elem.get('fy', grad_elem.get('cy', '0.5'))
        )
        if not is_project_radial_focus_point(focus_x, focus_y):
            raise ValueError(
                'Radial gradient effective focus must lie within the '
                'canonical circle centered at 0.5,0.5 with radius 0.5'
            )
        focus_l = quantize_ooxml_unit_ratio(focus_x)
        focus_t = quantize_ooxml_unit_ratio(focus_y)
        focus_r = 100000 - focus_l
        focus_b = 100000 - focus_t
        return f'''<a:gradFill rotWithShape="1">
<a:gsLst>{gs_list}</a:gsLst>
<a:path path="circle">
<a:fillToRect l="{focus_l}" t="{focus_t}" r="{focus_r}" b="{focus_b}"/>
</a:path>
</a:gradFill>'''

    return ''


def _reference_fill_xml(definition, ctx, opacity, usage, gradient_size):
    """Resolve a validated paint server for a shape fill or line."""
    if definition.tag.replace(f'{{{SVG_NS}}}', '') == 'pattern':
        return build_pattern_fill(definition, opacity, ctx.theme_color_spec, usage) or '<a:noFill/>'
    return build_gradient_fill(
        definition, opacity, ctx.theme_color_spec, usage, gradient_size=gradient_size,
    )


def build_fill_xml(
    elem: ET.Element,
    ctx: ConvertContext,
    opacity: float | None = None,
    usage: str = "fill",
    *,
    gradient_size: tuple[float, float] | None = None,
) -> str:
    """Build fill XML for a shape element, with inherited style support."""
    fill = _get_attr(elem, 'fill', ctx)
    if fill is None:
        fill = '#000000'  # SVG default fill is black

    if fill.strip().lower() in ('none', 'transparent'):
        return '<a:noFill/>'

    ref_id = resolve_url_id(fill)
    if ref_id and ref_id in ctx.defs:
        return _reference_fill_xml(ctx.defs[ref_id], ctx, opacity, usage, gradient_size)

    color, color_alpha = parse_svg_color(fill)
    if color:
        return build_solid_fill(
            color,
            combine_opacity(opacity, color_alpha),
            ctx.theme_color_spec,
            usage,
        )

    return '<a:noFill/>'


def parse_pattern_preset(pattern: ET.Element) -> str:
    """Validate a native pattern, retaining compatibility with unmarked tiles."""
    label = f'<pattern id="{pattern.get("id", "<unnamed>")}">'
    if pattern.get('patternTransform') is not None:
        raise ValueError(f'{label} cannot use patternTransform; remove the unsupported tile transform')
    preset = pattern.get('data-pptx-pattern') or 'ltUpDiag'
    if preset not in OOXML_PATTERN_PRESETS:
        raise ValueError(
            f'{label} uses data-pptx-pattern="{preset}" which is not in OOXML ST_PresetPatternVal. '
            'Choose a preset such as smGrid, lgGrid, dotGrid, or ltUpDiag.'
        )
    return preset


def parse_pattern_colors(
    pattern_elem: ET.Element,
    opacity: float | None = None,
) -> tuple[str | None, str | None, float | None, float | None]:
    """Resolve native pattern colors and alpha from metadata or child paints."""
    paint_entries = []
    for child in pattern_elem:
        tag = child.tag.replace(f'{{{SVG_NS}}}', '')
        style_values = parse_inline_style(child.get('style'))
        object_opacity = parse_opacity(
            style_values.get('opacity') or child.get('opacity')
        )
        for paint_attr in ('fill', 'stroke'):
            paint = style_values.get(paint_attr) or child.get(paint_attr)
            paint_hex, paint_alpha = parse_svg_color(paint) if paint else (None, 1.0)
            if paint_hex is None:
                continue
            paint_opacity = parse_opacity(
                style_values.get(f'{paint_attr}-opacity')
                or child.get(f'{paint_attr}-opacity')
            )
            paint_entries.append({
                'attr': paint_attr,
                'alpha': paint_alpha,
                'color': paint,
                'hex': paint_hex,
                'opacity': object_opacity * paint_opacity,
                'tag': tag,
            })

    fallback_bg = next((
        entry
        for entry in paint_entries
        if entry['tag'] == 'rect' and entry['attr'] == 'fill'
    ), None)
    fallback_fg = next((
        entry for entry in paint_entries if entry['attr'] == 'stroke'
    ), None)
    if fallback_fg is None:
        fallback_fg = next((
            entry
            for entry in paint_entries
            if entry['attr'] == 'fill' and entry is not fallback_bg
        ), None)

    fg_color = pattern_elem.get('data-pptx-fg')
    bg_color = pattern_elem.get('data-pptx-bg')
    fg_from_metadata = bool(fg_color)
    bg_from_metadata = bool(bg_color)
    if not fg_color and fallback_fg is not None:
        fg_color = fallback_fg['color']
    if not bg_color and fallback_bg is not None:
        bg_color = fallback_bg['color']

    fg_hex, fg_alpha = parse_svg_color(fg_color) if fg_color else (None, 1.0)
    bg_hex, bg_alpha = parse_svg_color(bg_color) if bg_color else (None, 1.0)
    if not fg_hex:
        if pattern_elem.get('data-pptx-pattern') is not None:
            pattern_id = pattern_elem.get('id') or '<unnamed>'
            raise ValueError(
                f'<pattern id="{pattern_id}"> is missing a valid foreground color; '
                'set data-pptx-fg or add a child stroke/fill after the first '
                'background rect fill'
            )
        return None, bg_hex, None, None

    bg_source = next((
        entry
        for entry in paint_entries
        if entry['tag'] == 'rect'
        and entry['attr'] == 'fill'
        and entry['hex'] == bg_hex
    ), None)
    fg_source = next((
        entry
        for entry in paint_entries
        if entry['attr'] == 'stroke' and entry['hex'] == fg_hex
    ), None)
    if fg_source is None:
        fg_source = next((
            entry
            for entry in paint_entries
            if entry['attr'] == 'fill'
            and entry['hex'] == fg_hex
            and entry is not bg_source
        ), None)

    fg_child_opacity = 1.0
    if fg_source is not None:
        fg_child_opacity = fg_source['opacity'] * (
            fg_source['alpha'] if fg_from_metadata else 1.0
        )
    bg_child_opacity = 1.0
    if bg_source is not None:
        bg_child_opacity = bg_source['opacity'] * (
            bg_source['alpha'] if bg_from_metadata else 1.0
        )

    fg_opacity = combine_opacity(opacity, fg_alpha, fg_child_opacity)
    bg_opacity = combine_opacity(opacity, bg_alpha, bg_child_opacity)
    return fg_hex, bg_hex, fg_opacity, bg_opacity


def build_pattern_fill(
    pattern_elem: ET.Element,
    opacity: float | None = None,
    theme_color_spec: ThemeColorSpec | None = None,
    usage: str = "fill",
) -> str:
    """Build native pattFill, retaining the unmarked-pattern compatibility fallback."""
    prst = parse_pattern_preset(pattern_elem)
    fg_hex, bg_hex, fg_opacity, bg_opacity = parse_pattern_colors(pattern_elem, opacity)
    if not fg_hex:
        return ''
    fg_alpha_xml = (
        f'<a:alpha val="{quantize_ooxml_alpha(fg_opacity)}"/>'
        if fg_opacity is not None else ''
    )
    bg_alpha_xml = (
        f'<a:alpha val="{quantize_ooxml_alpha(bg_opacity)}"/>'
        if bg_opacity is not None else ''
    )

    fg_xml = color_node_xml(fg_hex, theme_color_spec, usage, fg_alpha_xml)
    if bg_hex:
        bg_xml = color_node_xml(bg_hex, theme_color_spec, usage, bg_alpha_xml)
    else:
        bg_xml = color_node_xml('FFFFFF', theme_color_spec, usage, bg_alpha_xml)

    return (
        f'<a:pattFill prst="{prst}">'
        f'<a:fgClr>{fg_xml}</a:fgClr>'
        f'<a:bgClr>{bg_xml}</a:bgClr>'
        f'</a:pattFill>'
    )


# ---------------------------------------------------------------------------
# Marker (arrow-head) support
# ---------------------------------------------------------------------------

def _marker_bucket(ratio: float) -> str:
    """Map length in stroke widths to a DrawingML line-end size."""
    if ratio <= 2.0:
        return 'sm'
    if ratio >= 3.5:
        return 'lg'
    return 'med'


@dataclass
class _LineEnd:
    kind: str
    width: str
    length: str
    fixed: bool


def _resolve_line_end(
    elem: ET.Element,
    ctx: ConvertContext,
    attr: str,
    width_emu: int,
) -> _LineEnd | None:
    """Resolve this use of a marker without changing its shared definition."""
    ref = _get_attr(elem, attr, ctx)
    if not ref or ref == 'none':
        return None

    marker_id = resolve_url_id(ref)
    if not marker_id or marker_id not in ctx.defs:
        return None

    marker_elem = ctx.defs[marker_id]
    tag = marker_elem.tag.replace(f'{{{SVG_NS}}}', '')
    if tag != 'marker':
        # ID collision with non-marker defs entry; ignore.
        return None

    typ = classify_project_marker_shape(marker_elem)
    if typ is None:
        return None

    # DrawingML sizes both dimensions relative to the effective line width.
    # SVG user units follow geometry, even with a non-scaling stroke.
    unit = 1.0
    if marker_elem.get('markerUnits') == 'userSpaceOnUse' and width_emu > 0:
        unit = px_to_emu(1.0) * _geometry_scale(elem, ctx) / width_emu
    w_bucket = _marker_bucket(_f(marker_elem.get('markerHeight'), 3.0) * unit)
    len_bucket = _marker_bucket(_f(marker_elem.get('markerWidth'), 3.0) * unit)

    return _LineEnd(
        kind=typ, width=w_bucket, length=len_bucket,
        fixed=marker_elem.get(FIXED_MARKER_SIZE_ATTR) == '1',
    )


_MIN_TRIANGLE_BASE_EMU = 25400  # 2 pt floor matching thin-line renderer arrowheads


def _fit_triangle_ends(
    head: _LineEnd | None, tail: _LineEnd | None, lengths: LineLengths, width_emu: int,
) -> None:
    """Cap automatic triangles together so matching ends stay symmetric."""
    # Calibrated reach in effective base widths, largest first.
    reach = {'lg': 5, 'med': 3, 'sm': 2}
    base_emu = max(width_emu, _MIN_TRIANGLE_BASE_EMU)

    def budget(length: int) -> float:
        return length - max(2 * base_emu, 0.5 * length)

    available = budget(lengths.total)
    automatic = []
    for end, run in ((head, lengths.first), (tail, lengths.last)):
        if end is None or end.kind != 'triangle':
            continue
        if end.fixed:
            available -= reach[end.length] * base_emu
        else:
            automatic.append((end, budget(run)))
    if not automatic:
        return

    def fits(units: int) -> bool:
        total = 0
        for end, limit in automatic:
            needed = min(units, reach[end.length]) * base_emu
            if needed > limit:
                return False
            total += needed
        return total <= available

    # Even when no size fits, keep the native end at the smallest bucket.
    cap = next((name for name, units in reach.items() if fits(units)), 'sm')
    for end, _ in automatic:
        if reach[end.width] > reach[cap]:
            end.width = cap
        if reach[end.length] > reach[cap]:
            end.length = cap


def _emit_line_end(tag: str, end: _LineEnd | None) -> str:
    if end is None:
        return ''
    return f'<a:{tag} type="{end.kind}" w="{end.width}" len="{end.length}"/>'


def effective_stroke_scale_from_matrix(
    matrix: tuple[float, float, float, float, float, float],
    vector_effect: str | None = None,
) -> float:
    """Resolve DrawingML's single line-width scale from an SVG matrix and vector-effect."""
    if vector_effect:
        resolved = parse_project_stroke_enum('vector-effect', vector_effect)
        if resolved == 'non-scaling-stroke':
            return 1.0

    # DrawingML has one line width. sqrt(|det|) equals the uniform scale for a
    # similarity transform and the principal-scale geometric mean otherwise.
    a, b, c, d, _e, _f = matrix
    return math.sqrt(abs(a * d - b * c))


def _effective_stroke_scale(elem: ET.Element, ctx: ConvertContext) -> float:
    """Approximate the effective SVG geometry transform as one line-width scale."""
    vector_effect = _get_attr(elem, 'vector-effect', ctx)
    if ctx.use_transform_matrix:
        matrix = ctx.transform_matrix
    else:
        matrix = (
            ctx.scale_x, 0.0,
            0.0, ctx.scale_y,
            ctx.translate_x, ctx.translate_y,
        )

    # The context already contains ancestor transforms. Shape converters apply
    # the leaf element's transform directly, so compose that local matrix once.
    transform = elem.get('transform')
    if transform:
        matrix = matrix_multiply(matrix, parse_transform_matrix(transform))

    return effective_stroke_scale_from_matrix(matrix, vector_effect)


def _geometry_scale(elem: ET.Element, ctx: ConvertContext) -> float:
    if ctx.use_transform_matrix:
        matrix = ctx.transform_matrix
    else:
        matrix = (
            ctx.scale_x, 0.0,
            0.0, ctx.scale_y,
            ctx.translate_x, ctx.translate_y,
        )

    transform = elem.get('transform')
    if transform:
        matrix = matrix_multiply(matrix, parse_transform_matrix(transform))

    return effective_stroke_scale_from_matrix(matrix)


def build_stroke_xml(
    elem: ET.Element,
    ctx: ConvertContext,
    opacity: float | None = None,
    *,
    gradient_size: tuple[float, float] | None = None,
    line_lengths: LineLengths | None = None,
) -> str:
    """Build <a:ln> XML for stroke, with inherited style support."""
    stroke = _get_attr(elem, 'stroke', ctx)
    if not stroke or stroke.strip().lower() in ('none', 'transparent'):
        return '<a:ln><a:noFill/></a:ln>'

    source_width = parse_svg_length(_get_attr(elem, 'stroke-width', ctx), 1.0)
    if source_width <= 0:
        return '<a:ln><a:noFill/></a:ln>'
    width_emu = px_to_emu(source_width * _effective_stroke_scale(elem, ctx))
    validate_ooxml_line_width(width_emu)

    # Dash pattern
    dash_xml = ''
    dasharray = _get_attr(elem, 'stroke-dasharray', ctx)
    if dasharray:
        parsed_dasharray = parse_project_stroke_dasharray(dasharray)
        if parsed_dasharray is None:
            dash_xml = '<a:prstDash val="solid"/>'
        else:
            preset, values = parsed_dasharray
            if preset:
                dash_xml = f'<a:prstDash val="{preset}"/>'
            else:
                # SVG repeats an odd list before alternating dashes and gaps.
                if len(values) % 2:
                    values = values * 2
                sw = max(source_width, 0.001)
                units = [max(1, round(value / sw * 100000)) for value in values]
                stops = ''.join(
                    f'<a:ds d="{dash}" sp="{gap}"/>'
                    for dash, gap in zip(units[::2], units[1::2])
                )
                dash_xml = f'<a:custDash>{stops}</a:custDash>'

    # Line cap
    cap_map = {'round': 'rnd', 'square': 'sq', 'butt': 'flat'}
    cap_attr = ''
    linecap = _get_attr(elem, 'stroke-linecap', ctx)
    if linecap:
        linecap = parse_project_stroke_enum('stroke-linecap', linecap)
        cap_attr = f' cap="{cap_map[linecap]}"'

    # Line join
    join_xml = ''
    linejoin = _get_attr(elem, 'stroke-linejoin', ctx)
    if linejoin:
        linejoin = parse_project_stroke_enum('stroke-linejoin', linejoin)
    miterlimit_raw = _get_attr(elem, 'stroke-miterlimit', ctx)
    miter_lim = 800000
    if miterlimit_raw is not None:
        miter_lim = quantize_ooxml_miterlimit(parse_project_stroke_miterlimit(miterlimit_raw))
    if linejoin == 'round':
        join_xml = '<a:round/>'
    elif linejoin == 'bevel':
        join_xml = '<a:bevel/>'
    elif linejoin == 'miter' or (linejoin is None and miterlimit_raw is not None):
        join_xml = f'<a:miter lim="{miter_lim}"/>'

    # Line-end markers (SVG marker-start / marker-end → <a:headEnd>/<a:tailEnd>)
    # DrawingML schema order is: fill → prstDash → join → headEnd → tailEnd,
    # so these must be appended after join_xml.
    head = _resolve_line_end(elem, ctx, 'marker-start', width_emu)
    tail = _resolve_line_end(elem, ctx, 'marker-end', width_emu)
    if line_lengths is not None and (head or tail):
        _fit_triangle_ends(head, tail, line_lengths, width_emu)
    line_ends = _emit_line_end('headEnd', head) + _emit_line_end('tailEnd', tail)

    ref_id = resolve_url_id(stroke)
    if ref_id and ref_id in ctx.defs:
        paint = _reference_fill_xml(ctx.defs[ref_id], ctx, opacity, "stroke", gradient_size)
        return f'<a:ln w="{width_emu}"{cap_attr}>{paint}{dash_xml}{join_xml}{line_ends}</a:ln>'

    # Solid color stroke
    color, color_alpha = parse_svg_color(stroke)
    if not color:
        return '<a:ln><a:noFill/></a:ln>'

    opacity = combine_opacity(opacity, color_alpha)
    alpha_xml = ''
    if opacity is not None and opacity < 1.0:
        alpha_xml = f'<a:alpha val="{quantize_ooxml_alpha(opacity)}"/>'

    color_xml = color_node_xml(color, ctx.theme_color_spec, "stroke", alpha_xml)
    return f'''<a:ln w="{width_emu}"{cap_attr}>
<a:solidFill>{color_xml}</a:solidFill>{dash_xml}{join_xml}{line_ends}
</a:ln>'''


def _infer_shadow_alignment(dx: float, dy: float, threshold: float = 0.5) -> str:
    """Infer outer shadow alignment from the SVG offset vector.

    DrawingML applies alignment before blur/offset transforms, so we anchor the
    shadow opposite to the dominant offset direction:
    - diagonal offsets map to the opposite corner
    - pure vertical offsets stay centered, matching common PPT shadow presets
    - pure horizontal offsets anchor to the opposite side
    """
    if abs(dx) < threshold and abs(dy) < threshold:
        return 'ctr'
    if abs(dx) < threshold:
        return 'ctr'
    if abs(dy) < threshold:
        return 'l' if dx > 0 else 'r'
    if dx > 0 and dy > 0:
        return 'tl'
    if dx < 0 and dy > 0:
        return 'tr'
    if dx > 0 and dy < 0:
        return 'bl'
    return 'br'


def _shadow_dir_angle(dx: float, dy: float) -> int:
    """Convert an SVG offset vector to DrawingML clockwise angle units.

    OOXML angles are expressed in 60,000ths of a degree, with positive angles
    rotating clockwise toward the positive Y axis. SVG uses the same screen
    coordinate orientation (positive Y points downward), so the raw screen-space
    vector angle can be mapped directly with atan2(dy, dx).
    """
    if abs(dx) < 0.001 and abs(dy) < 0.001:
        return 0
    angle_deg = math.degrees(math.atan2(dy, dx)) % 360
    return round(angle_deg * ANGLE_UNIT) % (360 * ANGLE_UNIT)


def build_shadow_xml(
    filter_elem: ET.Element,
    opacity: float | None = None,
    *,
    matrix: AffineMatrix = IDENTITY_MATRIX,
) -> str:
    """Build <a:effectLst> with <a:outerShdw> from SVG filter element.

    SVG-to-DrawingML shadow mapping notes:
    - SVG feGaussianBlur stdDeviation (σ) maps to DrawingML blurRad using a
      2.0× scale. Rationale: σ is a standard deviation whose visual radius
      is ~3σ, while DrawingML blurRad is an outer-spread pixel distance.
      A 1.0× scale makes PowerPoint render sharp, concentrated shadows
      ("heavy" visual). 2.0× matches the CSS drop-shadow↔box-shadow
      convention and produces softer diffusion closer to the SVG preview.
    - The algn attribute is inferred from the offset direction so that
      the shadow aligns naturally with the shape edge.
    """
    if filter_elem is None:
        return ''

    p = parse_project_filter_params(filter_elem, matrix)
    dx = p['dx']
    dy = p['dy']
    # For shadow, default dy to 4 if no offset was found
    if not p['has_offset']:
        dy = 4.0
        p = {**p, 'dy': dy}

    coordinates = project_filter_drawingml_coordinates(p, 'shadow')
    blur_rad = coordinates['blurRad']
    dist = coordinates['dist']
    dir_angle = _shadow_dir_angle(dx, dy)
    # Only authored SVG shadows need visual compensation. Imported shadows
    # expose their native alpha directly through the editable flood-opacity.
    compensation = 1.0 if filter_elem.get(SHADOW_ALPHA_ATTR) == 'native' else 0.75
    opacity_multiplier = 1.0 if opacity is None else opacity
    alpha_val = quantize_ooxml_alpha(p['opacity'] * opacity_multiplier * compensation)
    algn = _infer_shadow_alignment(dx, dy)

    return f'''<a:effectLst>
<a:outerShdw blurRad="{blur_rad}" dist="{dist}" dir="{dir_angle}" algn="{algn}" rotWithShape="0">
<a:srgbClr val="{p['color']}"><a:alpha val="{alpha_val}"/></a:srgbClr>
</a:outerShdw>
</a:effectLst>'''


def build_glow_xml(
    filter_elem: ET.Element,
    opacity: float | None = None,
    *,
    matrix: AffineMatrix = IDENTITY_MATRIX,
) -> str:
    """Build <a:effectLst> with <a:glow> from SVG filter element.

    Used for filters that have feGaussianBlur without meaningful feOffset,
    typically title glow or highlight effects.
    """
    if filter_elem is None:
        return ''

    p = parse_project_filter_params(filter_elem, matrix)
    rad = project_filter_drawingml_coordinates(p, 'glow')['rad']
    opacity_multiplier = 1.0 if opacity is None else opacity
    alpha_val = quantize_ooxml_alpha(p['opacity'] * opacity_multiplier)

    return f'''<a:effectLst>
<a:glow rad="{rad}">
<a:srgbClr val="{p['color']}"><a:alpha val="{alpha_val}"/></a:srgbClr>
</a:glow>
</a:effectLst>'''


def classify_filter_effect(filter_elem: ET.Element) -> str | None:
    """Classify an SVG filter into a supported DrawingML effect kind."""
    if filter_elem is None:
        return None

    p = parse_project_filter_params(filter_elem)
    return 'shadow' if p['has_offset'] else 'glow'


def build_effect_xml(
    filter_elem: ET.Element,
    opacity: float | None = None,
    *,
    matrix: AffineMatrix = IDENTITY_MATRIX,
) -> str:
    """Build effect XML by classifying the SVG filter as shadow or glow.

    Classification rules:
    - feOffset with non-zero dx/dy → outer shadow
    - No feOffset or zero offset → glow effect
    """
    if filter_elem is None:
        return ''

    effect_kind = classify_filter_effect(filter_elem)
    if effect_kind == 'shadow':
        return build_shadow_xml(filter_elem, opacity, matrix=matrix)
    if effect_kind == 'glow':
        return build_glow_xml(filter_elem, opacity, matrix=matrix)
    return ''


def get_element_opacity(
    elem: ET.Element,
    ctx: ConvertContext | None = None,
) -> float | None:
    """Get local opacity multiplied by any approximated ancestor group alpha."""
    base = ctx.opacity_multiplier if ctx is not None else 1.0
    if ctx is not None:
        op = _get_attr(elem, 'opacity', ctx)
    else:
        op = parse_inline_style(elem.get('style')).get('opacity') or elem.get('opacity')
    if op is None:
        return base if base < 1.0 else None
    val = base * parse_opacity(op)
    return val if val < 1.0 else None


def get_fill_opacity(
    elem: ET.Element,
    ctx: ConvertContext | None = None,
) -> float | None:
    """Get effective fill opacity combining 'opacity' and 'fill-opacity'.

    Returns:
        Combined opacity value, or None if fully opaque.
    """
    base = ctx.opacity_multiplier if ctx is not None else 1.0

    op = _get_attr(elem, 'opacity', ctx) if ctx else elem.get('opacity')
    if op is not None:
        base *= parse_opacity(op)

    fill_op = _get_attr(elem, 'fill-opacity', ctx) if ctx else elem.get('fill-opacity')
    if fill_op is not None:
        base *= parse_opacity(fill_op)

    return base if base < 1.0 else None


def get_stroke_opacity(
    elem: ET.Element,
    ctx: ConvertContext | None = None,
) -> float | None:
    """Get effective stroke opacity combining 'opacity' and 'stroke-opacity'.

    Returns:
        Combined opacity value, or None if fully opaque.
    """
    base = ctx.opacity_multiplier if ctx is not None else 1.0

    op = _get_attr(elem, 'opacity', ctx) if ctx else elem.get('opacity')
    if op is not None:
        base *= parse_opacity(op)

    stroke_op = _get_attr(elem, 'stroke-opacity', ctx) if ctx else elem.get('stroke-opacity')
    if stroke_op is not None:
        base *= parse_opacity(stroke_op)

    return base if base < 1.0 else None
