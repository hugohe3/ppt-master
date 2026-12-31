#!/usr/bin/env python3
"""
PPT Master - Inspect PDF visual references without collecting page text.

Usage:
    Called by project_manager.py inspect-reference. See docs/project.md.

Examples:
    python3 scripts/project_manager.py inspect-reference projects/demo report.pdf --pages 1,3-5

Dependencies:
    Pillow and either PyMuPDF or Poppler (pdfinfo, pdftoppm, optional pdffonts).
"""

from __future__ import annotations

import io
import math
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from contextlib import contextmanager, nullcontext
from itertools import groupby
from pathlib import Path
from types import ModuleType

from PIL import Image

from contact_sheet import (
    PAGES_PER_SHEET,
    TILE_WIDTH,
    build_contact_sheets,
    tile_scale,
)
from pptx_delivery.pdf import load_pymupdf
from preflight import check_environment, resolve_pdf_reference_backend

from .reference_images import (
    PREVIEW_EDGE,
    orientation,
    pixel_counts,
    pixel_palette,
    preview_summary,
    save_preview,
)

DEFAULT_MAX_PAGES = 100
DETAIL_PREVIEW_THRESHOLD = PAGES_PER_SHEET
_SUBSET_RE = re.compile(r"^[A-Z]{6}\+")
_METRICS = {
    "top_fill_colors": "hex", "top_stroke_colors": "hex", "top_text_colors": "hex",
    "top_fonts": "font_family", "font_sizes_pt": "size",
}


def sample_pages(page_count: int, max_pages: int = DEFAULT_MAX_PAGES) -> list[int]:
    """Round evenly spaced positions to the nearest page with integer arithmetic."""
    if page_count < 1 or max_pages < 1:
        raise ValueError("Page counts must be positive")
    intervals = min(page_count, max_pages) - 1
    if not intervals:
        return [1]
    return [
        1 + (2 * i * (page_count - 1) + intervals) // (2 * intervals)
        for i in range(intervals + 1)
    ]


def parse_pages(pages: str, page_count: int) -> list[int]:
    """Check bounds before expanding inclusive, one-based ranges."""
    selected = set()
    for part in pages.split(","):
        match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", part.strip())
        if not match:
            raise ValueError("Invalid --pages syntax. Use page numbers or ranges such as 1,3-5.")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= page_count:
            raise ValueError(f"Invalid --pages range. Use ascending page numbers within 1-{page_count}.")
        selected.update(range(first, last + 1))
    return sorted(selected)


def pdf_engine() -> ModuleType | None:
    """Return the compatible engine, or None only when Poppler can take over."""
    compatible = check_environment(profile=None, capabilities=["pdf"]).ok
    engine = load_pymupdf() if compatible else None
    backend = resolve_pdf_reference_backend(engine is not None)
    if backend is None:
        raise RuntimeError("Install PyMuPDF or both Poppler tools (pdfinfo and pdftoppm) for PDF references.")
    return engine


def _engine_errors(engine):
    return (RuntimeError, OSError, getattr(getattr(engine, "mupdf", None), "FzErrorBase", RuntimeError))


@contextmanager
def _document(source, engine):
    try:
        with engine.open(str(source)) as doc:
            if not doc.is_pdf or doc.is_repaired:
                raise ValueError(f"Provide a valid, undamaged PDF: {source}")
            if doc.needs_pass:
                raise ValueError(f"Provide a PDF without an opening password: {source}")
            yield doc
    except _engine_errors(engine) as exc:
        raise ValueError(f"Cannot open or render PDF: {source}. Check the file and page data.") from exc


def _poppler(tool: str, source: Path, *args: str, prefix: Path | None = None) -> bytes:
    """Capture diagnostics privately. Even pdfinfo output can contain document text."""
    command = [tool, *args, str(source)]
    if prefix is not None:
        command.append(str(prefix))
    try:
        result = subprocess.run(command, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{tool} timed out inspecting {source}") from exc
    except OSError as exc:
        raise RuntimeError(f"Cannot run {tool} for {source}. Check the Poppler installation.") from exc
    if result.returncode:
        raise ValueError(f"{tool} failed for {source}. Provide a valid PDF without an opening password.")
    return result.stdout


def _pdfinfo(source, *args):
    # Multiline titles can resemble pdfinfo fields. Only use the final properties block.
    output = _poppler("pdfinfo", source, *args)
    _, marker, properties = (b"\n" + output).rpartition(b"\nPages:")
    if not marker:
        raise ValueError(f"Cannot read PDF page count: {source}")
    return properties


def pdf_selection(
    source: Path, engine: ModuleType | None, *, pages: str | None, max_pages: int,
) -> dict:
    """Resolve explicit page bounds before publishing any member of a mixed batch."""
    with source.open("rb") as stream:
        if b"%PDF-" not in stream.read(1024):
            raise ValueError(f"Expected PDF content: {source}")
    if engine is None:
        field = _pdfinfo(source).partition(b"\n")[0].strip()
        count = int(field) if field.isdigit() else 0
    else:
        with _document(source, engine) as doc:
            count = len(doc)
    if count < 1:
        raise ValueError(f"No readable PDF pages: {source}")
    if pages is None:
        uniform = count > max_pages
        selected = sample_pages(count, max_pages) if uniform else list(range(1, count + 1))
        sampling = {"method": "uniform" if uniform else "all", "max_pages": max_pages}
    else:
        try:
            selected = parse_pages(pages, count)
        except ValueError as exc:
            raise ValueError(f"{source}: {exc}") from exc
        sampling = {"method": "explicit"}
    return {"page_count": count, "sampled_pages": selected, "sampling": sampling}


def _geometry(index, width, height, rotation):
    if not all(math.isfinite(v) and v > 0 for v in (width, height)):
        raise ValueError(f"Invalid dimensions on PDF page {index}")
    return {
        "index": index, "width_pt": round(width, 4), "height_pt": round(height, 4),
        "aspect_ratio": round(width / height, 6), "rotation": rotation,
        "orientation": orientation(width, height), "preview_file": None,
    }


def _hex(color):
    # PyMuPDF converts the source color space to device RGB or gray.
    if isinstance(color, int):
        return f"#{color:06X}" if 0 <= color <= 0xFFFFFF else None
    if not color or len(color) not in (1, 3):
        return None
    if len(color) == 1:
        color = (color[0],) * 3
    if all(0 <= channel <= 1 for channel in color):
        return "#" + "".join(f"{round(channel * 255):02X}" for channel in color)
    return None


def _resource(name, embedded=None):
    family = _SUBSET_RE.sub("", name)
    return {"raw_name": name, "font_family": family, "subset": family != name, "embedded": embedded}


def _visual_stats(engine, page, counts):
    """Count visible declarations and measure the text region in display coordinates."""
    drawings = page.get_cdrawings()
    for drawing in drawings:
        for key, paint in (("fill", "fill"), ("stroke", "color")):
            if drawing.get(f"{key}_opacity") == 0:
                continue
            if color := _hex(drawing.get(paint)):
                counts[f"top_{key}_colors"][color] += 1

    bounds = engine.Rect()
    rect, rotation = page.rect, page.rotation_matrix
    spans = 0
    for span in page.get_texttrace():
        if span.get("type") == 3 or span.get("opacity") == 0:
            continue
        box = (engine.Rect(span["bbox"]) * rotation) & rect
        if box.is_empty:
            continue
        spans += 1
        bounds |= box
        if family := _SUBSET_RE.sub("", span.get("font") or ""):
            counts["top_fonts"][family] += 1
        if color := _hex(span.get("color")):
            counts["top_text_colors"][color] += 1
        size = span.get("size", 0)
        if math.isfinite(size) and size > 0:
            counts["font_sizes_pt"][round(size, 2)] += 1
    return {
        "drawing_count": len(drawings), "text_span_count": spans,
        "text_bounds_ratio": [
            round(value / extent, 5)
            for value, extent in zip(bounds, (rect.width, rect.height) * 2)
        ] if spans else None,
        "largest_font_pt": max(counts["font_sizes_pt"], default=None),
    }


def _render_page(engine, page, row, render_dir, mode):
    width, height = page.rect.width, page.rect.height
    scale = tile_scale(width, height) if mode == "overview" else PREVIEW_EDGE / max(width, height)
    pix = page.get_pixmap(
        matrix=engine.Matrix(scale, scale), colorspace=engine.csRGB, alpha=False, annots=False,
    )
    if mode == "overview":
        path = render_dir / f"p{row['index']:04d}.ppm"
        pix.save(str(path))
        return path
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return save_preview(image, render_dir, row)


def _full_analysis(engine, doc, selected, render_dir, mode):
    totals = {name: Counter() for name in _METRICS}
    coverage = {name: Counter() for name in _METRICS}
    resources = {}
    pages, notices, images = [], [], []
    for index in selected:
        page = doc[index - 1]
        row = _geometry(index, page.rect.width, page.rect.height, page.rotation)
        counts = {name: Counter() for name in _METRICS}
        try:
            row["layout"] = _visual_stats(engine, page, counts)
            for name, values in counts.items():
                totals[name].update(values)
                coverage[name].update(values.keys())
            for font in page.get_fonts(full=True):
                resources[font[3]] = _resource(font[3])
        except (*_engine_errors(engine), ValueError, TypeError, IndexError):
            notices.append(f"Page {index}: incomplete vector or font statistics.")
        if mode != "skipped":
            images.append(_render_page(engine, page, row, render_dir, mode))
        pages.append(row)
    stats = {
        name: [
            {key: value, "count": count, "page_count": coverage[name][value]}
            for value, count in totals[name].most_common(8 if name == "top_fonts" else 12)
        ]
        for name, key in _METRICS.items()
    }
    return {
        "backend": "pymupdf", "analysis_level": "full", "pages": pages, **stats,
        "font_resources": list(resources.values()), "warnings": notices,
    }, images


def _poppler_geometry(source, indices, args):
    """Match numbered properties within the final pdfinfo block, even for rotated pages."""
    info = _pdfinfo(source, *args, "-box")
    sizes = re.findall(rb"^Page\s+(?:(\d+)\s+)?size:\s+([\d.]+) x ([\d.]+) pts", info, re.MULTILINE)
    rotations = re.findall(rb"^Page\s+(?:(\d+)\s+)?rot:\s+(-?\d+)", info, re.MULTILINE)
    dimensions = {int(n or indices[0]): (float(w), float(h)) for n, w, h in sizes}
    angles = {int(n or indices[0]): int(rot) % 360 for n, rot in rotations}
    for index in indices:
        if index not in dimensions or index not in angles:
            raise ValueError(f"Cannot read geometry for PDF page {index}: {source}")
        width, height = dimensions[index]
        if angles[index] in (90, 270):
            width, height = height, width
        yield _geometry(index, width, height, angles[index])


def _poppler_previews(source, pages, render_dir, mode):
    """Read temporary PPM batches or render selected close-ups directly to stdout."""
    colors, images = Counter(), []
    overview = mode == "overview"
    # Poppler pads the output suffix according to the source page count.
    if overview:
        rendered = {int(p.stem.removeprefix("slide-")): p for p in render_dir.glob("slide-*.ppm")}
    for row in pages:
        index = row["index"]
        if overview:
            if index not in rendered:
                raise ValueError(f"pdftoppm produced no image for PDF page {index}: {source}")
            data = rendered[index]
        else:
            data = io.BytesIO(_poppler(
                "pdftoppm", source, "-f", str(index), "-l", str(index),
                "-singlefile", "-scale-to", str(PREVIEW_EDGE), "-cropbox", "-hide-annotations", "-png",
            ))
        try:
            with Image.open(data, formats=["PPM" if overview else "PNG"]) as image:
                colors.update(pixel_counts(image))
                images.append(data if overview else save_preview(image, render_dir, row))
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError(f"Invalid rendered PDF page {index}: {source}") from exc
    return pixel_palette(colors), images


def _raster_analysis(source, selected, render_dir, mode):
    notices = ["PyMuPDF unavailable. Raster analysis lacks vector, text paint and font usage statistics."]
    resources = {} if shutil.which("pdffonts") else None
    pages = []
    # Adjacent page numbers have the same difference from their position.
    for _, group in groupby(enumerate(selected), key=lambda pair: pair[1] - pair[0]):
        indices = [index for _, index in group]
        args = ["-f", str(indices[0]), "-l", str(indices[-1])]
        pages.extend(_poppler_geometry(source, indices, args))
        if mode == "overview":
            _poppler(
                "pdftoppm", source, *args, "-scale-to", str(TILE_WIDTH),
                "-cropbox", "-hide-annotations", prefix=render_dir / "slide",
            )
        if resources is not None:
            try:
                fonts = _poppler("pdffonts", source, *args).decode("utf-8", errors="replace")
                for line in fonts.splitlines()[2:]:
                    fields = line.split()
                    if len(fields) >= 7 and fields[-5] in ("yes", "no"):
                        resources[fields[0]] = _resource(fields[0], fields[-5] == "yes")
            except (RuntimeError, ValueError):
                resources = None
    palette, images = None, []
    if mode != "skipped":
        palette, images = _poppler_previews(source, pages, render_dir, mode)
    if resources is None:
        notices.append("Font resources unavailable. Check pdffonts.")
    return {
        "backend": "poppler", "analysis_level": "raster", "pages": pages,
        **dict.fromkeys(_METRICS), "top_pixel_colors": palette,
        "font_resources": list(resources.values()) if resources is not None else None, "warnings": notices,
    }, images


def inspect_pdf(
    source: Path, workspace: Path, output: Path, engine: ModuleType | None, selection: dict,
    *, skip_preview: bool,
) -> dict:
    """Inspect every selected page. A broken document never triggers backend fallback."""
    workspace.mkdir()
    selected = selection["sampled_pages"]
    method = selection["sampling"]["method"]
    if skip_preview:
        mode = "skipped"
    elif len(selected) <= DETAIL_PREVIEW_THRESHOLD or method == "explicit":
        mode = "full"
    else:
        mode = "overview"

    # Uncompressed tiles avoid PNG round trips and never enter the published workspace.
    directory = tempfile.TemporaryDirectory(dir=workspace) if mode == "overview" else nullcontext(workspace)
    with directory as render_dir:
        if engine is None:
            result, images = _raster_analysis(source, selected, Path(render_dir), mode)
        else:
            with _document(source, engine) as doc:
                if len(doc) != selection["page_count"]:
                    raise ValueError(f"PDF page count changed during inspection: {source}. Retry with a stable file.")
                result, images = _full_analysis(engine, doc, selected, Path(render_dir), mode)
        sheets = build_contact_sheets(
            images, workspace / "preview/contact_sheet.png", title="Visual reference", unit="page",
            tile_width=400 if len(images) <= PAGES_PER_SHEET else TILE_WIDTH,
        ) if images else []
    if method == "uniform":
        result["warnings"].append(
            f"Uniformly sampled {len(selected)} of {selection['page_count']} PDF pages. "
            "Use --pages with explicit ranges to inspect omitted pages."
        )
    pages = result["pages"]
    orientations = Counter(page["orientation"] for page in pages)
    return {
        **selection, **result,
        "orientation_counts": {key: orientations[key] for key in ("landscape", "portrait", "square")},
        "dominant_orientation": orientations.most_common(1)[0][0],
        "mixed_page_sizes": len({(page["width_pt"], page["height_pt"]) for page in pages}) > 1,
        "preview_mode": mode, **preview_summary(output, sheets),
    }
