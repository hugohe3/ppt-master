#!/usr/bin/env python3
"""
PPT Master - Slide Roster Helpers

Orders slide SVG filenames by numeric segments for consistent page rosters.

Usage:
    Imported by export, validation, preview, animation, and narration tools.

Examples:
    discover_slide_svgs(Path("projects/demo/svg_output"))

Dependencies:
    None (only uses standard library)
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path


_NUMBER_RE = re.compile(r"(\d+)")
_LEGACY_SLIDE_INDEX_RE = re.compile(r"slide_?(\d+)")


def _slide_filename_sort_key(
    path: Path,
) -> tuple[tuple[tuple[int, int | str], ...], str]:
    """Order numeric filename segments by value, then break ties by name."""
    name = path.name
    folded = name.casefold()
    segments = tuple(
        (0, int(segment)) if segment.isdigit() else (1, segment)
        for segment in _NUMBER_RE.split(folded)
    )
    return segments, name


def sort_slide_paths(paths: Iterable[Path]) -> list[Path]:
    """Order per-page files (SVG, notes, SRT) by numeric filename segments."""
    return sorted(paths, key=_slide_filename_sort_key)


def discover_slide_svgs(directory: Path) -> list[Path]:
    """Return direct child SVG files in numeric filename order."""
    return sort_slide_paths(directory.glob("*.svg"))


def legacy_slide_index_from_stem(stem: str) -> int | None:
    """Return the 1-based slide index for an exact legacy ``slide01`` / ``slide_01`` stem."""
    match = _LEGACY_SLIDE_INDEX_RE.fullmatch(stem)
    if match is None:
        return None
    index = int(match.group(1))
    return index if index > 0 else None
