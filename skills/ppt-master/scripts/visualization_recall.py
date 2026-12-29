#!/usr/bin/env python3
"""
PPT Master - Visualization Candidate Recall

Recall a deterministic chart or table shortlist from semantic tags, or validate
selected references against the live family catalogs.

Usage:
    python3 scripts/visualization_recall.py recall --page P03 --tag "time series" --tag "three metrics" --tag "trend"
    python3 scripts/visualization_recall.py validate chart/line_chart table/record_table

Examples:
    python3 scripts/visualization_recall.py recall --page P07 --family table \
        --tag "option comparison" --tag "shared criteria" \
        --tag "cell values" --limit 6
    python3 scripts/visualization_recall.py validate table/record_table
    python3 scripts/visualization_recall.py validate --legacy-bare process_flow

Dependencies:
    None (only uses the standard library)

See scripts/docs/visualization-recall.md for the planning workflow and output contract.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Optional

from console_encoding import configure_utf8_stdio
from recall_matching import normalize_tag
from visualization_catalog import (
    VISUALIZATION_SVG_KIND,
    VisualizationCatalogError,
    VisualizationEntry,
    load_visualization_entries,
    resolve_visualization_reference,
    visualization_families,
    visualization_resolution_payload,
)
from visualization_matching import match_confidence, score_candidate

configure_utf8_stdio()

_PAGE_RE = re.compile(r"^P\d{2,}$")


def _selected_families(family: str) -> tuple[str, ...]:
    return visualization_families() if family == "all" else (family,)


def load_catalog(family: str = "all") -> dict[str, VisualizationEntry]:
    """Load the selected live family catalogs."""
    return load_visualization_entries(
        _selected_families(family),
    )


def _catalog_payload(entry: VisualizationEntry, *, include_reference: bool = False) -> dict[str, object]:
    """Preserve the original SVG fields in candidates and fallback catalogs."""
    payload = visualization_resolution_payload(entry)
    if entry.kind == VISUALIZATION_SVG_KIND:
        del payload["kind"]
    if not include_reference:
        del payload["reference"]
    payload["summary"] = entry.summary
    return payload


def _candidate_payload(
    entry: VisualizationEntry,
    score: int,
    matched_tags: list[str],
    *,
    legacy_output: bool,
) -> dict[str, object]:
    payload = _catalog_payload(entry, include_reference=not legacy_output)
    if legacy_output:
        del payload["family"]
    payload.update(score=score, matched_tags=matched_tags)
    return payload


def recall_candidates(
    page: str,
    tags: list[str],
    limit: int,
    *,
    family: str = "all",
    force_semantic_fallback: bool = False,
    legacy_output: bool = False,
    brief: bool = False,
) -> dict[str, object]:
    """Recall a deterministic shortlist for one page."""
    entries = load_catalog(family)
    scored: list[tuple[int, VisualizationEntry, list[str]]] = []
    for entry in entries.values():
        score, matched_tags = score_candidate(entry.key, entry.summary, tags)
        if score > 0 and matched_tags:
            scored.append((score, entry, matched_tags))
    # Prefer more independent evidence, then fewer structural qualifiers.
    # The live catalog's stable order breaks any remaining ties.
    scored.sort(key=lambda item: (-item[0], -len(item[2]), item[1].key.count("_")))
    confidence = match_confidence([score for score, _, _ in scored[:2]])
    if brief:
        return {
            "confidence": confidence,
            "candidates": [
                [entry.reference, score, entry.kind] for score, entry, _ in scored[:limit]
            ],
        }

    candidates = [
        _candidate_payload(
            entry,
            score,
            matched_tags,
            legacy_output=legacy_output,
        )
        for score, entry, matched_tags in scored[:limit]
    ]

    fallback_required_before_no_match = (
        confidence in {"low", "none"} and not force_semantic_fallback
    )
    if fallback_required_before_no_match:
        no_match_instruction = (
            f"Lexical confidence is {confidence}. Select a bounded candidate when one "
            "fits; otherwise rerun the same recall with --semantic-fallback before "
            "keeping no-template-match. Keep the final negative result out of Design "
            "Spec Section VII and describe the chosen fallback in the page's Section "
            "IX block."
        )
    else:
        no_match_instruction = (
            "Use when none of the reviewed candidates fits the page structure. Keep "
            "this result out of Design Spec Section VII and describe the chosen fallback "
            "in the page's Section IX block."
        )

    result: dict[str, object] = {
        "page": page,
        "semantic_tags": tags,
        "confidence": confidence,
        "candidates": candidates,
        "no_template_match": {
            "allowed": not fallback_required_before_no_match,
            "key": "no-template-match",
            "instruction": no_match_instruction,
        },
    }
    if not legacy_output:
        result["family_filter"] = family
    if force_semantic_fallback:
        if legacy_output:
            catalog: object = {
                entry.key: entry.summary
                for entry in sorted(entries.values(), key=lambda item: item.key)
            }
        else:
            catalog = {
                entry.reference: _catalog_payload(entry)
                for entry in sorted(
                    entries.values(),
                    key=lambda item: (item.family, item.key),
                )
            }
        result["semantic_fallback"] = {
            "reason": "requested-after-bounded-review",
            "instruction": (
                "Semantically compare the page tags with every returned selection rule. "
                "Choose one exact catalog reference or keep no-template-match; lexical "
                "overlap is not required in this review."
            ),
            "reference_pattern": "family/key",
            "catalog": catalog,
        }
    return result


def _run_recall(args: argparse.Namespace) -> int:
    page = args.page.upper()
    if not _PAGE_RE.fullmatch(page):
        print("Error: --page must match P<NN>, for example P03.", file=sys.stderr)
        return 2

    distinct: dict[str, str] = {}
    for tag in args.tag:
        distinct.setdefault(normalize_tag(tag), tag.strip())
    if "" in distinct or not 1 <= len(distinct) <= 8:
        print("Error: recall requires 1-8 distinct non-empty --tag values.", file=sys.stderr)
        return 2

    result = recall_candidates(
        page,
        list(distinct.values()),
        args.limit,
        family=args.family,
        force_semantic_fallback=args.semantic_fallback,
        legacy_output=args.legacy_output,
        brief=args.brief,
    )
    if args.brief:
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def _resolve_validation_value(
    raw: str,
    family: str,
    *,
    allow_legacy_bare: bool,
) -> VisualizationEntry:
    if "/" in raw:
        return resolve_visualization_reference(raw)
    if family != "all":
        return resolve_visualization_reference(f"{family}/{raw}")
    return resolve_visualization_reference(
        raw,
        allow_legacy_bare=allow_legacy_bare,
    )


def _run_validate(args: argparse.Namespace) -> int:
    invalid: list[str] = []
    needs_recall = False
    resolved: dict[str, tuple[str, VisualizationEntry]] = {}
    for raw in dict.fromkeys(args.keys):
        value = raw.strip()
        try:
            entry = _resolve_validation_value(
                value,
                args.family,
                allow_legacy_bare=args.legacy_bare,
            )
        except VisualizationCatalogError as exc:
            invalid.append(raw)
            if "/" not in value and args.family == "all" and not args.legacy_bare:
                print(f"Error: {exc}. Try chart/column_chart or table/record_table.", file=sys.stderr)
            else:
                needs_recall = True
        else:
            # Only deduplicate successfully resolved identifiers by case.
            resolved.setdefault(value.casefold(), (value, entry))

    valid_entries = resolved.values()
    if args.legacy_output:
        valid: object = sorted(raw for raw, _entry in valid_entries)
    else:
        valid = [
            visualization_resolution_payload(entry)
            for _raw, entry in sorted(
                valid_entries,
                key=lambda item: (item[1].kind, item[1].family, item[1].key),
            )
        ]
    result: dict[str, object] = {"invalid": sorted(invalid), "valid": valid}
    if args.legacy_output:
        result["resolved"] = [
            {"input": raw, **visualization_resolution_payload(entry)}
            for raw, entry in sorted(valid_entries, key=lambda item: item[0])
        ]
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    if needs_recall:
        mapping_name = (
            "page_charts"
            if args.legacy_output or args.legacy_bare
            else "page_visualizations"
        )
        print(
            "Error: replace each invalid reference with one returned by recall, or "
            f"keep no-template-match out of Section VII and {mapping_name} while "
            "recording the custom fallback in the page's Section IX block.",
            file=sys.stderr,
        )
    return 1 if invalid else 0


def _add_family_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--family",
        choices=("all",) + visualization_families(),
        default="all",
        help="Limit candidates to one family (default: all).",
    )


def build_parser(*, legacy_output: bool = False) -> argparse.ArgumentParser:
    description = (
        "Recall legacy chart-catalog candidates or validate selected keys."
        if legacy_output
        else "Recall visualization candidates or validate selected references."
    )
    parser = argparse.ArgumentParser(
        description=description,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.set_defaults(legacy_output=legacy_output)
    subparsers = parser.add_subparsers(dest="command", required=True)

    recall = subparsers.add_parser("recall", help="Recall candidates for one page.")
    recall.add_argument("--page", required=True, help="Planned page key, for example P03.")
    recall.add_argument(
        "--tag",
        action="append",
        required=True,
        help="Chinese or English semantic tag; repeat for 1-8 distinct tags.",
    )
    recall.add_argument(
        "--limit",
        type=int,
        choices=range(3, 9),
        default=6,
        metavar="3..8",
        help="Candidate count (default: 6).",
    )
    output = recall.add_mutually_exclusive_group()
    output.add_argument(
        "--brief",
        action="store_true",
        help="Return only confidence and [reference, score, kind] candidates.",
    )
    output.add_argument(
        "--semantic-fallback",
        action="store_true",
        help="Include the selected live catalogs after a low-confidence review.",
    )
    _add_family_argument(recall)
    recall.set_defaults(handler=_run_recall)

    validate = subparsers.add_parser("validate", help="Validate selected references.")
    validate.add_argument("keys", nargs="+", help="One or more keys or family/key references.")
    validate.add_argument(
        "--legacy-bare",
        action="store_true",
        default=legacy_output,
        help=(
            argparse.SUPPRESS
            if legacy_output
            else "Allow unqualified keys from an existing legacy page_charts mapping."
        ),
    )
    _add_family_argument(validate)
    validate.set_defaults(handler=_run_validate)
    return parser


def main(
    argv: Optional[list[str]] = None,
    *,
    legacy_output: bool = False,
) -> int:
    parser = build_parser(legacy_output=legacy_output)
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except VisualizationCatalogError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
