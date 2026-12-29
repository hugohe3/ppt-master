#!/usr/bin/env python3
"""
PPT Master - Icon Sync

Copy chosen library icons into `<project>/icons/<lib>/` when selected. Missing
names exit non-zero before export. Known basenames need no separate existence
check; search the chosen library only for unresolved concepts.

Project-local custom icons count as satisfied. In one resource-selection batch,
`simple-icons` may accompany one of the four stylistic libraries for
real brand marks.

Usage:
    python3 scripts/icon_sync.py <project_path> <lib/name> [<lib/name> ...]
    python3 scripts/icon_sync.py search <query> [<query> ...] [--library <lib>] [--limit N]
    python3 scripts/icon_sync.py search-batch --library <lib> [--limit 4] (--input FILE_OR_DASH | TERM ...)

Examples:
    python3 scripts/icon_sync.py projects/deck tabler-outline/home tabler-outline/chart
    python3 scripts/icon_sync.py projects/deck tabler-outline/home simple-icons/github
    python3 scripts/icon_sync.py search idea --library tabler-outline
    python3 scripts/icon_sync.py search growth --limit 10
    python3 scripts/icon_sync.py search-batch --library tabler-outline idea growth "arrow up"

Dependencies:
    None (standard library only).

See references/executor-base.md §4 and templates/icons/README.md.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple, Optional

from console_encoding import configure_utf8_stdio

configure_utf8_stdio()

_STYLISTIC_LIBRARIES = {
    "chunk-filled",
    "phosphor-duotone",
    "tabler-filled",
    "tabler-outline",
}
_SYNC_LIBRARIES = _STYLISTIC_LIBRARIES | {"simple-icons"}
_GLOBAL_ICONS_DIR = Path(__file__).resolve().parent.parent / "templates" / "icons"
_SEARCH_HINT = "Try concrete English keywords such as 'arrow up' or 'chart'."
_TABLER_TAGS_RE = re.compile(r"tags:\s*\[([^\]]*)\]", re.IGNORECASE)
_TABLER_CAT_RE = re.compile(r"category:\s*([A-Za-z0-9_-]+)", re.IGNORECASE)
_SVG_TITLE_RE = re.compile(r"<title>([^<]+)</title>", re.IGNORECASE)


def _read_svg_header_metadata(
    svg_path: Path,
) -> tuple[str, tuple[str, ...], str]:
    """Read (category, tags, title) from the first 512 bytes of one source SVG."""
    try:
        with open(svg_path, "rb") as handle:
            head = handle.read(512).decode("utf-8", errors="ignore")
    except OSError:
        return "", (), ""
    cat_match = _TABLER_CAT_RE.search(head)
    category = cat_match.group(1).strip().lower() if cat_match else ""
    tags_match = _TABLER_TAGS_RE.search(head)
    tags = (
        tuple(
            token.strip().strip("\"'").lower()
            for token in tags_match.group(1).split(",")
            if token.strip().strip("\"'")
        )
        if tags_match
        else ()
    )
    title_match = _SVG_TITLE_RE.search(head)
    title = html.unescape(title_match.group(1)).strip() if title_match else ""
    return category, tags, title


class _Icon(NamedTuple):
    library: str
    stem: str
    category: str
    tags: tuple[str, ...]
    title: str


def _query_tokens(query_terms: list[str]) -> list[str]:
    tokens = [
        piece.lower()
        for raw in query_terms
        for piece in re.split(r"[\s,/_-]+", raw.strip())
        if piece
    ]
    if not tokens:
        raise ValueError("search requires at least one non-empty query keyword")
    return tokens


def _load_icon_catalog(library: str | None, global_dir: Path) -> list[_Icon]:
    """Read source names and metadata once per invocation, sharing Tabler headers."""
    if library is not None:
        if library not in _SYNC_LIBRARIES:
            allowed = ", ".join(sorted(_SYNC_LIBRARIES))
            raise ValueError(
                f"unsupported icon library {library!r}; choose from: {allowed}"
            )
        libraries = [library]
    else:
        libraries = [
            "tabler-outline",
            "tabler-filled",
            "phosphor-duotone",
            "chunk-filled",
            "simple-icons",
        ]

    @lru_cache(maxsize=None)
    def tabler_meta(stem: str) -> tuple[str, tuple[str, ...]]:
        cat, tags, _ = _read_svg_header_metadata(global_dir / "tabler-outline" / f"{stem}.svg")
        return cat, tags

    catalog = []
    for lib in libraries:
        lib_dir = global_dir / lib
        if not lib_dir.is_dir():
            continue
        for svg_path in sorted(lib_dir.glob("*.svg")):
            stem = svg_path.stem
            category = ""
            tags: tuple[str, ...] = ()
            title = ""
            if lib in {"tabler-outline", "tabler-filled"}:
                category, tags = tabler_meta(stem)
            elif lib == "simple-icons":
                _, _, title = _read_svg_header_metadata(svg_path)
            catalog.append(_Icon(lib, stem, category, tags, title))
    return catalog


def _rank_icons(catalog: list[_Icon], tokens: list[str], limit: int) -> list[tuple[int, str, str, str]]:
    """Rank by the weakest token match, then by name length, library and name."""
    scored = []
    full_query = "-".join(tokens)
    for lib, stem, category, tags, title in catalog:
        stem_lower = stem.lower()
        stem_parts = stem_lower.split("-")
        title_lower = title.lower()
        worst_tier = 0
        matched_via_tags: list[str] = []
        matched_via_title = False
        for tok in tokens:
            if stem_lower == full_query:
                tier = 0
            elif tok in stem_parts:
                tier = 1
            elif title_lower and (tok == title_lower or tok in re.split(r"[\s/_-]+", title_lower)):
                tier = 2
                matched_via_title = True
            elif tok == category or tok in tags:
                tier = 3
                matched_via_tags.append(tok)
            elif tok in stem_lower:
                tier = 4
            elif tok in title_lower:
                tier = 4
                matched_via_title = True
            elif any(tok in tag for tag in tags) or tok in category:
                tier = 4
                matched_via_tags.extend(tag for tag in tags if tok in tag and tag not in matched_via_tags)
            else:
                break
            worst_tier = max(worst_tier, tier)
        else:
            note = ""
            if matched_via_title and title:
                note = f"[title: {title}]"
            elif matched_via_tags:
                note = f"[tags: {', '.join(matched_via_tags[:4])}]"
            if worst_tier == 4:
                note = f"{note} [substring match]".strip()
            scored.append((worst_tier, lib, stem, note))

    scored.sort(key=lambda item: (item[0], len(item[2]), item[1], item[2]))
    return scored[:limit]


def search_icons(
    query_terms: list[str],
    *,
    library: str | None = None,
    limit: int = 20,
    global_dir: Path = _GLOBAL_ICONS_DIR,
) -> list[tuple[str, str]]:
    """Match all keywords as one query and return ranked (library/name, note) pairs."""
    tokens = _query_tokens(query_terms)
    if limit <= 0:
        raise ValueError("--limit must be a positive integer")
    matches = _rank_icons(_load_icon_catalog(library, global_dir), tokens, limit)
    return [(f"{lib}/{stem}", note) for _, lib, stem, note in matches]


def _split_name(icon_name: str) -> tuple[str, str]:
    """Validate and split one complete bundled ``library/name`` id."""
    if icon_name.count("/") != 1:
        raise ValueError(
            f"icon id must use the complete library/name form: {icon_name!r}"
        )
    lib, name = icon_name.split("/", 1)
    if lib not in _SYNC_LIBRARIES:
        raise ValueError(f"unsupported bundled icon library: {lib!r}")
    if (
        not name
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or Path(name).name != name
    ):
        raise ValueError(f"invalid icon name: {name!r}")
    return lib, name


def sync_icons(project_path: Path, icon_names: list[str], global_dir: Path = _GLOBAL_ICONS_DIR) -> tuple[list[str], list[str]]:
    """Copy each `lib/name` from the global library into `<project>/icons/`.

    Returns (copied, missing). A name already present in the project (e.g. a
    custom icon) counts as satisfied, not missing.
    """
    project_icons = project_path / "icons"
    copied: list[str] = []
    missing: list[str] = []

    for raw in icon_names:
        lib, name = _split_name(raw)
        src = global_dir / lib / f"{name}.svg"
        dst = project_icons / lib / f"{name}.svg"
        if src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(f"{lib}/{name}")
        elif dst.is_file():
            copied.append(f"{lib}/{name} (already in project)")
        else:
            missing.append(f"{lib}/{name}")

    return copied, missing


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Copy chosen library icons into a project's icons/ folder; report missing ones.",
        epilog="Use search --help for one query or search-batch --help for independent concepts.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "project_path",
        help="Project directory (prefix search or search-batch with ./ when used as directory names)",
    )
    parser.add_argument("icons", nargs="+", help="Icon names to copy, e.g. chunk-filled/home")
    return parser


def build_search_parser(*, batch: bool = False) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="icon_sync.py search-batch" if batch else "icon_sync.py search",
        description=(
            "Search bundled icons by keyword across filenames, Tabler tags, "
            "and Simple Icons titles."
        ),
    )
    if batch:
        parser.add_argument("query", nargs="*", metavar="TERM", help="Independent concepts, one per argument")
        parser.add_argument("--input", metavar="FILE_OR_DASH", help="JSON array of terms from a file or - for stdin")
    else:
        parser.add_argument("query", nargs="+", help="One or more keywords to match (e.g. idea, growth, github)")
    parser.add_argument(
        "--library",
        "-l",
        choices=sorted(_SYNC_LIBRARIES),
        required=batch,
        default=None,
        help="Restrict search to one bundled library",
    )
    parser.add_argument(
        "--limit",
        "-n",
        type=int,
        default=4 if batch else 20,
        help="Maximum results per query (default: %(default)s)",
    )
    return parser


def _batch_results(args: argparse.Namespace) -> dict:
    """Validate every concept before loading the selected library."""
    if args.limit <= 0:
        raise ValueError("--limit must be a positive integer")
    terms = args.query
    if args.input is not None:
        if terms:
            raise ValueError("provide positional terms or --input, not both")
        raw = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
        try:
            terms = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"--input expects a JSON array of concept strings: {exc}") from exc
    if not isinstance(terms, list) or not terms or not all(isinstance(term, str) for term in terms):
        raise ValueError("provide terms or --input with a non-empty JSON array of non-empty strings")
    queries = {term: _query_tokens([term]) for term in terms}
    catalog = _load_icon_catalog(args.library, _GLOBAL_ICONS_DIR)
    results = {
        term: [
            {"id": f"{lib}/{stem}", "score": 5 - tier}
            for tier, lib, stem, _ in _rank_icons(catalog, tokens, args.limit)
        ]
        for term, tokens in queries.items()
    }
    return {"library": args.library, "limit": args.limit, "results": results}


def _main_search(argv: list[str], *, batch: bool = False) -> int:
    args = build_search_parser(batch=batch).parse_args(argv)
    try:
        if batch:
            payload = _batch_results(args)
            print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
            if not all(payload["results"].values()):
                print(f"Some queries matched no bundled icons. {_SEARCH_HINT}", file=sys.stderr)
            return 0
        matches = search_icons(
            args.query,
            library=args.library,
            limit=args.limit,
        )
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    if not matches:
        lib_note = f" in {args.library}" if args.library else ""
        print(
            f"No bundled icons match {' '.join(args.query)!r}{lib_note}. {_SEARCH_HINT}",
            file=sys.stderr,
        )
        return 1
    for icon_id, note in matches:
        print(f"{icon_id}  {note}" if note else icon_id)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] in {"search", "search-batch"}:
        return _main_search(raw_argv[1:], batch=raw_argv[0] == "search-batch")

    args = build_parser().parse_args(raw_argv)
    project = Path(args.project_path)
    if not project.is_dir():
        print(f"[ERROR] project not found: {project}", file=sys.stderr)
        return 1

    try:
        requested_libraries = {_split_name(raw)[0] for raw in args.icons}
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    stylistic_libraries = sorted(requested_libraries & _STYLISTIC_LIBRARIES)
    if len(stylistic_libraries) > 1:
        print(
            f"[ERROR] mixed stylistic icon libraries: {', '.join(stylistic_libraries)}",
            file=sys.stderr,
        )
        print(
            "Choose one of the four stylistic libraries per selection batch; "
            "simple-icons may coexist for real brand marks.",
            file=sys.stderr,
        )
        return 1

    copied, missing = sync_icons(project, args.icons)

    if copied:
        print(f"[OK] {len(copied)} icon(s) in {project / 'icons'}:", file=sys.stderr)
        for c in copied:
            print(f"     + {c}", file=sys.stderr)

    if missing:
        print(f"\n[MISSING] {len(missing)} icon(s) not in the library — re-pick before continuing:", file=sys.stderr)
        for m in missing:
            lib = m.split("/", 1)[0]
            print(
                f'     ✗ {m}   (search: python3 scripts/icon_sync.py search <keyword> --library {lib})',
                file=sys.stderr,
            )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
