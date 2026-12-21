#!/usr/bin/env python3
"""
PPT Master - Imported Image Provenance

Register supplied files and refresh the project's image analysis. See docs/project.md.

Usage:
    Called once per import-sources batch while the project import lock is held.

Examples:
    python3 scripts/project_manager.py import-sources projects/demo photo.jpg

Dependencies:
    Pillow, analyze_images and local image manifest and export helpers.
"""

from __future__ import annotations

from contextlib import redirect_stdout
from pathlib import Path

import analyze_images
from delivery_artifacts import utc_timestamp, write_atomic_json
from svg_quality.image_references import read_image_sources_manifest
from svg_to_pptx.drawingml.elements import _read_image_size
from svg_write_guard import directory_write_lock


def load_sources(path: Path) -> dict:
    """Apply the checker's provenance contract before staging or merging."""
    if path.parent.is_symlink():
        raise RuntimeError(f"Expected an unlinked images directory at {path.parent}")
    if not path.exists() and not path.is_symlink():
        return {
            "generated_at": utc_timestamp(),
            "license_verification": "Supplied files require manual review before external delivery.",
            "items": [],
        }
    payload, error = read_image_sources_manifest(path)
    if error:
        raise RuntimeError(f"{error}. Repair or restore image_sources.json before importing images.")
    return payload


def _analyze(images: Path) -> dict[str, dict]:
    """Use the analyzer's oriented raster sizes and the exporter's intrinsic vector bounds."""
    with redirect_stdout(None):
        rows = {row["filename"]: row for row in analyze_images.analyze_images(str(images))}
    for path in images.iterdir():
        suffix = path.suffix.lower()
        office = suffix in analyze_images.OFFICE_VECTOR_EXTENSIONS
        if not (office or suffix == ".svg") or not path.is_file():
            continue
        width, height = _read_image_size(path.read_bytes())
        if not width or not height:
            continue
        width = int(width) if width == int(width) else width
        height = int(height) if height == int(height) else height
        # The analyzer uses display-size stand-ins for converter vectors and skips
        # vectors without display metadata. Preserve any source-specific fields.
        row = rows.setdefault(path.name, {
            "filename": path.name, "format": suffix[1:].upper(),
            "asset_kind": "office_vector" if office else "vector",
            "svg_renderable": not office, "pptx_native_supported": True,
            "filesize_kb": path.stat().st_size / 1024,
        })
        row.update(width=width, height=height, aspect_ratio=width / height, ratio_source="native",
                   category=analyze_images.classify_ratio(width / height))
    return rows


def register_images(project: Path, staged: dict[str, Path]) -> str:
    """Append only this batch's missing filenames, preserving all existing provenance."""
    images = project / "images"
    path = images / "image_sources.json"
    with directory_write_lock(images, lock_name=".image-sources.lock"):
        payload = load_sources(path)
        rows = _analyze(images)
        # Display-ratio stand-ins belong in the CSV only, never in source dimensions.
        measured = {name for name, row in rows.items() if row["ratio_source"] == "native"}
        known = {item["filename"].casefold() for item in payload["items"]}
        additions = []
        for name, source in staged.items():
            if name.casefold() in known:
                continue
            item = {
                "filename": name, "source_path": source.relative_to(project).as_posix(),
                "status": "Existing", "provider": "provided", "selection_method": "imported-source",
                "license_tier": "manual", "attribution_required": False, "attribution_text": "",
            }
            if name in measured:
                item.update(width=rows[name]["width"], height=rows[name]["height"])
            additions.append(item)
            known.add(name.casefold())
        if additions:
            payload["items"].extend(additions)
            write_atomic_json(path, payload, indent=2)
    with redirect_stdout(None):
        analyze_images.save_csv([rows[name] for name in sorted(rows)], project / "analysis/image_analysis.csv")
    missing = staged.keys() - measured
    if missing:
        return f"Images staged: {len(staged)} (dimensions unavailable for {len(missing)}: {min(missing)})"
    return f"Images staged: {len(staged)} (image_sources.json & analysis/image_analysis.csv ready)"
