#!/usr/bin/env python3
"""
PPT Master - Static visual references and shared raster previews.

Usage:
    Called by project_manager.py inspect-reference. See docs/project.md.

Examples:
    python3 scripts/project_manager.py inspect-reference projects/demo cover.webp

Dependencies:
    Pillow with the decoder for the supplied format.
"""

from __future__ import annotations

import io
import warnings
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageOps, features

from contact_sheet import build_contact_sheet

IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
PREVIEW_EDGE = 1440
_RESAMPLING = getattr(Image, "Resampling", Image)


def orientation(width: float, height: float) -> str:
    if width == height:
        return "square"
    return "landscape" if width > height else "portrait"


def pixel_counts(image: Image.Image) -> Counter:
    """Sample visible RGB pixels, keeping color frequency distinct from paint counts."""
    sample = image.copy()
    sample.thumbnail((256, 256), _RESAMPLING.BOX)
    palette = sample.quantize(colors=12).convert("RGB")
    return Counter({"#%02X%02X%02X" % rgb: count for count, rgb in palette.getcolors()})


def pixel_palette(counts: Counter) -> list[dict]:
    total = sum(counts.values())
    return [{"hex": color, "share": round(n / total, 6)} for color, n in counts.most_common(12)]


def save_preview(image: Image.Image, workspace: Path, page: dict) -> Path:
    """Keep the original page number in both the filename and contact sheet."""
    path = Path("preview/png") / f"p{page['index']:04d}.png"
    (workspace / path).parent.mkdir(parents=True, exist_ok=True)
    image.thumbnail((PREVIEW_EDGE, PREVIEW_EDGE), _RESAMPLING.LANCZOS)
    image.save(workspace / path, format="PNG")
    page.update(preview_file=path.as_posix(), preview_width_px=image.width, preview_height_px=image.height)
    return workspace / path


def preview_summary(output: Path, sheets: Sequence[Path] = (), *, status: str = "skipped") -> dict:
    """Publish ordered paths relative to the project, including the legacy first sheet."""
    paths = [(output / "preview" / sheet.name).as_posix() for sheet in sheets]
    return {
        "preview_status": "passed" if paths else status,
        "contact_sheet": paths[0] if paths else None,
        "contact_sheets": paths,
    }


def _white_background(image: Image.Image, notices: list[str]) -> Image.Image:
    """Normalize color and transparency without copying EXIF or text chunks."""
    rgba = image.convert("RGBA")
    color = rgba
    if profile := image.info.get("icc_profile"):
        try:
            from PIL import ImageCms
        except ImportError:
            notices.append("Pillow has no color management. Pixel colors are approximate.")
        else:
            try:
                color = ImageCms.profileToProfile(
                    image, io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB",
                )
            except (ImageCms.PyCMSError, OSError, ValueError):
                notices.append("Cannot apply the ICC profile. Pixel colors are approximate.")
    rgb = Image.new("RGB", image.size, "white")
    rgb.paste(color, mask=rgba.getchannel("A"))
    return rgb


def inspect_image(source: Path, workspace: Path, output: Path, *, skip_preview: bool) -> dict:
    """Inspect one static image in its displayed orientation."""
    workspace.mkdir()
    expected = IMAGE_FORMATS[source.suffix.lower()]
    if expected == "WEBP" and not features.check("webp"):
        raise RuntimeError(f"Install Pillow with WebP support to inspect {source}")
    notices = []
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source, formats=[expected]) as raw:
                if raw.format != expected or getattr(raw, "n_frames", 1) != 1 or getattr(raw, "is_animated", False):
                    raise ValueError(f"Provide a static, single-frame {expected} image: {source}")
                image = ImageOps.exif_transpose(raw)
                width, height = image.size
                image.thumbnail((PREVIEW_EDGE, PREVIEW_EDGE), _RESAMPLING.LANCZOS)
                rgb = _white_background(image, notices)
            if caught:
                notices.append("Pillow reported issues decoding image metadata.")
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError(f"Image exceeds Pillow's pixel safety limit: {source}") from exc
    except (OSError, SyntaxError, EOFError) as exc:
        raise ValueError(f"Cannot decode {source} as {expected}. Check the file and extension.") from exc

    page = {
        "index": 1, "width_px": width, "height_px": height, "aspect_ratio": round(width / height, 6),
        "orientation": orientation(width, height), "preview_file": None,
    }
    sheets = []
    if not skip_preview:
        png = save_preview(rgb, workspace, page)
        sheets.append(build_contact_sheet(
            [png], workspace / "preview/contact_sheet.png",
            title="Visual reference", tile_width=400, unit="image",
        ))
    return {
        "backend": "pillow", "analysis_level": "raster", "image_format": expected,
        "page_count": 1, "sampled_pages": [1], "pages": [page],
        "dominant_orientation": page["orientation"], "top_fonts": None,
        "top_pixel_colors": pixel_palette(pixel_counts(rgb)), "warnings": notices,
        **preview_summary(output, sheets),
    }
