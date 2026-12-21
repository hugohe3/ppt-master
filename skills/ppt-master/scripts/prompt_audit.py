#!/usr/bin/env python3
"""
PPT Master - Prompt Budget Audit Tool

Audits the repository's agent-facing documents without modifying them. Reports
exact o200k_base token counts, declared load-set budgets, Markdown references,
registry claims, schema-definition candidates, and cross-file duplication.

Usage:
    python3 scripts/prompt_audit.py
    python3 scripts/prompt_audit.py --json
    python3 scripts/prompt_audit.py --root /path/to/ppt-master

Examples:
    python3 skills/ppt-master/scripts/prompt_audit.py
    python3 skills/ppt-master/scripts/prompt_audit.py --json | python3 -m json.tool

Dependencies:
    tiktoken (o200k_base encoding)
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import statistics
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath
from typing import Any, Iterable
from urllib.parse import unquote

from console_encoding import configure_utf8_stdio
from project_management.spec_blocks import markdown_lines

configure_utf8_stdio()


_MARKDOWN_LINK_RE = re.compile(r"(?<![!\\])\[([^\]]+)\]\(((?:[^()]|\([^()]*\))+)\)")
_HTML_ANCHOR_RE = re.compile(r"""<[a-z][^>]*?\s(?:id|name)\s*=\s*["']([^"']+)["']""", re.I)
_CODE_SPAN_RE = re.compile(r"(`+)(.+?)\1")
_WORD_RE = re.compile(r"[0-9A-Za-z_./<>:+-]+|[\u3400-\u9fff]")
_HEADING_RE = re.compile(r"^#{1,6}\s+")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_SCHEMA_HEADING_RE = re.compile(r"^##\s+([A-Za-z][A-Za-z0-9_.-]*)\s*$")
_REGISTRY_INDEX_ENTRY_RE = re.compile(
    r"^\|\s*\[`(?P<label>[A-Za-z0-9][A-Za-z0-9_-]*)`\]"
    r"\(\./(?P<target>[A-Za-z0-9][A-Za-z0-9_-]*)\.md(?:#[^)]*)?\)\s*\|",
    re.MULTILINE,
)
_AUTHORITY_TERMS_RE = re.compile(
    r"\b(authorit(?:y|ative)|owns?|owner|source of truth|wins for)\b|权威|唯一事实源",
    re.IGNORECASE,
)
_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "data:", "javascript:")
_SEVERITY_ORDER = {"error": 0, "warning": 1}
_SCHEMA_PROJECTION_ROLES = frozenset(
    {"producer", "consumer", "reference", "compatibility"}
)


class AuditError(RuntimeError):
    """Represent a user-actionable audit setup failure."""


@dataclass
class Finding:
    severity: str
    code: str
    message: str
    path: str = ""
    line: int = 0
    related: list[str] = field(default_factory=list)


@dataclass
class Document:
    path: str
    absolute_path: Path
    text: str
    tokens: int


@dataclass
class Paragraph:
    path: str
    line: int
    text: str
    normalized: str
    words: tuple[str, ...]


@dataclass
class ReferenceEdge:
    source: str
    line: int
    target: str
    authority_candidate: bool = False


def _relative_path(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _read_utf8(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise AuditError(f"Cannot read UTF-8 file {path}: {exc}") from exc


def _validate_fixed_budget(label: str, budget: Any) -> None:
    """Require durable rounded ceilings instead of current-count ratchets."""
    if not isinstance(budget, int) or isinstance(budget, bool) or budget < 1:
        raise AuditError(f"{label} must be a positive integer")
    increment = 250 if budget < 10_000 else 1_000 if budget < 100_000 else 5_000
    if budget % increment:
        raise AuditError(
            f"{label} must use a fixed {increment}-token increment, got {budget}"
        )


def load_manifest(path: Path) -> dict[str, Any]:
    """Load and validate the prompt-audit manifest."""
    try:
        raw = json.loads(_read_utf8(path))
    except json.JSONDecodeError as exc:
        raise AuditError(f"Invalid JSON manifest {path}: {exc}") from exc

    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise AuditError("Manifest must be an object with schema_version: 1")
    for key in (
        "audit_only",
        "runtime_consumed",
        "budget_policy",
        "encoding",
        "documents",
        "load_sets",
    ):
        if key not in raw:
            raise AuditError(f"Manifest is missing required key: {key}")
    if raw["audit_only"] is not True or raw["runtime_consumed"] is not False:
        raise AuditError("Manifest must remain audit-only and excluded from runtime loading")
    if raw["budget_policy"] != "fixed_upper_bound":
        raise AuditError("Manifest budget_policy must remain fixed_upper_bound")
    if raw["encoding"] != "o200k_base":
        raise AuditError("Manifest encoding must remain o200k_base")
    documents = raw["documents"]
    if not isinstance(documents, dict):
        raise AuditError("documents must be an object")
    generated = documents.get("generated", [])
    if not isinstance(generated, list):
        raise AuditError("documents.generated must be an array")
    seen_generated: set[str] = set()
    for index, item in enumerate(generated):
        item_label = f"documents.generated[{index}]"
        item_id = item.get("id") if isinstance(item, dict) else None
        script = item.get("script") if isinstance(item, dict) else None
        args = item.get("args", []) if isinstance(item, dict) else None
        if (
            not isinstance(item, dict)
            or not isinstance(item_id, str)
            or not item_id.strip()
            or item_id.endswith(".md")
            or not isinstance(script, str)
            or not script.strip()
            or not isinstance(args, list)
            or not all(isinstance(arg, str) for arg in args)
        ):
            raise AuditError(
                f"{item_label} requires non-Markdown string id, script path, and string args array"
            )
        if item_id in seen_generated:
            raise AuditError(f"Duplicate documents.generated id: {item_id}")
        seen_generated.add(item_id)
    _validate_fixed_budget("documents.max_tokens", documents.get("max_tokens"))
    for key in ("load_sets", "file_budgets", "duplicates", "coverage"):
        if key in raw and not isinstance(raw[key], dict):
            raise AuditError(f"{key} must be an object")
    for key in ("authority_edges", "registries", "schema_grammars"):
        if key in raw and not isinstance(raw[key], list):
            raise AuditError(f"{key} must be an array")
    for file_path, budget in raw.get("file_budgets", {}).items():
        _validate_fixed_budget(f"file_budgets.{file_path}", budget)
    for name, load_set in raw.get("load_sets", {}).items():
        if not isinstance(load_set, dict):
            raise AuditError(f"load_sets.{name} must be an object")
        _validate_fixed_budget(
            f"load_sets.{name}.max_tokens",
            load_set.get("max_tokens"),
        )

    schema_configs = raw.get("schema_grammars", [])
    for index, config in enumerate(schema_configs):
        label = f"schema_grammars[{index}]"
        if not isinstance(config, dict):
            raise AuditError(f"{label} must be an object")
        source = config.get("source")
        if not isinstance(source, str) or not source.strip():
            raise AuditError(f"{label}.source must be a non-empty path")
        fields = config.get("fields")
        if fields is not None and (
            not isinstance(fields, list)
            or not fields
            or not all(isinstance(item, str) and item.strip() for item in fields)
            or len(set(fields)) != len(fields)
        ):
            raise AuditError(
                f"{label}.fields must be a non-empty array of unique field names"
            )
        scan = config.get("scan")
        if scan is not None and (
            not isinstance(scan, list)
            or not scan
            or not all(isinstance(item, str) and item.strip() for item in scan)
        ):
            raise AuditError(
                f"{label}.scan must be a non-empty array of path patterns"
            )
        accepted = config.get("accepted", [])
        if not isinstance(accepted, list):
            raise AuditError(f"{label}.accepted must be an array")
        accepted_fields: set[str] = set()
        for accepted_index, entry in enumerate(accepted):
            accepted_label = f"{label}.accepted[{accepted_index}]"
            field_name = entry.get("field") if isinstance(entry, dict) else None
            owner_fingerprint = (
                entry.get("owner_fingerprint") if isinstance(entry, dict) else None
            )
            projections = entry.get("projections") if isinstance(entry, dict) else None
            if (
                not isinstance(entry, dict)
                or not isinstance(field_name, str)
                or not field_name.strip()
                or not isinstance(owner_fingerprint, str)
                or re.fullmatch(r"[0-9a-f]{12}", owner_fingerprint) is None
                or not isinstance(projections, list)
                or not projections
            ):
                raise AuditError(
                    f"{accepted_label} requires field, a 12-hex owner_fingerprint, "
                    "and non-empty projections"
                )
            if field_name in accepted_fields:
                raise AuditError(
                    f"{label}.accepted repeats field {field_name!r}"
                )
            accepted_fields.add(field_name)
            projection_paths: set[str] = set()
            for projection_index, projection in enumerate(projections):
                projection_label = (
                    f"{accepted_label}.projections[{projection_index}]"
                )
                reason = (
                    projection.get("reason")
                    if isinstance(projection, dict)
                    else None
                )
                projection_path = (
                    projection.get("path")
                    if isinstance(projection, dict)
                    else None
                )
                if (
                    not isinstance(projection, dict)
                    or not isinstance(projection_path, str)
                    or not projection_path.strip()
                    or projection.get("role") not in _SCHEMA_PROJECTION_ROLES
                    or not isinstance(projection.get("fingerprint"), str)
                    or re.fullmatch(
                        r"[0-9a-f]{12}", projection["fingerprint"]
                    )
                    is None
                    or not isinstance(reason, str)
                    or not reason.strip()
                    or "\n" in reason
                    or "\r" in reason
                ):
                    raise AuditError(
                        f"{projection_label} requires path, role "
                        "(producer|consumer|reference|compatibility), a 12-hex "
                        "fingerprint, and a one-line reason"
                    )
                if projection_path in projection_paths:
                    raise AuditError(
                        f"{accepted_label}.projections repeats path "
                        f"{projection_path!r}"
                    )
                projection_paths.add(projection_path)

    exempt_entries = raw.get("coverage", {}).get("exempt", [])
    if not isinstance(exempt_entries, list):
        raise AuditError("coverage.exempt must be an array")
    for entry in exempt_entries:
        reason = entry.get("reason") if isinstance(entry, dict) else None
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("glob"), str)
            or not entry["glob"]
            or not isinstance(reason, str)
            or not reason.strip()
            or "\n" in reason
            or "\r" in reason
        ):
            raise AuditError(
                "coverage.exempt entries require a non-empty glob and one-line reason"
            )

    accepted_entries = raw.get("duplicates", {}).get("accepted", [])
    if not isinstance(accepted_entries, list):
        raise AuditError("duplicates.accepted must be an array")
    accepted_identities: set[tuple[str, str, tuple[str, ...]]] = set()
    for entry in accepted_entries:
        reason = entry.get("reason") if isinstance(entry, dict) else None
        paths = entry.get("paths") if isinstance(entry, dict) else None
        if (
            not isinstance(entry, dict)
            or entry.get("kind") not in {"exact", "near"}
            or not isinstance(entry.get("fingerprint"), str)
            or re.fullmatch(r"[0-9a-f]{12}", entry["fingerprint"]) is None
            or not isinstance(paths, list)
            or not paths
            or not all(isinstance(item, str) and item.strip() for item in paths)
            or len(set(paths)) != len(paths)
            or not isinstance(reason, str)
            or not reason.strip()
            or "\n" in reason
            or "\r" in reason
        ):
            raise AuditError(
                "duplicates.accepted entries require kind, 12-hex fingerprint, "
                "unique paths, and a one-line reason"
            )
        identity = (
            entry["kind"],
            entry["fingerprint"],
            tuple(sorted(paths)),
        )
        if identity in accepted_identities:
            raise AuditError(f"Duplicate duplicates.accepted identity: {identity}")
        accepted_identities.add(identity)
    return raw


def _expand_globs(
    root: Path,
    patterns: Iterable[str],
    *,
    require_match: bool,
) -> set[Path]:
    paths: set[Path] = set()
    for pattern in patterns:
        matches = {path for path in root.glob(pattern) if path.is_file()}
        if require_match and not matches:
            raise AuditError(f"Document include pattern matched no files: {pattern}")
        paths.update(matches)
    return paths


def discover_documents(root: Path, config: dict[str, Any]) -> list[Path]:
    """Resolve the manifest's document corpus into a stable file list."""
    include = config.get("include", [])
    exclude = config.get("exclude", [])
    if not isinstance(include, list) or not all(isinstance(item, str) for item in include):
        raise AuditError("documents.include must be a list of path patterns")
    if not isinstance(exclude, list) or not all(isinstance(item, str) for item in exclude):
        raise AuditError("documents.exclude must be a list of path patterns")

    paths = _expand_globs(root, include, require_match=True)
    excluded = _expand_globs(root, exclude, require_match=False) if exclude else set()
    return sorted(paths - excluded, key=lambda item: _relative_path(root, item))


def _load_encoder(name: str) -> Any:
    try:
        import tiktoken
    except ImportError as exc:
        raise AuditError(
            "tiktoken is required for exact prompt counts. "
            "Install it with: pip install 'tiktoken>=0.7.0'"
        ) from exc

    try:
        return tiktoken.get_encoding(name)
    except (KeyError, ValueError) as exc:
        raise AuditError(f"tiktoken does not provide the required encoding: {name}") from exc


def count_documents(root: Path, paths: list[Path], encoding_name: str) -> list[Document]:
    """Read corpus files and count exact tokenizer units."""
    encoder = _load_encoder(encoding_name)
    documents: list[Document] = []
    for path in paths:
        text = _read_utf8(path)
        documents.append(
            Document(
                path=_relative_path(root, path),
                absolute_path=path,
                text=text,
                tokens=len(encoder.encode(text, disallowed_special=())),
            )
        )
    return documents


def count_generated_documents(
    root: Path,
    config: dict[str, Any],
    encoding_name: str,
) -> list[Document]:
    """Run declared read-only CLI helpers and meter their stdout as corpus documents."""
    entries = config.get("generated", [])
    if not entries:
        return []
    encoder = _load_encoder(encoding_name)
    root_resolved = root.resolve()
    documents: list[Document] = []
    for entry in entries:
        doc_id = entry["id"]
        script_path = (root / entry["script"]).resolve()
        try:
            script_path.relative_to(root_resolved)
        except ValueError as exc:
            raise AuditError(
                f"Generated document script escapes repository root: {entry['script']}"
            ) from exc
        if not script_path.is_file():
            raise AuditError(f"Generated document script does not exist: {entry['script']}")
        proc = subprocess.run(
            [sys.executable, str(script_path), *entry.get("args", [])],
            cwd=root_resolved,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=30,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()[:240]
            raise AuditError(
                f"Generated document command failed for {doc_id} (exit {proc.returncode}): {detail}"
            )
        documents.append(
            Document(
                path=doc_id,
                absolute_path=script_path,
                text=proc.stdout,
                tokens=len(encoder.encode(proc.stdout, disallowed_special=())),
            )
        )
    return documents


def _matches_any(path: str, patterns: Iterable[str]) -> bool:
    candidate = PurePosixPath(path)
    return any(candidate.match(pattern) for pattern in patterns)


def _load_entry_paths(root: Path, entry: Any) -> tuple[list[Path], int | None, str]:
    if isinstance(entry, str):
        path = root / entry
        if not path.is_file():
            raise AuditError(f"Load-set file does not exist: {entry}")
        return [path], None, entry

    if not isinstance(entry, dict) or not isinstance(entry.get("glob"), str):
        raise AuditError("Each load-set file entry must be a path or an object with glob")

    pattern = entry["glob"]
    paths = sorted(root.glob(pattern))
    paths = [path for path in paths if path.is_file()]
    excludes = entry.get("exclude", [])
    if excludes:
        paths = [
            path
            for path in paths
            if not _matches_any(_relative_path(root, path), excludes)
        ]
    if not paths:
        raise AuditError(f"Load-set selector matched no files: {pattern}")

    select = entry.get("select")
    if not isinstance(select, int) or select < 1 or select > len(paths):
        raise AuditError(
            f"Load-set selector {pattern} has invalid select={select}; "
            f"expected 1..{len(paths)}"
        )
    return paths, select, pattern


def audit_load_sets(
    root: Path,
    config: dict[str, Any],
    token_counts: dict[str, int],
    manifest_label: str,
    registry_members: dict[str, set[Any]],
    generated_ids: set[str] | None = None,
) -> tuple[list[dict[str, Any]], list[Finding], set[str]]:
    """Resolve manifest-defined load scenarios and enforce their maximum budgets.

    Set names are opaque. Only ``include`` and ``files`` determine membership,
    including for cumulative sets. The ``scope`` label is report metadata.
    """
    generated_ids = generated_ids or set()
    findings: list[Finding] = []
    results: list[dict[str, Any]] = []
    resolved_cache: dict[str, list[Any]] = {}
    covered_paths: set[str] = set()

    def entry_key(entry: Any) -> str:
        if isinstance(entry, dict):
            return json.dumps(entry, sort_keys=True)
        return f"path:{entry}"

    def resolve_entries(name: str, stack: tuple[str, ...] = ()) -> list[Any]:
        if name in resolved_cache:
            return resolved_cache[name]
        if name not in config:
            raise AuditError(f"Load set includes unknown set: {name}")
        if name in stack:
            cycle = " -> ".join((*stack, name))
            raise AuditError(f"Load-set include cycle: {cycle}")
        load_set = config[name]
        if not isinstance(load_set, dict):
            raise AuditError(f"load_sets.{name} must be an object")
        includes = load_set.get("include", [])
        entries = load_set.get("files", [])
        if not isinstance(includes, list) or not all(isinstance(item, str) for item in includes):
            raise AuditError(f"load_sets.{name}.include must be a list of set names")
        if not isinstance(entries, list):
            raise AuditError(f"load_sets.{name}.files must be a list")

        resolved: list[Any] = []
        seen: set[str] = set()
        for included in includes:
            for entry in resolve_entries(included, (*stack, name)):
                key = entry_key(entry)
                if key not in seen:
                    seen.add(key)
                    resolved.append(entry)
        for entry in entries:
            key = entry_key(entry)
            if key not in seen:
                seen.add(key)
                resolved.append(entry)
        resolved_cache[name] = resolved
        return resolved

    for name, load_set in sorted(config.items()):
        if not isinstance(load_set, dict):
            raise AuditError(f"load_sets.{name} must be an object")
        entries = resolve_entries(name)
        budget = load_set.get("max_tokens")
        if not isinstance(budget, int) or budget < 1:
            raise AuditError(f"load_sets.{name} requires a positive max_tokens")

        fixed: set[str] = set()
        selectors: list[dict[str, Any]] = []
        claimed_options: set[str] = set()
        for entry in entries:
            if isinstance(entry, str) and entry in generated_ids:
                relative = [entry]
                select = None
                label = entry
            else:
                paths, select, label = _load_entry_paths(root, entry)
                relative = [_relative_path(root, path) for path in paths]
            covered_paths.update(relative)
            missing_counts = [path for path in relative if path not in token_counts]
            if missing_counts:
                raise AuditError(
                    f"Load set {name} references files outside documents.include: "
                    + ", ".join(missing_counts)
                )

            if select is None:
                overlap = (fixed | claimed_options).intersection(relative)
                if overlap:
                    raise AuditError(
                        f"Load set {name} repeats fixed files: {', '.join(sorted(overlap))}"
                    )
                fixed.update(relative)
                continue

            registry_name = entry.get("registry") if isinstance(entry, dict) else None
            if registry_name is not None:
                if registry_name not in registry_members:
                    raise AuditError(
                        f"Load set {name} selector references unknown registry: {registry_name}"
                    )
                candidate_ids = {Path(path).stem for path in relative}
                expected_ids = {str(item) for item in registry_members[registry_name]}
                if candidate_ids != expected_ids:
                    missing = sorted(expected_ids - candidate_ids)
                    extra = sorted(candidate_ids - expected_ids)
                    raise AuditError(
                        f"Load set {name} selector does not match registry {registry_name}; "
                        f"missing={missing}, extra={extra}"
                    )

            overlap = claimed_options.intersection(relative) | fixed.intersection(relative)
            allow_repeat = isinstance(entry, dict) and entry.get("allow_repeat") is True
            load_event = str(entry.get("load_event", ""))
            if allow_repeat and not load_event:
                raise AuditError(
                    f"Load set {name} uses allow_repeat without a named load_event: {label}"
                )
            if overlap and not allow_repeat:
                raise AuditError(
                    f"Load set {name} has overlapping selector files: "
                    + ", ".join(sorted(overlap))
                )
            claimed_options.update(relative)
            counts = sorted(token_counts[path] for path in relative)
            selectors.append(
                {
                    "glob": label,
                    "load_event": load_event,
                    "registry": str(registry_name or ""),
                    "select": select,
                    "candidates": len(relative),
                    "min_tokens": sum(counts[:select]),
                    "typical_tokens": round(statistics.mean(counts) * select),
                    "max_tokens": sum(counts[-select:]),
                }
            )

        fixed_tokens = sum(token_counts[path] for path in fixed)
        minimum = fixed_tokens + sum(item["min_tokens"] for item in selectors)
        typical = fixed_tokens + sum(item["typical_tokens"] for item in selectors)
        maximum = fixed_tokens + sum(item["max_tokens"] for item in selectors)
        status = "pass" if maximum <= budget else "fail"
        if status == "fail":
            findings.append(
                Finding(
                    severity="error",
                    code="BUDGET_LOAD_SET",
                    message=f"{name} maximum {maximum} exceeds budget {budget}",
                    path=manifest_label,
                )
            )
        results.append(
            {
                "name": name,
                "description": str(load_set.get("description", "")),
                "scope": str(load_set.get("scope", "incremental")),
                "includes": list(load_set.get("include", [])),
                "fixed_files": sorted(fixed),
                "selectors": selectors,
                "tokens": {"min": minimum, "typical": typical, "max": maximum},
                "max_tokens": budget,
                "status": status,
            }
        )
    return results, findings, covered_paths


def audit_load_coverage(
    document_paths: Iterable[str],
    covered_paths: set[str],
    config: dict[str, Any],
    manifest_label: str,
) -> tuple[dict[str, Any], list[Finding]]:
    """Force every corpus document into a load set or an explicit exemption."""
    findings: list[Finding] = []
    exempt_entries = config.get("exempt", [])
    all_paths = sorted(document_paths)
    exempt_paths: set[str] = set()
    exempt_owner: dict[str, str] = {}

    for entry in exempt_entries:
        glob = entry["glob"]
        matches = {
            path for path in all_paths if PurePosixPath(path).match(glob)
        }
        if not matches:
            findings.append(
                Finding(
                    severity="error",
                    code="COVERAGE_EXEMPT_STALE",
                    message=f"coverage.exempt glob matches no corpus file: {glob}",
                    path=manifest_label,
                )
            )
            continue
        duplicate_exemptions = sorted(path for path in matches if path in exempt_owner)
        if duplicate_exemptions:
            details = ", ".join(
                f"{path} (already matched by {exempt_owner[path]})"
                for path in duplicate_exemptions
            )
            findings.append(
                Finding(
                    severity="error",
                    code="COVERAGE_EXEMPT_DUPLICATE",
                    message=f"coverage.exempt glob {glob} overlaps: {details}",
                    path=manifest_label,
                )
            )
        overlap = sorted(matches & covered_paths)
        if overlap:
            findings.append(
                Finding(
                    severity="error",
                    code="COVERAGE_EXEMPT_OVERLAP",
                    message=(
                        f"coverage.exempt glob {glob} matches load-set files: "
                        + ", ".join(overlap)
                    ),
                    path=manifest_label,
                )
            )
        for path in matches:
            exempt_owner.setdefault(path, glob)
        exempt_paths.update(matches)

    uncovered = sorted(set(all_paths) - covered_paths - exempt_paths)
    for path in uncovered:
        findings.append(
            Finding(
                severity="error",
                code="LOAD_COVERAGE_GAP",
                message=(
                    "Document is in no load set and has no coverage.exempt entry; "
                    "add it to a load set or exempt it with a reason"
                ),
                path=path,
            )
        )
    return (
        {
            "documents": len(all_paths),
            "covered": len(set(all_paths) & covered_paths),
            "exempt": len(exempt_paths - covered_paths),
            "uncovered": uncovered,
        },
        findings,
    )


def audit_file_budgets(
    budgets: dict[str, Any],
    token_counts: dict[str, int],
) -> list[Finding]:
    """Check explicit per-file growth ceilings."""
    findings: list[Finding] = []
    for path, budget in sorted(budgets.items()):
        if path not in token_counts:
            raise AuditError(f"File budget references a file outside the corpus: {path}")
        if not isinstance(budget, int) or budget < 1:
            raise AuditError(f"File budget for {path} must be a positive integer")
        actual = token_counts[path]
        if actual > budget:
            findings.append(
                Finding(
                    severity="error",
                    code="BUDGET_FILE",
                    message=f"File has {actual} tokens; budget is {budget}",
                    path=path,
                )
            )
    return findings


def _duplicate_fingerprint(*texts: str) -> str:
    joined = "\n\x00\n".join(sorted(texts))
    return hashlib.sha1(joined.encode("utf-8")).hexdigest()[:12]


def _accepted_identity(
    kind: str,
    fingerprint: str,
    paths: Iterable[str],
) -> tuple[str, str, tuple[str, ...]]:
    return kind, fingerprint, tuple(sorted(paths))


def _partition_accepted(
    entries: list[dict[str, Any]],
    kind: str,
    accepted: list[dict[str, Any]],
    used: set[tuple[str, str, tuple[str, ...]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split duplicate findings into open ones and manifest-accepted ones."""
    lookup = {
        _accepted_identity(item["kind"], item["fingerprint"], item["paths"]): item
        for item in accepted
        if item["kind"] == kind
    }
    open_entries: list[dict[str, Any]] = []
    accepted_entries: list[dict[str, Any]] = []
    for entry in entries:
        identity = _accepted_identity(kind, entry["fingerprint"], entry["paths"])
        match = lookup.get(identity)
        if match is not None:
            used.add(identity)
            accepted_entries.append({**entry, "reason": match["reason"]})
        else:
            open_entries.append(entry)
    return open_entries, accepted_entries


def _normalize_paragraph(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[`*_>#|]", " ", text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def extract_paragraphs(
    documents: list[Document],
    config: dict[str, Any],
) -> list[Paragraph]:
    """Extract prose blocks for duplicate and registry analysis."""
    minimum = int(config.get("min_chars", 100))
    paragraphs: list[Paragraph] = []

    for document in documents:
        if not document.path.endswith(".md"):
            continue
        block: list[str] = []
        block_line = 1
        in_fence = False

        def flush() -> None:
            nonlocal block
            text = "\n".join(block).strip()
            block = []
            if len(text) < minimum:
                return
            normalized = _normalize_paragraph(text)
            words = tuple(_WORD_RE.findall(normalized))
            if not normalized or not words:
                return
            paragraphs.append(
                Paragraph(
                    path=document.path,
                    line=block_line,
                    text=text,
                    normalized=normalized,
                    words=words,
                )
            )

        for line_number, line in enumerate(document.text.splitlines(), start=1):
            if _FENCE_RE.match(line):
                flush()
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            if not line.strip() or _HEADING_RE.match(line) or line.strip() == "---":
                flush()
                continue
            if not block:
                block_line = line_number
            block.append(line)
        flush()

    return paragraphs


def extract_registry_blocks(documents: list[Document]) -> list[Paragraph]:
    """Extract unfiltered Markdown blocks, including headings and fenced examples."""
    blocks: list[Paragraph] = []
    for document in documents:
        if not document.path.endswith(".md"):
            continue
        lines: list[str] = []
        block_line = 1

        def flush() -> None:
            nonlocal lines
            text = "\n".join(lines).strip()
            lines = []
            if not text:
                return
            normalized = _normalize_paragraph(text)
            blocks.append(
                Paragraph(
                    path=document.path,
                    line=block_line,
                    text=text,
                    normalized=normalized,
                    words=tuple(_WORD_RE.findall(normalized)),
                )
            )

        for line_number, line in enumerate(document.text.splitlines(), start=1):
            if not line.strip():
                flush()
                continue
            if not lines:
                block_line = line_number
            lines.append(line)
        flush()
    return blocks


def find_exact_duplicates(
    paragraphs: list[Paragraph],
) -> tuple[list[dict[str, Any]], int]:
    """Find normalized prose blocks copied across files."""
    groups: dict[str, list[Paragraph]] = defaultdict(list)
    for paragraph in paragraphs:
        groups[paragraph.normalized].append(paragraph)

    duplicates: list[dict[str, Any]] = []
    for normalized, items in groups.items():
        if len({item.path for item in items}) < 2:
            continue
        paths = sorted({item.path for item in items})
        locations = sorted(
            ({"path": item.path, "line": item.line} for item in items),
            key=lambda item: (item["path"], item["line"]),
        )
        duplicates.append(
            {
                "kind": "exact",
                "fingerprint": _duplicate_fingerprint(*(item.text for item in items)),
                "paths": paths,
                "chars": len(normalized),
                "preview": normalized[:180],
                "locations": locations,
            }
        )
    duplicates.sort(key=lambda item: (-item["chars"], item["locations"][0]["path"]))
    return duplicates, len(duplicates)


def find_near_duplicates(
    paragraphs: list[Paragraph],
    config: dict[str, Any],
) -> tuple[list[dict[str, Any]], int]:
    """Find heuristic near-duplicate paragraph candidates using word shingles."""
    shingle_size = int(config.get("shingle_words", 4))
    minimum_words = int(config.get("min_words", 20))
    minimum_hits = int(config.get("min_shared_shingles", 3))
    max_frequency = int(config.get("max_shingle_frequency", 24))
    threshold = float(config.get("near_similarity", 0.82))

    eligible = [item for item in paragraphs if len(item.words) >= minimum_words]
    shingle_sets: list[set[tuple[str, ...]]] = []
    inverted: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for index, paragraph in enumerate(eligible):
        shingles = {
            paragraph.words[offset : offset + shingle_size]
            for offset in range(len(paragraph.words) - shingle_size + 1)
        }
        shingle_sets.append(shingles)
        for shingle in shingles:
            inverted[shingle].append(index)

    hits: Counter[tuple[int, int]] = Counter()
    for indices in inverted.values():
        if len(indices) > max_frequency:
            continue
        for left_offset, left in enumerate(indices):
            for right in indices[left_offset + 1 :]:
                if eligible[left].path != eligible[right].path:
                    hits[(left, right)] += 1

    candidates: list[dict[str, Any]] = []
    for (left, right), shared in hits.items():
        if shared < minimum_hits:
            continue
        first = eligible[left]
        second = eligible[right]
        if first.normalized == second.normalized:
            continue
        union = shingle_sets[left] | shingle_sets[right]
        if not union or shared / len(union) < 0.18:
            continue
        similarity = SequenceMatcher(
            None,
            first.normalized,
            second.normalized,
            autojunk=False,
        ).ratio()
        if similarity < threshold:
            continue
        candidates.append(
            {
                "kind": "near",
                "fingerprint": _duplicate_fingerprint(first.text, second.text),
                "paths": sorted((first.path, second.path)),
                "similarity": round(similarity, 4),
                "left": {"path": first.path, "line": first.line},
                "right": {"path": second.path, "line": second.line},
                "preview": first.normalized[:180],
            }
        )

    candidates.sort(
        key=lambda item: (
            -item["similarity"],
            item["left"]["path"],
            item["left"]["line"],
            item["right"]["path"],
            item["right"]["line"],
        )
    )
    return candidates, len(candidates)


def _clean_link_target(raw: str) -> str:
    target = raw.strip()
    if target.startswith("<") and ">" in target:
        target = target[1 : target.index(">")]
    elif " " in target:
        target = target.split(" ", 1)[0]
    return target.strip()


def _heading_slug(heading: str) -> str:
    """Slug rendered heading text, retaining GitHub's consecutive hyphens."""
    text = _MARKDOWN_LINK_RE.sub(r"\1", heading)
    # A code span can contain literal tag names and paired underscores.
    text = _CODE_SPAN_RE.sub(lambda m: html.escape(m[2]).replace("_", "&#95;"), text)
    text = re.sub(r"</?[A-Za-z][^>]*>", "", text)
    text = re.sub(r"(?<!\w)(_+)(\S.*?)(?<!\s)\1(?!\w)", r"\2", text)
    text = html.unescape(text).strip().lower()
    return "".join(
        char for char in text
        if char in " -_" or unicodedata.category(char)[0] in "LMN"
    ).replace(" ", "-")


def _reference_lines(text: str) -> Iterable[tuple[int, str]]:
    """Keep source line numbers while excluding fenced examples and HTML comments."""
    last_offset = 0
    line_number = 1
    commented = False
    for offset, line in markdown_lines(text):
        line_number += text.count("\n", last_offset, offset)
        last_offset = offset
        if commented:
            _, end, line = line.partition("-->")
            commented = not end
        line = re.sub(r"<!--.*?-->", " ", line)
        if "<!--" in line:
            line = line.partition("<!--")[0]
            commented = True
        yield line_number, line


def _markdown_anchors(text: str) -> set[str]:
    """Collect ATX, Setext and explicit HTML targets outside fenced examples."""
    anchors = set()
    headings = set()
    previous = ""
    for _, line in _reference_lines(text):
        anchors.update(_HTML_ANCHOR_RE.findall(line))
        match = re.match(r"^ {0,3}#{1,6}[ \t]+(.+)", line)
        if match:
            heading = re.sub(r"\s+#+\s*$", "", match[1]).strip()
        elif previous and re.fullmatch(r" {0,3}(?:=+|-+)\s*", line):
            heading = previous
        else:
            previous = line.strip()
            continue
        previous = ""
        base = slug = _heading_slug(heading)
        suffix = 0
        while slug in headings:
            suffix += 1
            slug = f"{base}-{suffix}"
        headings.add(slug)
    return anchors | headings


def extract_references(
    root: Path,
    documents: list[Document],
) -> tuple[list[ReferenceEdge], list[Finding]]:
    """Extract local Markdown links and report missing targets."""
    edges: list[ReferenceEdge] = []
    findings: list[Finding] = []
    anchors: dict[str, set[str]] = {}
    sources = {document.path: document.text for document in documents}

    for document in documents:
        if not document.path.endswith(".md"):
            continue
        for line_number, line in _reference_lines(document.text):
            prose = _CODE_SPAN_RE.sub("code", line)
            for match in _MARKDOWN_LINK_RE.finditer(prose):
                raw_target = _clean_link_target(match[2])
                if (
                    not raw_target
                    or raw_target.lower().startswith((*_EXTERNAL_SCHEMES, "//"))
                    or "${" in raw_target
                    or "<" in raw_target
                ):
                    continue
                destination, _, fragment = raw_target.partition("#")
                target_without_anchor = unquote(destination.split("?", 1)[0])
                if not target_without_anchor and not fragment:
                    continue
                target_path = (
                    (document.absolute_path.parent / target_without_anchor).resolve()
                    if target_without_anchor else document.absolute_path
                )
                try:
                    target_relative = _relative_path(root, target_path)
                except ValueError:
                    findings.append(
                        Finding(
                            severity="error",
                            code="REFERENCE_OUTSIDE_ROOT",
                            message=f"Local link escapes repository root: {raw_target}",
                            path=document.path,
                            line=line_number,
                        )
                    )
                    continue
                if target_relative not in sources and not target_path.exists():
                    findings.append(
                        Finding(
                            severity="error",
                            code="REFERENCE_MISSING",
                            message=f"Markdown target does not exist: {raw_target}",
                            path=document.path,
                            line=line_number,
                        )
                    )
                    continue
                if fragment and target_path.suffix.lower() == ".md" and not target_path.is_dir():
                    if target_relative not in anchors:
                        text = sources.get(target_relative)
                        content = text if text is not None else _read_utf8(target_path)
                        anchors[target_relative] = _markdown_anchors(content)
                    if unquote(fragment) not in anchors[target_relative]:
                        findings.append(Finding(
                            severity="error",
                            code="REFERENCE_ANCHOR_MISSING",
                            message=f"Markdown anchor does not exist: {raw_target}",
                            path=document.path,
                            line=line_number,
                        ))
                if not target_without_anchor:
                    continue
                edges.append(
                    ReferenceEdge(
                        source=document.path,
                        line=line_number,
                        target=target_relative,
                        authority_candidate=bool(_AUTHORITY_TERMS_RE.search(line)),
                    )
                )
    edges.sort(key=lambda edge: (edge.source, edge.line, edge.target))
    return edges, findings


def _strongly_connected_components(edges: Iterable[tuple[str, str]]) -> list[list[str]]:
    graph: dict[str, set[str]] = defaultdict(set)
    nodes: set[str] = set()
    for source, target in edges:
        graph[source].add(target)
        nodes.update((source, target))

    index = 0
    stack: list[str] = []
    indices: dict[str, int] = {}
    low_links: dict[str, int] = {}
    on_stack: set[str] = set()
    components: list[list[str]] = []

    def visit(node: str) -> None:
        nonlocal index
        indices[node] = index
        low_links[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)

        for neighbor in sorted(graph.get(node, set())):
            if neighbor not in indices:
                visit(neighbor)
                low_links[node] = min(low_links[node], low_links[neighbor])
            elif neighbor in on_stack:
                low_links[node] = min(low_links[node], indices[neighbor])

        if low_links[node] != indices[node]:
            return
        component: list[str] = []
        while stack:
            member = stack.pop()
            on_stack.remove(member)
            component.append(member)
            if member == node:
                break
        if len(component) > 1 or node in graph.get(node, set()):
            components.append(sorted(component))

    for node in sorted(nodes):
        if node not in indices:
            visit(node)
    return sorted(components, key=lambda item: (len(item), item))


def audit_authority_graph(
    root: Path,
    edges_config: list[dict[str, Any]],
) -> tuple[list[dict[str, str]], list[list[str]], list[Finding]]:
    """Validate the explicit concern-level authority DAG."""
    findings: list[Finding] = []
    normalized: list[dict[str, str]] = []
    by_concern: dict[str, list[tuple[str, str]]] = defaultdict(list)

    for edge in edges_config:
        if not isinstance(edge, dict):
            raise AuditError("authority_edges entries must be objects")
        source = edge.get("from")
        target = edge.get("to")
        concern = edge.get("concern")
        if not all(isinstance(value, str) and value for value in (source, target, concern)):
            raise AuditError("authority_edges require non-empty from, to, and concern")
        for path in (source, target):
            if not (root / path).is_file():
                raise AuditError(f"Authority edge references missing file: {path}")
        normalized.append({"from": source, "to": target, "concern": concern})
        by_concern[concern].append((source, target))

    cycles: list[list[str]] = []
    for concern, concern_edges in sorted(by_concern.items()):
        for component in _strongly_connected_components(concern_edges):
            labeled = [f"{concern}:{path}" for path in component]
            cycles.append(labeled)
            findings.append(
                Finding(
                    severity="error",
                    code="AUTHORITY_CYCLE",
                    message=f"Authority cycle for concern {concern}: " + " -> ".join(component),
                )
            )
    normalized.sort(key=lambda item: (item["concern"], item["from"], item["to"]))
    return normalized, cycles, findings


def _structured_registry_expected_order(config: dict[str, Any]) -> list[str]:
    """Build the canonical browse order for one structured registry."""
    prefix_counts = config.get("prefix_counts")
    sequence_width = config.get("sequence_width")
    if (
        not isinstance(prefix_counts, dict)
        or not prefix_counts
        or not all(
            isinstance(prefix, str)
            and re.fullmatch(r"[PMAC][1-9]\d*", prefix)
            and isinstance(count, int)
            and count > 0
            for prefix, count in prefix_counts.items()
        )
    ):
        raise AuditError(
            f"Registry {config.get('name')} needs positive prefix_counts"
        )
    if not isinstance(sequence_width, int) or sequence_width < 1:
        raise AuditError(
            f"Registry {config.get('name')} needs a positive sequence_width"
        )
    return [
        f"{prefix}-{sequence:0{sequence_width}d}"
        for prefix, count in prefix_counts.items()
        for sequence in range(1, count + 1)
    ]


def _registry_ids(
    root: Path,
    config: dict[str, Any],
) -> tuple[set[Any], str, list[Any], list[Any] | None]:
    kind = config.get("kind")
    source = config.get("source")
    if not isinstance(source, str) or not (root / source).is_file():
        raise AuditError(f"Registry has missing source: {source}")

    if kind == "structured_markdown":
        pattern = config.get("entry_pattern")
        if not isinstance(pattern, str):
            raise AuditError(f"Registry {config.get('name')} needs entry_pattern")
        try:
            regex = re.compile(pattern, re.MULTILINE)
        except re.error as exc:
            raise AuditError(f"Invalid registry entry_pattern: {exc}") from exc
        if "id" not in regex.groupindex:
            raise AuditError(
                f"Registry {config.get('name')} entry_pattern needs an id group"
            )
        matched_ids = [
            match.group("id")
            for match in regex.finditer(_read_utf8(root / source))
        ]
        duplicates = sorted(
            item for item, count in Counter(matched_ids).items() if count > 1
        )
        return set(matched_ids), source, duplicates, matched_ids

    if kind == "directory":
        pattern = config.get("glob")
        excludes = config.get("exclude", [])
        if not isinstance(pattern, str):
            raise AuditError(f"Registry {config.get('name')} needs glob")
        paths = [path for path in root.glob(pattern) if path.is_file()]
        ids = {
            path.stem
            for path in paths
            if not _matches_any(_relative_path(root, path), excludes)
        }
        return ids, source, [], None

    if kind == "json_collection":
        key = config.get("key")
        if not isinstance(key, str):
            raise AuditError(f"Registry {config.get('name')} needs key")
        try:
            value: Any = json.loads(_read_utf8(root / source))
        except json.JSONDecodeError as exc:
            raise AuditError(f"Registry source is invalid JSON: {source}: {exc}") from exc
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                raise AuditError(f"Registry key {key} is missing in {source}")
            value = value[part]
        if isinstance(value, dict):
            return set(value), source, [], None
        if isinstance(value, list):
            id_field = config.get("id_field")
            if id_field is not None:
                if not isinstance(id_field, str) or not id_field:
                    raise AuditError(
                        f"Registry {config.get('name')} id_field must be a non-empty string"
                    )
                matched_ids: list[str] = []
                for index, item in enumerate(value):
                    if not isinstance(item, dict):
                        raise AuditError(
                            f"Registry {config.get('name')} item {index} is not an object"
                        )
                    item_id = item.get(id_field)
                    if not isinstance(item_id, str) or not item_id.strip():
                        raise AuditError(
                            f"Registry {config.get('name')} item {index} has no "
                            f"non-empty {id_field!r}"
                        )
                    matched_ids.append(item_id.strip())
                duplicates = sorted(
                    item
                    for item, count in Counter(matched_ids).items()
                    if count > 1
                )
                return set(matched_ids), source, duplicates, matched_ids
            return set(range(len(value))), source, [], None
        raise AuditError(f"Registry key {key} in {source} is not a collection")

    if kind == "line_collection":
        values = [
            line.strip()
            for line in _read_utf8(root / source).splitlines()
            if line.strip()
        ]
        duplicates = sorted(
            item for item, count in Counter(values).items() if count > 1
        )
        return set(values), source, duplicates, values

    raise AuditError(f"Unsupported registry kind: {kind}")


def _registry_projection_ids(
    root: Path,
    registry_name: str,
    config: dict[str, Any],
) -> tuple[set[str], str, list[str]] | None:
    """Extract one declared Markdown projection of canonical registry ids."""
    projection = config.get("projection")
    if projection is None:
        return None
    if not isinstance(projection, dict):
        raise AuditError(
            f"Registry {registry_name} projection must be an object"
        )
    source = projection.get("source")
    if not isinstance(source, str) or not (root / source).is_file():
        raise AuditError(
            f"Registry {registry_name} projection has missing source: {source}"
        )
    pattern = projection.get("entry_pattern")
    if not isinstance(pattern, str):
        raise AuditError(
            f"Registry {registry_name} projection needs entry_pattern"
        )
    try:
        regex = re.compile(pattern, re.MULTILINE)
    except re.error as exc:
        raise AuditError(
            f"Invalid registry projection entry_pattern: {exc}"
        ) from exc
    if "id" not in regex.groupindex:
        raise AuditError(
            f"Registry {registry_name} projection entry_pattern needs an id group"
        )
    matched_ids = [
        match.group("id")
        for match in regex.finditer(_read_utf8(root / source))
    ]
    duplicates = sorted(
        item for item, count in Counter(matched_ids).items() if count > 1
    )
    return set(matched_ids), source, duplicates


def _registry_count_claims(paragraph: Paragraph, nouns: list[str]) -> list[int]:
    noun_pattern = "|".join(re.escape(noun) for noun in nouns)
    patterns = (
        rf"\bcatalog\s*\(\s*(\d+)\s+(?:{noun_pattern})\s*\)",
        rf"\bcatalog\s+read\s*:?\s*(\d+)\s+(?:{noun_pattern})\b",
        rf"\(\s*(\d+)\s+(?:{noun_pattern})\s*\)",
        rf"\b(?:all|every|the|total(?:\s+of)?|contains?|currently(?:\s+has)?|read(?:\s+all)?)\s+"
        rf"(\d+)\s+(?:{noun_pattern})\b",
    )
    claims: list[int] = []
    for pattern in patterns:
        matches = re.finditer(pattern, paragraph.normalized, re.I)
        claims.extend(int(match.group(1)) for match in matches)
    return claims


def audit_registries(
    root: Path,
    configs: list[dict[str, Any]],
    paragraphs: list[Paragraph],
    documents: list[Document],
) -> tuple[list[dict[str, Any]], list[Finding]]:
    """Compare live registry membership with documentation claims."""
    findings: list[Finding] = []
    reports: list[dict[str, Any]] = []

    for config in configs:
        name = config.get("name")
        if not isinstance(name, str) or not name:
            raise AuditError("Every registry requires a name")
        ids, source, duplicate_ids, source_order = _registry_ids(root, config)
        if not ids:
            raise AuditError(f"Registry {name} has no entries")
        for duplicate_id in duplicate_ids:
            findings.append(
                Finding(
                    severity="error",
                    code="REGISTRY_ID_DUPLICATE",
                    message=f"{name} defines id {duplicate_id!r} more than once",
                    path=source,
                )
            )
        projection = _registry_projection_ids(root, name, config)
        projection_source: str | None = None
        projection_ids: set[str] | None = None
        projection_duplicates: list[str] = []
        if projection is not None:
            projection_ids, projection_source, projection_duplicates = projection
            for duplicate_id in projection_duplicates:
                findings.append(
                    Finding(
                        severity="error",
                        code="REGISTRY_PROJECTION_ID_DUPLICATE",
                        message=(
                            f"{name} projection repeats id {duplicate_id!r}"
                        ),
                        path=projection_source,
                    )
                )
            canonical_ids = {str(item) for item in ids}
            missing_ids = sorted(canonical_ids - projection_ids)
            extra_ids = sorted(projection_ids - canonical_ids)
            if missing_ids or extra_ids:
                findings.append(
                    Finding(
                        severity="error",
                        code="REGISTRY_PROJECTION_MISMATCH",
                        message=(
                            f"{name} projection differs from its registry; "
                            f"missing={missing_ids}, extra={extra_ids}"
                        ),
                        path=projection_source,
                    )
                )
        expected_order: list[str] | None = None
        expected_ids: set[str] | None = None
        if config.get("kind") == "structured_markdown":
            expected_order = _structured_registry_expected_order(config)
            expected_ids = set(expected_order)
            string_ids = {str(item) for item in ids}
            missing_ids = sorted(expected_ids - string_ids)
            extra_ids = sorted(string_ids - expected_ids)
            if missing_ids:
                findings.append(
                    Finding(
                        severity="error",
                        code="REGISTRY_IDS_MISSING",
                        message=(
                            f"{name} is missing canonical ids: "
                            + ", ".join(missing_ids)
                        ),
                        path=source,
                    )
                )
            if (
                not missing_ids
                and not extra_ids
                and not duplicate_ids
                and source_order != expected_order
            ):
                mismatch = next(
                    index
                    for index, (actual, expected) in enumerate(
                        zip(source_order or [], expected_order)
                    )
                    if actual != expected
                )
                findings.append(
                    Finding(
                        severity="error",
                        code="REGISTRY_ID_ORDER",
                        message=(
                            f"{name} browse order expects {expected_order[mismatch]} "
                            f"at position {mismatch + 1}; found {source_order[mismatch]}"
                        ),
                        path=source,
                    )
                )
            if extra_ids:
                findings.append(
                    Finding(
                        severity="error",
                        code="REGISTRY_IDS_EXTRA",
                        message=(
                            f"{name} defines unexpected canonical ids: "
                            + ", ".join(extra_ids)
                        ),
                        path=source,
                    )
                )
        index_labels: list[str] | None = None
        index_targets: list[str] | None = None
        if config.get("validate_index_links") is True:
            if config.get("kind") != "directory":
                raise AuditError(
                    f"Registry {name} enables validate_index_links but is not a directory"
                )
            index_matches = list(
                _REGISTRY_INDEX_ENTRY_RE.finditer(_read_utf8(root / source))
            )
            index_labels = [match.group("label") for match in index_matches]
            index_targets = [match.group("target") for match in index_matches]
            for label, target in zip(index_labels, index_targets):
                if label != target:
                    findings.append(
                        Finding(
                            severity="error",
                            code="REGISTRY_INDEX_LABEL_TARGET_MISMATCH",
                            message=(
                                f"{name} index label {label!r} points to {target!r}"
                            ),
                            path=source,
                        )
                    )
            for field_name, values in (
                ("label", index_labels),
                ("target", index_targets),
            ):
                duplicates = sorted(
                    value for value, count in Counter(values).items() if count > 1
                )
                if duplicates:
                    findings.append(
                        Finding(
                            severity="error",
                            code="REGISTRY_INDEX_DUPLICATE",
                            message=(
                                f"{name} index repeats {field_name}(s): "
                                + ", ".join(duplicates)
                            ),
                            path=source,
                        )
                    )
                index_ids = set(values)
                if index_ids != ids:
                    missing = sorted(str(item) for item in ids - index_ids)
                    extra = sorted(str(item) for item in index_ids - ids)
                    findings.append(
                        Finding(
                            severity="error",
                            code="REGISTRY_INDEX_MISMATCH",
                            message=(
                                f"{name} index {field_name}s differ from registry files; "
                                f"missing={missing}, extra={extra}"
                            ),
                            path=source,
                        )
                    )
        terms = [_normalize_paragraph(str(item)) for item in config.get("reference_terms", [])]
        source_name = Path(source).name
        if not source_name.startswith("_"):
            terms.append(_normalize_paragraph(source_name))
        nouns = [str(item).lower() for item in config.get("claim_nouns", [])]
        claims: list[dict[str, Any]] = []
        seen_claims: set[tuple[str, int, int]] = set()
        line_claim_keys: set[tuple[str, int]] = set()

        def record_count_claim(path: str, line: int, count: int) -> None:
            key = (path, line, count)
            if key in seen_claims:
                return
            seen_claims.add(key)
            claims.append({"path": path, "line": line, "count": count})
            if count != len(ids):
                findings.append(
                    Finding(
                        severity="error",
                        code="REGISTRY_COUNT_MISMATCH",
                        message=f"{name} claims {count} entries; registry contains {len(ids)}",
                        path=path,
                        line=line,
                    )
                )

        for document in documents:
            if not document.path.endswith(".md"):
                continue
            for line_number, line in enumerate(document.text.splitlines(), start=1):
                normalized = _normalize_paragraph(line)
                if document.path != source and not any(term in normalized for term in terms):
                    continue
                claim_line = Paragraph(
                    path=document.path,
                    line=line_number,
                    text=line,
                    normalized=normalized,
                    words=tuple(_WORD_RE.findall(normalized)),
                )
                for count in _registry_count_claims(claim_line, nouns):
                    line_claim_keys.add((document.path, count))
                    record_count_claim(document.path, line_number, count)

        for paragraph in paragraphs:
            registry_context = paragraph.path == source or any(
                term in paragraph.normalized for term in terms
            )
            if registry_context:
                for count in _registry_count_claims(paragraph, nouns):
                    if (paragraph.path, count) not in line_claim_keys:
                        record_count_claim(paragraph.path, paragraph.line, count)
            kind = config.get("kind")
            if kind == "structured_markdown":
                canonical_ids = {str(item) for item in ids}
                structured_pattern = re.compile(r"#([PMAC][1-9]\d*-\d+)\b")
                for match in structured_pattern.finditer(paragraph.text):
                    claimed_id = match.group(1)
                    if claimed_id not in canonical_ids:
                        findings.append(
                            Finding(
                                severity="error",
                                code="REGISTRY_ID_MISSING",
                                message=(
                                    f"{name} references missing id #{claimed_id}"
                                ),
                                path=paragraph.path,
                                line=paragraph.line,
                            )
                        )
                legacy_named_pattern = re.compile(
                    r"#(?P<id>"
                    r"(?:single|canvas|multi|reveal|tone|depth|asset|continuity)_\d+"
                    r")\b"
                )
                for match in legacy_named_pattern.finditer(paragraph.text):
                    findings.append(
                        Finding(
                            severity="error",
                            code="REGISTRY_ID_LEGACY",
                            message=(
                                f"{name} uses removed id #{match.group('id')}"
                            ),
                            path=paragraph.path,
                            line=paragraph.line,
                        )
                    )
                if registry_context:
                    legacy_numeric_pattern = re.compile(r"#(?P<id>[1-9]\d*)\b")
                    for match in legacy_numeric_pattern.finditer(paragraph.text):
                        findings.append(
                            Finding(
                                severity="error",
                                code="REGISTRY_ID_LEGACY",
                                message=(
                                    f"{name} uses removed id #{match.group('id')}"
                                ),
                                path=paragraph.path,
                                line=paragraph.line,
                            )
                        )
                continue

        reports.append(
            {
                "name": name,
                "source": source,
                "entries": len(ids),
                "duplicate_ids": duplicate_ids,
                "minimum_id": min(ids) if all(isinstance(item, int) for item in ids) else None,
                "maximum_id": max(ids) if all(isinstance(item, int) for item in ids) else None,
                "expected_entries": len(expected_ids) if expected_ids is not None else None,
                "index_labels": index_labels,
                "index_targets": index_targets,
                "projection": (
                    {
                        "source": projection_source,
                        "entries": len(projection_ids),
                        "duplicate_ids": projection_duplicates,
                    }
                    if projection_ids is not None
                    else None
                ),
                "claims": sorted(claims, key=lambda item: (item["path"], item["line"])),
            }
        )
    return sorted(reports, key=lambda item: item["name"]), findings


def _schema_fingerprint(payload: Any) -> str:
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha1(serialized.encode("utf-8")).hexdigest()[:12]


def _schema_field_pattern(schema_field: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?<![A-Za-z0-9_]){re.escape(schema_field)}(?![A-Za-z0-9_])"
    )


def _schema_owner_fragments(value: Any, schema_field: str) -> list[dict[str, Any]]:
    """Extract stable, field-local fragments from a JSON schema owner."""
    field_re = _schema_field_pattern(schema_field)
    negative_field_re = re.compile(
        rf"\(\?!{re.escape(schema_field)}(?:\\?\$)?\)"
    )
    fragments: list[dict[str, Any]] = []

    def walk(item: Any, path: tuple[str, ...]) -> None:
        if isinstance(item, dict):
            direct_rule = any(
                isinstance(child, str)
                and field_re.search(negative_field_re.sub("", child))
                for key, child in item.items()
                if key != schema_field
            )
            if direct_rule:
                fragments.append(
                    {
                        "kind": "rule",
                        "path": "/".join(path),
                        "value": item,
                    }
                )
                return

            for key, child in item.items():
                child_path = (*path, str(key))
                if key == schema_field:
                    fragments.append(
                        {
                            "kind": "definition",
                            "path": "/".join(child_path),
                            "value": child,
                        }
                    )
                    continue
                walk(child, child_path)
            return

        if not isinstance(item, list):
            return
        for child in item:
            if isinstance(child, str) and child == schema_field:
                fragments.append(
                    {
                        "kind": "membership",
                        "path": "/".join(path),
                        "value": child,
                    }
                )
                continue
            child_path = path
            if isinstance(child, dict):
                semantic_id = child.get("id")
                if isinstance(semantic_id, str) and semantic_id:
                    child_path = (*path, f"id={semantic_id}")
            walk(child, child_path)

    walk(value, ())
    unique = {
        json.dumps(
            fragment,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ): fragment
        for fragment in fragments
    }
    return [unique[key] for key in sorted(unique)]


def _schema_owner_fingerprint(
    source_path: Path,
    source_text: str,
    schema_field: str,
) -> str:
    """Fingerprint only the owner's field-related contract fragments."""
    if source_path.suffix.casefold() == ".json":
        try:
            payload = json.loads(source_text)
        except json.JSONDecodeError as exc:
            raise AuditError(f"Invalid JSON schema owner {source_path}: {exc}") from exc

        fragments = _schema_owner_fragments(payload, schema_field)
        if not fragments:
            raise AuditError(
                f"Schema owner {source_path} has no fingerprintable contract "
                f"for {schema_field}"
            )
        return _schema_fingerprint(fragments)

    field_re = _schema_field_pattern(schema_field)
    lines: list[str] = []
    in_fence = False
    for line in source_text.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence and field_re.search(line):
            lines.append(line.strip())
    if not lines:
        raise AuditError(
            f"Schema owner {source_path} has no fingerprintable contract "
            f"for {schema_field}"
        )
    return _schema_fingerprint(lines)


def _has_schema_grammar_signal(line: str, schema_field: str) -> bool:
    """Detect field-local grammar text without treating unrelated key prose as syntax."""
    heading = _SCHEMA_HEADING_RE.match(line)
    if heading and heading.group(1) == schema_field:
        return True

    field_re = _schema_field_pattern(schema_field)
    for match in field_re.finditer(line):
        before = line[max(0, match.start() - 160) : match.start()]
        after = line[match.end() : match.end() + 240]
        context = f"{before} {schema_field} {after}"
        if re.match(r'''\s*[`*'\"]*\s*[:=]''', after):
            return True
        if re.search(
            r"\b(?:"
            r"grammars?|syntaxes?|formats?|schemas?|key formats?|"
            r"allowed values?|one of|uses? one|accepts? only|followed by"
            r")\b",
            context,
            re.I,
        ):
            return True
        if re.search(r"\bas\s+`?<[^>]+>", context, re.I):
            return True
        if re.search(r"(?:P<NN>|<[^>\n]+>)\s*:", context):
            return True
        if re.search(
            r"\b(?:writes?|written|records?|recorded|declares?|declared|"
            r"projects?|projected|assigns?|assigned|emits?|emitted|authors?|"
            r"authored)\b.{0,140}$",
            before,
            re.I,
        ):
            return True
        if re.search(
            r"^.{0,140}\b(?:is|are|must be|may be)?\s*(?:written|recorded|"
            r"declared|projected|assigned|emitted|authored)\b",
            after,
            re.I,
        ):
            return True
    return False


def _schema_projection(
    schema_field: str,
    path: str,
    sites: list[dict[str, Any]],
) -> dict[str, Any]:
    fingerprint = _schema_fingerprint(
        {
            "field": schema_field,
            "path": path,
            "lines": [site["text"] for site in sites],
        }
    )
    return {
        "path": path,
        "fingerprint": fingerprint,
        "definition_candidates": [
            {
                "line": site["line"],
                "excerpt": site["text"].strip()[:240],
            }
            for site in sites
        ],
    }


def audit_schema_grammars(
    root: Path,
    configs: list[dict[str, Any]],
    documents: list[Document],
    manifest_label: str,
) -> tuple[list[dict[str, Any]], list[Finding]]:
    """Surface open grammar projections and validate accepted projections."""
    findings: list[Finding] = []
    results: list[dict[str, Any]] = []
    document_map = {document.path: document for document in documents}

    for config in configs:
        source = config.get("source")
        if not isinstance(source, str) or not (root / source).is_file():
            raise AuditError(f"Schema source does not exist: {source}")
        source_text = _read_utf8(root / source)
        configured_fields = config.get("fields")
        if configured_fields is None:
            fields = sorted(set(_SCHEMA_HEADING_RE.findall(source_text)))
        elif isinstance(configured_fields, list):
            fields = sorted(str(item) for item in configured_fields)
        else:
            raise AuditError("schema_grammars fields must be a list when present")
        scan_patterns = config.get("scan", ["skills/ppt-master/**/*.md"])
        accepted_by_field = {
            str(entry["field"]): entry for entry in config.get("accepted", [])
        }
        processed_accepted_fields: set[str] = set()

        for schema_field in fields:
            owner_defines_field = any(
                re.search(
                    rf"(?<![A-Za-z0-9_]){re.escape(schema_field)}(?![A-Za-z0-9_])",
                    line,
                )
                and _has_schema_grammar_signal(line, schema_field)
                for line in source_text.splitlines()
            )
            if not owner_defines_field:
                raise AuditError(
                    f"Schema owner {source} does not define configured field {schema_field}"
                )
            owner_fingerprint = _schema_owner_fingerprint(
                root / source,
                source_text,
                schema_field,
            )
            sites_by_path: dict[str, list[dict[str, Any]]] = defaultdict(list)
            field_re = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(schema_field)}(?![A-Za-z0-9_])")
            for path, document in sorted(document_map.items()):
                if path == source or not _matches_any(path, scan_patterns):
                    continue
                in_fence = False
                for line_number, line in enumerate(document.text.splitlines(), start=1):
                    if _FENCE_RE.match(line):
                        in_fence = not in_fence
                        continue
                    if in_fence or not field_re.search(line):
                        continue
                    if not _has_schema_grammar_signal(line, schema_field):
                        continue
                    sites_by_path[path].append(
                        {
                            "line": line_number,
                            "text": line,
                        }
                    )

            projections = {
                path: _schema_projection(schema_field, path, sites)
                for path, sites in sorted(sites_by_path.items())
            }
            accepted_config = accepted_by_field.get(schema_field)
            if accepted_config is not None:
                processed_accepted_fields.add(schema_field)
            owner_matches = bool(
                accepted_config is not None
                and accepted_config["owner_fingerprint"] == owner_fingerprint
            )
            if accepted_config is not None and not owner_matches:
                findings.append(
                    Finding(
                        severity="error",
                        code="SCHEMA_ACCEPTED_STALE",
                        message=(
                            f"schema_grammars accepted owner fingerprint for "
                            f"{schema_field} is stale; expected "
                            f"{accepted_config['owner_fingerprint']}, current "
                            f"{owner_fingerprint}"
                        ),
                        path=manifest_label,
                        related=[source],
                    )
                )

            configured_projections = {
                projection["path"]: projection
                for projection in (
                    accepted_config.get("projections", [])
                    if accepted_config is not None
                    else []
                )
            }
            open_projections: list[dict[str, Any]] = []
            accepted_projections: list[dict[str, Any]] = []
            stale_projections: list[dict[str, Any]] = []
            for path, projection in projections.items():
                configured = configured_projections.get(path)
                projection_matches = bool(
                    configured is not None
                    and configured["fingerprint"] == projection["fingerprint"]
                )
                if owner_matches and projection_matches:
                    accepted_projections.append(
                        {
                            **projection,
                            "role": configured["role"],
                            "reason": configured["reason"],
                        }
                    )
                    continue

                if configured is None:
                    open_projections.append(projection)
                    first_line = projection["definition_candidates"][0]["line"]
                    findings.append(
                        Finding(
                            severity="warning",
                            code="SCHEMA_MULTIDEF_CANDIDATE",
                            message=(
                                f"{source} owns {schema_field}, but this file carries "
                                "an unaccepted grammar-like projection"
                            ),
                            path=path,
                            line=first_line,
                            related=[source],
                        )
                    )
                    continue

                stale_projections.append(
                    {
                        **projection,
                        "role": configured["role"],
                        "reason": configured["reason"],
                        "expected_fingerprint": configured["fingerprint"],
                        "stale_reason": (
                            "owner_fingerprint" if not owner_matches else "fingerprint"
                        ),
                    }
                )
                if owner_matches and not projection_matches:
                    findings.append(
                        Finding(
                            severity="error",
                            code="SCHEMA_ACCEPTED_STALE",
                            message=(
                                f"schema_grammars accepted projection fingerprint "
                                f"for {schema_field} at {path} is stale; expected "
                                f"{configured['fingerprint']}, current "
                                f"{projection['fingerprint']}"
                            ),
                            path=manifest_label,
                            related=[source, path],
                        )
                    )

            if owner_matches:
                for path, configured in configured_projections.items():
                    if path in projections:
                        continue
                    stale_projections.append(
                        {
                            "path": path,
                            "fingerprint": None,
                            "definition_candidates": [],
                            "role": configured["role"],
                            "reason": configured["reason"],
                            "expected_fingerprint": configured["fingerprint"],
                            "stale_reason": "missing",
                        }
                    )
                    findings.append(
                        Finding(
                            severity="error",
                            code="SCHEMA_ACCEPTED_STALE",
                            message=(
                                f"schema_grammars accepted projection for "
                                f"{schema_field} at {path} no longer exists"
                            ),
                            path=manifest_label,
                            related=[source, path],
                        )
                    )

            if not projections and accepted_config is None:
                continue
            results.append(
                {
                    "field": schema_field,
                    "owner": source,
                    "owner_fingerprint": owner_fingerprint,
                    "open": open_projections,
                    "accepted": accepted_projections,
                    "stale": stale_projections,
                }
            )

        for schema_field in sorted(
            set(accepted_by_field) - processed_accepted_fields
        ):
            findings.append(
                Finding(
                    severity="error",
                    code="SCHEMA_ACCEPTED_STALE",
                    message=(
                        f"schema_grammars accepted field {schema_field} is no "
                        "longer configured for this owner"
                    ),
                    path=manifest_label,
                    related=[source],
                )
            )
    results.sort(key=lambda item: item["field"])
    return results, findings


def _finding_key(finding: Finding) -> tuple[Any, ...]:
    return (
        _SEVERITY_ORDER.get(finding.severity, 9),
        finding.code,
        finding.path,
        finding.line,
        finding.message,
    )


def run_audit(
    root: Path,
    manifest_path: Path,
    *,
    include_near_duplicates: bool = True,
) -> dict[str, Any]:
    """Run the complete read-only prompt audit and return a stable report."""
    root = root.resolve()
    manifest = load_manifest(manifest_path)
    encoding_name = str(manifest["encoding"])
    paths = discover_documents(root, manifest["documents"])
    documents = count_documents(root, paths, encoding_name)
    generated_documents = count_generated_documents(root, manifest["documents"], encoding_name)
    generated_ids = {document.path for document in generated_documents}
    overlap_generated = generated_ids & {document.path for document in documents}
    if overlap_generated:
        raise AuditError(
            "documents.generated id collides with corpus file: "
            + ", ".join(sorted(overlap_generated))
        )
    documents.extend(generated_documents)
    token_counts = {document.path: document.tokens for document in documents}
    findings: list[Finding] = []
    try:
        manifest_label = _relative_path(root, manifest_path)
    except ValueError:
        manifest_label = str(manifest_path.resolve())

    corpus_budget = manifest["documents"].get("max_tokens")
    corpus_tokens = sum(token_counts.values())
    if isinstance(corpus_budget, int) and corpus_tokens > corpus_budget:
        findings.append(
            Finding(
                severity="error",
                code="BUDGET_CORPUS",
                message=f"Corpus has {corpus_tokens} tokens; budget is {corpus_budget}",
            )
        )

    findings.extend(audit_file_budgets(manifest.get("file_budgets", {}), token_counts))
    registry_configs = manifest.get("registries", [])
    registry_members: dict[str, set[Any]] = {}
    for registry_config in registry_configs:
        registry_name = registry_config.get("name")
        if not isinstance(registry_name, str) or not registry_name:
            raise AuditError("Every registry requires a name")
        if registry_name in registry_members:
            raise AuditError(f"Duplicate registry name: {registry_name}")
        members, _, _, _ = _registry_ids(root, registry_config)
        registry_members[registry_name] = members

    load_sets, load_findings, covered_paths = audit_load_sets(
        root,
        manifest["load_sets"],
        token_counts,
        manifest_label,
        registry_members,
        generated_ids=generated_ids,
    )
    findings.extend(load_findings)

    coverage, coverage_findings = audit_load_coverage(
        token_counts.keys(),
        covered_paths,
        manifest.get("coverage", {}),
        manifest_label,
    )
    findings.extend(coverage_findings)

    duplicate_config = manifest.get("duplicates", {})
    accepted_config = duplicate_config.get("accepted", [])
    accepted_used: set[tuple[str, str, tuple[str, ...]]] = set()
    paragraphs = extract_paragraphs(documents, duplicate_config)
    registry_blocks = extract_registry_blocks(documents)
    exact, _ = find_exact_duplicates(paragraphs)
    exact, exact_accepted = _partition_accepted(
        exact,
        "exact",
        accepted_config,
        accepted_used,
    )
    exact_total = len(exact)
    exact = exact[: int(duplicate_config.get("max_exact_results", 100))]
    if include_near_duplicates:
        near, _ = find_near_duplicates(paragraphs, duplicate_config)
        near, near_accepted = _partition_accepted(
            near,
            "near",
            accepted_config,
            accepted_used,
        )
        near_total = len(near)
        near = near[: int(duplicate_config.get("max_near_results", 100))]
    else:
        near, near_total, near_accepted = [], None, []

    scanned_duplicate_kinds = {"exact"}
    if include_near_duplicates:
        scanned_duplicate_kinds.add("near")
    for entry in accepted_config:
        identity = _accepted_identity(
            entry["kind"],
            entry["fingerprint"],
            entry["paths"],
        )
        if entry["kind"] in scanned_duplicate_kinds and identity not in accepted_used:
            findings.append(
                Finding(
                    severity="error",
                    code="DUPLICATE_ACCEPTED_STALE",
                    message=(
                        "duplicates.accepted entry matches no current duplicate; "
                        f"remove or update {entry['kind']} {entry['fingerprint']} "
                        f"for {entry['paths']}"
                    ),
                    path=manifest_label,
                )
            )

    if exact_total:
        findings.append(
            Finding(
                severity="warning",
                code="DUPLICATE_EXACT_CANDIDATES",
                message=f"Found {exact_total} cross-file exact paragraph groups",
            )
        )

    references, reference_findings = extract_references(root, documents)
    findings.extend(reference_findings)
    reference_cycles = _strongly_connected_components(
        (edge.source, edge.target)
        for edge in references
        if edge.source.endswith(".md") and edge.target.endswith(".md")
    )
    authority_candidates = [edge for edge in references if edge.authority_candidate]
    authority_candidate_cycles = _strongly_connected_components(
        (edge.source, edge.target) for edge in authority_candidates
    )
    authority_edges, authority_cycles, authority_findings = audit_authority_graph(
        root,
        manifest.get("authority_edges", []),
    )
    findings.extend(authority_findings)
    reference_pairs = {(edge.source, edge.target) for edge in references}
    for edge in authority_edges:
        if (edge["from"], edge["to"]) not in reference_pairs:
            findings.append(
                Finding(
                    severity="error",
                    code="AUTHORITY_EDGE_UNREFERENCED",
                    message=(
                        f"Declared authority edge has no Markdown reference: "
                        f"{edge['from']} -> {edge['to']}"
                    ),
                    path=manifest_label,
                )
            )

    registries, registry_findings = audit_registries(
        root,
        registry_configs,
        registry_blocks,
        documents,
    )
    findings.extend(registry_findings)
    schema_grammars, schema_findings = audit_schema_grammars(
        root,
        manifest.get("schema_grammars", []),
        documents,
        manifest_label,
    )
    findings.extend(schema_findings)

    findings.sort(key=_finding_key)
    serialized_findings = [asdict(finding) for finding in findings]
    errors = sum(finding.severity == "error" for finding in findings)
    warnings = sum(finding.severity == "warning" for finding in findings)

    return {
        "schema_version": 1,
        "encoding": encoding_name,
        "manifest": {
            "audit_only": manifest["audit_only"],
            "runtime_consumed": manifest["runtime_consumed"],
            "budget_policy": manifest["budget_policy"],
        },
        "summary": {
            "files": len(documents),
            "tokens": corpus_tokens,
            "max_tokens": corpus_budget,
            "errors": errors,
            "warnings": warnings,
        },
        "files": [
            {"path": path, "tokens": tokens}
            for path, tokens in sorted(token_counts.items(), key=lambda item: (-item[1], item[0]))
        ],
        "load_sets": load_sets,
        "coverage": coverage,
        "duplicates": {
            "exact_total": exact_total,
            "exact": exact,
            "exact_accepted": exact_accepted,
            "near_scanned": include_near_duplicates,
            "near_total": near_total,
            "near": near,
            "near_accepted": near_accepted,
        },
        "references": {
            "edges": [asdict(edge) for edge in references],
            "cycles": reference_cycles,
            "authority_candidates": [asdict(edge) for edge in authority_candidates],
            "authority_candidate_cycles": authority_candidate_cycles,
            "declared_authority_edges": authority_edges,
            "declared_authority_cycles": authority_cycles,
        },
        "registries": registries,
        "schema_grammars": schema_grammars,
        "findings": serialized_findings,
    }


def render_text(report: dict[str, Any]) -> str:
    """Render the stable JSON report as a maintainer-oriented text summary."""
    summary = report["summary"]
    lines = [
        "PPT Master Prompt Audit",
        "=======================",
        "Manifest: audit-only | runtime loading: disabled | budgets: fixed upper bounds",
        (
            f"Corpus: {summary['files']} files | {summary['tokens']} tokens "
            f"(budget {summary['max_tokens']})"
        ),
        (
            f"Coverage: {report['coverage']['covered']} in load sets | "
            f"{report['coverage']['exempt']} exempt | "
            f"{len(report['coverage']['uncovered'])} uncovered"
        ),
        f"Findings: {summary['errors']} error(s) | {summary['warnings']} warning(s)",
        "",
        "Load sets (min / typical / max <= budget):",
    ]
    for item in report["load_sets"]:
        tokens = item["tokens"]
        lines.append(
            f"  {item['status'].upper():4} {item['name']}: "
            f"{tokens['min']} / {tokens['typical']} / {tokens['max']} <= {item['max_tokens']}"
        )

    lines.extend(["", "Registries:"])
    for item in report["registries"]:
        bounds = ""
        if item["minimum_id"] is not None:
            bounds = f" | ids {item['minimum_id']}..{item['maximum_id']}"
        lines.append(f"  {item['name']}: {item['entries']} entries{bounds}")

    references = report["references"]
    duplicates = report["duplicates"]
    schema_open = sum(len(item["open"]) for item in report["schema_grammars"])
    schema_accepted = sum(
        len(item["accepted"]) for item in report["schema_grammars"]
    )
    schema_stale = sum(len(item["stale"]) for item in report["schema_grammars"])
    near_summary = (
        (
            f"{duplicates['near_total']} near pair(s) + "
            f"{len(duplicates['near_accepted'])} accepted"
        )
        if duplicates["near_scanned"]
        else "near scan skipped"
    )
    lines.extend(
        [
            "",
            "Candidates:",
            (
                f"  duplicate paragraphs: {duplicates['exact_total']} exact group(s) + "
                f"{len(duplicates['exact_accepted'])} accepted, "
                f"{near_summary}"
            ),
            (
                f"  reference graph: {len(references['edges'])} edge(s), "
                f"{len(references['cycles'])} cyclic component(s)"
            ),
            (
                f"  authority candidates: {len(references['authority_candidates'])} edge(s), "
                f"{len(references['authority_candidate_cycles'])} candidate cycle(s)"
            ),
            (
                f"  schema grammar projections: {schema_open} open + "
                f"{schema_accepted} accepted + {schema_stale} stale"
            ),
        ]
    )
    if duplicates["exact"]:
        lines.append("  exact examples:")
        for item in duplicates["exact"][:5]:
            locations = item["locations"][:2]
            lines.append(
                "    " + " <-> ".join(f"{site['path']}:{site['line']}" for site in locations)
            )
    if duplicates["near_scanned"] and duplicates["near"]:
        lines.append("  near examples:")
        for item in duplicates["near"][:5]:
            left = item["left"]
            right = item["right"]
            lines.append(
                f"    {left['path']}:{left['line']} <-> {right['path']}:{right['line']} "
                f"({item['similarity']:.2f})"
            )
    lines.extend(["", "Per-file tokens:"])
    for item in report["files"]:
        lines.append(f"  {item['tokens']:7d}  {item['path']}")

    lines.extend(["", "Findings:"])
    if not report["findings"]:
        lines.append("  none")
    else:
        for finding in report["findings"]:
            location = finding["path"]
            if location and finding["line"]:
                location += f":{finding['line']}"
            prefix = f" {location}" if location else ""
            lines.append(
                f"  [{finding['severity'].upper()} {finding['code']}]{prefix} "
                f"{finding['message']}"
            )
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Audit PPT Master's prompt budget and governance metadata without writes.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    default_root = Path(__file__).resolve().parents[3]
    default_manifest = Path(__file__).with_name("prompt_audit_manifest.json")
    parser.add_argument(
        "--root",
        type=Path,
        default=default_root,
        help=f"Repository root (default: {default_root})",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=default_manifest,
        help=f"Audit manifest (default: {default_manifest})",
    )
    parser.add_argument("--json", action="store_true", help="Emit the complete report as JSON")
    parser.add_argument(
        "--skip-near-duplicates",
        action="store_true",
        help="Skip the slower heuristic near-duplicate pass",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = args.root.resolve()
    manifest_path = args.manifest
    if not manifest_path.is_absolute():
        manifest_path = root / manifest_path
    try:
        report = run_audit(
            root,
            manifest_path,
            include_near_duplicates=not args.skip_near_duplicates,
        )
    except AuditError as exc:
        if args.json:
            print(
                json.dumps(
                    {
                        "schema_version": 1,
                        "error": {
                            "code": "AUDIT_SETUP_ERROR",
                            "message": str(exc),
                        },
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False))
    else:
        print(render_text(report), end="")
    return 1 if report["summary"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
