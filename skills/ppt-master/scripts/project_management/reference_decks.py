#!/usr/bin/env python3
"""
PPT Master - One-off Reference Deck Inspection

Summarize imported visuals under analysis/reference_decks/ for either Generate
mode. See docs/project.md for the output paths and preview statuses.

Usage:
    python3 scripts/project_manager.py inspect-reference <project_path> <ref> [ref ...] [options]

Examples:
    python3 scripts/project_manager.py inspect-reference projects/demo brand.pptx report.pdf cover.png --json

Dependencies:
    Pillow, the bundled PPTX importer, optional LibreOffice and PyMuPDF or Poppler for PDFs.
"""

from __future__ import annotations

import json
import ntpath
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw, ImageOps

from contact_sheet import build_contact_sheets
from delivery_artifacts import publish_candidate_directory, write_atomic_json
from pptx_ooxml.ooxml import _parse_slide_refs, _read_xml, _xml_bytes
from pptx_workspace import AUTHORING_SVG_DIR, template_manifest_path
from svg_quality.image_references import external_image_reference_basename
from svg_to_pptx.drawingml.elements import _read_image_size
from svg_to_pptx.drawingml.utils import parse_inline_style
from svg_write_guard import directory_write_lock
from template_import.manifest import _effective_inherited_image_assets

from .cli import sanitize_name
from .quick_verify import _run
from .reference_images import (
    IMAGE_FORMATS,
    PREVIEW_EDGE,
    inspect_image,
    preview_summary,
)
from .reference_pdf import DEFAULT_MAX_PAGES, inspect_pdf, pdf_engine, pdf_selection

_ROOT = Path("analysis/reference_decks")
_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")
_REFERENCE_TYPES = {".pptx": "pptx", ".pdf": "pdf", **dict.fromkeys(IMAGE_FORMATS, "image")}


def _new_slug(source: Path, taken: set[str]) -> str:
    # Leave room for suffixes and temporary names even with four-byte characters.
    stem = sanitize_name(source.stem)[:56].rstrip(".")
    reserved = (
        ntpath.isreserved(stem) if hasattr(ntpath, "isreserved")
        else PureWindowsPath(stem).is_reserved()
    )
    if reserved:
        stem = "_" + stem
    slug = stem
    number = 2
    while slug.casefold() in taken:
        slug = f"{stem}_{number}"
        number += 1
    return slug


def _scan_slide(path: Path, colors: Counter, fonts: Counter) -> set[str]:
    """Count SVG declarations, excluding text samples, fragment IDs and metadata."""
    try:
        tree = ET.parse(path)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid authoring SVG {path.name}: {exc}") from exc
    images = set()
    for node in tree.iter():
        style = parse_inline_style(node.get("style"))
        for key in ("fill", "stroke", "color", "stop-color", "flood-color", "lighting-color"):
            value = style.get(key, node.get(key, "")).strip()
            if _HEX_RE.fullmatch(value):
                colors[value.upper()] += 1
        family = style.get("font-family", node.get("font-family", "")).strip()
        if family:
            fonts[family] += 1
        if node.tag.rsplit("}", 1)[-1] == "image":
            href = node.get("href") or node.get("{http://www.w3.org/1999/xlink}href", "")
            if name := external_image_reference_basename(href):
                images.add(name)
    return images


def _owner_usage(records: list[dict]) -> dict[str, list[str]]:
    """Map extracted image basenames to the master or layout display names using them."""
    usage: dict[str, list[str]] = defaultdict(list)
    for item in records:
        label = item.get("displayName") or item.get("name") or item.get("path", "")
        names = set(item.get("imageAssets") or ()) | set(item.get("shapeImageAssets") or ())
        if bg := item.get("backgroundAsset"):
            names.add(bg)
        for name in sorted(names):
            if label and label not in usage[name]:
                usage[name].append(label)
    return usage


def _build_assets_sheet(workspace: Path, output: Path, rows: list[dict], *, limit: int = 16) -> str | None:
    """Render a compact Pillow contact sheet for top extracted raster assets."""
    tiles: list[tuple[Image.Image, str]] = []
    for row in rows:
        if len(tiles) >= limit:
            break
        rel = Path(row["path"]).relative_to(output)
        img_path = workspace / rel
        if not img_path.is_file() or img_path.suffix.lower() in {".svg", ".emf", ".wmf"}:
            continue
        try:
            with Image.open(img_path) as raw:
                thumb = ImageOps.contain(raw.convert("RGBA"), (300, 168), Image.Resampling.LANCZOS)
        except (OSError, Image.DecompressionBombError):
            continue
        size_tag = f"{row['width']}x{row['height']}" if row["width"] and row["height"] else "?"
        scope_tag = " [M/L]" if row["from_master_or_layout"] else ""
        tiles.append((thumb, f"{row['filename']} ({size_tag}){scope_tag}"))
    if not tiles:
        return None
    cols = min(4, len(tiles))
    row_count = (len(tiles) + cols - 1) // cols
    cell_w, cell_h, pad, cap_h = 320, 180, 14, 24
    canvas = Image.new("RGB", (cols * cell_w + (cols + 1) * pad, row_count * (cell_h + cap_h) + pad), (242, 245, 249))
    draw = ImageDraw.Draw(canvas)
    for idx, (thumb, label) in enumerate(tiles):
        r, c = divmod(idx, cols)
        x = pad + c * (cell_w + pad)
        y = pad + r * (cell_h + cap_h)
        draw.rectangle([x, y, x + cell_w - 1, y + cell_h - 1], fill=(255, 255, 255), outline=(203, 213, 225))
        tx = x + (cell_w - thumb.width) // 2
        ty = y + (cell_h - thumb.height) // 2
        canvas.paste(thumb, (tx, ty), thumb)
        draw.text((x + 4, y + cell_h + 4), label[:44], fill=(30, 41, 59))
    sheet = workspace / "assets_sheet.png"
    canvas.save(sheet, format="PNG")
    return (output / "assets_sheet.png").as_posix()


def _images(
    workspace: Path,
    output: Path,
    usage: dict[str, list[int]],
    master_usage: dict[str, list[str]],
    layout_usage: dict[str, list[str]],
) -> list[dict]:
    """Keep the entire inventory, including master/layout ownership and unknown dimensions."""
    directory = workspace / "images"
    directory.mkdir(exist_ok=True)
    rows = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        try:
            width, height = _read_image_size(path.read_bytes())
        except (EOFError, Image.DecompressionBombError):
            width = height = None
        masters = master_usage.get(path.name, [])
        layouts = layout_usage.get(path.name, [])
        rows.append({
            "filename": path.name, "path": (output / path.relative_to(workspace)).as_posix(),
            "width": width, "height": height,
            "ratio": round(width / height, 2) if width and height else None,
            "bytes": path.stat().st_size, "used_on_slides": usage.get(path.name, []),
            "used_in_masters": masters, "used_in_layouts": layouts,
            "from_master_or_layout": bool(masters or layouts),
        })
    return sorted(
        rows, key=lambda row: ((row["width"] or 0) * (row["height"] or 0), row["bytes"]),
        reverse=True,
    )


def _summarize_pptx(workspace: Path, source: Path, output: Path) -> dict:
    manifest = json.loads(template_manifest_path(workspace).read_text(encoding="utf-8"))
    size = manifest["slideSize"]
    width, height = size["width_px"], size["height_px"]
    layouts = {item["path"]: item for item in manifest["layouts"]}
    masters = {item["path"]: item for item in manifest["masters"]}
    colors, fonts = Counter(), Counter()
    usage = defaultdict(list)
    slides = []
    for slide in manifest["slides"]:
        svg = AUTHORING_SVG_DIR / slide["svgFile"]
        layout = layouts.get(slide["layoutPath"])
        images = _scan_slide(workspace / svg, colors, fonts)
        images.update(slide["imageAssets"])
        if background := slide["backgroundAsset"]:
            images.add(background)
        images.update(_effective_inherited_image_assets(
            show_inherited_shapes=slide["showInheritedShapes"],
            layout_record=layout, master_record=masters.get(slide["masterPath"]),
        ))
        for name in images:
            usage[name].append(slide["index"])
        slides.append({
            "index": slide["index"], "svg_file": svg.as_posix(),
            "layout": layout["displayName"] if layout else None,
            "sample_text": " ".join(" ".join(slide["textSamples"]).split())[:100],
            "images": sorted(images),
        })
    master_usage = _owner_usage(manifest["masters"])
    layout_usage = _owner_usage(manifest["layouts"])
    images = _images(workspace, output, usage, master_usage, layout_usage)
    assets_sheet = _build_assets_sheet(workspace, output, images)
    return {
        "source_pptx": str(source), "backend": "pptx_template_import", "warnings": [],
        "canvas": {"width_px": width, "height_px": height, "viewBox": f"0 0 {width} {height}"},
        "slide_count": len(slides), "master_count": len(masters), "layout_count": len(layouts),
        "theme_colors": manifest["theme"]["colors"],
        "top_svg_colors": [{"hex": key, "count": count} for key, count in colors.most_common(12)],
        "theme_fonts": manifest["theme"]["fonts"],
        "top_svg_fonts": [{"font_family": key, "count": count} for key, count in fonts.most_common(8)],
        "slides": slides, "reusable_images": images, "assets_sheet": assets_sheet,
    }


def _preview_source(source: Path, temporary: Path) -> Path:
    """Show hidden slides in a throwaway copy so Impress keeps the original numbering."""
    with zipfile.ZipFile(source) as package:
        updates = {}
        for ref in _parse_slide_refs(package):
            slide = _read_xml(package, ref.part_name)
            if slide.get("show", "").strip().lower() in {"0", "false", "off"}:
                del slide.attrib["show"]
                updates[ref.part_name] = _xml_bytes(slide)
        if not updates:
            return source
        copy = temporary / source.name
        with zipfile.ZipFile(copy, "x", compression=zipfile.ZIP_DEFLATED) as target:
            for part in package.infolist():
                if part.filename in updates:
                    target.writestr(part.filename, updates[part.filename])
                else:
                    with package.open(part) as src, target.open(part.filename, "w") as dst:
                        shutil.copyfileobj(src, dst)
        return copy


def _preview_pptx(source: Path, workspace: Path, output: Path, slide_count: int, skip: bool) -> dict:
    if skip:
        return preview_summary(output)
    try:
        import pptx_preview

        if not pptx_preview._find_soffice():
            return preview_summary(output, status="skipped_no_libreoffice")
        preview = workspace / "preview"
        render_source = _preview_source(source, workspace.parent)
        result = _run(
            "pptx_preview.py", render_source, "--backend", "libreoffice", "--out-dir", preview,
            "--no-contact-sheet", "--json", receipt=True,
        )
        if result.get("status") == "failed":
            raise RuntimeError(result.get("error") or "Preview failed")
        pngs = [Path(path) for path in result.get("pngs", [])]
        if len(pngs) != slide_count:
            raise RuntimeError(f"Rendered {len(pngs)} of {slide_count} slides. Check the presentation in Impress.")
        sheets = build_contact_sheets(pngs, preview / "contact_sheet.png", title="Presentation preview")
        return preview_summary(output, sheets)
    except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError,
            ET.ParseError, zipfile.BadZipFile) as exc:
        error = " ".join(str(exc).split())[:300]
        return {**preview_summary(output, status="failed"), "preview_error": error}


def _inspect_pptx(source: Path, workspace: Path, output: Path, *, skip_preview: bool) -> dict:
    try:
        _run("pptx_template_import.py", source, "-o", workspace)
    except RuntimeError as exc:
        raise RuntimeError(f"Cannot inspect {source}: {exc}") from exc
    summary = _summarize_pptx(workspace, source, output)
    summary.update(_preview_pptx(source, workspace, output, summary["slide_count"], skip_preview))
    return summary


def _source_identity(summary: dict) -> tuple[str, Path]:
    """Read historical source_pptx summaries without reopening the original."""
    kind = summary.get("source_type")
    if kind is None and "source_pptx" in summary:
        kind = "pptx"
    if kind not in {"pptx", "pdf", "image"}:
        raise ValueError("Unsupported reference type")
    raw = summary.get("source_path")
    if raw is None and kind == "pptx":
        raw = summary.get("source_pptx")
    if not isinstance(raw, str) or not raw:
        raise ValueError("Missing reference source path")
    return kind, Path(raw)


def _contact_sheets(record: dict) -> list[str]:
    """Accept summaries and receipts written before pagination."""
    if "contact_sheets" in record:
        return record["contact_sheets"]
    return [record["contact_sheet"]] if record.get("contact_sheet") else []


def _index_entry(summary: dict) -> dict:
    kind, source = _source_identity(summary)
    output = _ROOT / summary["slug"]
    if summary["output_dir"] != output.as_posix():
        raise ValueError("Invalid reference output directory")
    identity = {
        "source_type": kind, "source_path": str(source), "summary_path": (output / "summary.json").as_posix(),
        "contact_sheets": _contact_sheets(summary),
    }
    if kind != "pptx":
        keys = (
            "name", "slug", "output_dir", "backend", "analysis_level", "page_count",
            "dominant_orientation", "contact_sheet", "preview_status", "warnings",
        )
        entry = {**identity, **{key: summary[key] for key in keys}, "sample_count": len(summary["sampled_pages"])}
        if kind == "pdf":
            entry["preview_mode"] = summary.get("preview_mode", "full" if entry["contact_sheet"] else "skipped")
            if "sampling" in summary:
                entry["sampling"] = summary["sampling"]
        else:
            page = summary["pages"][0]
            entry.update(image_format=summary["image_format"], width_px=page["width_px"], height_px=page["height_px"])
        for key in ("top_fill_colors", "top_stroke_colors", "top_text_colors", "top_fonts", "top_pixel_colors"):
            if key in summary:
                entry[key] = summary[key][:3] if summary[key] else summary[key]
        return entry

    images = summary["reusable_images"]
    canvas = summary["canvas"]
    return {
        **{k: v for k, v in summary.items() if k not in {"slides", "reusable_images"}},
        **identity,
        "image_count": len(images),
        "master_layout_image_count": sum(1 for item in images if item.get("from_master_or_layout")),
        "canvas_sized_image_count": sum(
            (item["width"] or 0) >= canvas["width_px"] and (item["height"] or 0) >= canvas["height_px"]
            for item in images
        ),
    }


def _published(root: Path) -> tuple[dict[Path, dict], set[str]]:
    """Recover the index from local summaries without trusting stored output paths."""
    entries = {}
    taken = {"index.json"}
    for directory in sorted(root.iterdir()):
        taken.add(directory.name.casefold())
        path = directory / "summary.json"
        if not directory.is_dir() or not path.is_file() or path.resolve() != path:
            continue
        try:
            summary = json.loads(path.read_text(encoding="utf-8"))
            if summary["slug"] != directory.name:
                raise ValueError("Reference slug does not match directory")
            entry = _index_entry(summary)
            entries[Path(entry["source_path"])] = entry
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError(f"Cannot read reference summary {path}: {exc}") from exc
    return entries, taken


def _sources(references: list[Path]) -> dict[Path, str]:
    sources = {}
    for path in references:
        source = path.expanduser().resolve()
        suffix, resolved = path.suffix.lower(), source.suffix.lower()
        kind = _REFERENCE_TYPES.get(suffix)
        if not kind or _REFERENCE_TYPES.get(resolved) != kind or (
            IMAGE_FORMATS.get(suffix) != IMAGE_FORMATS.get(resolved)
        ):
            raise ValueError(f"Expected a matching .pptx, .pdf, .png, .jpg, .jpeg or .webp reference file: {path}")
        if not source.is_file():
            raise ValueError(f"Reference file does not exist or is not a file: {source}")
        sources[source] = kind
    return sources


def _page_limit(pdf_count: int, max_pages: int | str | None, pages: str | None) -> int:
    if pages is not None and max_pages is not None:
        raise ValueError("--pages and --max-pages are mutually exclusive")
    if pages is not None and pdf_count != 1:
        raise ValueError("--pages requires exactly one PDF reference")
    if max_pages is None:
        return DEFAULT_MAX_PAGES
    if not pdf_count:
        raise ValueError("--max-pages requires at least one PDF reference")
    if not re.fullmatch(r"[0-9]+", str(max_pages)) or int(max_pages) < 1:
        raise ValueError("--max-pages must be a positive integer")
    return int(max_pages)


def inspect_references(
    project: Path, references: list[Path], *, skip_preview: bool = False,
    max_pages: int | str | None = None, pages: str | None = None,
) -> dict:
    """Inspect a batch without archiving inputs or populating the project image pool."""
    project = project.expanduser().resolve()
    if not project.is_dir():
        raise ValueError(f"Project directory does not exist: {project}")
    sources = _sources(references)
    pdfs = [path for path, kind in sources.items() if kind == "pdf"]
    limit = _page_limit(len(pdfs), max_pages, pages)
    engine = pdf_engine() if pdfs else None
    explicit = pdf_selection(pdfs[0], engine, pages=pages, max_pages=limit) if pages is not None else None

    root = project / _ROOT
    if root.resolve() != root:
        raise ValueError(f"Use an unlinked reference directory: {root}")
    root.mkdir(parents=True, exist_ok=True)
    inspected = []
    with directory_write_lock(root, lock_name=".inspect.lock"):
        entries, taken = _published(root)
        outputs = {}
        for source in sources:
            slug = entries[source]["slug"] if source in entries else _new_slug(source, taken)
            output = _ROOT / slug
            if any((project / output) in path.parents for path in sources):
                raise ValueError(f"Reference input inside the output directory: {project / output}")
            outputs[source] = output
            taken.add(slug.casefold())

        for source, kind in sources.items():
            output = outputs[source]
            with tempfile.TemporaryDirectory(dir=root, prefix=".inspect-") as temporary:
                workspace = Path(temporary) / "deck"
                if kind == "pptx":
                    summary = _inspect_pptx(source, workspace, output, skip_preview=skip_preview)
                elif kind == "pdf":
                    selection = explicit or pdf_selection(source, engine, pages=None, max_pages=limit)
                    summary = inspect_pdf(source, workspace, output, engine, selection, skip_preview=skip_preview)
                else:
                    summary = inspect_image(source, workspace, output, skip_preview=skip_preview)
                summary.update(
                    source_type=kind, source_path=str(source), name=source.name,
                    slug=output.name, output_dir=output.as_posix(),
                )
                if any(project / folder in source.parents for folder in ("sources", "images")):
                    summary["warnings"].append("This file already belongs to the project's sources or image pool.")
                entry = _index_entry(summary)
                write_atomic_json(workspace / "summary.json", summary, indent=2)
                publish_candidate_directory(workspace, project / output)
            entries[source] = entry
            inspected.append(entry)
            write_atomic_json(root / "index.json", {"references": list(entries.values())}, indent=2)
    return {"index_path": (_ROOT / "index.json").as_posix(), "references": inspected}


def _visual_cues(item: dict) -> list[str]:
    label = f"[OK] {item['name']}"
    if item.get("source_type", "pptx") == "pptx":
        canvas = item["canvas"]
        colors = ", ".join(row["hex"] for row in item["top_svg_colors"][:5])
        fonts = " / ".join(row["font_family"] for row in item["top_svg_fonts"][:2])
        return [
            f"{label} | {item['slide_count']} slides | {canvas['width_px']} x {canvas['height_px']} px",
            f"  Colors: {colors or '-'} | Fonts: {fonts or '-'}",
            f"  Images: {item['image_count']} ({item['canvas_sized_image_count']} at least canvas size, "
            f"{item['master_layout_image_count']} master/layout)",
        ]
    if item["source_type"] == "pdf":
        lines = [
            f"{label} | PDF | {item['page_count']} pages | {item['sample_count']} inspected | "
            f"{item['dominant_orientation']}",
            f"  Backend: {item['backend']} | {item['analysis_level']} analysis",
        ]
    else:
        lines = [f"{label} | Image | {item['width_px']} x {item['height_px']} px"]
    for key, name in (("fill", "Fill"), ("stroke", "Stroke"), ("text", "Text"), ("pixel", "Pixel colors")):
        if rows := item.get(f"top_{key}_colors"):
            lines.append(f"  {name}: " + ", ".join(row["hex"] for row in rows))
    if fonts := item.get("top_fonts"):
        lines.append("  Fonts: " + " / ".join(row["font_family"] for row in fonts))
    return lines


def format_inspection(receipt: dict) -> str:
    """Print the visual cues and project-relative paths for this invocation."""
    lines = []
    for item in receipt["references"]:
        lines.extend(_visual_cues(item))
        lines.extend(f"  Warning: {notice}" for notice in item.get("warnings", []))
        lines.append(f"  Summary: {item['summary_path']}")
        if sheets := _contact_sheets(item):
            lines.extend(f"  Preview: {path}" for path in sheets)
        else:
            error = f" ({item['preview_error']})" if "preview_error" in item else ""
            lines.append(f"  Preview: {item['preview_status']}{error}")
        if item.get("preview_mode") == "overview":
            lines.append(
                f"  Overview: review all sheets, then rerun with --pages <list> for {PREVIEW_EDGE}px "
                "close-ups of representative layouts."
            )
        if item.get("assets_sheet"):
            lines.append(f"  Assets: {item['assets_sheet']}")
    return "\n".join([*lines, f"Index: {receipt['index_path']}"])
