#!/usr/bin/env python3
"""PPT Master - Composition methods

Join bundled studies to editorial groups without changing their geometry.

Usage:
    from composition_methods import attach_methods, browse_methods

Examples:
    python3 scripts/composition_recall.py --methods
    python3 scripts/composition_recall.py --list --method group-span

Dependencies:
    Standard library.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1] / "templates/compositions"
_PREFIXES = {"business.regions.json": "B", "creative.regions.json": "C"}


def attach_methods(path: Path, rows: list[dict]) -> None:
    """Annotate the two shipped files only. A local catalog can reuse names and page numbers."""
    prefix = _PREFIXES.get(path.name)
    if not prefix or path.parent != _ROOT:
        return
    try:
        index = json.loads((_ROOT / "methods.json").read_text(encoding="utf-8"))
        by_id = {f"{prefix}{row['page']:03d}": row for row in rows}
        annotations = {}
        for i, (name, method) in enumerate(index["methods"].items()):
            for j, (group, entry) in enumerate(method["groups"].items()):
                cases = entry.get("cases", [])
                members = [group, *cases, *entry.get("variants", [])]
                for k, key in enumerate(members):
                    if not key.startswith(prefix):
                        continue
                    if key in annotations or key not in by_id:
                        raise ValueError(f"Duplicate or unknown study {key}")
                    featured = entry.get("featured", False)
                    if type(featured) is not bool:
                        raise ValueError(f"Invalid featured flag for group {group}")
                    info = dict(method=name, study_group=group, study_id=key, cue=entry["cue"])
                    if featured:
                        info["featured"] = True
                    if key in cases:
                        info["boundary_case"] = True
                    if key in index["foreground_slots"]:
                        slots = index["foreground_slots"][key]
                        count = sum(r[0] == "picture" for r in by_id[key]["regions"])
                        if (not slots or len(slots) != len(set(slots))
                                or any(type(n) is not int or not 1 <= n <= count for n in slots)):
                            raise ValueError(f"Invalid foreground slots for {key}")
                        info["foreground_slots"] = slots
                    annotations[key] = (info, method["guide"], (i, j, k))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"Skipping composition methods for {path.name}: {exc}", file=sys.stderr)
        return
    for key, (info, guide, order) in annotations.items():
        by_id[key].update(info, _method_guide=guide, _method_order=order)


def browse_methods(rows: list[dict], method: str | None = None) -> list[dict]:
    """Show one available example per method or group, respecting catalog selection."""
    indexed = [r for r in rows if "_method_order" in r and (not method or r["method"] == method)]
    entries = {}
    featured_groups: dict[str, set[str]] = {}
    for row in sorted(indexed, key=lambda r: r["_method_order"]):
        key = row["study_group"] if method else row["method"]
        if key not in entries:
            item = dict(method=row["method"], study_id=row["study_id"], catalog=row["catalog"],
                        page=row["page"], job=row["job"], studies=0)
            if method:
                item.update(study_group=key, cue=row["cue"])
                if row.get("featured"):
                    item["featured"] = True
            else:
                item.update(guide=row["_method_guide"], featured_groups=0)
            entries[key] = item
        entries[key]["studies"] += 1
        if not method and row.get("featured"):
            featured_groups.setdefault(key, set()).add(row["study_group"])
            entries[key]["featured_groups"] = len(featured_groups[key])
    return list(entries.values())
