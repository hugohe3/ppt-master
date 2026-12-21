#!/usr/bin/env python3
"""
PPT Master - One-off Reference Deck Inspection

Summarize imported visuals under analysis/reference_decks/ for either Generate
mode. See docs/project.md for the output paths and preview statuses.

Usage:
    python3 scripts/project_manager.py inspect-reference <project_path> <ref.pptx> [options]

Examples:
    python3 scripts/project_manager.py inspect-reference projects/demo brand.pptx report.pptx --json

Dependencies:
    The bundled template importer, Pillow and optional LibreOffice preview tools.
"""

from __future__ import annotations

import json
import ntpath
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw, ImageOps

from delivery_artifacts import write_atomic_json
from finalize_svg import _publish_candidate_directory
from pptx_workspace import AUTHORING_SVG_DIR, template_manifest_path
from svg_quality.image_references import external_image_reference_basename
from svg_to_pptx.drawingml.elements import _read_image_size
from svg_to_pptx.drawingml.utils import parse_inline_style
from svg_write_guard import directory_write_lock
from template_import.manifest import _effective_inherited_image_assets

from .cli import sanitize_name
from .quick_verify import _run

_ROOT = Path("analysis/reference_decks")
_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")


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


def _summarize(workspace: Path, source: Path, output: Path) -> dict:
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
        "source_pptx": str(source), "name": source.name, "slug": output.name,
        "output_dir": output.as_posix(),
        "canvas": {"width_px": width, "height_px": height, "viewBox": f"0 0 {width} {height}"},
        "slide_count": len(slides), "master_count": len(masters), "layout_count": len(layouts),
        "theme_colors": manifest["theme"]["colors"],
        "top_svg_colors": [{"hex": key, "count": count} for key, count in colors.most_common(12)],
        "theme_fonts": manifest["theme"]["fonts"],
        "top_svg_fonts": [{"font_family": key, "count": count} for key, count in fonts.most_common(8)],
        "slides": slides, "reusable_images": images, "assets_sheet": assets_sheet,
    }


def _preview(source: Path, workspace: Path, output: Path, skip: bool) -> dict:
    if skip:
        return {"preview_status": "skipped", "contact_sheet": None}
    try:
        import pptx_preview

        if not pptx_preview._find_soffice():
            return {"preview_status": "skipped_no_libreoffice", "contact_sheet": None}
        sheet = Path("preview/contact_sheet.png")
        result = _run(
            "pptx_preview.py", source, "--out-dir", workspace / "preview", "--json", receipt=True,
        )
        rendered = workspace / sheet
        if result.get("status") == "failed" or not rendered.is_file() or not rendered.stat().st_size:
            raise RuntimeError(result.get("error") or "Preview produced no contact sheet")
        return {"preview_status": "passed", "contact_sheet": (output / sheet).as_posix()}
    except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        error = " ".join(str(exc).split())[:300]
        return {"preview_status": "failed", "contact_sheet": None, "preview_error": error}


def _index_entry(summary: dict) -> dict:
    images = summary["reusable_images"]
    canvas = summary["canvas"]
    return {
        **{k: v for k, v in summary.items() if k not in {"slides", "reusable_images"}},
        "summary_path": f"{summary['output_dir']}/summary.json",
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
            if summary["slug"] == directory.name:
                entries[Path(summary["source_pptx"])] = _index_entry(summary)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Cannot read reference summary {path}: {exc}") from exc
    return entries, taken


def inspect_references(project: Path, references: list[Path], *, skip_preview: bool = False) -> dict:
    """Inspect a batch without archiving inputs or populating the project image pool."""
    project = project.expanduser().resolve()
    if not project.is_dir():
        raise ValueError(f"Project directory does not exist: {project}")
    sources = []
    for path in references:
        source = path.expanduser().resolve()
        if path.suffix.lower() != ".pptx" or source.suffix.lower() != ".pptx":
            raise ValueError(f"Expected a .pptx reference file: {path}")
        if not source.is_file():
            raise ValueError(f"Reference file does not exist or is not a file: {source}")
        sources.append(source)

    root = project / _ROOT
    if root.resolve() != root:
        raise ValueError(f"Use an unlinked reference directory: {root}")
    root.mkdir(parents=True, exist_ok=True)
    inspected = []
    with directory_write_lock(root, lock_name=".inspect.lock"):
        entries, taken = _published(root)
        for source in dict.fromkeys(sources):
            slug = entries[source]["slug"] if source in entries else _new_slug(source, taken)
            output = _ROOT / slug
            if any((project / output) in path.parents for path in sources):
                raise ValueError(f"Reference input inside the output directory: {project / output}")
            with tempfile.TemporaryDirectory(dir=root, prefix=".inspect-") as temporary:
                workspace = Path(temporary) / "deck"
                _run("pptx_template_import.py", source, "-o", workspace)
                summary = _summarize(workspace, source, output)
                summary.update(_preview(source, workspace, output, skip_preview))
                write_atomic_json(workspace / "summary.json", summary, indent=2)
                _publish_candidate_directory(workspace, project / output)
            taken.add(slug.casefold())
            entries[source] = _index_entry(summary)
            inspected.append(entries[source])
            write_atomic_json(root / "index.json", {"references": list(entries.values())}, indent=2)
    return {"index_path": (_ROOT / "index.json").as_posix(), "references": inspected}


def format_inspection(receipt: dict) -> str:
    """Print the visual cues and project-relative paths for this invocation."""
    lines = []
    for item in receipt["references"]:
        canvas = item["canvas"]
        colors = ", ".join(row["hex"] for row in item["top_svg_colors"][:5])
        fonts = " / ".join(row["font_family"] for row in item["top_svg_fonts"][:2])
        preview = item["contact_sheet"] or item["preview_status"]
        if "preview_error" in item:
            preview += f" ({item['preview_error']})"
        dimensions = f"{canvas['width_px']} x {canvas['height_px']} px"
        lines.extend([
            f"[OK] {item['name']} | {item['slide_count']} slides | {dimensions}",
            f"  Colors: {colors or '-'} | Fonts: {fonts or '-'}",
            f"  Images: {item['image_count']} ({item['canvas_sized_image_count']} at least canvas size, {item['master_layout_image_count']} master/layout)",
            f"  Summary: {item['summary_path']}",
            f"  Preview: {preview}",
        ])
        if item.get("assets_sheet"):
            lines.append(f"  Assets: {item['assets_sheet']}")
    return "\n".join([*lines, f"Index: {receipt['index_path']}"])
