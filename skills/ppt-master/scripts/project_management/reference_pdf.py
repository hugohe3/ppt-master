#!/usr/bin/env python3
"""
PPT Master - Sample PDF visual references without collecting page text.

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
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

from PIL import Image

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

DEFAULT_MAX_PAGES = 12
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


def _poppler(tool: str, source: Path, *args: str) -> bytes:
    """Capture diagnostics privately. Even pdfinfo output can contain document text."""
    try:
        result = subprocess.run([tool, *args, str(source)], capture_output=True, timeout=60)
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
        selected = sample_pages(count, max_pages)
        sampling = {"method": "uniform", "max_pages": max_pages}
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
    drawings = page.get_drawings()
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


def _full_analysis(engine, doc, selected, workspace, skip_preview):
    totals = {name: Counter() for name in _METRICS}
    coverage = {name: Counter() for name in _METRICS}
    resources = {}
    pages, notices = [], []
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
        if not skip_preview:
            scale = PREVIEW_EDGE / max(page.rect.width, page.rect.height)
            pix = page.get_pixmap(
                matrix=engine.Matrix(scale, scale), colorspace=engine.csRGB, alpha=False, annots=False,
            )
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            save_preview(image, workspace, row)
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
    }


def _poppler_geometry(source, index, args):
    info = _pdfinfo(source, *args, "-box")
    size = re.search(rb"^Page\s+(?:\d+\s+)?size:\s+([\d.]+) x ([\d.]+) pts", info, re.MULTILINE)
    rotation = re.search(rb"^Page\s+(?:\d+\s+)?rot:\s+(-?\d+)", info, re.MULTILINE)
    if not size or not rotation:
        raise ValueError(f"Cannot read geometry for PDF page {index}: {source}")
    width, height = float(size[1]), float(size[2])
    angle = int(rotation[1]) % 360
    if angle in (90, 270):
        width, height = height, width
    return _geometry(index, width, height, angle)


def _raster_analysis(source, selected, workspace, skip_preview):
    notices = ["PyMuPDF unavailable. Raster analysis lacks vector, text paint and font usage statistics."]
    resources = {} if shutil.which("pdffonts") else None
    colors = Counter()
    pages = []
    for index in selected:
        args = ["-f", str(index), "-l", str(index)]
        row = _poppler_geometry(source, index, args)
        if not skip_preview:
            data = _poppler(
                "pdftoppm", source, *args, "-singlefile", "-scale-to", str(PREVIEW_EDGE),
                "-cropbox", "-hide-annotations", "-png",
            )
            try:
                with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
                    colors.update(pixel_counts(image))
                    save_preview(image, workspace, row)
            except (OSError, Image.DecompressionBombError) as exc:
                raise ValueError(f"Invalid rendered PDF page {index}: {source}") from exc
        if resources is not None:
            try:
                fonts = _poppler("pdffonts", source, *args).decode("utf-8", errors="replace")
                for line in fonts.splitlines()[2:]:
                    fields = line.split()
                    if len(fields) >= 7 and fields[-5] in ("yes", "no"):
                        resources[fields[0]] = _resource(fields[0], fields[-5] == "yes")
            except (RuntimeError, ValueError):
                resources = None
        pages.append(row)
    if resources is None:
        notices.append("Font resources unavailable. Check pdffonts.")
    return {
        "backend": "poppler", "analysis_level": "raster", "pages": pages,
        **dict.fromkeys(_METRICS), "top_pixel_colors": pixel_palette(colors) if colors else None,
        "font_resources": list(resources.values()) if resources is not None else None, "warnings": notices,
    }


def inspect_pdf(
    source: Path, workspace: Path, output: Path, engine: ModuleType | None, selection: dict,
    *, skip_preview: bool,
) -> dict:
    """Inspect sampled pages only. A broken document never triggers backend fallback."""
    workspace.mkdir()
    selected = selection["sampled_pages"]
    if engine is None:
        result = _raster_analysis(source, selected, workspace, skip_preview)
    else:
        with _document(source, engine) as doc:
            if len(doc) != selection["page_count"]:
                raise ValueError(f"PDF page count changed during inspection: {source}. Retry with a stable file.")
            result = _full_analysis(engine, doc, selected, workspace, skip_preview)
    pages = result["pages"]
    orientations = Counter(page["orientation"] for page in pages)
    return {
        **selection, **result,
        "orientation_counts": {key: orientations[key] for key in ("landscape", "portrait", "square")},
        "dominant_orientation": orientations.most_common(1)[0][0],
        "mixed_page_sizes": len({(page["width_pt"], page["height_pt"]) for page in pages}) > 1,
        **preview_summary(workspace, output, pages, "page"),
    }
