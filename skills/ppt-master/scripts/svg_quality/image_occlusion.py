#!/usr/bin/env python3
"""PPT Master - Foreground raster image checks

Usage:
    Call check_picture with visible lines preceding the image in paint order.

Examples:
    from svg_quality.image_occlusion import check_picture

Dependencies:
    Pillow, the native image resolver and local SVG diagnostics.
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
    result: dict, image: ET.Element, earlier: list[TextSpan], bounds: Bounds,
    matrix: tuple, frame: Bounds, opacity: float,
) -> None:
    """Record likely occlusions, skipping images with unresolved source or fitting."""
    x0, y0, x1, y1 = bounds
    spans = [s for s in earlier if s.left < x1 and s.right > x0 and s.top < y1 and s.bottom > y0]
    a, b, c, d, e, f = matrix
    det = a * d - b * c
    if not spans or not math.isfinite(det) or abs(det) < 1e-10:
        return
    from PIL import Image
    from svg_to_pptx.drawingml.elements import (
        _resolve_image_meet_fit,
        _resolve_image_src_rect_values,
        load_project_image_source,
    )

    x, y, w, h = frame
    try:
        source = load_project_image_source(image, Path(result['path']).parent)
        if not source.is_raster:
            return
        data = source.img_data
        dx, dy, fw, fh = _resolve_image_meet_fit(image, data, w, h) or (0, 0, w, h)
        crop = _resolve_image_src_rect_values(image, data, w, h) or (0, 0, 0, 0)
        left, top, right, bottom = (v / 100000 for v in crop)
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
        if alpha is None:
            return True
        i = min(iw - 1, int(iw * (left + u * (1 - left - right))))
        j = min(ih - 1, int(ih * (top + v * (1 - top - bottom))))
        return alpha.getpixel((i, j)) * opacity >= 0.9 * 255

    name = image.get('id') or image.get('data-pptx-alt') or 'image'
    reported = set()
    for span in spans:
        key = (span.group_id, span.element_id, span.text)
        if key in reported:
            continue
        width = _covered_width(span, opaque)
        if not width:
            continue
        reported.add(key)
        hint = 'Move the label clear of the picture or paint the text above it.'
        diagnostics.record(
            result, 'warning',
            f'Foreground image {name[:36]!r} may cover {span.text[:28]!r} ({width:.1f}px). {hint}',
            rule='image_over_text', repair_kind='layout_decision', fix_hint=hint,
            group_id=span.group_id, element_id=image.get('id') or span.element_id,
            metrics={'opaque_width_px': round(width, 1), 'text': span.text[:28], 'image': name[:36]},
        )
