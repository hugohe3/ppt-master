#!/usr/bin/env python3
"""Deterministic backdrop color sampling for SVG text/icon contrast checks.

Evaluates linear/radial gradient rectangles and static ``data-pptx-role="background"``
local raster images in SVG paint order so contrast checks stay active over quiet
material backdrops and gradient grounds instead of silently dropping to zero.

Usage:
    Called internally by ``SVGQualityChecker._check_solid_background_contrast``.

Examples:
    sampler = parse_gradient_sampler(fill_raw, fill_opacity, box, defs, resolve_rgb)
    rgb, is_backdrop = sampler(px, py, resolve_below)

Dependencies:
    Standard library, Pillow, and local PPT Master image loader helpers.
"""

from __future__ import annotations

import math
import re
from io import BytesIO
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

RGB = Tuple[int, int, int]
BelowResolver = Callable[[], Tuple[Optional[RGB], bool]]
BackdropSampler = Callable[[float, float, BelowResolver], Tuple[Optional[RGB], bool]]
ColorResolver = Callable[[Optional[str], Optional[str], float], Tuple[Optional[RGB], float]]

_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_URL_ID_RE = re.compile(r"^url\(\s*['\"]?#([^)'\"\s]+)['\"]?\s*\)$", re.IGNORECASE)
_BUSY_PATCH_LUMA_SPREAD = 0.25


def blend_rgb(fg: RGB, bg: RGB, alpha: float) -> RGB:
    """Alpha-composite ``fg`` over ``bg``."""
    return (
        int(round(alpha * fg[0] + (1.0 - alpha) * bg[0])),
        int(round(alpha * fg[1] + (1.0 - alpha) * bg[1])),
        int(round(alpha * fg[2] + (1.0 - alpha) * bg[2])),
    )


def relative_luminance(rgb: RGB) -> float:
    """Compute WCAG 2.x relative luminance in [0.0, 1.0]."""
    def _lin(ch: int) -> float:
        c = ch / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _local_name(elem: ET.Element) -> str:
    tag = elem.tag
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _inline_style(elem: ET.Element) -> Dict[str, str]:
    raw = elem.get("style") or ""
    if not raw.strip():
        return {}
    out: Dict[str, str] = {}
    for item in raw.split(";"):
        if ":" not in item:
            continue
        key, val = item.split(":", 1)
        k = key.strip().lower()
        v = val.strip()
        if k and v:
            out[k] = v
    return out


def _parse_offset(raw: Optional[str]) -> Optional[float]:
    if raw is None or not raw.strip():
        return 0.0
    text = raw.strip()
    try:
        val = float(text[:-1]) / 100.0 if text.endswith("%") else float(text)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    return max(0.0, min(1.0, val))


def _parse_grad_coord(
    raw: Optional[str],
    default: float,
    start: float,
    span: float,
    *,
    is_bbox: bool,
) -> Optional[float]:
    if raw is None or not raw.strip():
        return start + default * span if is_bbox else default
    text = raw.strip()
    try:
        if text.endswith("%"):
            frac = float(text[:-1]) / 100.0
            return start + frac * span
        val = float(text.rstrip("px"))
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    return start + val * span if is_bbox else val


def _apply_spread(t: float, spread: str) -> float:
    if spread == "repeat":
        return t % 1.0
    if spread == "reflect":
        period = t % 2.0
        return 2.0 - period if period > 1.0 else period
    return max(0.0, min(1.0, t))


def _interpolate_stops(stops: List[Tuple[float, RGB, float]], t: float) -> Tuple[RGB, float]:
    if t <= stops[0][0]:
        return stops[0][1], stops[0][2]
    if t >= stops[-1][0]:
        return stops[-1][1], stops[-1][2]
    for idx in range(len(stops) - 1):
        t0, c0, a0 = stops[idx]
        t1, c1, a1 = stops[idx + 1]
        if t <= t1:
            span = t1 - t0
            frac = 0.0 if span <= 1e-9 else (t - t0) / span
            rgb = (
                int(round(c0[0] + frac * (c1[0] - c0[0]))),
                int(round(c0[1] + frac * (c1[1] - c0[1]))),
                int(round(c0[2] + frac * (c1[2] - c0[2]))),
            )
            alpha = a0 + frac * (a1 - a0)
            return rgb, alpha
    return stops[-1][1], stops[-1][2]


def _resolve_gradient_chain(
    grad: ET.Element,
    definitions: Dict[str, ET.Element],
) -> Optional[Tuple[str, Dict[str, str], List[ET.Element]]]:
    """Merge attributes and stops across SVG gradient ``href`` inheritance."""
    kind = _local_name(grad)
    if kind not in {"linearGradient", "radialGradient"}:
        return None
    chain: List[ET.Element] = []
    seen: set[int] = set()
    cur: Optional[ET.Element] = grad
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        chain.append(cur)
        href = (cur.get("href") or cur.get(_XLINK_HREF) or "").strip()
        if not href.startswith("#"):
            break
        cur = definitions.get(href[1:])
        if cur is not None and _local_name(cur) not in {"linearGradient", "radialGradient"}:
            return None

    attrs: Dict[str, str] = {}
    stops: List[ET.Element] = []
    for node in reversed(chain):
        for k, v in node.attrib.items():
            if k not in {"id", "href", _XLINK_HREF}:
                attrs[k] = v
        node_stops = [c for c in node if _local_name(c) == "stop"]
        if node_stops:
            stops = node_stops
    if not stops or attrs.get("gradientTransform"):
        return None
    return kind, attrs, stops


def parse_gradient_sampler(
    fill_raw: str,
    rect_opacity: float,
    box: Tuple[float, float, float, float],
    definitions: Dict[str, ET.Element],
    resolve_color: ColorResolver,
) -> Optional[BackdropSampler]:
    """Build a deterministic point sampler for a simple SVG gradient rect."""
    match = _URL_ID_RE.match((fill_raw or "").strip())
    if not match:
        return None
    grad = definitions.get(match.group(1))
    if grad is None:
        return None
    resolved = _resolve_gradient_chain(grad, definitions)
    if resolved is None:
        return None
    kind, attrs, stop_elems = resolved

    parsed_stops: List[Tuple[float, RGB, float]] = []
    last_offset = 0.0
    for stop in stop_elems:
        style = _inline_style(stop)
        offset = _parse_offset(stop.get("offset"))
        if offset is None:
            return None
        offset = max(last_offset, offset)
        last_offset = offset
        color_raw = style.get("stop-color") or stop.get("stop-color") or "#000000"
        op_raw = style.get("stop-opacity") or stop.get("stop-opacity")
        rgb, alpha = resolve_color(color_raw, op_raw, rect_opacity)
        if rgb is None:
            return None
        parsed_stops.append((offset, rgb, alpha))
    if not parsed_stops:
        return None

    x1_b, y1_b, x2_b, y2_b = box
    bw, bh = x2_b - x1_b, y2_b - y1_b
    if bw <= 0 or bh <= 0:
        return None
    units = (attrs.get("gradientUnits") or "objectBoundingBox").strip()
    is_bbox = units != "userSpaceOnUse"
    spread = (attrs.get("spreadMethod") or "pad").strip().lower()

    if kind == "linearGradient":
        gx1 = _parse_grad_coord(attrs.get("x1"), 0.0, x1_b, bw, is_bbox=is_bbox)
        gy1 = _parse_grad_coord(attrs.get("y1"), 0.0, y1_b, bh, is_bbox=is_bbox)
        gx2 = _parse_grad_coord(attrs.get("x2"), 1.0, x1_b, bw, is_bbox=is_bbox)
        gy2 = _parse_grad_coord(attrs.get("y2"), 0.0, y1_b, bh, is_bbox=is_bbox)
        if None in (gx1, gy1, gx2, gy2):
            return None
        vx, vy = gx2 - gx1, gy2 - gy1
        denom = vx * vx + vy * vy

        def _sample_linear(px: float, py: float, resolve_below: BelowResolver) -> Tuple[Optional[RGB], bool]:
            t = 0.0 if denom <= 1e-9 else ((px - gx1) * vx + (py - gy1) * vy) / denom
            rgb, alpha = _interpolate_stops(parsed_stops, _apply_spread(t, spread))
            if alpha >= 0.99:
                return rgb, True
            if alpha <= 0.01:
                return resolve_below()
            below, _ = resolve_below()
            return (blend_rgb(rgb, below, alpha), True) if below is not None else (None, False)

        return _sample_linear

    cx = _parse_grad_coord(attrs.get("cx"), 0.5, x1_b, bw, is_bbox=is_bbox)
    cy = _parse_grad_coord(attrs.get("cy"), 0.5, y1_b, bh, is_bbox=is_bbox)
    rx = _parse_grad_coord(attrs.get("r"), 0.5, 0.0, bw if is_bbox else 1.0, is_bbox=is_bbox)
    ry = _parse_grad_coord(attrs.get("r"), 0.5, 0.0, bh if is_bbox else 1.0, is_bbox=is_bbox)
    if None in (cx, cy, rx, ry) or rx <= 0 or ry <= 0:
        return None
    if attrs.get("fx") is not None or attrs.get("fy") is not None:
        fx = _parse_grad_coord(attrs.get("fx"), 0.5, x1_b, bw, is_bbox=is_bbox)
        fy = _parse_grad_coord(attrs.get("fy"), 0.5, y1_b, bh, is_bbox=is_bbox)
        if fx is None or fy is None or abs(fx - cx) > 1.0 or abs(fy - cy) > 1.0:
            return None

    def _sample_radial(px: float, py: float, resolve_below: BelowResolver) -> Tuple[Optional[RGB], bool]:
        dx = (px - cx) / rx
        dy = (py - cy) / ry
        t = math.hypot(dx, dy)
        rgb, alpha = _interpolate_stops(parsed_stops, _apply_spread(t, spread))
        if alpha >= 0.99:
            return rgb, True
        if alpha <= 0.01:
            return resolve_below()
        below, _ = resolve_below()
        return (blend_rgb(rgb, below, alpha), True) if below is not None else (None, False)

    return _sample_radial


def build_raster_backdrop_sampler(
    elem: ET.Element,
    box: Tuple[float, float, float, float],
    eff_opacity: float,
    svg_dir: Optional[Path],
    cache: Dict[Tuple[str, float, float, str], Optional[Tuple[object, Tuple[float, float, float, float], Tuple[float, float, float, float]]]],
) -> Optional[BackdropSampler]:
    """Build a calm-patch pixel sampler for a static ``background`` raster image."""
    if svg_dir is None:
        return None
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    if w <= 0 or h <= 0:
        return None
    href = (elem.get("href") or elem.get(_XLINK_HREF) or "").strip()
    if not href:
        return None
    par = (elem.get("preserveAspectRatio") or "").strip()
    cache_key = (href, round(w, 2), round(h, 2), par)

    if cache_key not in cache:
        cache[cache_key] = _load_cached_raster(elem, w, h, svg_dir)
    entry = cache[cache_key]
    if entry is None:
        return None

    rgba, (dx, dy, fw, fh), (left, top, right, bottom) = entry
    iw, ih = rgba.size  # type: ignore[attr-defined]
    if fw <= 0 or fh <= 0 or iw <= 0 or ih <= 0:
        return None
    span_u = 1.0 - left - right
    span_v = 1.0 - top - bottom

    def _sample_image(px: float, py: float, resolve_below: BelowResolver) -> Tuple[Optional[RGB], bool]:
        below_loaded = False
        below_rgb: Optional[RGB] = None
        samples: List[RGB] = []

        for ox in (-3.0, 0.0, 3.0):
            for oy in (-3.0, 0.0, 3.0):
                sx_pt = min(x2 - 1e-4, max(x1, px + ox))
                sy_pt = min(y2 - 1e-4, max(y1, py + oy))
                u = (sx_pt - x1 - dx) / fw
                v = (sy_pt - y1 - dy) / fh
                if not (0.0 <= u < 1.0 and 0.0 <= v < 1.0):
                    continue
                su = left + u * span_u
                sv = top + v * span_v
                if not (0.0 <= su < 1.0 and 0.0 <= sv < 1.0):
                    continue
                ix = min(iw - 1, max(0, int(iw * su)))
                iy = min(ih - 1, max(0, int(ih * sv)))
                pr, pg, pb, pa = rgba.getpixel((ix, iy))  # type: ignore[attr-defined]
                alpha = (pa / 255.0) * eff_opacity
                if alpha >= 0.99:
                    samples.append((pr, pg, pb))
                else:
                    if not below_loaded:
                        below_rgb, _ = resolve_below()
                        below_loaded = True
                    if below_rgb is None:
                        return None, False
                    samples.append(blend_rgb((pr, pg, pb), below_rgb, alpha))

        if not samples:
            return resolve_below()
        lums = [relative_luminance(c) for c in samples]
        if max(lums) - min(lums) > _BUSY_PATCH_LUMA_SPREAD:
            return None, False
        n = len(samples)
        avg = (
            int(round(sum(c[0] for c in samples) / n)),
            int(round(sum(c[1] for c in samples) / n)),
            int(round(sum(c[2] for c in samples) / n)),
        )
        return avg, True

    return _sample_image


def _load_cached_raster(
    elem: ET.Element,
    w: float,
    h: float,
    svg_dir: Path,
) -> Optional[Tuple[object, Tuple[float, float, float, float], Tuple[float, float, float, float]]]:
    try:
        from PIL import Image
        from svg_to_pptx.drawingml.elements import (
            _resolve_image_meet_fit,
            _resolve_image_src_rect_values,
            load_project_image_source,
        )
    except ImportError:
        return None
    try:
        source = load_project_image_source(elem, svg_dir)
        if not source.is_raster:
            return None
        data = source.img_data
        fit = _resolve_image_meet_fit(elem, data, w, h) or (0.0, 0.0, w, h)
        margins = _resolve_image_src_rect_values(elem, data, w, h) or (0, 0, 0, 0)
        crop = tuple(v / 100000.0 for v in margins)
        with Image.open(BytesIO(data)) as bitmap:
            if getattr(bitmap, "is_animated", False) or bitmap.getexif().get(274, 1) != 1:
                return None
            rgba = bitmap.convert("RGBA")
        return rgba, (float(fit[0]), float(fit[1]), float(fit[2]), float(fit[3])), (
            crop[0], crop[1], crop[2], crop[3],
        )
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
