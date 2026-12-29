#!/usr/bin/env python3
"""
PPT Master - Versioned SVG Writes

Serialize Live Preview, preset expansion, and fallback stamping and reject
writes derived from stale source bytes.

Usage:
    Import guarded_svg_replace from svg_write_guard.

Examples:
    guarded_svg_replace(path, digest, payload)

Dependencies:
    None (only uses the standard library)
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Iterator, Sequence

from delivery_artifacts import write_atomic_json
from slide_roster import discover_slide_svgs


class SvgWriteConflict(ValueError):
    """The staged data cannot safely replace the current SVG."""


def _is_junction(path: Path) -> bool:
    if hasattr(path, "is_junction"):
        return path.is_junction()
    # Python 3.10/3.11 expose Windows junctions only as reparse points.
    mount_point = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)
    if mount_point is None:
        return False
    try:
        return getattr(os.lstat(path), "st_reparse_tag", None) == mount_point
    except FileNotFoundError:
        return False  # The publication lock file may not exist yet.


_MACOS_SYSTEM_SYMLINKS = {
    Path("/etc"): "private/etc",
    Path("/tmp"): "private/tmp",
    Path("/var"): "private/var",
}


def _is_macos_system_symlink(part: object) -> bool:
    """Allow macOS root links (/var, /tmp, /etc -> private/*), never user links."""
    if sys.platform != "darwin" or not isinstance(part, Path):
        return False
    expected = _MACOS_SYSTEM_SYMLINKS.get(part)
    if expected is None:
        return False
    try:
        target = os.readlink(part)
    except OSError:
        return False
    return target in (expected, "/" + expected)


def reject_svg_symlinks(path: Path) -> None:
    """Reject linked inputs, including a linked project svg_output directory."""
    for part in (*reversed(path.parents), path):
        if (part.is_symlink() and not _is_macos_system_symlink(part)) or _is_junction(part):
            raise SvgWriteConflict(f"Refusing symlink or junction {part}. Use the real SVG path.")


def slide_manifest_path(path: Path, project: Path | None = None) -> Path:
    """Locate the composer's manifest for a project slide or a standalone SVG."""
    target = path.absolute()
    reject_svg_symlinks(target)
    directory = target.parent
    if project is None:
        project = directory.parent if directory.name == "svg_output" else directory
    manifest = project / "validation" / "svg_slide_hashes.json"
    reject_svg_symlinks(manifest)
    return manifest


def slide_manifest_key(path: Path, manifest: Path) -> str:
    """Use the same project-relative key for authoring and trusted expansion."""
    return path.resolve().relative_to(manifest.parent.parent.resolve()).as_posix()


def read_slide_manifest(path: Path) -> dict:
    """Read the composer's edit baselines without accepting unknown formats."""
    reject_svg_symlinks(path)
    if not path.exists():
        return {"schema_version": 1, "hashes": {}}
    state = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(state, dict) or state.get("schema_version") != 1
            or not isinstance(state.get("hashes"), dict)):
        raise ValueError(f"Invalid slide hash manifest: {path}")
    return state


def select_svg_pages(project: Path, pages: Sequence[str | Path]) -> list[Path]:
    """Select project slides in roster order before guarded expansion."""
    reject_svg_symlinks(project)
    project = project.resolve()
    if project.is_file():
        if pages or project.parent.name != "svg_output" or project.suffix != ".svg":
            raise ValueError("Select a project or one <project>/svg_output/*.svg")
        return [project]
    directory = project / "svg_output"
    reject_svg_symlinks(directory)
    roster = discover_slide_svgs(directory)
    selected = set()
    for page in map(Path, pages):
        candidate = (directory if page.parent == Path(".") else project) / page
        if candidate not in roster:
            raise ValueError(f"Select a slide in {directory}: {page}")
        selected.add(candidate)
    if not roster:
        raise ValueError(f"No slides in {directory}")
    return [page for page in roster if not selected or page in selected]


@contextmanager
def directory_write_lock(directory: Path, *, lock_name: str = ".svg-write.lock") -> Iterator[None]:
    """Serialize writers on a stable object that survives atomic file replacement."""
    if os.name == "nt":
        import msvcrt

        lock_path = directory / lock_name
        reject_svg_symlinks(lock_path)
        with lock_path.open("a+b") as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)


@contextmanager
def slide_write_lock(directory: Path, manifest: Path | None = None) -> Iterator[None]:
    """Lock the SVG directory and any shared manifest directory in stable order."""
    reject_svg_symlinks(directory)
    directories = {directory.resolve()}
    if manifest is not None:
        reject_svg_symlinks(manifest)
        directories.add(manifest.parent.resolve())
    with ExitStack() as stack:
        for folder in sorted(directories):
            stack.enter_context(directory_write_lock(folder))
        yield


@contextmanager
def _stage_svg(path: Path, payload: bytes) -> Iterator[Path]:
    reject_svg_symlinks(path)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        yield temporary
    finally:
        temporary.unlink(missing_ok=True)


def _require_current(path: Path, expected_digest: str) -> tuple[int, bytes]:
    reject_svg_symlinks(path)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        original = path.read_bytes()
    except FileNotFoundError as exc:
        raise SvgWriteConflict(f"{path} disappeared. Reload the SVG and retry.") from exc
    if hashlib.sha256(original).hexdigest() != expected_digest:
        raise SvgWriteConflict(f"{path} changed on disk. Reload the SVG and retry.")
    return mode, original


def _publish_staged(path: Path, expected_digest: str, temporary: Path) -> None:
    mode, _ = _require_current(path, expected_digest)
    temporary.chmod(mode)
    os.replace(temporary, path)


def _existing_manifest(path: Path, sync_slide_hashes: bool) -> Path | None:
    if not sync_slide_hashes:
        return None
    manifest = slide_manifest_path(path)
    # A Slide with an explicit project_path may be saved in a custom subdirectory.
    # Stop at a standard project boundary or the nearest existing manifest.
    project = manifest.parent.parent
    while not manifest.is_file():
        if (project / "svg_output").is_dir() or project == project.parent:
            return None
        project = project.parent
        manifest = slide_manifest_path(path, project)
    return manifest


def guarded_svg_replace(
    path: Path, expected_digest: str, payload: bytes, *, sync_slide_hashes: bool = False,
) -> None:
    """Publish a sibling temporary file only if the source SHA-256 still matches."""
    manifest = _existing_manifest(path, sync_slide_hashes)
    if manifest is not None:
        # A manifest write can fail after publication. Keep a guarded rollback copy.
        _, original = _require_current(path, expected_digest)
        _publish_batch([(path, original, payload)], manifest)
        return
    with _stage_svg(path, payload) as temporary, directory_write_lock(path.parent):
        _publish_staged(path, expected_digest, temporary)


def guarded_svg_batch(
    plans: list[tuple[Path, bytes, bytes]], *, sync_slide_hashes: bool = False,
) -> None:
    """Publish (path, original, replacement) siblings under one lock with guarded rollback."""
    if not plans:
        return
    manifest = _existing_manifest(plans[0][0], sync_slide_hashes)
    if len(plans) == 1 and manifest is None:
        path, original, replacement = plans[0]
        guarded_svg_replace(path, hashlib.sha256(original).hexdigest(), replacement)
        return
    _publish_batch(plans, manifest)


def _publish_batch(plans: list[tuple[Path, bytes, bytes]], manifest: Path | None) -> None:
    directory = plans[0][0].parent
    with ExitStack() as stack:
        pending = []
        for path, original, replacement in plans:
            if path.parent != directory:
                raise ValueError("A batch of SVG writes must share one directory")
            staged = stack.enter_context(_stage_svg(path, replacement))
            backup = stack.enter_context(_stage_svg(path, original))
            pending.append(((path, hashlib.sha256(original).hexdigest(), staged),
                            (path, hashlib.sha256(replacement).hexdigest(), backup)))

        with slide_write_lock(directory, manifest):
            state = read_slide_manifest(manifest) if manifest is not None else None
            changed = False
            for (path, digest, _), (_, expanded_digest, _) in pending:
                _require_current(path, digest)
                if state is not None:
                    key = slide_manifest_key(path, manifest)
                    if state["hashes"].get(key) == digest:
                        state["hashes"][key] = expanded_digest
                        changed = True
            published = []
            try:
                for change, restore in pending:
                    _publish_staged(*change)
                    published.append(restore)
                if changed:
                    write_atomic_json(manifest, state, indent=2)
            except (OSError, SvgWriteConflict) as failure:
                errors = []
                for restore in reversed(published):
                    try:
                        _publish_staged(*restore)
                    except (OSError, SvgWriteConflict) as exc:
                        errors.append(f"{restore[0]}: {exc}")
                if errors:
                    raise SvgWriteConflict(f"{failure}. Incomplete rollback: {' | '.join(errors)}") from failure
                raise
