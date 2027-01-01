#!/usr/bin/env python3
"""
PPT Master - Curated Font Cache

Fetch pinned OFL TrueType sources on demand and expose the external cache to
preview processes. Cache checks work offline and without fontTools.

Usage:
    python3 scripts/font_assets.py {list,sync,verify} [options]

Examples:
    python3 scripts/font_assets.py sync --font inter "Noto Serif SC Medium"
    python3 scripts/font_assets.py verify --cache-dir /tmp/ppt-fonts

Dependencies:
    None (only uses the standard library)
"""

from __future__ import annotations

import argparse
import hashlib
import os
import struct
import sys
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from http.client import HTTPException, HTTPMessage
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from font_resolver import ResolvedFontFace, load_font_catalog, resolve_font_face  # noqa: E402


def _cache_root(cache_dir: Path | str | None) -> Path:
    configured = cache_dir or os.environ.get("PPT_MASTER_FONT_CACHE_DIR")
    try:
        root = Path(configured or "~/.cache/ppt-master/fonts").expanduser().resolve()
    except RuntimeError as exc:
        raise ValueError(f"Cannot resolve PPT_MASTER_FONT_CACHE_DIR: {exc}") from exc
    # A worktree has a .git file or a .git/HEAD. Sandboxes may mount empty .git directories.
    markers = (parent / ".git" for parent in (root, *root.parents))
    if any(marker.is_file() or (marker / "HEAD").is_file() for marker in markers):
        raise ValueError("Set PPT_MASTER_FONT_CACHE_DIR to a directory outside Git repositories")
    return root


def font_cache_dir() -> Path:
    """Resolve the external font directory without creating it."""
    return _cache_root(None)


def _entry(family_or_id: str, weight: int | None = None) -> dict | None:
    catalog = load_font_catalog()
    entry = catalog.get(family_or_id.strip().casefold())
    if entry is None or weight is not None:
        family = entry["family"] if entry else family_or_id
        face = resolve_font_face(family, weight)
        entry = catalog.get(face.catalog_id)
    if entry and entry["availability"] == "curated-ofl" and entry["license"] == "OFL-1.1":
        return entry
    return None


def _font_path(root: Path, entry: dict) -> Path:
    filename = entry["filename"]
    if Path(filename).name != filename or not filename.endswith(".ttf") or "\\" in filename:
        raise ValueError("Expected a single catalog TTF filename")
    return root / filename


def _validated_bytes(path: Path, expected: dict | None) -> bytes:
    """Check the exact bytes consumed by the browser, including OS/2.fsType."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular font file")
    with path.open("rb") as source:
        size = os.fstat(source.fileno()).st_size
        if expected is not None and size != expected.get("bytes"):
            raise ValueError(f"Expected {expected.get('bytes')} bytes, received {size}")
        data = source.read(size + 1)
    if len(data) != size or size < 12 or data[:4] != b"\x00\x01\x00\x00":
        raise ValueError("Invalid TrueType sfnt header")
    count = struct.unpack_from(">H", data, 4)[0]
    tables = {}
    for idx in range(count):
        tag, offset, length = struct.unpack_from(">4s4xII", data, 12 + 16 * idx)
        if offset < 12 + 16 * count or offset + length > size or tag in tables:
            raise ValueError("Invalid TrueType table directory")
        tables[tag] = offset, length
    if b"glyf" not in tables or b"loca" not in tables or tables.get(b"OS/2", (0, 0))[1] < 10:
        raise ValueError("Expected TrueType outlines and an OS/2 table")
    if struct.unpack_from(">H", data, tables[b"OS/2"][0] + 8)[0]:
        raise ValueError("OS/2.fsType must be zero for installable embedding")
    if expected is not None and hashlib.sha256(data).hexdigest() != expected.get("sha256"):
        raise ValueError("SHA-256 mismatch")
    return data


def read_verified_font(path: Path | str, expected_entry: dict | None = None) -> bytes | None:
    """Return verified bytes without reopening a potentially replaced cache path."""
    path = Path(path)
    if expected_entry is None:
        expected_entry = next(
            (entry for entry in load_font_catalog().values() if entry.get("filename") == path.name),
            None,
        )
    try:
        return _validated_bytes(path, expected_entry)
    except (OSError, ValueError, struct.error):
        return None


def verify_font_file(path: Path | str, expected_entry: dict | None = None) -> bool:
    """Check outline and rights, also checking size and SHA-256 for catalog files."""
    return read_verified_font(path, expected_entry) is not None


def _require_https(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        raise ValueError("Font sources require an HTTPS catalog URL without credentials")


class _FontRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Request, fp: BinaryIO, code: int, msg: str,
                         headers: HTTPMessage, newurl: str) -> Request | None:
        _require_https(newurl)
        # GitHub release downloads redirect to a signed asset URL.
        host = urlsplit(newurl).hostname
        if host != urlsplit(req.full_url).hostname and not host.endswith(".githubusercontent.com"):
            raise ValueError("Refusing an untrusted font redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(entry: dict, path: Path) -> None:
    url = entry["url"]
    _require_https(url)
    path.parent.mkdir(parents=True, exist_ok=True)
    with build_opener(_FontRedirect()).open(url, timeout=30) as response:
        pending = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        try:
            with pending:
                remaining = entry["bytes"]
                while block := response.read(min(1024 * 1024, remaining + 1)):
                    remaining -= len(block)
                    if remaining < 0:
                        raise ValueError("Download exceeds the catalog size")
                    pending.write(block)
            _validated_bytes(Path(pending.name), entry)
            os.replace(pending.name, path)
        finally:
            Path(pending.name).unlink(missing_ok=True)


def get_cached_font_path(
    family_or_id: str,
    weight: int | None = None,
    allow_download: bool = True,
    cache_dir: Path | str | None = None,
) -> Path | None:
    """Return a verified curated source or None when missing or unavailable."""
    entry = _entry(family_or_id, weight)
    if not entry:
        return None
    try:
        path = _font_path(_cache_root(cache_dir), entry)
        if not verify_font_file(path, entry):
            if not allow_download or os.environ.get("PPT_MASTER_FONT_OFFLINE") == "1":
                return None
            _download(entry, path)
        return path
    except (OSError, ValueError, struct.error, HTTPException) as exc:
        print(f"Warning: cannot cache {entry['id']}: {exc}. Check font_assets.py verify.", file=sys.stderr)
        return None


def ensure_fonts_for_faces(
    faces: Iterable[str | ResolvedFontFace | tuple[str, int]],
    allow_download: bool = True,
    cache_dir: Path | str | None = None,
) -> dict[str, Path | None]:
    """Resolve curated sources once per catalog ID, mapping unavailable sources to None."""
    paths = {}
    for face in faces:
        if isinstance(face, ResolvedFontFace):
            entry = _entry(face.family, face.weight)
        elif isinstance(face, tuple):
            entry = _entry(*face)
        else:
            entry = _entry(face)
        if entry and entry["id"] not in paths:
            paths[entry["id"]] = get_cached_font_path(
                entry["id"], allow_download=allow_download, cache_dir=cache_dir,
            )
    return paths


def list_font_cache_status(cache_dir: Path | str | None = None) -> list[dict[str, str]]:
    """Report each curated catalog source as verified, missing or invalid."""
    root = _cache_root(cache_dir)
    rows = []
    for entry in load_font_catalog().values():
        if entry["availability"] != "curated-ofl":
            continue
        path = _font_path(root, entry)
        status = "missing"
        if path.exists() or path.is_symlink():
            status = "verified" if verify_font_file(path, entry) else "invalid"
        rows.append({"id": entry["id"], "family": entry["family"], "status": status})
    return rows


def _add_named_weights(config: ET.Element, root: Path) -> None:
    """Map standalone PowerPoint Medium families back to the cache's variable faces."""
    for entry in load_font_catalog().values():
        if not entry.get("named_weights") or not _font_path(root, entry).is_file():
            continue
        for family, weight in entry["named_weights"].items():
            if weight != 500:
                continue
            match = ET.SubElement(config, "match", target="pattern")
            test = ET.SubElement(match, "test", name="family", compare="eq")
            ET.SubElement(test, "string").text = family
            edit = ET.SubElement(match, "edit", name="family", mode="assign", binding="strong")
            ET.SubElement(edit, "string").text = entry["family"]
            edit = ET.SubElement(match, "edit", name="weight", mode="assign")
            ET.SubElement(edit, "const").text = "medium"


@contextmanager
def fontconfig_env(cache_dir: Path | str | None = None) -> Iterator[dict[str, str]]:
    """Mount the cache for preview children without changing the parent environment."""
    env = os.environ.copy()
    try:
        root = _cache_root(cache_dir)
        mounted = root.is_dir() and any(path.is_file() for path in root.glob("*.ttf"))
    except (OSError, ValueError) as exc:
        print(f"Warning: font cache unavailable: {exc}", file=sys.stderr)
        mounted = False
    if not mounted:
        yield env
        return
    with tempfile.TemporaryDirectory(prefix="ppt-fontconfig-") as tmp:
        overlay = Path(tmp) / "fonts.conf"
        config = ET.Element("fontconfig")
        include = ET.SubElement(config, "include", ignore_missing="yes")
        include.text = env.get("FONTCONFIG_FILE") or "/etc/fonts/fonts.conf"
        ET.SubElement(config, "dir").text = str(root)
        ET.SubElement(config, "cachedir").text = tmp
        _add_named_weights(config, root)
        ET.ElementTree(config).write(overlay, encoding="utf-8", xml_declaration=True)
        env["FONTCONFIG_FILE"] = str(overlay)
        yield env


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage verified OFL fonts in the external PPT Master cache.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="List catalog IDs and cache status.")
    verify = commands.add_parser("verify", help="Validate cached files without downloading.")
    sync = commands.add_parser("sync", help="Download missing or invalid OFL fonts.")
    for command in (listing, verify, sync):
        command.add_argument("--cache-dir", type=Path, help="Override PPT_MASTER_FONT_CACHE_DIR.")
    group = sync.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true", help="Sync all curated sources (default).")
    group.add_argument("--font", nargs="+", action="extend", help="Sync one or more IDs or families.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        root = _cache_root(args.cache_dir)
        if args.command == "sync":
            requested = args.font or [key for key in load_font_catalog() if _entry(key)]
            for name in requested:
                if not _entry(name):
                    parser.error(f"Unknown curated font {name!r}. Run font_assets.py list for IDs.")
            paths = ensure_fonts_for_faces(requested, cache_dir=root)
            for key, path in paths.items():
                print(f"{key}\t{path or 'unavailable'}")
            return int(not all(paths.values()))
        rows = list_font_cache_status(root)
        for row in rows:
            print(f"{row['id']}\t{row['family']}\t{row['status']}")
        return int(args.command == "verify" and any(row["status"] == "invalid" for row in rows))
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    configure_utf8_stdio()
    raise SystemExit(main())
