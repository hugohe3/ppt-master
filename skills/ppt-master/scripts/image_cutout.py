#!/usr/bin/env python3
"""
PPT Master - Deterministic Real-Photo Subject Cutout

Extract a clean RGBA foreground subject from a studio, plain, or smoothly lit
photograph with a strict fail-closed edge quality gate and fringe color
decontamination. Uses optional ``rembg`` when installed under ``mode="auto"``,
and falls back to a fast perceptual CIE-Lab + 2D background-plane border
segmentation engine (NumPy + SciPy) with zero extra dependencies.

Complex, cluttered, or multi-texture backgrounds are rejected cleanly rather
than producing ragged cutouts so authoring can fall back to intact photography.

Usage:
    Import extract_subject_cutout from image_cutout, or invoke via image_treat.py --cutout.

Dependencies:
    NumPy, Pillow, SciPy (optional rembg for complex cluttered backgrounds).
"""

from __future__ import annotations

import importlib.util
from typing import Any

import numpy as np
from PIL import Image
from scipy import ndimage

CUTOUT_MODES = ("auto", "studio", "soft")
_DEFAULT_TOLERANCE = 22.0
_MAX_WORK_SIDE = 1024
_MIN_FG_RATIO = 0.05
_MAX_FG_RATIO = 0.90
_MIN_BORDER_BG_RATIO = 0.72
_MAX_BORDER_STD_LAB = 11.0
_MAX_RAW_COMPONENTS = 60
_MIN_TOP_COMPONENTS_SHARE = 0.92
_TRIM_PAD_PX = 4


def _srgb_to_lab(rgb_u8: np.ndarray) -> np.ndarray:
    """Convert uint8 sRGB (H, W, 3) to perceptual CIE Lab (D65) float32."""
    srgb = rgb_u8.astype(np.float32) / 255.0
    linear = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    x = linear[..., 0] * 0.4124564 + linear[..., 1] * 0.3575761 + linear[..., 2] * 0.1804375
    y = linear[..., 0] * 0.2126729 + linear[..., 1] * 0.7151522 + linear[..., 2] * 0.0721750
    z = linear[..., 0] * 0.0193339 + linear[..., 1] * 0.1191920 + linear[..., 2] * 0.9503041
    x /= 0.95047
    z /= 1.08883
    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0

    def _f(t: np.ndarray) -> np.ndarray:
        return np.where(t > eps, np.cbrt(np.maximum(t, 0.0)), (kappa * t + 16.0) / 116.0)

    fx, fy, fz = _f(x), _f(y), _f(z)
    return np.stack((116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)), axis=-1)


def _hex_to_rgb(color_hex: str) -> tuple[int, int, int]:
    cleaned = color_hex.strip().lstrip("#")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _border_mask(height: int, width: int, ring: int = 4) -> np.ndarray:
    ring = max(1, min(ring, height // 4, width // 4))
    mask = np.zeros((height, width), dtype=bool)
    mask[:ring, :] = True
    mask[-ring:, :] = True
    mask[:, :ring] = True
    mask[:, -ring:] = True
    return mask


def _fit_bg_plane(
    lab: np.ndarray,
    rgb: np.ndarray,
    border: np.ndarray,
    inliers: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Fit a gentle 2D linear plane to backdrop inliers to handle studio lighting falloff."""
    h, w = lab.shape[:2]
    ys, xs = np.nonzero(inliers)
    if len(ys) < 16:
        med_lab = np.median(lab[border], axis=0).astype(np.float32)
        med_rgb = np.median(rgb[border], axis=0).astype(np.float32)
        return (
            np.broadcast_to(med_lab, lab.shape).copy(),
            np.broadcast_to(med_rgb, rgb.shape).copy(),
        )
    step = max(1, len(ys) // 1600)
    ys_s = ys[::step].astype(np.float32) / max(1, h - 1)
    xs_s = xs[::step].astype(np.float32) / max(1, w - 1)
    design = np.column_stack((np.ones_like(xs_s), xs_s, ys_s))
    lab_samples = lab[ys[::step], xs[::step]]
    rgb_samples = rgb[ys[::step], xs[::step]].astype(np.float32)
    coef_lab, *_ = np.linalg.lstsq(design, lab_samples, rcond=None)
    coef_rgb, *_ = np.linalg.lstsq(design, rgb_samples, rcond=None)
    coef_lab[1:] = np.clip(coef_lab[1:], -14.0, 14.0)
    coef_rgb[1:] = np.clip(coef_rgb[1:], -36.0, 36.0)
    gx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    gy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    bg_lab = coef_lab[0] + coef_lab[1] * gx[..., None] + coef_lab[2] * gy[..., None]
    bg_rgb = np.clip(
        coef_rgb[0] + coef_rgb[1] * gx[..., None] + coef_rgb[2] * gy[..., None],
        0.0,
        255.0,
    )
    return bg_lab.astype(np.float32), bg_rgb.astype(np.float32)


def _validate_quality(
    fg_mask: np.ndarray,
    bg_mask: np.ndarray,
    border: np.ndarray,
    *,
    border_std_lab: float | None,
    explicit_bg: bool,
    engine: str,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Fail closed when segmentation is empty, unseparated, uneven, or fragmented."""
    fg_ratio = float(fg_mask.mean())
    if fg_ratio < _MIN_FG_RATIO:
        raise ValueError(
            f"Cutout quality check failed ({engine}): foreground covers only {fg_ratio * 100:.1f}% "
            "of the image. Lower --cutout-tolerance or keep the original photo intact."
        )
    if fg_ratio > _MAX_FG_RATIO:
        raise ValueError(
            f"Cutout quality check failed ({engine}): foreground still covers {fg_ratio * 100:.1f}% "
            "of the image (background could not be cleanly separated). Keep the original photo intact."
        )
    border_bg_ratio = float(bg_mask[border].mean())
    if not explicit_bg and engine != "rembg":
        if border_bg_ratio < _MIN_BORDER_BG_RATIO:
            raise ValueError(
                f"Cutout quality check failed ({engine}): only {border_bg_ratio * 100:.0f}% of the border "
                "matches a coherent studio backdrop. Keep the original photo intact, supply a plain-ground "
                "source, or install rembg for complex scenes."
            )
        if border_std_lab is not None and border_std_lab > _MAX_BORDER_STD_LAB:
            raise ValueError(
                f"Cutout quality check failed ({engine}): border backdrop color variance is too high "
                f"(Lab std {border_std_lab:.1f} > {_MAX_BORDER_STD_LAB:.0f}, multi-texture scene). "
                "Keep the original photo intact."
            )

    labeled, count = ndimage.label(fg_mask)
    if count == 0:
        raise ValueError(f"Cutout quality check failed ({engine}): no foreground region found.")
    sizes = np.bincount(labeled.ravel())[1:]
    total_fg = int(fg_mask.sum())
    if engine != "rembg" and count > _MAX_RAW_COMPONENTS:
        raise ValueError(
            f"Cutout quality check failed ({engine}): mask shattered into {count} disconnected pieces "
            "(subject blends into background or scene is cluttered). Keep the original photo intact."
        )
    top3_share = float(np.sort(sizes)[-3:].sum() / max(1, total_fg)) if count > 3 else 1.0
    if top3_share < _MIN_TOP_COMPONENTS_SHARE:
        raise ValueError(
            f"Cutout quality check failed ({engine}): mask is too fragmented "
            f"(top 3 regions hold only {top3_share * 100:.0f}% of foreground). "
            "Keep the original photo intact instead of using a noisy cutout."
        )

    # Drop tiny residual dust speckles (< 0.1% of foreground and < 24 px) for crisp edges.
    min_island = min(24, max(4, int(total_fg * 0.001)))
    keep_labels = np.nonzero(sizes >= min_island)[0] + 1
    cleaned_fg = np.isin(labeled, keep_labels)
    cleaned_count = int(len(keep_labels))
    report = {
        "engine": engine,
        "fg_pct": round(float(cleaned_fg.mean()) * 100.0, 1),
        "border_bg_pct": round(border_bg_ratio * 100.0, 1),
        "border_std_lab": round(border_std_lab, 1) if border_std_lab is not None else None,
        "components": cleaned_count,
        "top3_share_pct": round(top3_share * 100.0, 1),
    }
    return cleaned_fg, report


def _trim_alpha(rgba: Image.Image, pad: int = _TRIM_PAD_PX) -> Image.Image:
    alpha = np.asarray(rgba.getchannel("A"))
    ys, xs = np.nonzero(alpha > 10)
    if len(ys) == 0:
        return rgba
    h, w = alpha.shape
    x0 = max(0, int(xs.min()) - pad)
    y0 = max(0, int(ys.min()) - pad)
    x1 = min(w, int(xs.max()) + 1 + pad)
    y1 = min(h, int(ys.max()) + 1 + pad)
    return rgba.crop((x0, y0, x1, y1))


def _rembg_cutout(image: Image.Image, *, trim: bool) -> tuple[Image.Image, dict[str, Any]]:
    import rembg  # type: ignore[import-not-found]

    rgba = rembg.remove(image.convert("RGBA")).convert("RGBA")
    arr = np.asarray(rgba)
    fg_mask = arr[..., 3] > 32
    bg_mask = ~fg_mask
    border = _border_mask(arr.shape[0], arr.shape[1])
    _, report = _validate_quality(
        fg_mask, bg_mask, border, border_std_lab=None, explicit_bg=True, engine="rembg",
    )
    if trim:
        rgba = _trim_alpha(rgba)
    return rgba, report


def extract_subject_cutout(
    image: Image.Image,
    *,
    mode: str = "auto",
    bg_color: str | None = None,
    tolerance: float = _DEFAULT_TOLERANCE,
    remove_holes: bool = False,
    trim: bool = False,
) -> tuple[Image.Image, dict[str, Any]]:
    """Extract a transparent RGBA foreground cutout with fail-closed quality validation."""
    if mode not in CUTOUT_MODES:
        raise ValueError(f"Unsupported cutout mode {mode!r}; choose from {', '.join(CUTOUT_MODES)}")
    if tolerance <= 0:
        raise ValueError("--cutout-tolerance must be positive")

    if mode == "auto" and bg_color is None and importlib.util.find_spec("rembg") is not None:
        return _rembg_cutout(image, trim=trim)

    rgb_full = image.convert("RGB")
    orig_w, orig_h = rgb_full.size
    if min(orig_h, orig_w) < 16:
        raise ValueError(f"Image is too small ({orig_w}x{orig_h}) for subject cutout")

    # Compute segmentation at bounded working resolution so 24MP photos finish in < 0.25s.
    max_side = max(orig_w, orig_h)
    if max_side > _MAX_WORK_SIDE:
        scale = _MAX_WORK_SIDE / max_side
        work_size = (max(16, round(orig_w * scale)), max(16, round(orig_h * scale)))
        rgb_work_img = rgb_full.resize(work_size, Image.Resampling.BILINEAR)
    else:
        rgb_work_img = rgb_full

    rgb = np.asarray(rgb_work_img)
    h, w = rgb.shape[:2]
    lab = _srgb_to_lab(rgb)
    border = _border_mask(h, w)

    border_std_lab: float | None = None
    if bg_color is not None:
        seed_rgb = np.array(_hex_to_rgb(bg_color), dtype=np.uint8).reshape(1, 1, 3)
        seed_lab = _srgb_to_lab(seed_rgb)[0, 0]
        bg_lab = np.broadcast_to(seed_lab, lab.shape).copy()
        bg_rgb = np.broadcast_to(seed_rgb[0, 0].astype(np.float32), rgb.shape).copy()
    else:
        b_lab = lab[border]
        quant = np.round(b_lab / 8.0).astype(np.int32)
        uniq, counts = np.unique(quant, axis=0, return_counts=True)
        dom_q = uniq[int(np.argmax(counts))]
        dom_seed = np.median(b_lab[np.all(quant == dom_q, axis=1)], axis=0)
        border_dist = np.linalg.norm(lab - dom_seed, axis=2)
        inliers = border & (border_dist <= max(tolerance * 1.15, 18.0))
        bg_lab, bg_rgb = _fit_bg_plane(lab, rgb, border, inliers)
        # Residual Lab spread across background border pixels measures studio uniformity.
        if inliers.any():
            residual = np.linalg.norm(lab[inliers] - bg_lab[inliers], axis=1)
            border_std_lab = float(np.sqrt(np.mean(residual ** 2)))

    dist = np.linalg.norm(lab - bg_lab, axis=2)
    l_chan = lab[..., 0]
    grad = np.hypot(ndimage.sobel(l_chan, axis=1), ndimage.sobel(l_chan, axis=0))
    grad_barrier = 26.0 if mode == "soft" else 20.0

    core_bg = dist <= tolerance * 0.55
    cand_bg = core_bg | ((dist <= tolerance) & (grad <= grad_barrier))

    labeled_bg, num_bg = ndimage.label(cand_bg)
    if num_bg == 0:
        raise ValueError(
            "Cutout quality check failed: no border-connected backdrop detected. "
            "Keep the original photo intact or supply --cutout-bg."
        )
    edge_labels = np.unique(labeled_bg[border])
    edge_labels = edge_labels[edge_labels > 0]
    bg_mask = np.isin(labeled_bg, edge_labels)

    if remove_holes:
        tight_bg = (dist <= tolerance * 0.78) & (grad <= grad_barrier * 0.85) & (~bg_mask)
        hole_lbl, hole_cnt = ndimage.label(tight_bg)
        if hole_cnt > 0:
            hole_sizes = np.bincount(hole_lbl.ravel())
            keep_holes = np.nonzero(hole_sizes >= 16)[0]
            keep_holes = keep_holes[keep_holes > 0]
            if len(keep_holes):
                bg_mask |= np.isin(hole_lbl, keep_holes)

    struct = ndimage.generate_binary_structure(2, 1)
    fg_mask = ~bg_mask
    fg_mask = ndimage.binary_closing(fg_mask, structure=struct, iterations=1)
    fg_mask = ndimage.binary_opening(fg_mask, structure=struct, iterations=1)
    bg_mask = ~fg_mask

    fg_mask, report = _validate_quality(
        fg_mask,
        bg_mask,
        border,
        border_std_lab=border_std_lab,
        explicit_bg=(bg_color is not None),
        engine=mode,
    )
    bg_mask = ~fg_mask

    # Smooth anti-aliased alpha matte along the narrow boundary transition band.
    feather = 2.4 if mode == "soft" else 1.5
    dist_in = ndimage.distance_transform_edt(fg_mask)
    dist_out = ndimage.distance_transform_edt(bg_mask)
    signed = dist_in - dist_out
    alpha_work = np.clip((signed + feather * 0.5) / feather, 0.0, 1.0)
    edge_band = (signed > -feather) & (signed < feather * 1.4)
    color_alpha = np.clip((dist - tolerance * 0.45) / max(tolerance * 0.85, 6.0), 0.0, 1.0)
    alpha_work = np.where(edge_band, np.clip(0.55 * alpha_work + 0.45 * color_alpha, 0.0, 1.0), alpha_work)
    alpha_work[dist_out >= feather + 1.0] = 0.0
    alpha_work[dist_in >= feather + 1.5] = 1.0

    # Upsample alpha and background RGB estimate to full native resolution when downscaled.
    alpha_u8_work = Image.fromarray(np.rint(alpha_work * 255.0).astype(np.uint8), mode="L")
    bg_rgb_work = Image.fromarray(np.rint(bg_rgb).astype(np.uint8), mode="RGB")
    if (w, h) != (orig_w, orig_h):
        alpha_u8 = np.asarray(alpha_u8_work.resize((orig_w, orig_h), Image.Resampling.BILINEAR))
        bg_rgb_full = np.asarray(bg_rgb_work.resize((orig_w, orig_h), Image.Resampling.BILINEAR)).astype(np.float32)
    else:
        alpha_u8 = np.asarray(alpha_u8_work)
        bg_rgb_full = bg_rgb

    alpha = alpha_u8.astype(np.float32) / 255.0
    out_rgb = np.asarray(rgb_full, dtype=np.float32).copy()
    fringe = (alpha > 0.04) & (alpha < 0.98)
    if np.any(fringe):
        a_f = alpha[fringe, None]
        denom = np.maximum(a_f, 0.32)
        out_rgb[fringe] = np.clip((out_rgb[fringe] - (1.0 - a_f) * bg_rgb_full[fringe]) / denom, 0.0, 255.0)
    out_rgb[alpha <= 0.01] = 0.0

    rgba = Image.fromarray(np.dstack((np.rint(out_rgb).astype(np.uint8), alpha_u8)), mode="RGBA")
    if trim:
        rgba = _trim_alpha(rgba)
    return rgba, report
