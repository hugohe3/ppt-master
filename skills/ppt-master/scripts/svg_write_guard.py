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
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Iterator, Sequence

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


def reject_svg_symlinks(path: Path) -> None:
    """Reject linked inputs, including a linked project svg_output directory."""
    for part in (*reversed(path.parents), path):
        if part.is_symlink() or _is_junction(part):
            raise SvgWriteConflict(f"Refusing symlink or junction {part}. Use the real SVG path.")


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


def _require_current(path: Path, expected_digest: str) -> int:
    reject_svg_symlinks(path)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        current = hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError as exc:
        raise SvgWriteConflict(f"{path} disappeared. Reload the SVG and retry.") from exc
    if current != expected_digest:
        raise SvgWriteConflict(f"{path} changed on disk. Reload the SVG and retry.")
    return mode


def _publish_staged(path: Path, expected_digest: str, temporary: Path) -> None:
    temporary.chmod(_require_current(path, expected_digest))
    os.replace(temporary, path)


def guarded_svg_replace(path: Path, expected_digest: str, payload: bytes) -> None:
    """Publish a sibling temporary file only if the source SHA-256 still matches."""
    with _stage_svg(path, payload) as temporary, directory_write_lock(path.parent):
        _publish_staged(path, expected_digest, temporary)


def guarded_svg_batch(plans: list[tuple[Path, bytes, bytes]]) -> None:
    """Publish (path, original, replacement) siblings under one lock with guarded rollback."""
    if not plans:
        return
    if len(plans) == 1:
        path, original, replacement = plans[0]
        guarded_svg_replace(path, hashlib.sha256(original).hexdigest(), replacement)
        return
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

        with directory_write_lock(directory):
            for (path, digest, _), _backup in pending:
                _require_current(path, digest)
            published = []
            try:
                for change, restore in pending:
                    _publish_staged(*change)
                    published.append(restore)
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
