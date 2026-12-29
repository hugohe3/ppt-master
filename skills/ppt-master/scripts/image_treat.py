#!/usr/bin/env python3
"""
PPT Master - Image Treatment

Create a non-destructive PNG or opaque JPEG derivative from one project-local
bitmap. Record its lineage and any inherited web provenance in images/image_sources.json.

Usage:
    python3 scripts/image_treat.py <project_path> <source> --output <filename.png> [options]

Examples:
    python3 scripts/image_treat.py projects/demo hero.jpg --output banner.png \
        --crop-aspect 920x228 --focal 0.5,0.25 --fit 920x228
    python3 scripts/image_treat.py projects/demo hero.jpg --output hero_soft.png --blur 12
    python3 scripts/image_treat.py projects/demo hero.jpg --output hero_duotone.png \
        --contrast 1.1 --duotone "#14213D" "#FCA311"
    python3 scripts/image_treat.py projects/demo hero.jpg --output cover.png \
        --canvas-extend "16:9:#161614:right" --edge-fade "left:#161614:0.35-0.68"

Dependencies:
    NumPy, Pillow and project image-search dependencies

After EXIF orientation, treatments run in this fixed order:
focal crop -> brightness -> contrast -> warmth -> tint -> desaturate/grayscale/duotone
-> blur -> canvas-extend -> edge-fade (in argument order) -> vignette -> fit.
The crop takes the largest matching rectangle to the nearest pixel without
resampling. Canvas extension keeps the whole image. Fit only downscales.
"""

from __future__ import annotations

import argparse
import copy
import math
import os
import re
import shutil
import sys
import tempfile
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from io import BytesIO
from operator import mul
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import (
    Image,
    ImageCms,
    ImageEnhance,
    ImageFilter,
    ImageOps,
    UnidentifiedImageError,
)


_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from image_normalization import normalize_grayscale_depth  # noqa: E402

configure_utf8_stdio()


_HEX_COLOR_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")
_SIDES = {"left", "right", "top", "bottom"}


def _read_sources_manifest(path: Path) -> dict:
    from image_search import _read_existing_manifest

    return _read_existing_manifest(path)


def _write_sources_manifest(path: Path, item: dict) -> Path:
    from image_search import write_sources_manifest

    return write_sources_manifest(path, item, replace_existing=False)


def _finite_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise argparse.ArgumentTypeError("value must be finite")
    return number


def _nonnegative_float(value: str) -> float:
    number = _finite_float(value)
    if number < 0:
        raise argparse.ArgumentTypeError("value must be greater than or equal to 0")
    return number


def _positive_float(value: str) -> float:
    number = _finite_float(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("value must be greater than 0")
    return number


def _unit_float(value: str) -> float:
    number = _finite_float(value)
    if not 0 <= number <= 1:
        raise argparse.ArgumentTypeError("value must be between 0 and 1")
    return number


def _strength(value: str) -> float:
    number = _finite_float(value)
    if not 0 < number <= 1:
        raise argparse.ArgumentTypeError("strength must be greater than 0 and at most 1")
    return number


def _warmth(value: str) -> float:
    number = _finite_float(value)
    if not -1 <= number <= 1:
        raise argparse.ArgumentTypeError("warmth must be between -1 and 1")
    return number


_FIT_RE = re.compile(r"^(\d+)x(\d+)$")


def _fit_box(value: str) -> tuple[int, int]:
    match = _FIT_RE.fullmatch(value.strip().lower())
    if match is None:
        raise argparse.ArgumentTypeError("fit box must be WIDTHxHEIGHT in pixels, e.g. 920x228")
    width, height = int(match.group(1)), int(match.group(2))
    if width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError("fit box dimensions must be positive")
    return width, height


def _crop_aspect(value: str) -> Fraction:
    text = value.strip().lower()
    if _FIT_RE.fullmatch(text):
        parts = text.split("x")
    elif re.fullmatch(r"[\d.]+\s*:\s*[\d.]+", text):
        parts = text.split(":")
    else:
        raise argparse.ArgumentTypeError("expected W:H or WxH, e.g. 1.5:1 or 920x228")
    try:
        width, height = (Fraction(Decimal(part.strip())) for part in parts)
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid aspect ratio '{value}'. Expected W:H or WxH with positive numbers."
        ) from exc
    if width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError(
            f"Invalid aspect ratio '{value}'. Both sides must be positive."
        )
    return width / height


def _focal(value: str) -> tuple[float, float]:
    parts = value.split(",")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError("expected FX,FY, e.g. 0.5,0.5")
    return _unit_float(parts[0]), _unit_float(parts[1])


def _hex_color(value: str) -> str:
    match = _HEX_COLOR_RE.fullmatch(value)
    if match is None:
        raise argparse.ArgumentTypeError("color must be #RRGGBB or RRGGBB")
    return f"#{match.group(1).upper()}"


def _color(value: str, *, allow_transparent: bool = False) -> str:
    if allow_transparent and value == "transparent":
        return value
    if not value.startswith("#") or not _HEX_COLOR_RE.fullmatch(value):
        expected = "#RRGGBB or transparent" if allow_transparent else "#RRGGBB"
        raise argparse.ArgumentTypeError(f"expected {expected}, got {value!r}")
    return value.upper()


def _tint(value: str) -> tuple[str, float]:
    color, separator, strength = value.partition(":")
    if not separator:
        raise argparse.ArgumentTypeError("expected #RRGGBB:STRENGTH")
    return _color(color), _strength(strength)


def _edge_fade(value: str) -> tuple[str, str, float, float]:
    parts = value.split(":")
    if len(parts) != 3 or parts[0].lower() not in _SIDES:
        raise argparse.ArgumentTypeError("expected left/right/top/bottom:TARGET:SPAN or SIDE:TARGET:START-END")
    side, target, distances = parts
    # A minus sign in a scientific exponent is part of the number.
    bounds = re.split(r"(?<![eE])-", distances)
    if len(bounds) == 1:
        bounds.insert(0, "0")
    if len(bounds) != 2:
        raise argparse.ArgumentTypeError("expected SPAN or START-END")
    start, end = map(_unit_float, bounds)
    if start >= end:
        raise argparse.ArgumentTypeError("expected 0 <= START < END <= 1")
    return side.lower(), _color(target, allow_transparent=True), start, end


def _canvas_extend(value: str) -> tuple[Fraction | tuple[int, int], str, str]:
    parts = value.split(":")
    if "x" in parts[0].lower():
        size = _fit_box(parts[0])
        rest = parts[1:]
    else:
        size = _crop_aspect(":".join(parts[:2]))
        rest = parts[2:]
    if len(rest) not in (1, 2):
        raise argparse.ArgumentTypeError("expected WxH:BACKGROUND[:ALIGN] or W:H:BACKGROUND[:ALIGN]")
    align = rest[1] if len(rest) == 2 else "center"
    if align not in _SIDES and align != "center":
        raise argparse.ArgumentTypeError("align must be left, right, top, bottom or center")
    return size, _color(rest[0], allow_transparent=True), align


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Create a project-local PNG or opaque JPEG derivative. Processing order:\n"
            "focal crop -> brightness -> contrast -> warmth -> tint -> desaturate/grayscale/duotone\n"
            "-> blur -> canvas-extend -> edge-fade -> vignette -> fit.\n"
            "Warmth and tint cannot be used with grayscale or duotone."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("project_path", help="Project root containing an images/ directory.")
    parser.add_argument(
        "source",
        help="Existing bare bitmap filename under <project_path>/images (no path components).",
    )
    parser.add_argument(
        "--output",
        required=True,
        help=(
            "New bare .png filename under <project_path>/images (or .jpg for an "
            "opaque photograph). Existing files are never replaced."
        ),
    )
    parser.add_argument(
        "--crop-aspect",
        type=_crop_aspect,
        metavar="SPEC",
        help=(
            "Crop the largest rectangle at W:H or WxH (16:9, 1.5:1, 920x228), "
            "rounded to whole pixels without resizing. Use --fit to downscale."
        ),
    )
    parser.add_argument(
        "--focal",
        type=_focal,
        metavar="FX,FY",
        help=(
            "Anchor --crop-aspect from left to right and top to bottom "
            "(each 0..1, default 0.5,0.5). Requires --crop-aspect."
        ),
    )
    parser.add_argument(
        "--cutout",
        nargs="?",
        const="auto",
        choices=("auto", "studio", "soft"),
        default=None,
        help=(
            "Extract a transparent RGBA foreground cutout (requires .png output). "
            "'auto' uses optional rembg when installed, else built-in studio matting; "
            "'studio' and 'soft' run deterministic perceptual border segmentation with "
            "a fail-closed edge quality gate."
        ),
    )
    parser.add_argument(
        "--cutout-bg",
        type=_hex_color,
        default=None,
        metavar="#RRGGBB",
        help="Optional explicit backdrop color for --cutout (auto-estimated from border when omitted).",
    )
    parser.add_argument(
        "--cutout-tolerance",
        type=_positive_float,
        metavar="DELTA",
        help="Perceptual Lab distance threshold for --cutout (default 24).",
    )
    parser.add_argument(
        "--cutout-holes",
        action="store_true",
        help="Also knock out interior closed backdrop pockets matching the studio ground (requires --cutout).",
    )
    parser.add_argument(
        "--cutout-trim",
        action="store_true",
        help="Tight-crop the resulting transparent cutout to its visible subject bounds (requires --cutout).",
    )
    parser.add_argument(
        "--brightness",
        type=_positive_float,
        help="Brightness factor greater than 0; 1 is unchanged.",
    )
    parser.add_argument(
        "--contrast",
        type=_positive_float,
        help="Contrast factor greater than 0; 1 is unchanged.",
    )
    parser.add_argument(
        "--warmth", type=_warmth, metavar="DELTA",
        help="Shift midtones from cooler (-1) to warmer (+1). 0 is unchanged.",
    )
    parser.add_argument(
        "--tint", type=_tint, metavar="SPEC",
        help="Blend toward #RRGGBB:STRENGTH (0 < strength <= 1).",
    )
    tone_group = parser.add_mutually_exclusive_group()
    tone_group.add_argument(
        "--desaturate",
        type=_unit_float,
        help="Remove this fraction of color (0..1); 1 is grayscale.",
    )
    tone_group.add_argument(
        "--grayscale",
        action="store_true",
        help="Convert RGB content to grayscale while preserving any alpha mask.",
    )
    tone_group.add_argument(
        "--duotone",
        nargs=2,
        type=_hex_color,
        metavar=("SHADOW", "HIGHLIGHT"),
        help="Map sRGB luminance between two sRGB #RRGGBB colors.",
    )
    parser.add_argument(
        "--blur",
        type=_nonnegative_float,
        help="Gaussian blur radius greater than or equal to 0; 0 is unchanged.",
    )
    parser.add_argument(
        "--canvas-extend", type=_canvas_extend, metavar="SPEC",
        help=(
            "Pad to W:H (exact ratio) or fit inside WxH (pixels) without cropping or enlarging. "
            "Use SIZE:BACKGROUND[:ALIGN], e.g. 16:9:#161614:right or 1280x720:transparent. "
            "Align left, right, top, bottom or center (default)."
        ),
    )
    parser.add_argument(
        "--edge-fade", type=_edge_fade, action="append", default=[], metavar="SPEC",
        help=(
            "Fade inward from left, right, top or bottom toward #RRGGBB or transparent. "
            "Use SIDE:TARGET:START-END or SIDE:TARGET:SPAN (0..1). Repeat in compositing order."
        ),
    )
    parser.add_argument(
        "--vignette", type=_strength, metavar="STRENGTH",
        help="Darken the outer ellipse (0 < strength <= 1), preserving alpha.",
    )
    parser.add_argument(
        "--fit",
        type=_fit_box,
        default=None,
        metavar="WxH",
        help=(
            "Downscale the resulting image to fit inside WIDTHxHEIGHT pixels, "
            "preserving aspect ratio and alpha. These are maximum dimensions. "
            "Never upscales."
        ),
    )
    return parser


def _validate_bare_filename(value: str, *, field_name: str) -> str:
    if (
        not value.strip()
        or value in {".", ".."}
        or "/" in value
        or "\\" in value
        or ":" in value
        or Path(value).is_absolute()
    ):
        raise ValueError(
            f"{field_name} must be a bare filename without path components: {value!r}"
        )
    return value


def _assert_output_absent(output_path: Path) -> None:
    for child in output_path.parent.iterdir():
        if child.name.casefold() == output_path.name.casefold():
            raise ValueError(f"output already exists or conflicts by casing: {child}")


def _resolve_paths(project_value: str, source_name: str, output_name: str) -> tuple[Path, Path, Path]:
    source_name = _validate_bare_filename(source_name, field_name="source")
    output_name = _validate_bare_filename(output_name, field_name="output")
    if Path(output_name).suffix.casefold() not in {".png", ".jpg", ".jpeg"}:
        raise ValueError("output must use the .png extension, or .jpg for an opaque photographic derivative")
    if source_name.casefold() == output_name.casefold():
        raise ValueError("output must differ from source, including filename casing")

    project_input = Path(project_value).expanduser()
    try:
        project_path = project_input.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"project path does not resolve safely: {project_input} ({exc})") from exc
    if not project_path.is_dir():
        raise ValueError(f"project path is not a directory: {project_path}")

    images_link = project_path / "images"
    if images_link.is_symlink():
        raise ValueError(f"project images directory must not be a symlink: {images_link}")
    if not images_link.is_dir():
        raise ValueError(f"project images directory does not exist: {images_link}")
    images_path = images_link.resolve(strict=True)
    if images_path.parent != project_path:
        raise ValueError(f"project images directory escapes the project root: {images_link}")

    source_link = images_path / source_name
    if source_link.is_symlink():
        raise ValueError(f"source must not be a symlink: {source_link}")
    try:
        source_path = source_link.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"source does not resolve safely: {source_link} ({exc})") from exc
    if source_path.parent != images_path or not source_path.is_file():
        raise ValueError(f"source must be a file directly under project images/: {source_link}")

    output_path = images_path / output_name
    _assert_output_absent(output_path)
    if output_path.exists() or output_path.is_symlink():
        raise ValueError(f"output already exists: {output_path}")
    if output_path.parent.resolve() != images_path:
        raise ValueError(f"output escapes the project images directory: {output_path}")

    return images_path, source_path, output_path


def _treatment_plan(args: argparse.Namespace) -> list[dict]:
    plan: list[dict] = []
    if args.crop_aspect is not None:
        ratio = args.crop_aspect
        plan.append({
            "operation": "crop_aspect",
            "aspect": f"{ratio.numerator}:{ratio.denominator}",
            "focal": args.focal,
        })
    if args.cutout is not None:
        entry: dict = {"operation": "cutout", "mode": args.cutout}
        if args.cutout_bg is not None:
            entry["bg"] = args.cutout_bg
        if args.cutout_tolerance != 24.0:
            entry["tolerance"] = args.cutout_tolerance
        if args.cutout_holes:
            entry["remove_holes"] = True
        if args.cutout_trim:
            entry["trim"] = True
        plan.append(entry)
    if args.brightness is not None and args.brightness != 1:
        plan.append({"operation": "brightness", "factor": args.brightness})
    if args.contrast is not None and args.contrast != 1:
        plan.append({"operation": "contrast", "factor": args.contrast})
    if args.warmth:
        plan.append({"operation": "warmth", "delta": args.warmth})
    if args.tint is not None:
        color, strength = args.tint
        plan.append({"operation": "tint", "color": color, "strength": strength})
    if args.desaturate is not None and args.desaturate > 0:
        plan.append({"operation": "desaturate", "amount": args.desaturate})
    elif args.grayscale:
        plan.append({"operation": "grayscale"})
    elif args.duotone is not None:
        plan.append(
            {
                "operation": "duotone",
                "shadow": args.duotone[0],
                "highlight": args.duotone[1],
            }
        )
    if args.blur is not None and args.blur > 0:
        plan.append({"operation": "blur", "radius": args.blur})
    if args.canvas_extend is not None:
        size, background, align = args.canvas_extend
        if isinstance(size, Fraction):
            dimensions = {"aspect": f"{size.numerator}:{size.denominator}"}
        else:
            dimensions = {"width": size[0], "height": size[1]}
        plan.append({
            "operation": "canvas_extend", **dimensions, "background": background, "align": align,
        })
    for side, target, start, end in args.edge_fade:
        plan.append({
            "operation": "edge_fade", "side": side, "target": target, "start": start, "end": end,
        })
    if args.vignette is not None:
        plan.append({"operation": "vignette", "strength": args.vignette})
    if args.fit is not None:
        plan.append({"operation": "fit", "width": args.fit[0], "height": args.fit[1]})
    if not plan:
        raise ValueError(
            "select at least one effective treatment; identity values such as "
            "--brightness 1, --warmth 0, --desaturate 0, or --blur 0 do not change the image"
        )
    return plan


def _crop_box(
    width: int, height: int, aspect: Fraction, focal: tuple[float, float],
) -> tuple[int, int, int, int]:
    """Keep the limiting edge and anchor the remaining span to whole pixels."""
    if width > height * aspect:
        crop_width = max(1, round(height * aspect))
        left = round((width - crop_width) * focal[0])
        return left, 0, left + crop_width, height
    crop_height = max(1, round(width / aspect))
    top = round((height - crop_height) * focal[1])
    return 0, top, width, top + crop_height


def _validate_blur_radius(radius: Optional[float], width: int, height: int) -> None:
    if radius is None or radius <= 0:
        return
    effective_maximum = max(width, height)
    if radius > effective_maximum:
        raise ValueError(
            f"blur radius {radius:g} exceeds the effective maximum "
            f"{effective_maximum} for a {width}x{height} image; choose --blur "
            f"at or below {effective_maximum}"
        )


def _convert_duotone_source_to_srgb(image: Image.Image) -> tuple[Image.Image, bytes]:
    output_profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    output_icc = output_profile.tobytes()
    source_icc = image.info.get("icc_profile")
    if not source_icc:
        return image.convert("RGB"), output_icc
    if not isinstance(source_icc, bytes):
        raise ValueError(
            "source ICC profile has an unsupported representation; convert the "
            "source to sRGB or remove the invalid profile, then retry"
        )
    try:
        input_profile = ImageCms.ImageCmsProfile(BytesIO(source_icc))
        converted = ImageCms.profileToProfile(
            image,
            input_profile,
            output_profile,
            outputMode="RGB",
        )
    except (ImageCms.PyCMSError, OSError, TypeError, ValueError) as exc:
        raise ValueError(
            "source ICC profile is invalid or incompatible with the image mode; "
            "convert the source to sRGB or remove the invalid profile, then retry"
        ) from exc
    if converted is None:
        raise RuntimeError("ICC conversion did not produce an image")
    return converted, output_icc


def _has_alpha(image: Image.Image, *, keep_opaque: bool = False) -> bool:
    if keep_opaque:
        return "A" in image.getbands() or "transparency" in image.info
    if "A" in image.getbands():
        with image.getchannel("A") as alpha:
            return alpha.getextrema()[0] < 255
    if "transparency" in image.info:
        with image.convert("RGBA") as rgba:
            return rgba.getextrema()[3][0] < 255
    return False


def _adjust_contrast(rgb: Image.Image, alpha: Image.Image | None, factor: float) -> Image.Image:
    """Use the visible luminance mean as the contrast pivot."""
    if alpha is None:
        return ImageEnhance.Contrast(rgb).enhance(factor)
    weights = alpha.tobytes()
    coverage = sum(weights)
    if not coverage:
        return rgb
    with ImageOps.grayscale(rgb) as luminance:
        mean = sum(map(mul, luminance.tobytes(), weights)) / coverage
    with Image.new("RGB", rgb.size, (int(mean + 0.5),) * 3) as pivot:
        return Image.blend(pivot, rgb, factor)


def _adjust_warmth(rgb: Image.Image, delta: float) -> Image.Image:
    """Shift red and blue by up to 10% of full scale, tapering to zero at black and white."""
    levels = np.arange(256)
    c = levels / 255
    shift = 0.10 * 255 * delta * 4 * c * (1 - c)
    table = np.concatenate((levels + shift, levels, levels - shift))
    return rgb.point(np.rint(table).astype(np.uint8).tolist())


def _blur_visible(rgb: Image.Image, alpha: Image.Image | None, radius: float) -> Image.Image:
    """Blur premultiplied color and coverage together, then restore straight RGB."""
    blur = ImageFilter.GaussianBlur(radius=radius)
    if alpha is None:
        return rgb.filter(blur)
    with rgb.convert("RGBA") as rgba:
        rgba.putalpha(alpha)
        with rgba.convert("RGBa") as premultiplied, premultiplied.filter(blur) as blurred:
            with blurred.convert("RGBA") as normalized:
                return normalized.convert("RGB")


def _fit_inside(image: Image.Image, box: tuple[int, int]) -> Image.Image:
    width, height = image.size
    if width <= box[0] and height <= box[1]:
        return image
    scale = min(box[0] / width, box[1] / height)
    size = max(1, round(width * scale)), max(1, round(height * scale))
    # Pillow resamples RGBA through premultiplied RGBa for non-nearest filters.
    return image.resize(size, Image.Resampling.LANCZOS)


def _extend_canvas(
    image: Image.Image, size: Fraction | tuple[int, int], background: str, align: str,
) -> Image.Image:
    if isinstance(size, Fraction):
        # Only integer multiples of the reduced ratio match it exactly.
        w, h = size.numerator, size.denominator
        multiple = max((image.width + w - 1) // w, (image.height + h - 1) // h)
        width, height = w * multiple, h * multiple
    else:
        width, height = size
    if Image.MAX_IMAGE_PIXELS and width * height > Image.MAX_IMAGE_PIXELS:
        raise ValueError("--canvas-extend exceeds Pillow's pixel limit. Use a smaller size or simpler ratio.")
    image = _fit_inside(image, (width, height))
    dx, dy = width - image.width, height - image.height
    x = {"left": 0, "right": dx}.get(align, dx // 2)
    y = {"top": 0, "bottom": dy}.get(align, dy // 2)
    if background == "transparent":
        canvas = Image.new("RGBA", (width, height))
    else:
        canvas = Image.new(image.mode, (width, height), background)
    if image.mode == "RGBA":
        canvas.alpha_composite(image, (x, y))
    else:
        canvas.paste(image, (x, y))
    return canvas


def _smoothstep(values: np.ndarray, start: float, end: float) -> np.ndarray:
    t = (np.clip(values, start, end) - start) / (end - start)
    return t * t * (3 - 2 * t)


def _fade_edge(image: Image.Image, side: str, target: str, start: float, end: float) -> Image.Image:
    horizontal = side in {"left", "right"}
    distance = np.linspace(0, 1, image.width if horizontal else image.height)
    if side in {"right", "bottom"}:
        distance = distance[::-1]
    keep = _smoothstep(distance, start, end)
    keep = keep[None, :] if horizontal else keep[:, None]
    if target == "transparent":
        alpha = np.asarray(image.getchannel("A")) if image.mode == "RGBA" else 255
        faded = np.rint(alpha * keep).astype(np.uint8)
        image.putalpha(Image.fromarray(np.broadcast_to(faded, (image.height, image.width))))
        return image

    strip = Image.fromarray(np.rint(255 * (1 - keep)).astype(np.uint8))
    mask = strip.resize(image.size, Image.Resampling.NEAREST)
    if image.mode == "RGB":
        image.paste(target, (0, 0, *image.size), mask)
        return image
    with Image.new("RGBA", image.size, target) as overlay:
        overlay.putalpha(mask)
        return Image.alpha_composite(image, overlay)


def _apply_vignette(image: Image.Image, strength: float) -> Image.Image:
    # Sample both edges symmetrically at +/- one radius. A single pixel is centered.
    def axis(length: int) -> np.ndarray:
        return np.linspace(-1, 1, length, dtype=np.float32) if length > 1 else np.zeros(1)

    radius = np.hypot(axis(image.height)[:, None], axis(image.width))
    factor = 1 - strength * _smoothstep(radius, 0.55, 1.414)
    pixels = np.array(image)
    for channel in range(3):
        pixels[..., channel] = np.rint(pixels[..., channel] * factor)
    return Image.fromarray(pixels)


def _apply_treatments(
    source_path: Path,
    temporary_path: Path,
    args: argparse.Namespace,
) -> tuple[int, int]:
    try:
        with Image.open(source_path) as source:
            if int(getattr(source, "n_frames", 1)) != 1:
                if (source.format or "").upper() == "MPO":
                    # A camera multi-picture JPEG: the primary frame is the
                    # photograph; the sibling frames are stereo/preview data.
                    source.seek(0)
                else:
                    raise RuntimeError(
                        f"animated images are unsupported: {source_path}"
                    )
            oriented = ImageOps.exif_transpose(source)
            try:
                oriented.load()
                if args.crop_aspect is not None:
                    cropped = oriented.crop(_crop_box(*oriented.size, args.crop_aspect, args.focal))
                    oriented.close()
                    oriented = cropped
                normalized = normalize_grayscale_depth(oriented, source_format=source.format)
                if normalized is not oriented:
                    oriented.close()
                    oriented = normalized
                if args.cutout is not None:
                    if args.output_format != "PNG":
                        raise ValueError("--cutout produces transparency and requires a .png output filename.")
                    from image_cutout import extract_subject_cutout

                    cutout_img, cutout_report = extract_subject_cutout(
                        oriented,
                        mode=args.cutout,
                        bg_color=args.cutout_bg,
                        tolerance=args.cutout_tolerance,
                        remove_holes=args.cutout_holes,
                        trim=args.cutout_trim,
                    )
                    args._cutout_report = cutout_report
                    if oriented is not source:
                        oriented.close()
                    oriented = cutout_img
                width, height = oriented.size
                _validate_blur_radius(args.blur, width, height)
                if (
                    args.fit is not None and width <= args.fit[0] and height <= args.fit[1]
                    and source.format == "JPEG" and getattr(args, "output_format", "PNG") == "JPEG"
                    and source.getexif().get(274, 1) == 1 and len(_treatment_plan(args)) == 1
                ):
                    shutil.copyfile(source_path, temporary_path)
                    return width, height
                # A focal crop may exclude every transparent pixel. Preserve the
                # channel in PNG while allowing an entirely opaque JPEG crop.
                has_alpha = _has_alpha(
                    oriented,
                    keep_opaque=args.crop_aspect is not None and args.output_format == "PNG",
                )
                rgba = oriented.convert("RGBA") if has_alpha else None
                alpha = rgba.getchannel("A") if rgba is not None else None
                if args.duotone is not None:
                    rgb, icc_profile = _convert_duotone_source_to_srgb(oriented)
                else:
                    keep_icc = oriented.mode in {"RGB", "RGBA"}
                    icc_profile = oriented.info.get("icc_profile") if keep_icc else None
                    rgb = rgba.convert("RGB") if rgba is not None else oriented.convert("RGB")

                # Coverage is now separate. A new color must never activate an unused PNG tRNS key.
                rgb.info.pop("transparency", None)
                if args.brightness is not None and args.brightness != 1:
                    rgb = ImageEnhance.Brightness(rgb).enhance(args.brightness)
                if args.contrast is not None and args.contrast != 1:
                    rgb = _adjust_contrast(rgb, alpha, args.contrast)
                if args.warmth:
                    rgb = _adjust_warmth(rgb, args.warmth)
                if args.tint is not None:
                    color, strength = args.tint
                    with Image.new("RGB", rgb.size, color) as tint:
                        rgb = Image.blend(rgb, tint, strength)
                if args.desaturate is not None and args.desaturate > 0:
                    rgb = ImageEnhance.Color(rgb).enhance(1 - args.desaturate)
                elif args.grayscale:
                    rgb = ImageOps.grayscale(rgb).convert("RGB")
                elif args.duotone is not None:
                    rgb = ImageOps.colorize(
                        ImageOps.grayscale(rgb),
                        black=args.duotone[0],
                        white=args.duotone[1],
                    )
                if args.blur is not None and args.blur > 0:
                    rgb = _blur_visible(rgb, alpha, args.blur)

                result = rgb.convert("RGBA") if alpha is not None else rgb
                if alpha is not None:
                    result.putalpha(alpha)
                if args.canvas_extend is not None:
                    result = _extend_canvas(result, *args.canvas_extend)
                for fade in args.edge_fade:
                    result = _fade_edge(result, *fade)
                if args.vignette is not None:
                    result = _apply_vignette(result, args.vignette)
                # Test actual coverage after compositing, before resizing can erase a tiny hole.
                if args.output_format == "JPEG" and _has_alpha(result):
                    raise ValueError(
                        "JPEG output cannot hold the source's transparency or transparent "
                        "treatments. Use a .png output instead."
                    )
                if args.fit is not None:
                    result = _fit_inside(result, args.fit)
                width, height = result.size
                if args.output_format == "JPEG":
                    save_options = {"format": "JPEG", "quality": 90, "optimize": True}
                    if result.mode != "RGB":
                        converted = result.convert("RGB")
                        if result is not rgb:
                            result.close()
                        result = converted
                else:
                    save_options = {"format": "PNG"}
                if isinstance(icc_profile, bytes) and icc_profile:
                    save_options["icc_profile"] = icc_profile
                result.save(temporary_path, **save_options)
                result.close()
                if rgba is not None:
                    rgba.close()
                if alpha is not None:
                    alpha.close()
                rgb.close()
                return width, height
            finally:
                if oriented is not source:
                    oriented.close()
    except (OSError, UnidentifiedImageError) as exc:
        raise RuntimeError(f"unable to read or treat source image {source_path}: {exc}") from exc


def _rewrite_attribution_text(item: dict, source_name: str, output_name: str) -> str:
    value = item.get("attribution_text")
    if not isinstance(value, str) or not value:
        return value if isinstance(value, str) else ""
    if not value.startswith(source_name):
        return value
    remainder = value[len(source_name) :]
    if remainder and not (remainder[0].isspace() or remainder[0] in "—–-:"):
        return value
    return output_name + remainder


def _prepare_provenance(
    manifest_path: Path,
    source_name: str,
    output_name: str,
    treatments: list[dict],
) -> dict:
    if manifest_path.is_symlink():
        raise ValueError(f"image source manifest must not be a symlink: {manifest_path}")

    payload = _read_sources_manifest(manifest_path)
    items = payload.get("items") or []
    source_item = None
    for item in items:
        filename = item.get("filename")
        if not isinstance(filename, str):
            continue
        if filename.casefold() == output_name.casefold():
            raise ValueError(
                f"output already has an image_sources.json record: {filename!r}"
            )
        if filename.casefold() == source_name.casefold():
            if filename != source_name:
                raise ValueError(
                    "source filename casing does not match image_sources.json: "
                    f"{source_name!r} vs {filename!r}"
                )
            if "derived_from" in item:
                raise ValueError(
                    f"{source_name!r} is already a derivative; apply all treatments "
                    "to the original bitmap in one call"
                )
            source_item = item

    derived_item = {}
    if source_item is not None:
        derived_item = copy.deepcopy(source_item)
        derived_item["attribution_text"] = _rewrite_attribution_text(
            source_item, source_name, output_name,
        )
    derived_item["filename"] = output_name
    derived_item["derived_from"] = source_name
    derived_item["treatments"] = copy.deepcopy(treatments)
    return derived_item


def _is_staged_output(temporary_path: Path, output_path: Path) -> bool:
    try:
        return not output_path.is_symlink() and os.path.samefile(temporary_path, output_path)
    except OSError:
        return False


def _write_derivative(
    source_path: Path,
    output_path: Path,
    manifest_path: Path,
    provenance_item: dict,
    args: argparse.Namespace,
) -> None:
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{output_path.stem}.",
        suffix=".tmp.png",
        dir=str(output_path.parent),
    )
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        width, height = _apply_treatments(source_path, temporary_path, args)
        provenance_item["width"] = width
        provenance_item["height"] = height
        _assert_output_absent(output_path)
        try:
            os.chmod(temporary_path, 0o644)
        except OSError:
            pass
        try:
            os.link(temporary_path, output_path)
        except FileExistsError as exc:
            raise RuntimeError(
                f"output appeared during processing and will not be replaced: {output_path}"
            ) from exc
        try:
            if not _is_staged_output(temporary_path, output_path):
                raise RuntimeError(
                    f"installed output changed before provenance commit: {output_path}"
                )
            _write_sources_manifest(manifest_path, provenance_item)
        except Exception as exc:
            try:
                if _is_staged_output(temporary_path, output_path):
                    output_path.unlink()
            except OSError as cleanup_exc:
                raise RuntimeError(
                    f"manifest update failed and output rollback also failed: {cleanup_exc}"
                ) from exc
            raise RuntimeError(f"manifest update failed; output was rolled back: {exc}") from exc
    finally:
        try:
            temporary_path.unlink()
        except FileNotFoundError:
            pass


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.focal is not None and args.crop_aspect is None:
        parser.error("--focal requires --crop-aspect")
    if args.cutout is None and (
        args.cutout_bg is not None or args.cutout_tolerance is not None or args.cutout_holes or args.cutout_trim
    ):
        parser.error("--cutout-bg, --cutout-tolerance, --cutout-holes and --cutout-trim require --cutout")
    if args.cutout_tolerance is None:
        args.cutout_tolerance = 24.0
    if (args.warmth is not None or args.tint is not None) and (args.grayscale or args.duotone):
        parser.error("--warmth and --tint cannot be combined with --grayscale or --duotone")
    if args.focal is None:
        args.focal = (0.5, 0.5)
    try:
        images_path, source_path, output_path = _resolve_paths(
            args.project_path,
            args.source,
            args.output,
        )
        args.output_format = (
            "JPEG" if output_path.suffix.casefold() in {".jpg", ".jpeg"} else "PNG"
        )
        treatments = _treatment_plan(args)
        manifest_path = images_path / "image_sources.json"
        provenance_item = _prepare_provenance(
            manifest_path,
            args.source,
            args.output,
            treatments,
        )
        _write_derivative(
            source_path,
            output_path,
            manifest_path,
            provenance_item,
            args,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
