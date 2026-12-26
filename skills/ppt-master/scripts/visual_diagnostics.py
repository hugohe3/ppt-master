#!/usr/bin/env python3
"""
PPT Master - Visual Diagnostics

Measure text against a text-free slide, check source pixel density and
locate differences between rendered slides. All findings are advisory.

Usage:
    Import the image analyzers directly or call diagnose_page on a rendered page.

Examples:
    compare_slide_pngs(Path("reference.png"), Path("actual.png"))

Dependencies:
    Pillow. Only diagnose_page needs a live browser page.
"""

from __future__ import annotations

import io
import math
import struct
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageDraw

if TYPE_CHECKING:
    from playwright.sync_api import Page


def _rgb(source: Path | bytes | Image.Image) -> Image.Image:
    """Compare visible pixels on a white slide, ignoring hidden RGB under alpha."""
    if not isinstance(source, Image.Image):
        with Image.open(io.BytesIO(source) if isinstance(source, bytes) else source) as image:
            return _rgb(image)
    if "A" in source.getbands() or "transparency" in source.info:
        rgba = source.convert("RGBA")
        result = Image.new("RGB", rgba.size, "white")
        result.paste(rgba, mask=rgba.getchannel("A"))
        return result
    return source.convert("RGB")


_LINEAR = tuple(
    c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    for c in (value / 255 for value in range(256))
)


def _luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.2126 * _LINEAR[r] + 0.7152 * _LINEAR[g] + 0.0722 * _LINEAR[b]


def _percentile(ordered: list[float], fraction: float) -> float:
    rank = fraction * (len(ordered) - 1)
    floor = int(rank)
    return ordered[floor] + (ordered[math.ceil(rank)] - ordered[floor]) * (rank - floor)


def _sample_contrast(crop: Image.Image, color: tuple[int, int, int], opacity: float) -> tuple[float, float]:
    """Composite translucent ink before linearizing the two sRGB colors."""
    ink = _luminance(color) + 0.05
    ratios = []
    # Stream triples so a large title does not allocate a tuple per pixel up front.
    for rgb in struct.iter_unpack("BBB", crop.tobytes()):
        base = _luminance(rgb) + 0.05
        if opacity < 1:
            blended = tuple(round(bg + (fg - bg) * opacity) for bg, fg in zip(rgb, color))
            ink = _luminance(blended) + 0.05
        ratios.append(ink / base if ink >= base else base / ink)
    ratios.sort()
    return _percentile(ratios, 0.15), _percentile(ratios, 0.5)


def _checkable_text(item: dict) -> bool:
    return (
        not item.get("complex_fill") and item.get("opacity", 1) > 0
        and bool(item.get("text_preview", "").strip()) and item.get("font_size_px", 0) >= 2
        and min(item["bbox"][2:]) >= 2 and bool(item.get("fill_rgb"))
    )


def analyze_text_contrast(
    background_png: bytes | Image.Image,
    text_items: list[dict],
    *,
    canvas_width: float,
    canvas_height: float,
) -> list[dict]:
    """Measure local WCAG contrast and canvas overflow in CSS pixel coordinates."""
    image = _rgb(background_png)
    sx, sy = image.width / canvas_width, image.height / canvas_height
    findings = []
    for item in text_items:
        if not _checkable_text(item):
            continue
        x, y, w, h = item["bbox"]
        details = {key: item[key] for key in ("element_id", "text_preview", "bbox")}
        overhang = {
            "left": -x, "top": -y, "right": x + w - canvas_width, "bottom": y + h - canvas_height,
        }
        edges = [edge for edge, amount in overhang.items() if amount > 2]
        if edges:
            findings.append({"kind": "text_canvas_overflow", **details, "edges": edges})

        left, top = max(0, math.floor(x * sx)), max(0, math.floor(y * sy))
        right = min(image.width, math.ceil((x + w) * sx))
        bottom = min(image.height, math.ceil((y + h) * sy))
        if left >= right or top >= bottom:
            continue
        crop = image.crop((left, top, right, bottom))
        p15, median = _sample_contrast(crop, tuple(item["fill_rgb"]), item.get("opacity", 1))
        size = item["font_size_px"]
        weight = item.get("font_weight", 400)
        try:
            bold = float(weight) >= 700
        except (TypeError, ValueError):
            bold = str(weight).lower() in {"bold", "bolder"}
        threshold = 3.0 if size >= 24 or (bold and size >= 18.67) else 4.5
        if p15 < threshold:
            findings.append({
                "kind": "low_local_contrast", **details, "p15_contrast": round(p15, 4),
                "median_contrast": round(median, 4), "threshold": threshold,
                "text_rgb": list(item["fill_rgb"]),
            })
    return findings


def analyze_image_density(image_items: list[dict]) -> list[dict]:
    """Compare available source pixels with the painted size, excluding meet gutters."""
    findings = []
    for item in image_items:
        nw, nh = item.get("natural_width"), item.get("natural_height")
        w, h = item["bbox"][2:]
        if not nw or not nh or min(nw, nh, w, h) <= 0:
            continue
        modes = (item.get("preserve_aspect_ratio") or "").lower().split()
        if "slice" in modes or "none" in modes:
            # Cover crops the excess source pixels. Stretch uses the weaker axis.
            scale = min(nw / w, nh / h)
        else:
            scale = max(nw / w, nh / h)
            w, h = nw / scale, nh / scale
        if (w >= 120 or h >= 80) and scale < 0.65:
            findings.append({
                "kind": "image_upscaled", "element_id": item["element_id"],
                "natural_size": [nw, nh], "rendered_size": [round(w, 3), round(h, 3)],
                "effective_scale": round(scale, 4),
            })
    return findings


def _hotspots(mask: Image.Image, cols: int, rows: int) -> list[dict]:
    """Join edge-adjacent changed tiles and tighten each box to changed pixels."""
    cols, rows = min(cols, mask.width), min(rows, mask.height)
    tiles = {}
    for row in range(rows):
        y = row * mask.height // rows
        for col in range(cols):
            x = col * mask.width // cols
            tile = mask.crop((x, y, (col + 1) * mask.width // cols, (row + 1) * mask.height // rows))
            bounds = tile.getbbox()
            if bounds:
                x0, y0, x1, y1 = bounds
                tiles[col, row] = (x + x0, y + y0, x + x1, y + y1, tile.histogram()[255])

    regions = []
    while tiles:
        pending = [next(iter(tiles))]
        left, top = mask.size
        right = bottom = count = 0
        while pending:
            col, row = pending.pop()
            tile = tiles.pop((col, row), None)
            if tile is None:
                continue
            x0, y0, x1, y1, pixels = tile
            left, top = min(left, x0), min(top, y0)
            right, bottom = max(right, x1), max(bottom, y1)
            count += pixels
            pending.extend(((col - 1, row), (col + 1, row), (col, row - 1), (col, row + 1)))
        width, height = right - left, bottom - top
        regions.append((count, count / (width * height), [left, top, width, height]))
    return [
        {"bbox": bbox, "changed_fraction": fraction}
        for _, fraction, bbox in sorted(regions, reverse=True)[:8]
    ]


def compare_slide_pngs(
    reference_png: Path | bytes,
    actual_png: Path | bytes,
    *,
    diff_out: Path | None = None,
    pixel_tolerance: int = 16,
    grid_cols: int = 16,
    grid_rows: int = 9,
) -> dict:
    """Compare maximum absolute RGB channel errors at the reference resolution."""
    if min(grid_cols, grid_rows) <= 0 or not 0 <= pixel_tolerance <= 255:
        raise ValueError("Use positive grid dimensions and a pixel tolerance from 0 to 255.")
    reference, actual = _rgb(reference_png), _rgb(actual_png)
    resized = reference.size != actual.size
    if resized:
        actual = actual.resize(reference.size, getattr(Image, "Resampling", Image).LANCZOS)
    red, green, blue = ImageChops.difference(reference, actual).split()
    delta = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    histogram = delta.histogram()
    pixels = delta.width * delta.height
    mean = sum(value * count for value, count in enumerate(histogram)) / (255 * pixels)
    changed = sum(histogram[pixel_tolerance + 1:]) / pixels
    mask = delta.point(lambda value: 255 if value > pixel_tolerance else 0)
    hotspots = _hotspots(mask, grid_cols, grid_rows) if changed else []
    result = {
        "resized": resized, "mean_abs_error": mean, "changed_fraction": changed,
        "needs_review": mean > 0.03 or changed > 0.08, "hotspots": hotspots,
    }
    if diff_out is not None:
        overlay = Image.blend(reference, Image.new("RGB", reference.size, "white"), 0.65)
        overlay.paste("#ff5273", (0, 0, *reference.size), mask)
        draw = ImageDraw.Draw(overlay)
        for region in hotspots:
            x, y, w, h = region["bbox"]
            draw.rectangle((x, y, x + w - 1, y + h - 1), outline="#9b0034", width=2)
        diff_out.parent.mkdir(parents=True, exist_ok=True)
        overlay.save(diff_out, format="PNG")
        result["diff_path"] = str(diff_out)
    return result


_MEASURE_SVG = r"""
async () => {
    const text_items = [], image_items = [];
    for (const el of document.querySelectorAll("svg text, svg image")) {
        if (el.closest("defs, clipPath, mask, pattern, symbol, marker")) continue;
        const style = getComputedStyle(el);
        const {x, y, width, height} = el.getBoundingClientRect();
        if (!width || !height || style.visibility !== "visible") continue;
        let opacity = 1;
        for (let node = el; node; node = node.parentElement) {
            const raw = getComputedStyle(node).opacity;
            opacity *= raw === "" ? 1 : Number(raw);
        }
        if (!opacity) continue;
        const item = {element_id: el.id, bbox: [x, y, width, height]};
        if (el.localName === "image") {
            if (x >= innerWidth || y >= innerHeight || x + width <= 0 || y + height <= 0) continue;
            const href = el.href.baseVal;
            let source = el;
            if (!el.naturalWidth && /^data:image\/(png|jpeg|webp|avif|gif|bmp)[;,]/i.test(href)) {
                source = new Image();
                source.src = href;
                try { await source.decode(); } catch { continue; }
            }
            image_items.push({
                ...item, href: href.startsWith("data:") ? "" : href,
                natural_width: source.naturalWidth || 0, natural_height: source.naturalHeight || 0,
                preserve_aspect_ratio: el.getAttribute("preserveAspectRatio") || "xMidYMid meet"
            });
            continue;
        }
        const fill = style.fill;
        const rgba = /^rgba?\((.+)\)$/.exec(fill);
        const channels = rgba ? rgba[1].trim().split(/[\s,/]+/).filter(Boolean).map(Number) : [];
        const mixed = Array.from(el.querySelectorAll("tspan")).some(span => {
            const run = getComputedStyle(span);
            return run.fill !== fill || run.fillOpacity !== style.fillOpacity;
        });
        const matrix = el.getScreenCTM();
        const scale = matrix ? Math.hypot(matrix.c, matrix.d) : 1;
        const fillOpacity = style.fillOpacity === "" ? 1 : Number(style.fillOpacity);
        text_items.push({
            ...item, text_preview: el.textContent.trim().slice(0, 100),
            fill_rgb: channels.slice(0, 3).map(Math.round),
            opacity: opacity * fillOpacity * (channels[3] ?? 1),
            font_size_px: parseFloat(style.fontSize) * scale, font_weight: style.fontWeight,
            complex_fill: !rgba || channels.length < 3 || channels.some(Number.isNaN) || mixed
        });
    }
    return {text_items, image_items};
}
"""


def _source_size(item: dict, project: Path) -> None:
    """Read missing SVG image dimensions without fetching URLs or leaving the project."""
    from resource_paths import resolve_external_image_reference

    if item.get("natural_width") and item.get("natural_height"):
        return
    href = item.get("href", "")
    if href.startswith(("images/", "/images/")):
        href = "../" + href.lstrip("/")
    path = resolve_external_image_reference(project / "svg_output", href, project_root=project)
    if path is not None and path.suffix.lower() != ".svg" and path.is_relative_to(project / "images"):
        with Image.open(path) as image:
            # EXIF orientations 5-8 swap the displayed axes.
            rotated = image.getexif().get(274) in (5, 6, 7, 8)
            item["natural_width"], item["natural_height"] = image.size[::-1] if rotated else image.size


def diagnose_page(page: Page, project: Path, canvas: dict, warnings: list[str]) -> dict:
    """Capture the background on the same page without modifying authored styles."""
    measured = page.evaluate(_MEASURE_SVG)
    style = page.add_style_tag(content="svg text, svg text * { visibility: hidden !important; }")
    try:
        background = page.screenshot(type="png", full_page=False)
    finally:
        style.evaluate("node => node.remove()")

    texts = [item for item in measured["text_items"] if _checkable_text(item)]
    findings = analyze_text_contrast(
        background, texts, canvas_width=canvas["width"], canvas_height=canvas["height"],
    )
    images = []
    project = project.resolve()
    for item in measured["image_items"]:
        try:
            _source_size(item, project)
        except (OSError, RuntimeError, ValueError, Image.DecompressionBombError) as exc:
            warnings.append(f"image density skipped for {item['element_id']} ({exc})")
            continue
        if item.get("natural_width") and item.get("natural_height"):
            images.append(item)
    findings.extend(analyze_image_density(images))
    return {"findings": findings, "text_checked": len(texts), "images_checked": len(images)}
