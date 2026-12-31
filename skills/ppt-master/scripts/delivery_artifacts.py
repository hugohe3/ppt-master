#!/usr/bin/env python3
"""
PPT Master - Delivery Artifact Helpers

Hash export files and publish staged directories and JSON metadata.

Usage:
    Import from delivery_artifacts.

Examples:
    write_atomic_json(path, {"checked_at": utc_timestamp()})

Dependencies:
    Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def file_sha256(path: Path) -> str:
    """Hash a file without loading a full presentation into memory."""
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def utc_timestamp() -> str:
    """Return a UTC ISO 8601 timestamp."""
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def write_atomic_json(path: Path, data: dict, *, indent: int | None = None) -> None:
    """Replace a regular JSON file only after a complete write in the same directory."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError(f"Refusing symlink or non-regular JSON target: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False,
    )
    temporary = Path(handle.name)
    try:
        with handle:
            separators = None if indent else (",", ":")
            json.dump(data, handle, ensure_ascii=False, indent=indent, separators=separators)
            handle.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _path_lexists(path: Path) -> bool:
    """Return whether a path or dangling symlink occupies the target name."""
    return os.path.lexists(path)


def publish_candidate_directory(candidate_dir: Path, output_dir: Path) -> None:
    """Publish one staged directory and restore the previous output on failure."""
    if output_dir.is_symlink() or (
        _path_lexists(output_dir) and not output_dir.is_dir()
    ):
        raise RuntimeError(f"Output path must be a real directory: {output_dir}")

    transaction_dir = Path(
        tempfile.mkdtemp(
            prefix=f".{output_dir.name}.publish-",
            dir=output_dir.parent,
        )
    )
    backup_dir = transaction_dir / "previous"
    preserve_backup = False

    try:
        if output_dir.is_dir():
            try:
                os.replace(output_dir, backup_dir)
                os.replace(candidate_dir, output_dir)
            except BaseException as publish_error:
                try:
                    if _path_lexists(backup_dir):
                        if _path_lexists(output_dir):
                            failed_output = transaction_dir / "failed-publish"
                            os.replace(output_dir, failed_output)
                        os.replace(backup_dir, output_dir)
                except BaseException as restore_error:
                    if (
                        not _path_lexists(backup_dir)
                        and _path_lexists(output_dir)
                    ):
                        raise publish_error
                    preserve_backup = _path_lexists(backup_dir)
                    raise RuntimeError(
                        f"Failed to publish {output_dir.name} and restore the previous "
                        "directory. Recovery directory: "
                        f"{transaction_dir}"
                    ) from restore_error
                raise
        else:
            os.replace(candidate_dir, output_dir)
    finally:
        if not preserve_backup:
            shutil.rmtree(transaction_dir, ignore_errors=True)
