#!/usr/bin/env python3
"""
PPT Master - SVG Export Artifacts

Manage export names, source snapshots and verified promotion of staged decks.

Usage:
    Imported by the svg_to_pptx CLI.

Examples:
    python3 scripts/svg_to_pptx.py projects/demo --publish-draft

Dependencies:
    Standard library and local project helpers.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import shlex
import shutil
import sys
import tempfile
from collections.abc import Iterator
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree as ET

from delivery_artifacts import file_sha256, utc_timestamp, write_atomic_json
from native_payloads import PAYLOAD_STORE_RELATIVE_PATH
from pptx_embedded_fonts import FONT_EMBED_MODES
from resource_paths import icon_dir_for_project
from slide_roster import discover_slide_svgs

PREVIEW = Path("validation/preview")
DRAFT = PREVIEW / "draft.pptx"
REPORT = PREVIEW / "draft.report.json"
_META = PREVIEW / "draft_meta.json"
_RECEIPT = PREVIEW / "delivery_receipt.json"
_PDF = PREVIEW / "draft.pdf"
_DRAFT_FILES = (DRAFT, REPORT, _PDF, DRAFT.with_suffix(".odp"), _META)
_DRAFT_DIRS = (PREVIEW / "png", PREVIEW / "chartex_svg")
_TAGS = ("native_charts_tables", "narrated", "kiosk")


def export_tags(*, native_objects: bool, narrated: bool, kiosk: bool) -> list[str]:
    """Return the effective export flags in canonical filename order."""
    return [tag for tag, enabled in zip(_TAGS, (native_objects, narrated, kiosk)) if enabled]


def export_stem(project_name: str, timestamp: str, tags: list[str]) -> str:
    return "_".join([project_name, timestamp, *tags])


def backup_sources(project: Path, backup: Path, *, verbose: bool, strict: bool = False) -> Path | None:
    """Snapshot SVGs and native payloads. Only legacy exports allow partial backups."""
    source = project / "svg_output"
    if not strict and not source.is_dir():
        if verbose:
            print("  [info] svg_output/ not found, backup skipped")
        return None

    backup.mkdir(parents=True, exist_ok=True)
    destination = backup / "svg_output"
    try:
        shutil.copytree(source, destination)
    except Exception as exc:
        if strict:
            raise
        if verbose:
            print(f"  [warn] svg_output backup skipped: {exc}")
        return None
    if verbose:
        print(f"  svg_output backup: {destination}")

    payload = project / PAYLOAD_STORE_RELATIVE_PATH
    if payload.is_file():
        try:
            target = backup / PAYLOAD_STORE_RELATIVE_PATH
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(payload, target)
            if verbose:
                print(f"  native payload backup: {target}")
        except Exception as exc:
            if strict:
                raise
            if verbose:
                print(f"  [warn] native payload backup skipped: {exc}")
    return destination


def svg_source_fingerprint(svg_files: list[Path]) -> dict[str, object]:
    """Return the existing quality and postflight digest for the exact SVG roster."""
    files: list[dict[str, object]] = []
    aggregate = hashlib.sha256()
    for path in sorted(svg_files, key=lambda item: item.name):
        digest = file_sha256(path)
        files.append({'file': path.name, 'sha256': digest})
        aggregate.update(path.name.encode('utf-8'))
        aggregate.update(b'\0')
        aggregate.update(digest.encode('ascii'))
        aggregate.update(b'\n')
    return {
        'algorithm': 'sha256',
        'digest': aggregate.hexdigest(),
        'file_count': len(files),
        'files': files,
    }


def _project_path(project: Path, relative: str) -> Path:
    """Only follow canonical, project-relative paths supplied by draft metadata."""
    if not isinstance(relative, str) or not relative or '\\' in relative:
        raise ValueError(f"Invalid project-relative path: {relative!r}")
    path = Path(relative)
    if (
        not path.parts or path.as_posix() != relative
        or PureWindowsPath(relative).anchor or ".." in path.parts
    ):
        raise ValueError(f"Invalid project-relative path: {relative!r}")
    current = project
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"Refusing symlink: {current}")
    return current


def _regular_file(path: Path, *, required: bool = True) -> None:
    if path.is_symlink() or ((required or path.exists()) and not path.is_file()):
        raise ValueError(f"Expected a regular file, not a symlink or missing file: {path}")


def _referenced_assets(project: Path, source: Path, svgs: list[Path]) -> set[Path]:
    """Resolve references relative to the live SVG directory even when verifying a snapshot."""
    from svg_finalize.embed_icons import resolve_icon_path
    from svg_finalize.icon_contract import icon_placeholders
    from svg_quality.image_references import visible_image_references

    assets = set()
    icons = icon_dir_for_project(project)
    for svg in svgs:
        try:
            root = ET.parse(svg).getroot()
        except ET.ParseError as exc:
            raise ValueError(f"Cannot read draft inputs from {svg.name}: {exc}") from exc
        for reference in visible_image_references(root, source / svg.name, project_root=project):
            if reference.resolved is not None:
                assets.add(reference.resolved)
        for node in icon_placeholders(root):
            path, _ = resolve_icon_path(node.attrib["data-icon"], icons)
            assets.add(path)
    return assets


def _fingerprint(project: Path, meta: dict, *, snapshot: Path | None = None) -> str:
    """Bind slides, planning files, referenced assets and the selected sidecars."""
    project = project.resolve()
    source = _project_path(project, meta["svg_dir"])
    svgs = discover_slide_svgs(snapshot or source)
    if not svgs:
        raise ValueError(f"No SVGs in {source}")
    svg_digest = svg_source_fingerprint(svgs)["digest"]
    digest = hashlib.sha256(str(svg_digest).encode("ascii"))
    if "build_options" in meta:
        digest.update(json.dumps(meta["build_options"], sort_keys=True).encode("utf-8"))
    animation = _project_path(project, meta.get("animation_config", "animations.json"))
    inputs = _referenced_assets(project, source, svgs)
    for path in (animation, project / "design_spec.md", project / "spec_lock.md"):
        if path.exists():
            inputs.add(path)
    if meta.get("include_notes", True):
        inputs.update((project / "notes").glob("*.md"))
    for relative in sorted(path.relative_to(project).as_posix() for path in inputs):
        path = _project_path(project, relative)
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_sha256(path).encode("ascii"))
    return digest.hexdigest()


def prepare_draft(
    project: Path, *, project_name: str, svg_dir: str, diagnostic_source: bool,
    include_notes: bool, animation_config: str | None, font_embed: str = "subset",
) -> dict:
    """Record inputs before conversion and check the fixed staging destinations."""
    preview = _project_path(project, PREVIEW.as_posix())
    preview.mkdir(parents=True, exist_ok=True)
    for relative in (DRAFT, REPORT, _META):
        _regular_file(project / relative, required=False)
    meta = {
        "schema_version": 1,
        "project_name": project_name,
        "draft_path": DRAFT.as_posix(),
        "report_path": REPORT.as_posix(),
        "svg_dir": Path(svg_dir).as_posix(),
        "diagnostic_source": diagnostic_source,
        "build_options": {"font_embed": font_embed},
    }
    if not include_notes:
        meta["include_notes"] = False
    if animation_config:
        selected = (project / animation_config).absolute().relative_to(project.absolute())
        meta["animation_config"] = selected.as_posix()
    meta["svg_fingerprint"] = _fingerprint(project, meta)
    return meta


def check_draft_trace(project: Path, trace: Path) -> None:
    """Keep optional conversion diagnostics out of delivery and backup paths."""
    relative = trace.absolute().relative_to(project.absolute())
    _project_path(project, relative.as_posix())
    if (
        relative.parts[0].lower() in {"exports", "backup"}
        or relative in (*_DRAFT_FILES, _RECEIPT)
        or any(relative == folder or folder in relative.parents for folder in _DRAFT_DIRS)
    ):
        raise ValueError("Choose a separate --conversion-trace path under validation/")
    _regular_file(trace, required=False)
    if trace.exists() and trace.stat().st_nlink > 1:
        raise ValueError(f"Refusing shared --conversion-trace target: {trace}")


def _check_fingerprint(project: Path, meta: dict, *, snapshot: Path | None = None) -> None:
    message = "draft.pptx is stale. SVG, spec, asset, notes or animation inputs changed. Rerun --draft."
    try:
        current = _fingerprint(project, meta, snapshot=snapshot)
    except (ValueError, OSError) as exc:
        raise ValueError(f"{message} {exc}") from exc
    if current != meta.get("svg_fingerprint"):
        raise ValueError(message)


def finish_draft(project: Path, meta: dict, tags: list[str]) -> None:
    """Commit the metadata last, after postflight and a second input check."""
    _check_fingerprint(project, meta)
    report = _read_json(project / REPORT)
    if report.get("build_options") != meta["build_options"]:
        raise ValueError("Draft font options changed during export. Rerun --draft.")
    write_atomic_json(project / _META, {
        **meta,
        "embedded_fonts": report["package"].get("embedded_fonts"),
        "warning_summaries": report.get("warning_summaries", []),
        "suffix_tags": tags,
        "draft_sha256": file_sha256(project / DRAFT),
        "report_sha256": file_sha256(project / REPORT),
        "exported_at": utc_timestamp(),
    })


def _read_json(path: Path) -> dict:
    _regular_file(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


def _load_metadata(project: Path, project_name: str) -> dict:
    _project_path(project, PREVIEW.as_posix())
    if not (project / _META).exists():
        raise ValueError("Missing draft_meta.json. Run quick-verify again before publishing a new draft.")
    meta = _read_json(project / _META)
    tags = meta.get("suffix_tags")
    if (
        type(meta.get("schema_version")) is not int or meta["schema_version"] != 1
        or meta.get("project_name") != project_name
        or not isinstance(meta.get("draft_sha256"), str)
        or not isinstance(meta.get("report_sha256"), str)
        or not isinstance(meta.get("build_options"), dict)
        or meta["build_options"].get("font_embed") not in FONT_EMBED_MODES
        or "embedded_fonts" not in meta
        or meta.get("draft_path") != DRAFT.as_posix() or meta.get("report_path") != REPORT.as_posix()
        or not isinstance(tags, list) or tags != [tag for tag in _TAGS if tag in tags]
        or not isinstance(meta.get("diagnostic_source"), bool)
        or not isinstance(meta.get("include_notes", True), bool)
        or not meta.get("svg_dir") or (not meta["diagnostic_source"] and meta["svg_dir"] != "svg_output")
    ):
        raise ValueError("Invalid draft_meta.json. Rerun --draft.")
    return meta


def _check_receipt(project: Path, work: Path, meta: dict, also_pdf: bool) -> Path | None:
    """Require a passing receipt for the exact files requested for publication."""
    checker = Path(__file__).resolve().parents[2] / "pptx_delivery_check.py"
    command = [sys.executable, str(checker), str(project / DRAFT), "--source-report", str(project / REPORT)]
    if also_pdf:
        command.extend(["--pdf", str(project / _PDF)])
    command.extend(["--receipt-out", str(project / _RECEIPT)])
    try:
        receipt = _read_json(project / _RECEIPT)
        if receipt.get("pptx_sha256") != meta["draft_sha256"]:
            raise ValueError("stale PPTX digest")
        if "source_report_sha256" in receipt and receipt["source_report_sha256"] != meta["report_sha256"]:
            raise ValueError("stale source report digest")
        if receipt.get("font_embed") != meta["build_options"]["font_embed"]:
            raise ValueError("stale --font-embed mode")
        if receipt.get("embedded_fonts") != meta["embedded_fonts"]:
            raise ValueError("stale embedded font fingerprint")
        blocking = receipt.get("blocking_count")
        status = receipt.get("status")
        if status not in {"passed", "passed-with-advisories"} or type(blocking) is not int or blocking != 0:
            raise ValueError(
                f"expected passed or passed-with-advisories with zero blockers, got {status!r}, blocking_count={blocking!r}"
            )
        if not also_pdf:
            return None
        pdf_hash = receipt.get("pdf_sha256")
        if not pdf_hash:
            raise ValueError("draft.pdf has no verified SHA-256 in the receipt")
        return _verified_copy(project, work, _PDF, pdf_hash)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Invalid delivery_receipt.json: {exc}\nRun: {shlex.join(command)}") from exc


def _verified_copy(project: Path, work: Path, relative: Path, expected: str) -> Path:
    """Verify the private copy that will be published, avoiding a check-then-reopen gap."""
    source = project / relative
    _regular_file(source)
    copy = work / relative.name
    shutil.copy2(source, copy)
    if file_sha256(copy) != expected:
        fix = "Regenerate the preview." if relative == _PDF else "Rerun --draft and the delivery check."
        raise ValueError(f"{relative.name} SHA-256 mismatch. {fix}")
    return copy


def _destinations(project: Path, meta: dict, now: datetime) -> Iterator[tuple[Path, Path, Path]]:
    """Advance the timestamp by whole seconds to retain the canonical filename."""
    while True:
        timestamp = now.strftime("%Y%m%d_%H%M%S")
        stem = export_stem(meta["project_name"], timestamp, meta["suffix_tags"])
        pptx = project / "exports" / f"{stem}.pptx"
        report = project / "validation" / f"{stem}.report.json"
        backup = project / "backup" / timestamp
        if not any(os.path.lexists(path) for path in (pptx, pptx.with_suffix(".pdf"), report, backup)):
            yield pptx, report, backup
        now += timedelta(seconds=1)


def _install_version(
    files: list[tuple[Path, Path]], snapshot: Path | None, backup: Path,
) -> None:
    """Link private copies without overwriting files and unwind an interrupted publish."""
    with ExitStack() as rollback:
        if snapshot is not None:
            snapshot.rename(backup)
            rollback.callback(backup.rename, snapshot)
        for source, destination in files:
            os.link(source, destination)
            rollback.callback(destination.unlink)
        rollback.pop_all()


def _cleanup_published_draft(project: Path, meta: dict) -> None:
    """Discard only this draft's staging files after the final version is installed."""
    try:
        if _read_json(_project_path(project, _META.as_posix())) != meta:
            raise ValueError("A different draft has been staged")
    except (OSError, ValueError) as exc:
        print(f"Warning: skipping draft cleanup: {exc}", file=sys.stderr)
        return
    for relative in (*_DRAFT_FILES, *_DRAFT_DIRS):
        try:
            path = _project_path(project, relative.as_posix())
            if relative in _DRAFT_DIRS:
                if path.is_dir():
                    shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            print(f"Warning: could not clean up {relative}: {exc}", file=sys.stderr)


def publish_draft(
    project: Path, project_name: str, *, now: datetime, also_pdf: bool, font_embed: str = "subset",
) -> None:
    """Publish private, verified copies without rerendering or replacing prior deliveries."""
    meta = _load_metadata(project, project_name)
    if meta["build_options"]["font_embed"] != font_embed:
        raise ValueError(f"Draft --font-embed mode differs. Rerun --draft --font-embed {font_embed}.")
    exports = _project_path(project, "exports")
    with tempfile.TemporaryDirectory(dir=project / PREVIEW) as directory:
        work = Path(directory)
        draft = _verified_copy(project, work, DRAFT, meta["draft_sha256"])
        report = _verified_copy(project, work, REPORT, meta["report_sha256"])
        audit = _read_json(report)
        if not isinstance(audit.get("output"), dict):
            raise ValueError("Invalid draft report output. Rerun --draft.")
        if (
            audit.get("build_options") != meta["build_options"]
            or audit.get("package", {}).get("embedded_fonts") != meta.get("embedded_fonts")
        ):
            raise ValueError("Draft font options or embedded fonts changed. Rerun --draft.")
        audit["draft_source"] = {
            "output": audit["output"].copy(),
            "backup_path": audit.get("backup_path"),
            "report_path": str((project / REPORT).resolve()),
            "draft_sha256": meta["draft_sha256"],
            "report_sha256": meta["report_sha256"],
        }
        _check_fingerprint(project, meta)
        pdf = _check_receipt(project, work, meta, also_pdf)

        snapshot = None
        if not meta["diagnostic_source"]:
            snapshot = work / "backup"
            svg_copy = backup_sources(project, snapshot, verbose=False, strict=True)
            _check_fingerprint(project, meta, snapshot=svg_copy)
            _project_path(project, "backup").mkdir(exist_ok=True)
        exports.mkdir(exist_ok=True)

        # Install the PPTX last. A competing publisher can claim a timestamp
        # after the existence check, in which case try the next free second.
        for target, report_target, backup in _destinations(project, meta, now):
            audit["output"]["path"] = str(target.resolve())
            audit["backup_path"] = str((backup / "svg_output").resolve()) if snapshot else None
            write_atomic_json(report, audit, indent=2)
            files = [(report, report_target)]
            if pdf is not None:
                files.append((pdf, target.with_suffix(".pdf")))
            files.append((draft, target))
            try:
                _install_version(files, snapshot, backup)
            except OSError as exc:
                if exc.errno in (errno.EEXIST, errno.ENOTEMPTY):
                    continue
                raise
            break

    _cleanup_published_draft(project, meta)
    print(f"[PPTX] {target}")
    print(f"[REPORT] {report_target}")
    if pdf is not None:
        print(f"[PDF] {target.with_suffix('.pdf')}")
