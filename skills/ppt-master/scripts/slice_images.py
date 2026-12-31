#!/usr/bin/env python3
"""
PPT Master - Illustration Sheet Slicer

Slice one AI-generated "illustration sheet" (a single image whose prompt laid
out several illustration elements in a grid) into N individual element files in
the project's `images/` folder. This is the cheap-and-consistent path for spot
illustrations: generate one multi-element sheet with `image_gen.py` (one call,
one coherent style/palette), then cut the cells out here so each element is a
normal image the Executor places like any other.

Two optional cleanups address the realities of cropping a raster sheet:
  --trim   tight-crop each cell to its content bounding box, so imprecise AI
           placement inside a cell does not leave lopsided margins.
  --alpha  knock the (flat) sheet background out to transparency, so an element
           can sit on a differently-colored slide without a visible box.
Both need a background color; it is auto-sampled from the dominant flat field
unless you pass --bg. Keying only works on a genuinely flat ground, so each
element is checked before writing. --strict-alpha turns an incomplete key into
an error with no output files. An explicit pure red, green, or blue key also
recovers clean RGB and partial alpha for antialiasing, shadows, and glows. See
references/image-generator.md section 4.3 for the sheet contract.

Usage:
    python3 scripts/slice_images.py <sheet_image> --grid RxC [options]

Examples:
    python3 scripts/slice_images.py projects/demo/images/illus_sheet.png --grid 2x3
    python3 scripts/slice_images.py projects/demo/images/illus_sheet.png --grid 2x3 \
        --names team,product,customer,growth,risk,vision --trim --alpha \
        --bg "#00FF00" --strict-alpha
    python3 scripts/slice_images.py projects/demo/images/illus_sheet.png --grid 1x4 \
        --prefix spot_ --bg "#F8F9FA" --alpha

Dependencies:
    Pillow
"""

import argparse
import re
import sys
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Optional

from console_encoding import configure_utf8_stdio

configure_utf8_stdio()

from PIL import (
    Image,
    ImageChops,
    ImageFilter,
    ImageMath,
    ImageOps,
)

from image_normalization import normalize_grayscale_depth

_GRID_RE = re.compile(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$")
_BG_BUCKET_SIZE = 16
_BG_SAMPLE_BORDER = 2
_BG_SAMPLE_MAX_SIDE = 256
_DEFAULT_FEATHER = 4
_BOUNDARY_OPAQUE_ALPHA = 32
# Same rule as image_layers.layer_alpha: any pixel this transparent means the
# image already carries real alpha, so its ground is not a key colour.
_NATIVE_ALPHA_FLOOR = 20
# Faint 3x3-supported glow/shadow threshold unioned into the --trim crop box on
# natively transparent sheets after a zero-padded 3x3 opening.
_NATIVE_ALPHA_SOFT_FLOOR = 6
_NATIVE_ALPHA_SOFT_OPEN_SIZE = 3
# Maximum shift (as a fraction of one nominal cell span) when snapping an
# interior divider of a natively transparent sheet into a zero-alpha gutter.
_NATIVE_ALPHA_GUTTER_SEARCH_FRACTION = 0.25
_SHEET_DIAGNOSTIC_BORDER_RATIO = 0.01
_SHEET_DIAGNOSTIC_BUCKET_SIZE = 4
# Isolated pixels this close to the key are compression or ringing artifacts a
# larger tolerance absorbs; farther pixels are content crossing the gutter.
_KEY_DRIFT_MAX_TOLERANCE = 48
_KEY_DRIFT_MARGIN = 4
# A key-dominant pixel whose strongest non-key channel reaches this fraction of
# the key channel is opaque foreground of a key-like hue (malachite green on a
# green key), not a semi-transparent blend with the key; color-to-alpha recovery
# and despill skip it so the element keeps its own color.
_KEY_PURITY_OPAQUE_RATIO = 0.6
# An element edge blended with the key can keep enough non-key channel to pass
# as opaque (a cream or teal edge over green). Within this radius of recovered
# ground, a pixel whose key dominance rises this far above the lowest in its
# neighbourhood is recovered as a blend; a hard edge of a key-hued colour has
# no such rise and stays opaque.
_KEY_EDGE_RADIUS = 2
_KEY_EDGE_MIN_RISE = 16
# At most this many trim pixels on a touched edge count as isolated drift.
_EDGE_DRIFT_MAX_PIXELS = 8
# Semi-transparent coverage nominates a haze candidate; only a failed key-only
# margin can distinguish off-key ground from legitimate shadows and glows.
_HAZE_ALPHA_LOW = 20
_HAZE_ALPHA_HIGH = 150
_HAZE_MAX_SHARE = 0.15
# An uneven key ground (gradient, lighting, texture) is keyed by key-channel
# dominance against a local ground estimate instead of distance to one colour.
_UNEVEN_RING_RATIO = 0.01
_UNEVEN_MIN_DOMINANCE = 48
_UNEVEN_RING_KEY_SHARE = 0.98
_UNEVEN_RING_DOMINANCE_RANGE = 32
_UNEVEN_TRIM_ALPHA = 8
_UNEVEN_ESTIMATE_SIDE = 96
_UNEVEN_ESTIMATE_WINDOW = 15
# Corner sample inset (px) and minimum cell fill for the backing-panel notice.
_PANEL_CORNER_INSET = 2
_PANEL_MIN_FILL = 0.75


def _log(msg: str) -> None:
    """Print progress to stderr (stdout carries the created file paths)."""
    print(msg, file=sys.stderr)


def parse_grid(spec: str) -> tuple[int, int]:
    """Parse a 'RxC' grid spec into (rows, cols)."""
    m = _GRID_RE.match(spec)
    if not m:
        raise ValueError(f"--grid must look like '2x3' (rows x cols), got {spec!r}")
    rows, cols = int(m.group(1)), int(m.group(2))
    if rows < 1 or cols < 1:
        raise ValueError(f"--grid rows and cols must be >= 1, got {rows}x{cols}")
    return rows, cols


def parse_inset(spec: str) -> tuple[float, float]:
    """Parse `--inset` as one fraction or `H,V`; both must lie in [0, 0.5)."""
    parts = [part.strip() for part in str(spec).split(",")]
    if len(parts) not in (1, 2) or not all(parts):
        raise ValueError("--inset must be one fraction or H,V")
    try:
        values = [float(part) for part in parts]
    except ValueError as exc:
        raise ValueError("--inset must be one fraction or H,V") from exc
    if not all(0.0 <= value < 0.5 for value in values):
        raise ValueError("--inset must be in [0, 0.5)")
    return (values[0], values[-1])


def parse_hex(value: str) -> tuple[int, int, int]:
    """Parse '#RRGGBB' / 'RRGGBB' into an (r, g, b) tuple."""
    h = value.strip().lstrip("#")
    if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
        raise ValueError(f"--bg must be a 6-digit hex color, got {value!r}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _safe_basename(name: str) -> str:
    """Reject path components in an output name — this tool writes bare files only."""
    base = name.strip()
    if (not base or base in {".", ".."} or ".." in base
            or "/" in base or "\\" in base or Path(base).is_absolute()):
        raise ValueError(f"unsafe output name {name!r}: must be a bare filename, no path parts")
    return base


def _sample_border_bg(rgb: Image.Image) -> tuple[int, int, int]:
    """Estimate a background candidate from a cell's border ring."""
    w, h = rgb.size
    border = max(1, min(_BG_SAMPLE_BORDER, w, h))
    px = rgb.load()
    pixels = []

    for y in range(border):
        for x in range(w):
            pixels.append(px[x, y])

    bottom_start = max(border, h - border)
    for y in range(bottom_start, h):
        for x in range(w):
            pixels.append(px[x, y])

    right_start = max(border, w - border)
    for y in range(border, bottom_start):
        for x in range(border):
            pixels.append(px[x, y])
        for x in range(right_start, w):
            pixels.append(px[x, y])

    return tuple(round(median(channel)) for channel in zip(*pixels))  # type: ignore[return-value]


def _sample_pixels(rgb: Image.Image) -> list[tuple[int, int, int]]:
    """Return a bounded RGB sample for background-candidate scoring."""
    sample = rgb.copy()
    sample.thumbnail(
        (_BG_SAMPLE_MAX_SIDE, _BG_SAMPLE_MAX_SIDE),
        Image.Resampling.NEAREST,
    )
    raw = sample.tobytes()
    return list(zip(raw[0::3], raw[1::3], raw[2::3]))


def _dominant_bg_candidate(
    pixels: list[tuple[int, int, int]],
) -> tuple[int, int, int]:
    """Estimate the dominant flat field from quantized sampled pixels."""
    buckets = Counter(
        tuple(channel // _BG_BUCKET_SIZE for channel in pixel)
        for pixel in pixels
    )
    dominant_bucket = buckets.most_common(1)[0][0]
    members = [
        pixel
        for pixel in pixels
        if tuple(channel // _BG_BUCKET_SIZE for channel in pixel) == dominant_bucket
    ]
    return tuple(round(median(channel)) for channel in zip(*members))  # type: ignore[return-value]


def _background_coverage(
    pixels: list[tuple[int, int, int]],
    candidate: tuple[int, int, int],
    tolerance: int,
) -> int:
    """Count sampled pixels close enough to a background candidate."""
    return sum(
        max(abs(pixel[index] - candidate[index]) for index in range(3)) <= tolerance
        for pixel in pixels
    )


def _sample_bg(cell: Image.Image, tolerance: int) -> tuple[int, int, int]:
    """Choose the background candidate that covers most of the cell."""
    rgb = cell.convert("RGB")
    pixels = _sample_pixels(rgb)
    candidates = (
        _sample_border_bg(rgb),
        _dominant_bg_candidate(pixels),
    )
    return max(
        candidates,
        key=lambda candidate: _background_coverage(pixels, candidate, tolerance),
    )


def _sample_sheet_border(
    sheet: Image.Image,
    *,
    border_ratio: float = _SHEET_DIAGNOSTIC_BORDER_RATIO,
    key: Optional[tuple[int, int, int]] = None,
) -> tuple[tuple[int, int, int], int, int]:
    """Return the dominant RGB cluster, its spread, and the ring's farthest pixel.

    The spread describes the key field itself; the outlier distance is what a
    ``--tolerance`` must reach so that isolated ringing or compression pixels
    in the gutter still key out.
    """
    rgb = sheet.convert("RGB")
    width, height = rgb.size
    border_x = max(1, round(width * border_ratio))
    border_y = max(1, round(height * border_ratio))
    px = rgb.load()
    pixels: list[tuple[int, int, int]] = []

    for y in range(border_y):
        pixels.extend(px[x, y] for x in range(width))
    for y in range(max(border_y, height - border_y), height):
        pixels.extend(px[x, y] for x in range(width))
    for y in range(border_y, max(border_y, height - border_y)):
        pixels.extend(px[x, y] for x in range(border_x))
        pixels.extend(
            px[x, y]
            for x in range(max(border_x, width - border_x), width)
        )

    buckets = Counter(
        tuple(channel // _SHEET_DIAGNOSTIC_BUCKET_SIZE for channel in pixel)
        for pixel in pixels
    )
    dominant_bucket = buckets.most_common(1)[0][0]
    dominant_pixels = [
        pixel
        for pixel in pixels
        if tuple(
            channel // _SHEET_DIAGNOSTIC_BUCKET_SIZE
            for channel in pixel
        ) == dominant_bucket
    ]
    dominant = tuple(
        round(median(channel))
        for channel in zip(*dominant_pixels)
    )
    channel_spreads = [
        max(pixel[index] for pixel in dominant_pixels)
        - min(pixel[index] for pixel in dominant_pixels)
        for index in range(3)
    ]
    measured_key = dominant if key is None else key
    outlier = max(
        max(abs(pixel[index] - measured_key[index]) for index in range(3))
        for pixel in pixels
    )
    return dominant, max(channel_spreads), outlier  # type: ignore[return-value]


def _max_channel_difference(cell: Image.Image, bg: tuple[int, int, int]) -> Image.Image:
    """Return the maximum absolute RGB channel difference from the background."""
    diff = ImageChops.difference(cell.convert("RGB"), Image.new("RGB", cell.size, bg))
    red, green, blue = diff.split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def _pure_chroma_channel(bg: tuple[int, int, int]) -> Optional[int]:
    """Return the active channel for an exact pure RGB key, if any."""
    if bg.count(255) != 1 or bg.count(0) != 2:
        return None
    return bg.index(255)


def _nearest_pure_key(
    color: tuple[int, int, int],
) -> Optional[tuple[tuple[int, int, int], int]]:
    """Return the pure RGB key a drifted gutter color came from, with its distance."""
    best: Optional[tuple[tuple[int, int, int], int]] = None
    for index in range(3):
        pure = tuple(255 if i == index else 0 for i in range(3))
        distance = max(abs(color[i] - pure[i]) for i in range(3))
        if distance <= _KEY_DRIFT_MAX_TOLERANCE and (best is None or distance < best[1]):
            best = (pure, distance)  # type: ignore[assignment]
    return best


def _key_edge_band(dominance: Image.Image, ground: Image.Image) -> Image.Image:
    """Mask element edge pixels blended with the key that the purity ratio keeps opaque."""
    size = 2 * _KEY_EDGE_RADIUS + 1
    rise = ImageChops.subtract(dominance, dominance.filter(ImageFilter.MinFilter(size)))
    rising = rise.point(lambda value: 255 if value >= _KEY_EDGE_MIN_RISE else 0)
    return ImageChops.multiply(rising, ground.filter(ImageFilter.MaxFilter(size)))


def _pure_key_recovery(rgb: Image.Image, key_index: int) -> tuple[Image.Image, Image.Image]:
    """Recover opacity and colour over a pure single-channel chroma key.

    A key blend takes the minimum opacity that explains every channel, which
    preserves soft shadows, glows, and antialiased edges without making a solid
    foreground translucent. Un-premultiplying cannot recover the key channel,
    so the foreground's key channel is taken as its strongest non-key channel:
    spill leaves the edge, and a soft shadow comes back grey instead of tinted
    with the key's complement. A non-key-dominant pixel, or an opaque colour
    that merely shares the key's hue, keeps full opacity and its own colour.
    """
    channels = rgb.split()
    key = channels[key_index]
    others = [channel for index, channel in enumerate(channels) if index != key_index]
    other = ImageChops.lighter(others[0], others[1])
    blend = _key_blend_mask(key, other)
    raw_alpha = ImageChops.lighter(other, ImageChops.invert(key))
    ground = ImageChops.multiply(blend, raw_alpha.point(lambda value: 255 if value < 128 else 0))
    recover = ImageChops.lighter(blend, _key_edge_band(ImageChops.subtract(key, other), ground))
    alpha = Image.composite(raw_alpha, Image.new("L", rgb.size, 255), recover)
    unmixed = [_decontaminate_channel(channel, alpha, 0) for channel in others]
    key_out = Image.composite(ImageChops.lighter(unmixed[0], unmixed[1]), key, recover)
    out = [key_out if index == key_index else unmixed.pop(0) for index in range(3)]
    return alpha, Image.merge("RGB", out)


def _key_blend_mask(key_channel: Image.Image, other_max: Image.Image) -> Image.Image:
    """Mask the pixels that read as a blend of foreground with a pure key.

    A pixel qualifies only when the key channel dominates and the strongest
    non-key channel stays below `_KEY_PURITY_OPAQUE_RATIO` of it. An opaque
    foreground color that merely shares the key's hue (a malachite green under a
    green key) keeps a substantial non-key channel and is left opaque, while
    antialiased edges, soft shadows, and glows composited over the key fall
    below the ratio and still receive color-to-alpha recovery.
    """
    ratio_num = round(_KEY_PURITY_OPAQUE_RATIO * 10)
    if hasattr(ImageMath, "lambda_eval"):
        blend = ImageMath.lambda_eval(
            lambda op: op["convert"](
                (op["key"] > op["other"])
                & (op["other"] * 10 < op["key"] * ratio_num),
                "L",
            ),
            key=key_channel,
            other=other_max,
        )
    else:
        blend = ImageMath.eval(  # type: ignore[attr-defined]
            "convert((key > other) & (other * 10 < key * ratio), 'L')",
            key=key_channel,
            other=other_max,
            ratio=ratio_num,
        )
    return blend.point(lambda value: 255 if value else 0)


def _decontaminate_channel(
    channel: Image.Image,
    alpha: Image.Image,
    bg_value: int,
) -> Image.Image:
    """Remove a composited key channel while supporting Pillow 9 through 12."""
    if hasattr(ImageMath, "lambda_eval"):
        return ImageMath.lambda_eval(
            lambda op: op["convert"](
                bg_value
                + (op["channel"] - bg_value)
                * 255
                / op["max"](op["alpha"], 1),
                "L",
            ),
            channel=channel,
            alpha=alpha,
        )
    return ImageMath.eval(  # type: ignore[attr-defined]
        "convert(bg + (channel - bg) * 255 / max(alpha, 1), 'L')",
        channel=channel,
        alpha=alpha,
        bg=bg_value,
    )


def _key_hue_channel(bg: tuple[int, int, int]) -> Optional[int]:
    """Return the channel a key-hued ground is dominated by, if any."""
    index = max(range(3), key=lambda channel: bg[channel])
    others = max(bg[channel] for channel in range(3) if channel != index)
    if bg[index] - others < _UNEVEN_MIN_DOMINANCE:
        return None
    if others >= bg[index] * _KEY_PURITY_OPAQUE_RATIO:
        return None
    return index


def _sheet_keys_by_dominance(sheet: Image.Image, bg: Optional[tuple[int, int, int]]) -> bool:
    """Tell whether the sheet's key-hued ground needs dominance keying.

    It does when the outer gutter is not flat, or when the ground sits farther
    from every pure key than drift explains: such a ground gets no pure-key
    recovery, and one-colour distance leaves shadows cast on it as opaque
    key-tinted blotches.
    """
    try:
        import numpy as np
    except ImportError:
        return False
    pixels = np.asarray(sheet.convert("RGB"), dtype=np.int16)
    height, width = pixels.shape[:2]
    ring_y = max(_BG_SAMPLE_BORDER, round(height * _UNEVEN_RING_RATIO))
    ring_x = max(_BG_SAMPLE_BORDER, round(width * _UNEVEN_RING_RATIO))
    if ring_y * 2 >= height or ring_x * 2 >= width:
        return False
    ring = np.ones((height, width), dtype=bool)
    ring[ring_y:height - ring_y, ring_x:width - ring_x] = False
    ring_pixels = pixels[ring]
    ground = bg if bg is not None else tuple(int(v) for v in np.median(ring_pixels, axis=0))
    key_index = _key_hue_channel(ground)  # type: ignore[arg-type]
    if key_index is None:
        return False
    other = np.delete(ring_pixels, key_index, axis=1).max(axis=1)
    dominance = np.clip(ring_pixels[:, key_index] - other, 0, 255)
    keyed = (dominance >= _UNEVEN_MIN_DOMINANCE) & (
        other < ring_pixels[:, key_index] * _KEY_PURITY_OPAQUE_RATIO
    )
    if keyed.mean() < _UNEVEN_RING_KEY_SHARE:
        return False
    if _nearest_pure_key(ground) is None:  # type: ignore[arg-type]
        return True
    low, high = np.percentile(dominance[keyed], (1, 99))
    return bool(high - low > _UNEVEN_RING_DOMINANCE_RANGE)


def _dominance_masks(
    rgb: Image.Image,
    bg: tuple[int, int, int],
    tolerance: int,
    uneven_sheet: bool = False,
) -> Optional[tuple[Image.Image, Image.Image, Image.Image, Image.Image]]:
    """Key an uneven key-hued ground by key-channel dominance, or return None.

    A generated sheet often paints its key as a gradient or textured field, so
    no single colour with any tolerance separates it: a tolerance wide enough
    to clear the dark end also eats thin strokes and leaves their edges
    key-tinted. The ground's invariant is that the key channel dominates the
    other two, whatever its brightness. Each pixel's dominance is compared with
    a local estimate of the ground's dominance; the shortfall is its opacity,
    and colour is un-premultiplied against the same local ground.

    Applies only when the cell's outer ring is a clean key-hued gutter and the
    ground is not flat in this cell, or when ``uneven_sheet`` says the sheet
    needs it (``_sheet_keys_by_dominance``), so every cell of one sheet is keyed
    the same way.
    """
    key_index = _key_hue_channel(bg)
    if key_index is None:
        return None
    try:
        import numpy as np
    except ImportError:
        return None

    pixels = np.asarray(rgb, dtype=np.int16)
    height, width = pixels.shape[:2]
    other_indexes = [channel for channel in range(3) if channel != key_index]
    key = pixels[..., key_index]
    other = pixels[..., other_indexes].max(axis=2)
    dominance = np.clip(key - other, 0, 255)

    ring_y = max(_BG_SAMPLE_BORDER, round(height * _UNEVEN_RING_RATIO))
    ring_x = max(_BG_SAMPLE_BORDER, round(width * _UNEVEN_RING_RATIO))
    if ring_y * 2 >= height or ring_x * 2 >= width:
        return None
    ring = np.ones((height, width), dtype=bool)
    ring[ring_y:height - ring_y, ring_x:width - ring_x] = False
    ring_pixels = pixels[ring]
    ring_dominance = dominance[ring]
    ring_other = other[ring]
    keyed = (ring_dominance >= _UNEVEN_MIN_DOMINANCE) & (
        ring_other < ring_pixels[:, key_index] * _KEY_PURITY_OPAQUE_RATIO
    )
    if keyed.mean() < _UNEVEN_RING_KEY_SHARE:
        return None
    # Uneven means the gutter spans a dominance range no flat field with
    # compression noise produces. A flat ground that merely differs from the
    # stated key is not this case: it keeps the single-colour path, which
    # rejects it and names the measured colour to rerun with.
    low, high = np.percentile(ring_dominance[keyed], (1, 99))
    if not uneven_sheet and high - low <= _UNEVEN_RING_DOMINANCE_RANGE:
        return None

    # Local ground dominance: the brightest dominance in each neighbourhood is
    # ground wherever the neighbourhood holds any; a floor covers the interior
    # of a large element, where the estimate does not change the result.
    scale = max(1, max(width, height) // _UNEVEN_ESTIMATE_SIDE)
    small_size = (max(1, width // scale), max(1, height // scale))
    dominance_image = Image.fromarray(dominance.astype(np.uint8), "L")
    estimate = (
        dominance_image.resize(small_size, Image.BOX)
        .filter(ImageFilter.MaxFilter(_UNEVEN_ESTIMATE_WINDOW))
        .filter(ImageFilter.GaussianBlur(_UNEVEN_ESTIMATE_WINDOW // 4))
        .resize((width, height), Image.BILINEAR)
    )
    floor = max(_UNEVEN_MIN_DOMINANCE, int(np.median(ring_dominance[keyed])) // 2)
    ground = np.maximum(np.asarray(estimate, dtype=np.float32), floor)

    shortfall = np.clip(ground - dominance, 0, None)
    # The gutter holds ground only, so its own shortfall is the field's grain:
    # the gate clears that grain even when it exceeds the stated tolerance.
    gate = max(float(tolerance), float(np.percentile(shortfall[ring][keyed], 99.5)) + 2.0)
    span = np.maximum(ground - gate, 1.0)
    opacity = np.clip((shortfall - gate) / span, 0.0, 1.0)
    # A colour that merely shares the key's hue keeps a substantial non-key
    # channel and stays opaque, as in the pure-key path.
    blend = (key > other) & (other < key * _KEY_PURITY_OPAQUE_RATIO)
    ground_like = Image.fromarray(np.where(blend & (opacity < 0.5), 255, 0).astype(np.uint8), "L")
    band = _key_edge_band(Image.fromarray(dominance.astype(np.uint8), "L"), ground_like)
    blend |= np.asarray(band) > 0
    opacity = np.where(blend, opacity, 1.0)

    ground_colour = np.median(ring_pixels[keyed], axis=0).astype(np.float32)
    ground_other = float(max(ground_colour[channel] for channel in other_indexes))
    backdrop = np.empty(pixels.shape, dtype=np.float32)
    for channel in range(3):
        backdrop[..., channel] = (
            ground + ground_other if channel == key_index else ground_colour[channel]
        )
    safe = np.maximum(opacity, 1 / 255)[..., None]
    colour = (pixels - (1.0 - opacity[..., None]) * backdrop) / safe
    colour = np.clip(colour, 0, 255)
    # Un-premultiplying cannot recover the key channel of a blended pixel, so
    # it takes the strongest non-key channel, as in the pure-key path: spill
    # leaves the edge and a shadow stays grey instead of the key's complement.
    edge = blend & (opacity < 1.0)
    limit = colour[..., other_indexes].max(axis=2)
    colour[..., key_index] = np.where(edge, limit, colour[..., key_index])

    alpha_mask = Image.fromarray(np.rint(opacity * 255).astype(np.uint8), "L")
    # The gate is a percentile of the gutter's grain, so a few ground pixels sit
    # just above it; they are not content and must not reach the trim box.
    trim_mask = alpha_mask.point(lambda value: 255 if value > _UNEVEN_TRIM_ALPHA else 0)
    distance = np.where(blend, np.clip(shortfall, 0, 255), 255)
    diff = Image.fromarray(distance.astype(np.uint8), "L")
    keyed_rgb = Image.fromarray(np.rint(colour).astype(np.uint8), "RGB")
    return trim_mask, alpha_mask, keyed_rgb, diff


def _soft_mask_from_diff(diff: Image.Image, tolerance: int) -> Image.Image:
    """Build a feathered alpha mask around the tolerance threshold."""
    low = max(0, tolerance - _DEFAULT_FEATHER)
    high = min(255, tolerance + _DEFAULT_FEATHER)
    if high <= low:
        return diff.point(lambda p: 255 if p > tolerance else 0)

    span = high - low
    lut = []
    for value in range(256):
        if value <= low:
            lut.append(0)
        elif value >= high:
            lut.append(255)
        else:
            lut.append(round((value - low) * 255 / span))
    return diff.point(lut)


def _content_masks(
    cell: Image.Image,
    bg: tuple[int, int, int],
    tolerance: int,
    notices: Optional[list[str]] = None,
    uneven_sheet: bool = False,
) -> tuple[Image.Image, Image.Image, Optional[Image.Image], Image.Image]:
    """Build trim/alpha masks, optional chroma-decontaminated RGB, and the key diff."""
    rgb = cell.convert("RGB")
    uneven = _dominance_masks(rgb, bg, tolerance, uneven_sheet)
    if uneven is not None:
        if notices is not None:
            notices.append(
                "the key ground is uneven (gradient, lighting, or texture) or off every "
                "pure key; keyed by key-channel dominance against the local ground "
                "instead of one colour — "
                "inspect the cut elements"
            )
        return uneven
    diff = _max_channel_difference(rgb, bg)
    trim_mask = diff.point(lambda p: 255 if p > tolerance else 0)
    tolerance_gate = _soft_mask_from_diff(diff, tolerance)
    key_index = _pure_chroma_channel(bg)
    if key_index is None:
        # A measured ground within drift of a pure key is that key drifted;
        # it keeps pure-key recovery, gated by distance to the measured ground.
        drifted = _nearest_pure_key(bg)
        if drifted is not None:
            key_index = _pure_chroma_channel(drifted[0])
    if key_index is not None:
        chroma_alpha, keyed_rgb = _pure_key_recovery(rgb, key_index)
        alpha_mask = ImageChops.multiply(chroma_alpha, tolerance_gate)
        return trim_mask, alpha_mask, keyed_rgb, diff

    alpha_mask = tolerance_gate.filter(ImageFilter.MinFilter(3))
    return trim_mask, alpha_mask, None, diff


def _touched_edges(
    bbox: tuple[int, int, int, int], cell_size: tuple[int, int]
) -> list[str]:
    cell_width, cell_height = cell_size
    edges = []
    if bbox[0] <= 0:
        edges.append("left")
    if bbox[1] <= 0:
        edges.append("top")
    if bbox[2] >= cell_width:
        edges.append("right")
    if bbox[3] >= cell_height:
        edges.append("bottom")
    return edges


def _keying_findings(
    label: str,
    cell_size: tuple[int, int],
    bbox: tuple[int, int, int, int],
    alpha_mask: Optional[Image.Image],
    cell_bg: tuple[int, int, int],
    *,
    trim: bool,
    alpha: bool,
    trim_mask: Optional[Image.Image] = None,
    diff: Optional[Image.Image] = None,
    notices: Optional[list[str]] = None,
) -> list[str]:
    """Report objective signs that the flat-background key did not take.

    Two deterministic symptoms: a cut element whose cell boundary is still
    opaque, and content that reaches any cell edge. Both violate the clear-key
    gutter required by the sheet contract, usually because the ground is not
    flat or an element/effect crossed its cell boundary.
    """
    findings: list[str] = []
    hex_bg = "#{:02X}{:02X}{:02X}".format(*cell_bg)

    if alpha and trim and alpha_mask is not None and notices is not None:
        notice = _backing_panel_notice(label, alpha_mask, bbox, cell_size)
        if notice:
            notices.append(notice)

    if alpha and alpha_mask is not None:
        px = alpha_mask.load()
        width, height = alpha_mask.size
        border = max(1, min(_BG_SAMPLE_BORDER, width, height))
        boundary = []
        for y in range(border):
            boundary.extend(px[x, y] for x in range(width))
        for y in range(max(border, height - border), height):
            boundary.extend(px[x, y] for x in range(width))
        for y in range(border, max(border, height - border)):
            boundary.extend(px[x, y] for x in range(border))
            boundary.extend(
                px[x, y] for x in range(max(border, width - border), width)
            )
        opaque = sum(
            1 for value in boundary if value > _BOUNDARY_OPAQUE_ALPHA
        )
        if opaque:
            findings.append(
                f"{label}: {opaque}/{len(boundary)} boundary pixels stayed opaque "
                f"after --alpha "
                f"(key background {hex_bg})"
            )

    if trim:
        touched_edges = _touched_edges(bbox, cell_size)
        if touched_edges:
            drift = _edge_drift(trim_mask, diff, touched_edges)
            if drift is not None:
                count, distance, isolated = drift
                if isolated:
                    findings.append(
                        f"{label}: {count} isolated pixel(s) on the "
                        f"{'/'.join(touched_edges)} cell edge(s) exceed the key "
                        f"tolerance (farthest {distance} from key {hex_bg}); this is "
                        f"key drift, not content — rerun with --tolerance "
                        f"{distance + _KEY_DRIFT_MARGIN} or higher"
                    )
                else:
                    findings.append(
                        f"{label}: {count} pixel(s) on the "
                        f"{'/'.join(touched_edges)} cell edge(s) exceed the key "
                        f"tolerance but all stay within {distance} of key {hex_bg}; "
                        f"this is key noise (JPEG compression or a slightly off "
                        f"key), not content — rerun with --tolerance "
                        f"{distance + _KEY_DRIFT_MARGIN} or higher"
                    )
            else:
                findings.append(
                    f"{label}: content reaches the {'/'.join(touched_edges)} "
                    f"cell edge(s) (key background {hex_bg})"
                )

    return findings


def _haze_finding(
    label: str,
    alpha_mask: Image.Image,
    bbox: tuple[int, int, int, int],
    bg: tuple[int, int, int],
    *,
    cell: Image.Image,
    tolerance: int,
    uneven: bool = False,
) -> Optional[str]:
    """Report semi-transparent haze only when the key-only margins are off-key.

    Soft-alpha recovery assumes the key field lies at the stated key; when the
    real ground sits farther than the tolerance, the whole field comes back as
    faint half-foreground that reads as a glowing rectangle on a dark slide.
    A shadow or glow can fill most of the trimmed box. Check all four margins
    at the sheet contract's 10% width before diagnosing the field itself.
    """
    box = alpha_mask.crop(bbox)
    total = box.width * box.height
    if total == 0:
        return None
    histogram = box.histogram()
    hazy = sum(histogram[_HAZE_ALPHA_LOW:_HAZE_ALPHA_HIGH + 1])
    share = hazy / total
    if share <= _HAZE_MAX_SHARE:
        return None
    if uneven:
        # Dominance keying has no single stated colour to compare with: the
        # four key-only margins must simply have come back transparent.
        width, height = alpha_mask.size
        margin_x, margin_y = max(1, round(width * 0.10)), max(1, round(height * 0.10))
        margins = [
            alpha_mask.crop((0, 0, width, margin_y)),
            alpha_mask.crop((0, height - margin_y, width, height)),
            alpha_mask.crop((0, 0, margin_x, height)),
            alpha_mask.crop((width - margin_x, 0, width, height)),
        ]
        total_margin = sum(part.width * part.height for part in margins)
        residue = sum(sum(part.histogram()[_HAZE_ALPHA_LOW:]) for part in margins)
        if residue / total_margin <= _HAZE_MAX_SHARE:
            return None
        return (
            f"{label}: {residue / total_margin:.0%} of the four 10% key-only margins "
            "stayed visible after dominance keying of an uneven ground: an effect or "
            "the ground's lighting occupies the margin; regenerate with clear margins"
        )
    dominant, spread, distance = _sample_sheet_border(
        cell, border_ratio=0.10, key=bg,
    )
    dominant_distance = max(abs(dominant[index] - bg[index]) for index in range(3))
    # Haze comes from the field itself; a glow or shadow tail entering the
    # margin over an on-key field recovers as soft alpha and is not haze.
    if max(dominant_distance, spread) <= tolerance:
        return None
    hex_bg = "#{:02X}{:02X}{:02X}".format(*bg)
    measured_bg = "#{:02X}{:02X}{:02X}".format(*dominant)
    return (
        f"{label}: {share:.0%} of the trimmed element box is semi-transparent "
        f"(alpha {_HAZE_ALPHA_LOW}-{_HAZE_ALPHA_HIGH}) and its four 10% key-only "
        f"margins differ from {hex_bg} (dominant {measured_bg}; key spread "
        f"{spread}; farthest pixel {distance} from key): the ground or an effect "
        "occupies the key-only margin; regenerate with clear margins or rerun "
        "with --bg set to the measured ground colour when it is flat"
    )


def _backing_panel_notice(
    label: str,
    alpha_mask: Image.Image,
    bbox: tuple[int, int, int, int],
    cell_size: tuple[int, int],
) -> Optional[str]:
    """Flag a trimmed element whose corners are opaque: a painted backing panel.

    A cut-out silhouette almost never fills all four corners of its own
    bounding box; a rectangle behind it does. The key cannot see the panel
    (the gutters are clean), so this is advisory, never a strict failure.
    """
    left, top, right, bottom = bbox
    if right - left < 2 * _PANEL_CORNER_INSET + 1 or bottom - top < 2 * _PANEL_CORNER_INSET + 1:
        return None
    cell_width, cell_height = cell_size
    fill_w = (right - left) / cell_width if cell_width else 0.0
    fill_h = (bottom - top) / cell_height if cell_height else 0.0
    if min(fill_w, fill_h) < _PANEL_MIN_FILL:
        return None
    px = alpha_mask.load()
    corners = (
        (left + _PANEL_CORNER_INSET, top + _PANEL_CORNER_INSET),
        (right - 1 - _PANEL_CORNER_INSET, top + _PANEL_CORNER_INSET),
        (left + _PANEL_CORNER_INSET, bottom - 1 - _PANEL_CORNER_INSET),
        (right - 1 - _PANEL_CORNER_INSET, bottom - 1 - _PANEL_CORNER_INSET),
    )
    opaque = sum(1 for x, y in corners if px[x, y] > _BOUNDARY_OPAQUE_ALPHA)
    if opaque < 3:
        return None
    return (
        f"{label}: the trimmed element fills {fill_w:.0%} x {fill_h:.0%} of its "
        f"cell and is opaque in {opaque} of 4 corners; it "
        "may sit on a painted backing panel the key could not remove — look at "
        "the slice, and regenerate with the element alone on the key if so"
    )


def _edge_drift(
    trim_mask: Optional[Image.Image],
    diff: Optional[Image.Image],
    touched_edges: list[str],
) -> Optional[tuple[int, int, bool]]:
    """Return (pixel count, max key distance, isolated) when every pixel on
    the touched edges stays near the key, or None when real content reaches
    an edge. ``isolated`` is True for a handful of stray pixels; False means
    the whole edge is near-key noise (JPEG ringing, a slightly off key), which
    is still keying drift rather than content."""
    if trim_mask is None or diff is None:
        return None
    width, height = trim_mask.size
    mask_px = trim_mask.load()
    diff_px = diff.load()
    coords = set()
    if "left" in touched_edges:
        coords.update((0, y) for y in range(height))
    if "right" in touched_edges:
        coords.update((width - 1, y) for y in range(height))
    if "top" in touched_edges:
        coords.update((x, 0) for x in range(width))
    if "bottom" in touched_edges:
        coords.update((x, height - 1) for x in range(width))
    hits = [diff_px[x, y] for x, y in coords if mask_px[x, y]]
    if not hits:
        return None
    distance = max(hits)
    if distance > _KEY_DRIFT_MAX_TOLERANCE:
        return None
    return len(hits), distance, len(hits) <= _EDGE_DRIFT_MAX_PIXELS


def _empty_alpha_lines(mask: Image.Image, axis: str) -> list[bool]:
    """Return True for each row ('y') or column ('x') with no content pixels."""
    scan = mask.transpose(Image.Transpose.TRANSPOSE) if axis == "x" else mask
    width, height = scan.size
    raw = scan.tobytes()
    return [b"\xff" not in raw[y * width : (y + 1) * width] for y in range(height)]


def _snap_dividers_1d(empty: list[bool], count: int) -> tuple[list[int], int, int]:
    """Snap interior grid dividers into nearby >=2 px zero-alpha valleys.

    Returns ``(splits, unsnapped_count, snapped_count)``. Dividers that already
    sit in a zero-alpha gutter (both adjacent lines empty) stay untouched.
    """
    span = len(empty)
    splits = [round(i * span / count) for i in range(count + 1)]
    if count <= 1 or span < 2:
        return splits, 0, 0

    max_shift = max(1, round((span / count) * _NATIVE_ALPHA_GUTTER_SEARCH_FRACTION))
    valleys: list[tuple[int, int]] = []
    idx = 0
    while idx < span:
        if not empty[idx]:
            idx += 1
            continue
        start = idx
        while idx < span and empty[idx]:
            idx += 1
        if idx - start >= 2:
            valleys.append((start, idx - 1))

    content_prefix = [0] * (span + 1)
    running = 0
    for pos, is_empty in enumerate(empty):
        if not is_empty:
            running += 1
        content_prefix[pos + 1] = running

    snapped = 0
    unsnapped = 0
    for i in range(1, count):
        nom = splits[i]
        if 1 <= nom < span and empty[nom - 1] and empty[nom]:
            continue
        best: Optional[tuple[int, int, int, int]] = None
        lo_bound = splits[i - 1] + 1
        hi_bound = splits[i + 1] - 1
        for v_start, v_end in valleys:
            # Valid cut positions inside [v_start, v_end] with both cut-1 and
            # cut empty are [v_start + 1, v_end].
            if v_end < nom:
                dist = nom - v_end
            elif nom < v_start + 1:
                dist = (v_start + 1) - nom
            else:
                dist = 0
            if dist > max_shift:
                continue
            mid = (v_start + v_end + 1) // 2
            if not (lo_bound <= mid <= hi_bound):
                continue
            # Never snap in a way that leaves either neighbouring cell empty.
            if content_prefix[mid] - content_prefix[splits[i - 1]] == 0:
                continue
            if content_prefix[splits[i + 1]] - content_prefix[mid] == 0:
                continue
            candidate = (dist, -(v_end - v_start + 1), abs(mid - nom), mid)
            if best is None or candidate < best:
                best = candidate
        if best is not None:
            splits[i] = best[3]
            snapped += 1
        else:
            unsnapped += 1
    return splits, unsnapped, snapped


def _native_alpha_cell_boxes(
    mask: Image.Image, rows: int, cols: int
) -> tuple[list[list[tuple[int, int, int, int]]], int]:
    """Compute cell boxes from the binary native-alpha mask, snapping interior
    dividers that cross content into nearby empty-alpha gutters.

    Tries row-first splitting first, and falls back to column-first splitting
    only if column-first resolves strictly more interior crossings.
    """
    sw, sh = mask.size

    def _row_first() -> tuple[list[list[tuple[int, int, int, int]]], int, int]:
        y_splits, y_un, y_snap = _snap_dividers_1d(_empty_alpha_lines(mask, "y"), rows)
        boxes: list[list[tuple[int, int, int, int]]] = []
        total_un = y_un
        total_snap = y_snap
        for r in range(rows):
            y0, y1 = y_splits[r], y_splits[r + 1]
            strip = mask.crop((0, y0, sw, y1))
            x_splits, x_un, x_snap = _snap_dividers_1d(_empty_alpha_lines(strip, "x"), cols)
            total_un += x_un
            total_snap += x_snap
            boxes.append([(x_splits[c], y0, x_splits[c + 1], y1) for c in range(cols)])
        return boxes, total_un, total_snap

    boxes, unsnapped, snapped = _row_first()
    if rows > 1 and cols > 1 and unsnapped > 0:
        x_splits, x_un, x_snap = _snap_dividers_1d(_empty_alpha_lines(mask, "x"), cols)
        col_boxes: list[list[tuple[int, int, int, int]]] = [
            [(0, 0, 0, 0)] * cols for _ in range(rows)
        ]
        col_un = x_un
        col_snap = x_snap
        for c in range(cols):
            x0, x1 = x_splits[c], x_splits[c + 1]
            strip = mask.crop((x0, 0, x1, sh))
            y_splits, y_un, y_snap = _snap_dividers_1d(_empty_alpha_lines(strip, "y"), rows)
            col_un += y_un
            col_snap += y_snap
            for r in range(rows):
                col_boxes[r][c] = (x0, y_splits[r], x1, y_splits[r + 1])
        if col_un < unsnapped:
            return col_boxes, col_snap
    return boxes, snapped


def _inset_cell_box(
    box: tuple[int, int, int, int], inset_x: float, inset_y: float
) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    dx = round((x1 - x0) * inset_x)
    dy = round((y1 - y0) * inset_y)
    return x0 + dx, y0 + dy, x1 - dx, y1 - dy


def _transposed_grid_hint(
    mask: Image.Image, rows: int, cols: int, inset_x: float, inset_y: float
) -> str:
    """Suggest a swapped grid only when every cell has isolated content."""
    if rows == cols:
        return ""
    boxes, _ = _native_alpha_cell_boxes(mask, cols, rows)
    for row in boxes:
        for box in row:
            cell = mask.crop(_inset_cell_box(box, inset_x, inset_y))
            bbox = cell.getbbox()
            if bbox is None or _touched_edges(bbox, cell.size):
                return ""
    return (
        f"Grid orientation may be transposed: detected {cols} rows x {rows} columns "
        f"— try --grid {cols}x{rows}."
    )


def _native_alpha_trim_bbox(
    alpha_mask: Image.Image, strong_bbox: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    """Expand a native-alpha trim box with 3x3-supported faint alpha regions.

    Unions ``strong_bbox`` (``alpha >= _NATIVE_ALPHA_FLOOR``) with the bounding
    box of ``alpha >= _NATIVE_ALPHA_SOFT_FLOOR`` after a zero-padded 3x3
    morphological opening, keeping 3x3-supported faint halos or shadows while
    discarding smaller specks; the crop retains the original RGBA pixels and
    thin strong strokes remain protected by ``strong_bbox``.
    """
    w, h = alpha_mask.size
    pad = _NATIVE_ALPHA_SOFT_OPEN_SIZE // 2
    soft_mask = alpha_mask.point(
        lambda value: 255 if value >= _NATIVE_ALPHA_SOFT_FLOOR else 0
    )
    opened = (
        ImageOps.expand(soft_mask, border=pad, fill=0)
        .filter(ImageFilter.MinFilter(_NATIVE_ALPHA_SOFT_OPEN_SIZE))
        .filter(ImageFilter.MaxFilter(_NATIVE_ALPHA_SOFT_OPEN_SIZE))
        .crop((pad, pad, w + pad, h + pad))
    )
    soft_bbox = opened.getbbox()
    if soft_bbox is None:
        return strong_bbox
    return (
        min(strong_bbox[0], soft_bbox[0]),
        min(strong_bbox[1], soft_bbox[1]),
        max(strong_bbox[2], soft_bbox[2]),
        max(strong_bbox[3], soft_bbox[3]),
    )


def _log_keying_findings(
    findings: list[str],
    *,
    sheet_border: tuple[tuple[int, int, int], int, int] | None = None,
    tolerance: int,
    notices: list[str] | None = None,
    native_alpha: bool = False,
    grid_hint: str = "",
) -> None:
    """Report incomplete flat-background keying or native-alpha cell collisions."""
    if native_alpha:
        _log("\n[WARN] Native-alpha cell isolation failed — content reaches a")
        _log("       cell edge:")
        for finding in findings:
            _log(f"       - {finding}")
        if grid_hint:
            return
        _log("       Fix: regenerate with every element fully inside its own cell "
             "and away from the outer image edges (leaving a clear transparent "
             "gutter between cells). Chroma-key options (--bg / --tolerance) "
             "are ignored on natively transparent sheets.")
        return
    _log("\n[WARN] Alpha extraction is incomplete — the key field or cell")
    _log("       isolation failed:")
    for finding in findings:
        _log(f"       - {finding}")
    # A field recovered as haze is an off-key ground, not a panel: keep the
    # measured-border rerun advice for it instead of the panel verdict.
    hazy = any("semi-transparent" in finding for finding in findings)
    panel_notices = [] if hazy else [n for n in (notices or []) if "backing panel" in n]
    for notice in panel_notices:
        _log(f"       - {notice}")
    if panel_notices:
        _log("       Cells painted as panels or cards keep their own ground "
             "inside the key gutters: no --bg/--tolerance rerun on the outer "
             "key can remove them. Regenerate with each element alone on the "
             "key, or key each cell on its measured inner ground.")
        return
    _log("       Fix: regenerate with one genuinely flat ground and keep every "
         "element/effect")
    _log("       inside its cell with a clear key-only gutter, or rerun with an "
         "explicit")
    _log("       --bg <hex> and a larger --tolerance; use --inset when a drawn "
         "outer gutter is isolated from every element, or when the model drew "
         "grid lines between cells (--inset 0.02, or H,V for wide cells).")
    if sheet_border is not None:
        dominant, drift, outlier = sheet_border
        hex_bg = "#{:02X}{:02X}{:02X}".format(*dominant)
        _log(
            "       Measured outer 1% border/gutter: "
            f"dominant {hex_bg}; key spread {drift}; farthest pixel {outlier} "
            "from the key."
        )
        if outlier > _KEY_DRIFT_MAX_TOLERANCE:
            _log(
                "       The gutter holds pixels far from the key: content or an "
                "effect crosses it. Regenerate with a clear key-only gutter; a "
                "larger --tolerance would eat into the elements."
            )
        elif (
            outlier <= tolerance
            and any("content reaches the" in finding for finding in findings)
            and not any("boundary pixels stayed opaque" in finding for finding in findings)
        ):
            # The key itself passed at this tolerance; only element tips
            # crossed a gutter. When the farthest gutter pixel exceeds the
            # tolerance the branch below still offers the rerun instead.
            _log(
                "       Content crosses a cell edge: no --bg/--tolerance rerun "
                "can separate it. Regenerate with a wider key-only gutter "
                "(each element about 65% of its cell, at least 10% key on "
                "every side, tips and effects included)."
            )
        else:
            pure = _nearest_pure_key(dominant)
            if pure is not None:
                # A pure key enables despill and soft-alpha recovery; keep it
                # and widen the tolerance by the measured drift instead.
                pure_rgb, pure_distance = pure
                hex_bg = "#{:02X}{:02X}{:02X}".format(*pure_rgb)
                drift += pure_distance
                outlier += pure_distance
            suggested_tolerance = max(
                tolerance, drift, outlier + _KEY_DRIFT_MARGIN
            )
            _log(
                "       Suggested rerun: "
                f"--bg {hex_bg} --tolerance {suggested_tolerance}"
            )


def slice_sheet(
    sheet_path: Path,
    rows: int,
    cols: int,
    output_dir: Path,
    *,
    names: Optional[list[str]] = None,
    prefix: Optional[str] = None,
    inset: float | tuple[float, float] = 0.0,
    trim: bool = False,
    alpha: bool = False,
    strict_alpha: bool = False,
    bg: Optional[tuple[int, int, int]] = None,
    tolerance: int = 18,
    _auto_retry: bool = True,
) -> list[Path]:
    """Slice `sheet_path` into rows*cols element PNGs under `output_dir`.

    Returns the list of written file paths (row-major order). When `names` is
    given it must hold exactly rows*cols entries — a mismatch is an error so an
    automated run never silently drops cells. Each name must be a bare filename.
    """
    total_cells = rows * cols
    inset_x, inset_y = inset if isinstance(inset, tuple) else (inset, inset)
    if strict_alpha and not alpha:
        raise ValueError("strict_alpha requires alpha=True")
    if names is not None and len(names) != total_cells:
        raise ValueError(
            f"--names has {len(names)} entries but the {rows}x{cols} grid has "
            f"{total_cells} cells; provide exactly one name per cell"
        )
    safe_names = [_safe_basename(n) for n in names] if names else None
    if safe_names:
        seen_outputs: set[str] = set()
        for name in safe_names:
            output_name = name if Path(name).suffix else f"{name}.png"
            normalized_output = output_name.casefold()
            if normalized_output in seen_outputs:
                raise ValueError(
                    f"--names repeats output filename {output_name!r} "
                    "(case-insensitive)"
                )
            seen_outputs.add(normalized_output)
    if alpha and safe_names:
        for name in safe_names:
            suffix = Path(name).suffix.lower()
            if suffix and suffix != ".png":
                raise ValueError(f"--alpha requires .png output names, got {name!r}")

    with Image.open(sheet_path) as source:
        with ImageOps.exif_transpose(source) as oriented:
            normalized = normalize_grayscale_depth(oriented, source_format=source.format)
            try:
                sheet = normalized.convert("RGBA")
            finally:
                if normalized is not oriented:
                    normalized.close()
    sw, sh = sheet.size
    native_alpha = (trim or alpha) and (
        sheet.getchannel("A").getextrema()[0] < _NATIVE_ALPHA_FLOOR
    )
    uneven_sheet = (
        (trim or alpha) and not native_alpha
        and _sheet_keys_by_dominance(sheet, bg)
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    stem = sheet_path.stem
    name_prefix = _safe_basename(prefix) if prefix else f"{stem}_"
    prepared: list[tuple[int, int, Image.Image, Path]] = []
    written: list[Path] = []
    findings: list[str] = []
    notices: list[str] = []
    native_boxes: Optional[list[list[tuple[int, int, int, int]]]] = None
    if native_alpha:
        notices.append(
            "the sheet carries its own transparency; --trim/--alpha use it"
            + (" and ignore --bg" if bg is not None else "")
        )
        native_mask = sheet.getchannel("A").point(
            lambda value: 255 if value >= _NATIVE_ALPHA_FLOOR else 0
        )
        native_boxes, snapped_dividers = _native_alpha_cell_boxes(native_mask, rows, cols)
        if snapped_dividers:
            notices.append(
                f"snapped {snapped_dividers} interior grid divider(s) to "
                "transparent gutter(s)"
            )

    idx = 0
    for r in range(rows):
        for c in range(cols):
            if native_boxes is not None:
                box = native_boxes[r][c]
            else:
                # Integer cell box via per-index rounding to avoid drift.
                x0, x1 = round(c * sw / cols), round((c + 1) * sw / cols)
                y0, y1 = round(r * sh / rows), round((r + 1) * sh / rows)
                box = (x0, y0, x1, y1)
            box = _inset_cell_box(box, inset_x, inset_y)
            cell = sheet.crop(box)

            trim_mask: Optional[Image.Image] = None
            alpha_mask: Optional[Image.Image] = None
            keyed_rgb: Optional[Image.Image] = None
            bbox = None
            if native_alpha:
                alpha_mask = cell.getchannel("A")
                trim_mask = native_mask.crop(box)
                bbox = trim_mask.getbbox()
                if bbox is None:
                    hint = _transposed_grid_hint(native_mask, rows, cols, inset_x, inset_y)
                    raise ValueError(
                        f"cell ({r},{c}) is fully transparent; no element was sliced"
                        + (f". {hint}" if hint else "")
                    )
                touched_edges = _touched_edges(bbox, cell.size) if trim else []
                if touched_edges:
                    findings.append(
                        f"cell ({r},{c}): content reaches the "
                        f"{'/'.join(touched_edges)} cell edge(s) (native transparency)"
                    )
                if trim:
                    bbox = _native_alpha_trim_bbox(alpha_mask, bbox)
            elif trim or alpha:
                cell_bg = bg if bg is not None else _sample_bg(cell, tolerance)
                cell_notices: list[str] = []
                trim_mask, alpha_mask, keyed_rgb, diff = _content_masks(
                    cell, cell_bg, tolerance, cell_notices, uneven_sheet
                )
                notices.extend(
                    f"cell ({r},{c}): {notice}" for notice in cell_notices
                )
                bbox = trim_mask.getbbox()
                if bbox is None:
                    raise ValueError(f"cell ({r},{c}) is all background; no element was sliced")
                findings.extend(_keying_findings(
                    f"cell ({r},{c})", cell.size, bbox, alpha_mask, cell_bg,
                    trim=trim, alpha=alpha, trim_mask=trim_mask, diff=diff,
                    notices=notices,
                ))
                if strict_alpha:
                    haze = _haze_finding(
                        f"cell ({r},{c})", alpha_mask, bbox, cell_bg,
                        cell=cell, tolerance=tolerance, uneven=bool(cell_notices),
                    )
                    if haze:
                        findings.append(haze)

            if trim and trim_mask is not None and alpha_mask is not None and bbox is not None:
                cell = cell.crop(bbox)
                alpha_mask = alpha_mask.crop(bbox)
                if keyed_rgb is not None:
                    keyed_rgb = keyed_rgb.crop(bbox)

            if alpha and alpha_mask is not None:
                if keyed_rgb is not None:
                    cell = keyed_rgb.convert("RGBA")
                cell.putalpha(alpha_mask)

            if safe_names:
                out_name = safe_names[idx]
                if not Path(out_name).suffix:
                    out_name += ".png"
            else:
                out_name = f"{name_prefix}{idx + 1:02d}.png"
            out_path = output_dir / out_name
            prepared.append((r, c, cell, out_path))
            idx += 1

    if findings:
        # When every finding is measured key noise or drift (never content on
        # an edge), the tool already knows the tolerance that clears it: apply
        # it once instead of asking for the same command again.
        suggested = [
            int(match.group(1))
            for finding in findings
            for match in [re.search(r"rerun with --tolerance (\d+)", finding)]
            if match is not None
        ]
        if (
            strict_alpha
            and _auto_retry
            and len(suggested) == len(findings)
        ):
            retry_tolerance = max(suggested)
            _log(
                f"[WARN] strict alpha: all {len(findings)} finding(s) are key noise; "
                f"auto-retrying once with --tolerance {retry_tolerance} (measured)"
            )
            return slice_sheet(
                sheet_path, rows, cols, output_dir,
                names=names, prefix=prefix, inset=inset, trim=trim, alpha=alpha,
                strict_alpha=strict_alpha, bg=bg, tolerance=retry_tolerance,
                _auto_retry=False,
            )
        sheet_border = (
            _sample_sheet_border(sheet)
            if (strict_alpha and not native_alpha)
            else None
        )
        grid_hint = (
            _transposed_grid_hint(native_mask, rows, cols, inset_x, inset_y)
            if native_alpha else ""
        )
        _log_keying_findings(
            findings,
            sheet_border=sheet_border,
            tolerance=tolerance,
            notices=notices,
            native_alpha=native_alpha,
            grid_hint=grid_hint,
        )
        if strict_alpha:
            if native_alpha:
                raise ValueError(
                    "strict alpha validation found content reaching a cell edge "
                    "on a natively transparent sheet; no output files were written"
                    + (f". {grid_hint}" if grid_hint else "")
                )
            raise ValueError(
                "strict alpha validation found incomplete background keying; "
                "no output files were written"
            )
        if grid_hint:
            notices.append(grid_hint)

    for notice in notices:
        _log(f"[WARN] {notice}")

    source_path = sheet_path.resolve()
    for _, _, _, out_path in prepared:
        if out_path.is_symlink():
            raise ValueError(
                f"output is a symlink: {out_path}; "
                "remove the output symlink or choose unused --names before rerunning; "
                "no output files were written"
            )
        if out_path.resolve() == source_path or (
            out_path.exists() and out_path.samefile(sheet_path)
        ):
            raise ValueError(
                f"output would overwrite the source sheet: {out_path}; "
                "choose unused --names, a different --prefix, or a different --output directory; "
                "no output files were written"
            )

    for r, c, cell, out_path in prepared:
        cell.save(out_path)
        written.append(out_path)
        _log(f"[OK] cell ({r},{c}) -> {out_path.name}  ({cell.width}x{cell.height})")

    if len(written) != total_cells:
        raise ValueError(f"sliced {len(written)} elements but expected {total_cells}")

    from svg_quality.image_references import record_project_image_sources

    record_project_image_sources(
        output_dir,
        [
            {
                "filename": out_path.name,
                "provider": "slice_images",
                "generated_by": "slice_images.py",
                "source_sheet": sheet_path.name,
                "grid": f"{rows}x{cols}",
                "attribution_required": False,
            }
            for out_path in written
        ],
    )
    return written


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(
        description="Slice an AI illustration sheet into individual element images.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python3 scripts/slice_images.py projects/demo/images/illus_sheet.png --grid 2x3
  python3 scripts/slice_images.py projects/demo/images/illus_sheet.png --grid 2x3 \\
      --names team,product,customer,growth,risk,vision --trim --alpha \\
      --bg "#00FF00" --strict-alpha
""",
    )
    parser.add_argument("sheet", help="Path to the generated illustration sheet image")
    parser.add_argument("--grid", required=True, help="Grid as ROWSxCOLS (2x3 = 2 rows x 3 columns)")
    parser.add_argument(
        "-o", "--output", default=None,
        help="Output directory (default: the sheet's own directory)",
    )
    parser.add_argument(
        "--names", default=None,
        help="Comma-separated element names, row-major (extension optional). "
             "Must provide exactly rows*cols bare filenames.",
    )
    parser.add_argument(
        "--prefix", default=None,
        help="Filename prefix when --names is absent (default: '<sheet-stem>_')",
    )
    parser.add_argument(
        "--inset", type=str, default="0",
        help=(
            "Trim each cell inward by this fraction (0-0.49) to drop gutters: "
            "one value for every side, or H,V (e.g. 0.01,0.03) when wide cells "
            "only need the horizontal grid line trimmed"
        ),
    )
    parser.add_argument(
        "--trim", action="store_true",
        help="Tight-crop each cell to its content bounding box",
    )
    parser.add_argument(
        "--alpha", action="store_true",
        help="Make the (flat) background transparent in each element",
    )
    parser.add_argument(
        "--strict-alpha", action="store_true",
        help="Fail without writing outputs when --alpha validation finds incomplete keying",
    )
    parser.add_argument(
        "--bg", default=None,
        help="Background hex color for --trim/--alpha; an exact pure red/green/blue "
             "key enables despill and soft-alpha recovery, skipping opaque "
             "foreground pixels of a key-like hue (default: auto-sample)",
    )
    parser.add_argument(
        "--tolerance", type=int, default=18,
        help="Maximum per-channel color distance treated as background for --trim/--alpha "
             "(default: 18)",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """Run the CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    sheet_path = Path(args.sheet)
    if not sheet_path.exists():
        print(f"[ERROR] Sheet not found: {sheet_path}", file=sys.stderr)
        return 1

    try:
        rows, cols = parse_grid(args.grid)
        bg = parse_hex(args.bg) if args.bg else None
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    try:
        inset = parse_inset(args.inset)
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    if not 0 <= args.tolerance <= 255:
        print("[ERROR] --tolerance must be in [0, 255]", file=sys.stderr)
        return 1
    if args.strict_alpha and not args.alpha:
        print("[ERROR] --strict-alpha requires --alpha", file=sys.stderr)
        return 1

    names = [n.strip() for n in args.names.split(",") if n.strip()] if args.names else None
    output_dir = Path(args.output) if args.output else sheet_path.parent

    try:
        written = slice_sheet(
            sheet_path, rows, cols, output_dir,
            names=names, prefix=args.prefix, inset=inset,
            trim=args.trim, alpha=args.alpha, strict_alpha=args.strict_alpha,
            bg=bg, tolerance=args.tolerance,
        )
    except (OSError, ValueError) as exc:
        print(f"[ERROR] Slicing failed: {exc}", file=sys.stderr)
        return 1

    _log(f"\n[DONE] Wrote {len(written)} element(s) to {output_dir}")
    for p in written:
        print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
