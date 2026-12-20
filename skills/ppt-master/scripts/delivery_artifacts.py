#!/usr/bin/env python3
"""
PPT Master - Delivery Artifact Helpers

Hash export files and write metadata shared by the exporter and delivery checker.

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
