#!/usr/bin/env python3
"""PPT Master - Foreground raster image checks

Usage:
    Call check_picture with visible lines preceding the image in paint order.

Examples:
    from svg_quality.image_occlusion import check_picture

Dependencies:
    Pillow, the native image resolver, skia-pathops for contours and local SVG diagnostics.
"""

from __future__ import annotations

import math
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

from . import diagnostics
from .line_geometry import TextSpan
from .text_containers import Bounds


def _covered_width(span: TextSpan, opaque) -> float:
    """Estimate the longest opaque run crossing the middle of a text line."""
    width, height = span.right - span.left, span.bottom - span.top
    if width <= 0 or height <= 0:
        return 0.0
    columns = min(360, max(6, math.ceil(width * 5 / height)))
    step = width / columns
    run = longest = 0
    for col in range(columns):
        x = span.left + (col + 0.5) * step
        hits = sum(opaque(x, span.top + height * p) for p in (0.25, 0.5, 0.75))
        run = run + 1 if hits >= 2 else 0
        longest = max(longest, run)
    covered = longest * step
    return covered if covered >= min(0.55 * height, 0.65 * width) else 0.0


def check_picture(
    result: dict, owner: ET.Element, earlier: list[TextSpan], bounds: Bounds,
    matrix: tuple, frame: Bounds, opacity: float, *, crop=None, clip: ET.Element | None = None,
    depth_foreground: bool = False,
) -> None:
    """Record likely occlusions, skipping images with unresolved source or fitting."""
    x0, y0, x1, y1 = bounds
    spans = [s for s in earlier if s.left < x1 and s.right > x0 and s.top < y1 and s.bottom > y0]
    a, b, c, d, e, f = matrix
    det = a * d - b * c
    if not spans or not math.isfinite(det) or abs(det) < 1e-10:
        return
    outline = None
    if clip is not None:
        # An inner clip is authored in the unit image's source coordinates.
        if len(clip) != 1:
            return
        try:
            import pathops
            from svg_to_pptx.drawingml.paths import path_commands_to_pathops
            from svg_to_pptx.shape_boolean import _shape_commands

            outline = path_commands_to_pathops(_shape_commands(clip[0]), pathops)
        except (ImportError, TypeError, ValueError, ArithmeticError):
            return
    from PIL import Image
    from svg_to_pptx.drawingml.elements import (
        _resolve_image_meet_fit,
        _resolve_image_src_rect_values,
        load_project_image_source,
    )

    x, y, w, h = frame
    image = crop.image if crop is not None else owner
    try:
        source = load_project_image_source(image, Path(result['path']).parent)
        if not source.is_raster:
            return
        data = source.img_data
        if crop is None:
            dx, dy, fw, fh = _resolve_image_meet_fit(image, data, w, h) or (0, 0, w, h)
            margins = _resolve_image_src_rect_values(image, data, w, h) or (0, 0, 0, 0)
        else:
            dx, dy, fw, fh = 0, 0, w, h
            margins = crop.src_l, crop.src_t, crop.src_r, crop.src_b
        left, top, right, bottom = (v / 100000 for v in margins)
        with Image.open(BytesIO(data)) as bitmap:
            if getattr(bitmap, 'is_animated', False) or bitmap.getexif().get(274, 1) != 1:
                return
            iw, ih = bitmap.size
            alpha = None
            if 'A' in bitmap.getbands():
                alpha = bitmap.getchannel('A')
            elif 'transparency' in bitmap.info:
                alpha = bitmap.convert('RGBA').getchannel('A')
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return  # Image validation owns malformed references and decoding errors.

    def opaque(px: float, py: float) -> bool:
        # Invert the SVG transform, then map the fitted frame back to source pixels.
        u = ((d * (px - e) - c * (py - f)) / det - x - dx) / fw
        v = ((a * (py - f) - b * (px - e)) / det - y - dy) / fh
        if not (0 <= u < 1 and 0 <= v < 1):
            return False
        # Negative crop margins leave part of the viewport outside the source.
        sx, sy = left + u * (1 - left - right), top + v * (1 - top - bottom)
        if not (0 <= sx < 1 and 0 <= sy < 1):
            return False
        if outline is not None and not outline.contains((sx, sy)):
            return False
        if alpha is None:
            return True
        return alpha.getpixel((int(iw * sx), int(ih * sy))) * opacity >= 0.9 * 255

    has_transparent_bg = alpha is not None and alpha.getextrema()[0] < 25
    picture_id = owner.get('id') or image.get('id')
    name = picture_id or owner.get('data-pptx-alt') or image.get('data-pptx-alt') or 'image'
    reported = set()
    for span in spans:
        key = (span.group_id, span.element_id, span.text)
        if key in reported:
            continue
        width = _covered_width(span, opaque)
        if not width:
            continue
        # Allow explicit transparent cutout pop-out layering across oversized display type
        # while still protecting body/caption copy and preventing buried headlines.
        span_height = span.bottom - span.top
        span_width = span.right - span.left
        if (
            depth_foreground
            and has_transparent_bg
            and span_height >= 44.0
            and span_width > 0
            and width < 0.55 * span_width
        ):
            continue
        reported.add(key)
        hint = 'Move the label clear of the picture or paint the text above it.'
        diagnostics.record(
            result, 'warning',
            f'Foreground image {name[:36]!r} may cover {span.text[:28]!r} ({width:.1f}px). {hint}',
            rule='image_over_text', repair_kind='layout_decision', fix_hint=hint,
            group_id=span.group_id, element_id=picture_id or span.element_id,
            metrics={'opaque_width_px': round(width, 1), 'text': span.text[:28], 'image': name[:36]},
        )
