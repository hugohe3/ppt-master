#!/usr/bin/env python3
"""
PPT Master - Curated Font Cache and User Installation

Fetch pinned OFL TrueType sources for previews and export, or install them
for the current user. See scripts/docs/svg-pipeline.md for the CLI contract.

Usage:
    python3 scripts/font_assets.py {list,sync,verify,install,uninstall} [options]

Examples:
    python3 scripts/font_assets.py sync --font inter "Noto Serif SC Medium"
    python3 scripts/font_assets.py verify --cache-dir /tmp/ppt-fonts
    python3 scripts/font_assets.py install --no-download --font inter
    python3 scripts/font_assets.py uninstall --font inter

Dependencies:
    None (only uses the standard library)
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, nullcontext, suppress
from http.client import HTTPException, HTTPMessage
from pathlib import Path, PureWindowsPath
from typing import BinaryIO
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from delivery_artifacts import write_atomic_json  # noqa: E402
from font_resolver import ResolvedFontFace, load_font_catalog, resolve_font_face  # noqa: E402
from svg_write_guard import SvgWriteConflict, directory_write_lock, reject_svg_symlinks  # noqa: E402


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


def user_font_dir() -> Path:
    """Return the current user's font destination without creating it."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Fonts" / "ppt-master"
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return local / "Microsoft" / "Windows" / "Fonts"
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return data / "fonts" / "ppt-master"


def _destination(directory: Path | None) -> Path:
    # Check before resolving so a linked directory cannot redirect an install or uninstall.
    try:
        path = (directory or user_font_dir()).expanduser().absolute()
        reject_svg_symlinks(path)
        return path.resolve()
    except SvgWriteConflict as exc:
        raise ValueError(f"Refusing symlink or junction in font directory: {path}") from exc
    except RuntimeError as exc:
        raise ValueError(f"Cannot resolve user font directory: {exc}") from exc


def _entry(family_or_id: str, weight: int | None = None) -> dict | None:
    catalog = load_font_catalog()
    entry = catalog.get(family_or_id.strip().casefold())
    if entry is None or weight is not None:
        family = entry["family"] if entry else family_or_id
        face = resolve_font_face(family, weight, italic=entry is not None and entry.get("style") == "italic")
        entry = catalog.get(face.catalog_id)
    if entry and entry["availability"] == "curated-ofl" and entry["license"] == "OFL-1.1":
        return entry
    return None


def _font_path(root: Path, entry: dict) -> Path:
    filename = entry["filename"]
    if PureWindowsPath(filename).name != filename or not filename.endswith(".ttf"):
        raise ValueError("Expected a single catalog TTF filename")
    return root / filename


def require_embedding_rights(fs_type: int | None) -> None:
    """Allow only installable or editable embedding without additional restrictions."""
    if fs_type not in (0, 8):
        raise ValueError("Embedding requires OS/2.fsType 0 (installable) or 8 (editable).")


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
    require_embedding_rights(struct.unpack_from(">H", data, tables[b"OS/2"][0] + 8)[0])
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


def _copy_exact(source: BinaryIO, target: BinaryIO, size: int) -> None:
    """Bound both network reads and decompressed output by the catalog size."""
    if not isinstance(size, int) or size <= 0:
        raise ValueError("Missing or invalid catalog size")
    remaining = size
    while block := source.read(min(1024 * 1024, remaining + 1)):
        remaining -= len(block)
        if remaining < 0:
            raise ValueError("Download exceeds the catalog size")
        target.write(block)
    if remaining:
        raise ValueError(f"Expected {size} bytes, received {size - remaining}")


def _extract_font(source: BinaryIO, target: BinaryIO, entry: dict) -> None:
    """Verify the complete release ZIP before reading its single pinned TTF."""
    archive = io.BytesIO()
    _copy_exact(source, archive, entry.get("archive_bytes"))
    if hashlib.sha256(archive.getbuffer()).hexdigest() != entry.get("archive_sha256"):
        raise ValueError("Archive SHA-256 mismatch")
    member = entry["archive_member"]
    with zipfile.ZipFile(archive) as bundle:
        matches = []
        for info in bundle.infolist():
            name = info.orig_filename
            path = PureWindowsPath(name)
            if (name != info.filename or "\\" in name or path.anchor or ".." in path.parts
                    or stat.S_ISLNK(info.external_attr >> 16)):
                raise ValueError(f"Unsafe font archive member: {name!r}")
            if name == member:
                matches.append(info)
        if len(matches) != 1 or matches[0].is_dir() or matches[0].file_size != entry["bytes"]:
            raise ValueError(f"Expected one font archive member {member!r} of the catalog size")
        if matches[0].flag_bits & 1:
            raise ValueError("Encrypted font archive members are unsupported")
        with bundle.open(matches[0]) as ttf:
            _copy_exact(ttf, target, entry["bytes"])


@contextmanager
def _atomic_font(path: Path, entry: dict, *, install: bool = False) -> Iterator[BinaryIO]:
    """Verify the exact bytes to publish. Only cache updates may replace existing files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with pending:
            yield pending
        _validated_bytes(Path(pending.name), entry)
        if install and os.path.lexists(path):
            raise FileExistsError(f"Refusing to replace existing font: {path}")
        os.replace(pending.name, path)
    finally:
        Path(pending.name).unlink(missing_ok=True)


def _download(entry: dict, path: Path) -> None:
    url = entry["url"]
    _require_https(url)
    with build_opener(_FontRedirect()).open(url, timeout=30) as response:
        with _atomic_font(path, entry) as pending:
            if "archive_member" in entry:
                _extract_font(response, pending, entry)
            else:
                _copy_exact(response, pending, entry["bytes"])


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
    except (OSError, ValueError, struct.error, HTTPException, zipfile.BadZipFile) as exc:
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
            entry = _entry(face.catalog_id) if face.catalog_id else _entry(face.family, face.weight)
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


def _requested_ids(names: list[str] | None, parser: argparse.ArgumentParser) -> list[str]:
    """Expand a family or its default ID, but keep explicit style IDs specific."""
    catalog = load_font_catalog()
    if not names:
        return [key for key in catalog if _entry(key)]
    requested = []
    for name in names:
        entry = _entry(name)
        if not entry:
            parser.error(f"Unknown curated font {name!r}. Run font_assets.py list for IDs.")
        family = entry["family"]
        if entry["id"] == resolve_font_face(family).catalog_id:
            requested.extend(key for key, item in catalog.items() if item["family"] == family and _entry(key))
        else:
            requested.append(entry["id"])
    return list(dict.fromkeys(requested))


def _windows_font_value(name: str, path: Path, *, remove: bool) -> bool:
    """Change only the per-user value associated with this exact path."""
    try:
        import winreg

        subkey = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
        open_key = winreg.OpenKey if remove else winreg.CreateKeyEx
        access = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
        with open_key(winreg.HKEY_CURRENT_USER, subkey, 0, access) as key:
            try:
                value, kind = winreg.QueryValueEx(key, name)
            except FileNotFoundError:
                if remove:
                    return False
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(path))
                return True
            if kind != winreg.REG_SZ or value != str(path):
                print(f"Warning: preserving conflicting Windows font value {name!r}.", file=sys.stderr)
            elif remove:
                winreg.DeleteValue(key, name)
                return True
    except (ImportError, OSError) as exc:
        print(f"Warning: cannot update Windows font value {name!r}: {exc}", file=sys.stderr)
    return False


def _refresh_fonts(dest: Path) -> None:
    """Notify the OS once per batch without making refresh a prerequisite."""
    try:
        if sys.platform.startswith("linux") and shutil.which("fc-cache"):
            subprocess.run(["fc-cache", "-f", str(dest)], check=True, capture_output=True, timeout=60)
        elif sys.platform == "win32":
            import ctypes

            # HWND_BROADCAST, WM_FONTCHANGE, SMTO_ABORTIFHUNG, 1 second per window.
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001D, 0, 0, 0x0002, 1000, None)
    except (ImportError, AttributeError, OSError, subprocess.SubprocessError) as exc:
        print(f"Warning: cannot refresh fonts: {exc}. Reopen the application.", file=sys.stderr)


class _InstallManifest:
    """Track ownership for one destination while preserving other installations."""

    def __init__(self, root: Path, dest: Path) -> None:
        path = root / ".installed-manifest.json"
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"Expected a regular font installation manifest: {path}")
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict) or not all(isinstance(records, dict) for records in data.values()):
            raise ValueError(f"Invalid font installation manifest: {path}")
        self.path = path
        self.directory = str(dest)
        self.records = data.pop(self.directory, {})
        self.other_dirs = data

    def update(self, key: str, record: dict | None) -> None:
        """Publish each change before accepting it in memory."""
        records = self.records.copy()
        if record is None:
            del records[key]
        else:
            records[key] = record
        data = {**self.other_dirs, self.directory: records} if records else self.other_dirs
        write_atomic_json(self.path, data, indent=2)
        self.records = records


def _install_font(source: Path, target: Path, entry: dict) -> str:
    if target.is_symlink():
        raise ValueError(f"Refusing to overwrite font symlink: {target}")
    if target.exists():
        if verify_font_file(target, entry):
            return "up-to-date"
        raise FileExistsError(f"Refusing to overwrite a different font: {target}")
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"Expected a regular cache file: {source}")
    with source.open("rb") as handle, _atomic_font(target, entry, install=True) as pending:
        _copy_exact(handle, pending, entry["bytes"])
    return "installed"


def _remove_verified_font(target: Path, entry: dict) -> bool:
    """Skip missing or replaced files, but propagate access errors so removal can be retried."""
    try:
        before = target.lstat()
        _validated_bytes(target, entry)
        after = target.lstat()
    except (FileNotFoundError, ValueError, struct.error):
        return False
    if not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns:
        return False
    target.unlink()
    return True


def _update_user_font(
    manifest: _InstallManifest, entry: dict, target: Path, source: Path | None, *, uninstall: bool,
) -> tuple[str, bool]:
    """Return the file status and whether the OS needs to refresh its font list."""
    key = entry["id"]
    name = f"{entry['family']} ({key}) (TrueType)" if sys.platform == "win32" else None
    # Derive the path, digest and registry name from the catalog, never from the manifest.
    record = {"filename": target.name, "path": str(target), "sha256": entry["sha256"], "registry_name": name}
    managed = manifest.records.get(key) == record
    if uninstall:
        if not managed:
            return "skipped", False
        # Retire stale claims too. A later, user-supplied copy must not inherit ownership.
        manifest.update(key, None)
        try:
            removed = _remove_verified_font(target, entry)
        except OSError:
            manifest.update(key, record)
            raise
        unregistered = False
        if name and (removed or not os.path.lexists(target)):
            unregistered = _windows_font_value(name, target, remove=True)
        return ("removed" if removed else "skipped"), removed or unregistered

    if source is None:
        return "unavailable", False
    status = _install_font(source, target, entry)
    if status == "installed":
        try:
            manifest.update(key, record)
        except OSError:
            _remove_verified_font(target, entry)
            raise
    elif not managed:
        return status, False  # An identical pre-existing font remains user-owned.
    registered = bool(name and _windows_font_value(name, target, remove=False))
    return status, status == "installed" or registered


def _manage_user_fonts(
    root: Path, dest: Path, requested: list[str], *, uninstall: bool, allow_download: bool,
) -> int:
    if dest == root:
        raise ValueError("Choose a font destination different from the cache directory.")
    paths = {} if uninstall else ensure_fonts_for_faces(requested, allow_download=allow_download, cache_dir=root)
    catalog = load_font_catalog()
    changed = failed = False
    # Offline misses and an unmanaged uninstall must not create a cache or a font folder.
    lock = directory_write_lock(root, lock_name=".installed-manifest.lock") if root.is_dir() else nullcontext()
    with lock:
        manifest = _InstallManifest(root, dest)
        for key in requested:
            entry = catalog[key]
            target = _font_path(dest, entry)
            try:
                _destination(dest)
                status, refresh = _update_user_font(manifest, entry, target, paths.get(key), uninstall=uninstall)
                changed |= refresh
            except (OSError, ValueError, struct.error) as exc:
                print(f"Error: {key}: {exc}", file=sys.stderr)
                failed = True
                status = "skipped"
            print(f"{key}\t{status}\t{target}")
            failed |= status == "unavailable"
        if changed:
            _refresh_fonts(dest)
            if uninstall and sys.platform != "win32" and dest.name == "ppt-master":
                with suppress(OSError):
                    dest.rmdir()  # Only the empty application subdirectory.
    return int(failed)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Cache verified OFL fonts and install them for the current user.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="List catalog IDs and cache status.")
    verify = commands.add_parser("verify", help="Validate cached files without downloading.")
    sync = commands.add_parser("sync", help="Download missing or invalid OFL fonts.")
    install = commands.add_parser("install", help="Install verified fonts for this user without admin rights.")
    uninstall = commands.add_parser("uninstall", help="Remove unchanged fonts installed by PPT Master.")
    for command in (listing, verify, sync, install, uninstall):
        command.add_argument("--cache-dir", type=Path, help="Override PPT_MASTER_FONT_CACHE_DIR.")
    for command in (sync, install, uninstall):
        group = command.add_mutually_exclusive_group()
        if command is sync:
            group.add_argument("--all", action="store_true", help="Sync all curated sources (default).")
        group.add_argument("--font", nargs="+", action="extend", metavar="NAME",
                           help="Select families or specific variant IDs (default: all curated sources).")
        command.add_argument("--dest-dir", type=Path, help="Override the user font directory.")
    sync.add_argument("--install", action="store_true", help="Also install the selected fonts for this user.")
    for command in (sync, install):
        command.add_argument("--no-download", action="store_true", help="Use only verified files already in the cache.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        root = _cache_root(args.cache_dir)
        if args.command in ("sync", "install", "uninstall"):
            requested = _requested_ids(args.font, parser)
            if args.command != "sync" or args.install:
                return _manage_user_fonts(
                    root, _destination(args.dest_dir), requested, uninstall=args.command == "uninstall",
                    allow_download=args.command != "uninstall" and not args.no_download,
                )
            if args.dest_dir:
                parser.error("sync --dest-dir requires --install.")
            paths = ensure_fonts_for_faces(requested, allow_download=not args.no_download, cache_dir=root)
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
