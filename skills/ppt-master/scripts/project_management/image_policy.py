#!/usr/bin/env python3
"""
PPT Master - Confirmed Image Sources

Validate the acquisition boundary shared by Confirm UI, Design Specs and generation.

Usage:
    Import image_sources() and validate_ai_path().

Examples:
    validate_ai_path("auto", ["unrestricted"])

Dependencies:
    Standard library only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

AI_IMAGE_PATHS = ("auto", "api", "host-native", "manual")
_SOURCES = ("unrestricted", "provided", "web", "ai", "placeholder", "none")


def image_sources(value: object) -> list[str]:
    """Accept legacy single IDs and reject contradictory acquisition boundaries."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value:
        raise ValueError("image_usage must contain at least one source")
    sources = ["web" if item == "search" else item for item in value]
    if not all(item in _SOURCES for item in sources) or len(set(sources)) != len(sources):
        raise ValueError("image_usage must contain distinct catalog source IDs")
    if len(sources) > 1 and ("unrestricted" in sources or "none" in sources):
        raise ValueError('image_usage "unrestricted" and "none" must each be selected alone')
    return sources


def image_source_allowed(source: str, sources: list[str]) -> bool:
    """Map an acquisition or local generator to its confirmed source."""
    usage = {"user": "provided", "script": "provided", "slice": "ai"}.get(source, source)
    return "none" not in sources and ("unrestricted" in sources or usage in sources)


def quick_image_task_errors(project: Path) -> list[str]:
    """Check active Quick acquisitions even if a file with the target name exists."""
    errors = []
    for name in ("image_queries.json", "image_prompts.json"):
        path = project / "images" / name
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            items = data.get("items") if isinstance(data, dict) else None
            if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
                raise ValueError("expected an items array of image tasks")
        except (OSError, ValueError) as exc:
            errors.append(f"Cannot check images/{name}: {exc}. Repair the manifest before export.")
            continue
        for index, item in enumerate(items):
            if item.get("required") is False or item.get("active") is False or any(
                item.get(flag) is True for flag in ("optional", "skipped", "cancelled", "replanned")
            ):
                continue
            status = str(item.get("status", "")).strip()
            if status.casefold() in {"needs-selection", "needs-manual", "pending", "failed"}:
                filename = item.get("filename") or f"items[{index}]"
                errors.append(f"images/{name}: {filename} is {status}. Complete or replan the required image.")
    return errors


def validate_ai_path(path: object, sources: list[str]) -> None:
    """Permit the inactive sentinel only when AI acquisition is excluded."""
    if path == "none" and "ai" not in sources and "unrestricted" not in sources:
        return
    if path not in AI_IMAGE_PATHS:
        raise ValueError(f"image_ai_path must be one of {', '.join(AI_IMAGE_PATHS)}")


def design_image_sources(info: dict[str, str]) -> list[str]:
    """Read §I Image Usage as a single ID, comma-separated IDs or a JSON array."""
    raw = info.get("Image Usage", "unrestricted")
    try:
        sources = image_sources(json.loads(raw) if raw.startswith("[") else re.split(r"\s*,\s*", raw))
        if "AI Image Acquisition Path" in info:
            validate_ai_path(info["AI Image Acquisition Path"], sources)
    except ValueError as exc:
        raise ValueError(f"design_spec.md §I Image Usage / AI Image Acquisition Path: {exc}") from exc
    return sources
