#!/usr/bin/env python3
"""
PPT Master - Font Resolver

Resolve one typeface against bundled metadata without consulting installed fonts.
DrawingML stack selection and generic CSS fallbacks live in drawingml.utils.

Usage:
    Import resolve_font_face or catalog_entry_for_family from this module.

Examples:
    face = resolve_font_face("Noto Serif SC Medium")
    bold = catalog_entry_for_family("IBM Plex Mono", 700)

Dependencies:
    None (only uses the standard library)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path


EAST_ASIAN_SCRIPTS = frozenset({"Hans", "Hant", "Jpan", "Hang"})


@dataclass(frozen=True)
class ResolvedFontFace:
    """Keep the exported family distinct from its source and metrics family."""

    requested_family: str
    family: str
    base_family: str
    weight: int
    catalog_id: str | None = None
    scripts: tuple[str, ...] = ()
    category: str = ""
    availability: str = "unknown"
    real_weights: tuple[int, ...] = ()
    file_sha256: str | None = None


@cache
def load_font_catalog() -> dict[str, dict]:
    """Return the bundled records keyed by source ID, shared read-only."""
    path = Path(__file__).with_name("font_catalog.json")
    with path.open(encoding="utf-8") as handle:
        records = json.load(handle)["fonts"]
    return {entry["id"]: entry for entry in records}


@cache
def _face_index() -> dict[tuple[str, int | None], tuple[dict, str]]:
    """Index aliases and separate static files without relying on file order."""
    index = {}
    for entry in load_font_catalog().values():
        family = entry["family"]
        # Only static sources have a file per weight. A variable font's
        # weight_class describes the axis default, which may be as low as 100.
        static_weight = None if entry.get("axes") else entry.get("weight_class")
        for name in (family, *entry.get("aliases", ())):
            key = name.casefold()
            index[key, static_weight] = entry, family
            if static_weight == 400:
                index[key, None] = entry, family
            for variant in entry.get("named_weights", {}):
                spelling = name + variant.removeprefix(family)
                index[spelling.casefold(), None] = entry, variant
    return index


@lru_cache(maxsize=512)
def resolve_font_face(family: str, weight: int | None = None) -> ResolvedFontFace:
    """Resolve a name or alias, preserving named instances and unknown faces."""
    name = family.strip().strip("'\"").strip()
    key = name.casefold()
    index = _face_index()
    match = index.get((key, weight)) or index.get((key, None))
    if match is None:
        return ResolvedFontFace(
            requested_family=family, family=name, base_family=name,
            weight=400 if weight is None else weight,
        )
    entry, exported = match
    named_weight = entry.get("named_weights", {}).get(exported)
    weights = (named_weight,) if named_weight else tuple(entry["real_weights"])
    if weight is None:
        weight = 400 if 400 in weights else weights[0]
    return ResolvedFontFace(
        requested_family=family,
        family=exported,
        base_family=entry["family"],
        weight=named_weight or weight,
        catalog_id=entry["id"],
        scripts=tuple(entry["scripts"]),
        category=entry["category"],
        availability=entry["availability"],
        real_weights=weights,
        file_sha256=entry.get("sha256"),
    )


def catalog_entry_for_family(family: str, weight: int | None = None) -> dict | None:
    """Look up the source record for a family, alias or named instance."""
    face = resolve_font_face(family, weight)
    return load_font_catalog().get(face.catalog_id) if face.catalog_id else None


def is_east_asian_face(face: str | ResolvedFontFace) -> bool:
    """Classify CJK faces as East Asian even when they also cover Latin."""
    if isinstance(face, str):
        face = resolve_font_face(face)
    return not EAST_ASIAN_SCRIPTS.isdisjoint(face.scripts)


def face_has_real_weight(face: str | ResolvedFontFace, weight: int) -> bool:
    """Check a static weight or the continuous range of a verified weight axis."""
    if isinstance(face, str):
        face = resolve_font_face(face)
    if face.family != face.base_family or not face.catalog_id:
        return weight in face.real_weights
    axis = load_font_catalog()[face.catalog_id].get("axes", {}).get("wght")
    if axis:
        return axis[0] <= weight <= axis[2]
    return weight in face.real_weights
