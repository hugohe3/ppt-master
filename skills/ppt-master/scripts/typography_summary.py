#!/usr/bin/env python3
"""
PPT Master - Typography Distribution

Summarize per-slide point-size histograms without producing diagnostics.

Usage:
    Import summarize_typography and format_typography from either checker.

Examples:
    format_typography(summarize_typography({1: Counter({12.0: 25})}))

Dependencies:
    Standard library only.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping


def _percentile(ordered: list, total: int, percentile: int) -> float | None:
    """Find the nearest rank without expanding counts into individual characters."""
    rank = (total * percentile + 99) // 100
    for pt, count in ordered:
        rank -= count
        if rank <= 0:
            return round(pt, 1)
    return None


def _below(counts: Counter, total: int, threshold: int) -> float:
    if not total:
        return 0.0
    return round(100 * sum(n for pt, n in counts.items() if pt < threshold) / total, 1)


def summarize_typography(
    slides: Mapping[str | int, Counter], *, include_unresolved: bool = False,
) -> dict:
    """Count unknown sizes (None) for density only. Preserve roster order on ties."""
    deck = Counter()
    unresolved = 0
    rows = []
    for slide, histogram in slides.items():
        counts = histogram.copy()
        unknown = counts.pop(None, 0)
        total = sum(counts.values())
        if not total and not unknown:
            continue
        deck.update(counts)
        unresolved += unknown
        rows.append({
            "slide": slide,
            "visible_chars": total + unknown,
            "p50_pt": _percentile(sorted(counts.items()), total, 50),
            "pct_below_11pt": _below(counts, total, 11),
        })

    ordered = sorted(deck.items())
    total = sum(deck.values())
    smallest = sorted(
        (row for row in rows if row["p50_pt"] is not None),
        key=lambda row: (row["p50_pt"], -row["pct_below_11pt"]),
    )
    densest = sorted(rows, key=lambda row: -row["visible_chars"])
    result = {
        "total_visible_chars": total + unresolved,
        "p10_pt": _percentile(ordered, total, 10),
        "p50_pt": _percentile(ordered, total, 50),
        "p90_pt": _percentile(ordered, total, 90),
        "pct_below_11pt": _below(deck, total, 11),
        "pct_below_12pt": _below(deck, total, 12),
        "smallest_slides": smallest[:3],
        "densest_slides": [
            {key: row[key] for key in ("slide", "visible_chars", "p50_pt")} for row in densest[:3]
        ],
    }
    if include_unresolved:
        result["unresolved_chars"] = unresolved
    return result


def summarize_svg_typography(slides: Mapping[str, Mapping[str, Counter]]) -> dict:
    """Pool visible SVG runs by category while retaining the original slide rankings."""
    pages = {}
    categories = defaultdict(Counter)
    for slide, groups in slides.items():
        pages[slide] = sum(groups.values(), Counter())
        for name, histogram in groups.items():
            categories[name].update(histogram)
    result = summarize_typography(pages)
    total = result["total_visible_chars"]
    if total:
        result["by_category"] = {
            name: {
                "pct_chars": round(100 * count / total, 1),
                "p50_pt": _percentile(sorted(histogram.items()), count, 50),
            }
            for name, histogram in categories.items() if (count := sum(histogram.values()))
        }
    return result


def format_typography(summary: dict) -> str:
    """Format one informational line for either CLI."""
    sizes = " ".join(
        f"P{p}={value:.1f}" if (value := summary[f"p{p}_pt"]) is not None else f"P{p}=n/a"
        for p in (10, 50, 90)
    )
    smallest = ", ".join(f"{row['slide']} ({row['p50_pt']:.1f})" for row in summary["smallest_slides"])
    line = (
        f"Typography (pt): {sizes} | <11pt={summary['pct_below_11pt']:.1f}% "
        f"<12pt={summary['pct_below_12pt']:.1f}% | smallest: {smallest or 'n/a'}"
    )
    if summary.get("unresolved_chars"):
        line += f" | unresolved: {summary['unresolved_chars']}"
    for name, group in summary.get("by_category", {}).items():
        line += f" | {name}={group['pct_chars']:.1f}% P50={group['p50_pt']:.1f}"
    return line
