#!/usr/bin/env python3
"""PPT Master project-management CLI implementation.

Usage:
    python3 scripts/project_manager.py init <project_name> [--format <registered_format>]
        [--dir <path>] [--quick-generate]
    python3 scripts/project_manager.py import-sources <project_path> <source1> [<source2> ...] [--move | --copy]
    python3 scripts/project_manager.py inspect-reference <project_path> <ref> [ref ...]
        [--max-pages N | --pages LIST] [--skip-preview] [--json]
    python3 scripts/project_manager.py adapt <parent_project> --to <registered_format>
        [--purpose <purpose>] [--dry-run] [--name <name>] [--dir <path>]
        [--source <rel> ... | --all-sources] [--asset <rel> ... | --all-assets]
        [--icon <rel> ... | --all-icons] [--supplement <file> ...]
        [--expect <digest>] [--json]
    python3 scripts/project_manager.py adapt-uses <child_project> --uses <json_or_-> [--json]
    python3 scripts/project_manager.py scaffold-spec <project_path>
    python3 scripts/project_manager.py scaffold-lock <project_path>
    python3 scripts/project_manager.py compile-lock <project_path> [--json]
    python3 scripts/project_manager.py reconstruct-spec <project_path> [--output-dir DIR] [--json]
    python3 scripts/project_manager.py validate <project_path>
    python3 scripts/project_manager.py next-commands <project_path> [--stage STAGE]
    python3 scripts/project_manager.py quick-verify <project_path> [--mode {auto,quick,guided}] [--json]
    python3 scripts/project_manager.py info <project_path>
    python3 scripts/project_manager.py page-context <project_path> P07 [--record-usage]
    python3 scripts/project_manager.py page-context-report <project_path>

Examples:
    python3 scripts/project_manager.py init demo
    python3 scripts/project_manager.py init widescreen --format ppt169
    python3 scripts/project_manager.py validate projects/demo

Dependencies:
    Standard library plus local PPT Master project and source-conversion modules.
"""

from __future__ import annotations

import argparse
import errno
import filecmp
import json
import os
import stat
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from . import quick_verify
from .commands import COMMAND_STAGES, next_commands, next_commands_hint
from .paths import (
    PROJECTS_ROOT,
    REPO_ROOT,
    SCRIPTS_DIR,
    SOURCE_TO_MD_DIR,
)
from .project_specs import scaffold_project_artifact, validate_project_artifacts

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from attribution_guard import require_skill_integrity  # noqa: E402
from workflow_log import append_note  # noqa: E402

try:
    from project_utils import (
        CANVAS_FORMATS,
        DEFERRED_CANVAS_MESSAGE,
        get_project_info as get_project_info_common,
        normalize_canvas_format,
        validate_project_structure,
        validate_svg_viewbox,
    )
except ImportError:
    tools_dir = SCRIPTS_DIR
    if str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    from project_utils import (  # type: ignore
        CANVAS_FORMATS,
        DEFERRED_CANVAS_MESSAGE,
        get_project_info as get_project_info_common,
        normalize_canvas_format,
        validate_project_structure,
        validate_svg_viewbox,
    )

TOOLS_DIR = SCRIPTS_DIR
SOURCE_TO_MD_TOOLS_DIR = SOURCE_TO_MD_DIR
if str(SOURCE_TO_MD_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_TO_MD_TOOLS_DIR))

from _dispatcher import (  # noqa: E402
    DOC_SUFFIXES,
    EXCEL_SUFFIXES,
    LEGACY_EXCEL_SUFFIXES,
    PDF_SUFFIXES,
    PRESENTATION_SUFFIXES,
    build_conversion_command,
)
from _markdown_links import rewrite_local_asset_links  # noqa: E402
from _text_encoding import decode_text_source  # noqa: E402

SOURCE_DIRNAME = "sources"
TEXT_SOURCE_SUFFIXES = {".md", ".markdown", ".txt"}
TABLE_TEXT_SUFFIXES = {".csv", ".tsv"}
BITMAP_IMAGE_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".tif",
}
IMAGE_ASSET_SUFFIXES = BITMAP_IMAGE_SUFFIXES | {
    ".emf", ".wmf", ".svg",
}


_IMPORT_LOCK_FILENAME = ".import-sources.lock"
_IS_WINDOWS = os.name == "nt"
_WINDOWS_LOCK_WINERRORS = frozenset({32, 33})  # ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION
_WINDOWS_LOCK_ERRNOS = frozenset({errno.EACCES, errno.EDEADLK})


def _is_windows_lock_contention(exc: OSError) -> bool:
    """Return whether a Windows msvcrt.locking error represents lock contention."""
    return (
        getattr(exc, "winerror", None) in _WINDOWS_LOCK_WINERRORS
        or exc.errno in _WINDOWS_LOCK_ERRNOS
    )


@contextmanager
def _project_import_lock(project_dir: Path):
    """Serialize import-sources runs that target the same local project.

    Unique-name selection under sources/ and the read-merge-write of
    images/image_manifest.json are check-then-act steps, so two runs that
    overlap can pick the same destination or drop each other's manifest
    entries. Later runs wait for the earlier one instead of failing.
    """
    if _IS_WINDOWS:
        import msvcrt

        with (project_dir / _IMPORT_LOCK_FILENAME).open("a+b") as handle:
            while True:
                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if not _is_windows_lock_contention(exc):
                        raise
                    time.sleep(0.1)
            try:
                yield
            finally:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        return

    import fcntl

    # Lock the directory itself so every path spelling or symlink to the
    # project shares one lock and no lock file is left behind.
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(project_dir, flags)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        try:
            yield
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        os.close(descriptor)


def _is_project_tree(source_path: Path) -> bool:
    """Return whether a file under projects/ sits inside an initialized project.

    A sibling directory such as ``projects/<slug>_web_sources/`` (topic-research
    output) is scratch material, not another project's tree.
    """
    projects_root = PROJECTS_ROOT.resolve()
    source_path = source_path.resolve()
    try:
        relative = source_path.relative_to(projects_root)
    except ValueError:
        return False
    if not relative.parts:
        return False
    for root in source_path.parents:
        if root == projects_root:
            break
        if any(
            (root / marker).exists()
            for marker in ("svg_output", "design_spec.md", "spec_lock.md", "README.md")
        ):
            return True
    return False


def _validate_image_manifest(
    payload: object,
    path: Path,
) -> list[dict]:
    """Require a safe, case-insensitively unique image manifest payload."""
    if not isinstance(payload, list):
        raise RuntimeError(
            f"Image manifest must be a JSON array: {path}"
        )

    seen_filenames: dict[str, str] = {}
    for index, item in enumerate(payload):
        if not isinstance(item, dict):
            raise RuntimeError(
                f"Existing image manifest item {index} must be an object: {path}"
            )
        filename = item.get("filename")
        if (
            not isinstance(filename, str)
            or not filename.strip()
            or filename in {".", ".."}
            or "/" in filename
            or "\\" in filename
            or ":" in filename
            or Path(filename).is_absolute()
            or Path(filename).name != filename
        ):
            raise RuntimeError(
                f"Image manifest item {index} has no safe bare filename: {path}"
            )
        normalized_filename = filename.casefold()
        if normalized_filename in seen_filenames:
            raise RuntimeError(
                f"Image manifest filename {filename!r} conflicts with "
                f"{seen_filenames[normalized_filename]!r} (case-insensitive): {path}"
            )
        seen_filenames[normalized_filename] = filename
    return payload


def _read_existing_image_manifest(path: Path) -> list[dict]:
    """Load an existing project image manifest or fail closed on corruption."""
    if not path.exists():
        return []
    if not path.is_file():
        raise RuntimeError(f"Existing image manifest is not a regular file: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Existing image manifest is unreadable: {path} ({exc}); "
            "repair or restore it before importing more assets"
        ) from exc
    return _validate_image_manifest(payload, path)


def _write_json_atomic(path: Path, payload: object) -> None:
    """Write JSON through a same-directory temporary file and atomic rename."""
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, temp_name = tempfile.mkstemp(
        prefix=f"{path.stem}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        # mkstemp creates 0600; keep the file's own (or the default) mode.
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def is_url(value: str) -> bool:
    """Return whether a string looks like an HTTP(S) URL."""
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def sanitize_name(value: str) -> str:
    """Sanitize a user-facing name into a filesystem-safe token."""
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in value.strip())
    safe = safe.strip("._")
    while "__" in safe:
        safe = safe.replace("__", "_")
    return safe[:120] or "source"


def derive_url_basename(url: str) -> str:
    """Derive a stable base filename from a URL."""
    parsed = urlparse(url)
    parts = [sanitize_name(parsed.netloc)]
    if parsed.path and parsed.path != "/":
        path_part = sanitize_name(parsed.path.strip("/").replace("/", "_"))
        if path_part:
            parts.append(path_part)
    return "_".join(part for part in parts if part) or "web_source"


def is_within_path(path: Path, parent: Path) -> bool:
    """Return whether `path` resolves inside `parent`."""
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _is_conversion_profile_sidecar(path_str: str) -> bool:
    return path_str.lower().endswith(".conversion_profile.json")


def _has_usable_import(summary: dict[str, list[str]]) -> bool:
    """Return whether import-sources produced at least one usable source artifact."""
    failed_conversions = set(summary.get("conversion_failures") or ())
    usable_archived = [
        item for item in (summary.get("archived") or ())
        if item not in failed_conversions and not _is_conversion_profile_sidecar(item)
    ]
    failed_analysis = set(summary.get("failed_analysis") or ())
    usable_analysis = [
        item for item in (summary.get("analysis") or ())
        if item not in failed_analysis
    ]
    return bool(
        usable_archived
        or usable_analysis
        or any(
            summary.get(key)
            for key in ("markdown", "assets", "images")
        )
    )


def default_projects_root() -> Path:
    """Return where `init` creates projects when `--dir` is omitted.

    Inside the repository checkout this is the repository's `projects/`, so a
    command run from within `projects/` never nests `projects/projects/`. A
    skill-only installation (npx skills, plugin cache) has no repository, so
    projects go under the caller's working folder instead of the install tree.
    """
    if is_within_path(Path.cwd(), REPO_ROOT):
        return PROJECTS_ROOT
    return Path.cwd() / "projects"


class ProjectManager:
    """Create, inspect, validate, and populate project folders."""

    CANVAS_FORMATS = CANVAS_FORMATS

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self.base_dir = Path(base_dir) if base_dir is not None else default_projects_root()

    def scaffold_artifact(self, project_path: str, artifact: str) -> str:
        """Delegate deterministic Markdown scaffold rendering."""
        return scaffold_project_artifact(Path(project_path), artifact)

    def init_project(
        self,
        project_name: str,
        canvas_format: str | None = None,
        base_dir: str | None = None,
        *,
        quick_generate: bool = False,
    ) -> str:
        base_path = Path(base_dir) if base_dir else self.base_dir

        if (
            not project_name
            or project_name in {".", ".."}
            or Path(project_name).is_absolute()
            or "/" in project_name
            or "\\" in project_name
        ):
            raise ValueError(
                "Project name must be a single, non-absolute path component"
            )

        normalized_format: str | None = None
        if canvas_format is not None:
            normalized_format = normalize_canvas_format(canvas_format)
            if normalized_format not in self.CANVAS_FORMATS:
                available = ", ".join(sorted(self.CANVAS_FORMATS.keys()))
                raise ValueError(
                    f"Unsupported canvas format: {canvas_format} "
                    f"(available: {available}; common alias: xhs -> xiaohongshu)"
                )

        date_str = datetime.now().strftime("%Y%m%d")
        if normalized_format is None:
            # A name already carrying a `_<YYYYMMDD>` suffix (e.g. a full
            # project dir name pasted back into init) is used as-is —
            # re-appending would produce `name_20260101_20260102`.
            if re.search(r"_\d{8}$", project_name):
                project_dir_name = project_name
            else:
                project_dir_name = f"{project_name}_{date_str}"
        else:
            # A name already carrying a `_<format>_<YYYYMMDD>` suffix (e.g. a
            # full project dir name pasted back into init) is used as-is —
            # re-appending would produce
            # `name_ppt169_20260101_ppt169_20260102`.
            if re.search(r"_\d{8}$", project_name):
                # `_<format>_<YYYYMMDD>` or a plain `_<YYYYMMDD>`: the caller
                # pinned the directory name; --format still sets the canvas.
                project_dir_name = project_name
            else:
                project_dir_name = f"{project_name}_{normalized_format}_{date_str}"
        project_path = base_path / project_dir_name

        if not is_within_path(project_path, base_path):
            raise ValueError(
                f"Project directory must stay within the base directory: {base_path}"
            )
        if project_path.exists():
            raise FileExistsError(f"Project directory already exists: {project_path}")

        from preflight import EnvironmentPreflightError, check_environment

        env_report = check_environment(
            profile="quick" if quick_generate else "guided",
        )
        if not env_report.ok:
            raise EnvironmentPreflightError(env_report)
        for warning in env_report.warnings:
            print(f"[WARN] {warning}", file=sys.stderr)
        for advisory in env_report.advisory:
            detail = f" ({advisory.note})" if advisory.note else ""
            print(
                f"[WARN] Optional capability unavailable: {advisory.package}: {advisory.reason}{detail}",
                file=sys.stderr,
            )

        project_dirs = (
            ("svg_output",)
            if quick_generate
            else (
                "svg_output",
                "svg_final",
                "images",
                "icons",
                "notes",
                "templates",
                "live_preview",
                SOURCE_DIRNAME,
                "analysis",
                "validation",
                "exports",
            )
        )
        base_path.mkdir(parents=True, exist_ok=True)
        with _project_import_lock(base_path):
            try:
                project_path.mkdir(parents=False, exist_ok=False)
            except FileExistsError as exc:
                raise FileExistsError(
                    f"Project directory already exists: {project_path}"
                ) from exc
            for rel_path in project_dirs:
                (project_path / rel_path).mkdir(parents=True, exist_ok=True)

        if not quick_generate:
            canvas_summary = (
                f"- Canvas format: {normalized_format}\n"
                if normalized_format is not None
                else f"- {DEFERRED_CANVAS_MESSAGE}\n"
            )
            readme_path = project_path / "README.md"
            readme_path.write_text(
                (
                    f"# {project_name}\n\n"
                    f"{canvas_summary}"
                    f"- Created: {date_str}\n\n"
                    "## Directories\n\n"
                    "- `svg_output/`: raw SVG output\n"
                    "- `svg_final/`: self-contained SVG visual preview; may be inserted manually as an SVG image, but PowerPoint Convert to Shape is unsupported\n"
                    "- `images/`: runtime image pool; converter assets keep their original short filenames when possible\n"
                    "- `icons/`: project icon set — selected library icons copied in (via icon_sync.py) plus any custom icons you add; embedded from here at export\n"
                    "- `notes/`: speaker notes\n"
                    "- `templates/`: project templates\n"
                    "- `live_preview/`: browser preview runtime files and history (lock.json, server.log, edits.jsonl, annotations.jsonl)\n"
                    "- `sources/`: source materials and normalized markdown\n"
                    "- `analysis/`: read PPTX intake and image_analysis.csv for source and asset facts. "
                    "Keep `reference_decks/` isolated for visual guidance only.\n"
                    "- `validation/`: cold workflow audit log, SVG quality reports, and PPTX postflight audit reports\n"
                    "- `exports/`: final native DrawingML pptx deliverables only (timestamped); `_native_charts_tables.pptx` name with `--native-charts-and-tables`, `_narrated.pptx` name when narration audio is embedded\n"
                    "- `backup/<timestamp>/`: svg_output/ archive for exports to the default output path "
                    "(safe to delete old timestamps)\n"
                ),
                encoding="utf-8",
            )

        print(f"Project created: {project_path}")
        if normalized_format is None:
            print(DEFERRED_CANVAS_MESSAGE)
        else:
            canvas_info = self.CANVAS_FORMATS[normalized_format]
            print(f"Canvas: {canvas_info['name']} ({canvas_info['dimensions']})")
        return str(project_path)

    def _source_dir(self, project_path: Path) -> Path:
        sources_dir = project_path / SOURCE_DIRNAME
        sources_dir.mkdir(parents=True, exist_ok=True)
        return sources_dir

    def _analysis_dir(self, project_path: Path) -> Path:
        analysis_dir = project_path / "analysis"
        analysis_dir.mkdir(parents=True, exist_ok=True)
        return analysis_dir

    def _ensure_unique_path(self, path: Path) -> Path:
        if not path.exists():
            return path

        suffix = path.suffix
        stem = path.stem
        counter = 2
        while True:
            candidate = path.with_name(f"{stem}_{counter}{suffix}")
            if not candidate.exists():
                return candidate
            counter += 1

    def _copy_or_move_file(self, source: Path, destination: Path, move: bool) -> Path:
        try:
            if source.resolve() == destination.resolve():
                return destination
        except FileNotFoundError:
            pass

        destination = self._ensure_unique_path(destination)
        if move:
            shutil.move(str(source), str(destination))
        else:
            shutil.copy2(source, destination)
        return destination

    def _copy_or_move_tree(self, source: Path, destination: Path, move: bool) -> Path:
        try:
            if source.resolve() == destination.resolve():
                return destination
        except FileNotFoundError:
            pass

        destination = self._ensure_unique_path(destination)
        if move:
            shutil.move(str(source), str(destination))
        else:
            shutil.copytree(source, destination)
        return destination

    def _run_tool(self, args: list[str]) -> None:
        child_env = os.environ.copy()
        child_env["PYTHONUTF8"] = "1"
        child_env["PYTHONIOENCODING"] = "utf-8:replace"
        try:
            result = subprocess.run(
                args,
                cwd=REPO_ROOT,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=child_env,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(f"Missing executable: {args[0]}") from exc
        except subprocess.CalledProcessError as exc:
            details = (exc.stderr or exc.stdout or "").strip()
            raise RuntimeError(details or "tool execution failed") from exc

        if result.stdout.strip():
            print(result.stdout.strip())
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)

    def _import_pdf(self, pdf_path: Path, markdown_path: Path) -> None:
        route = build_conversion_command(
            str(pdf_path),
            markdown_path,
            forced_type="pdf",
        )
        self._run_tool(route.command)

    def _import_doc(self, doc_path: Path, markdown_path: Path) -> None:
        route = build_conversion_command(
            str(doc_path),
            markdown_path,
            forced_type="doc",
        )
        self._run_tool(route.command)

    def _import_presentation(self, presentation_path: Path, markdown_path: Path) -> None:
        route = build_conversion_command(
            str(presentation_path),
            markdown_path,
            forced_type="pptx",
        )
        self._run_tool(route.command)

    def _import_pptx_intake(self, presentation_path: Path, project_dir: Path) -> Path:
        # Multi-deck intake: each PPTX writes its own `<stem>.identity.json` /
        # `<stem>.slide_library.json` and is merged into the single multi-deck
        # index `analysis/source_profile.json` (one entry per source deck).
        analysis_dir = self._analysis_dir(project_dir)
        self._run_tool(
            [
                sys.executable,
                str(TOOLS_DIR / "pptx_intake.py"),
                str(presentation_path),
                "-o",
                str(analysis_dir),
            ]
        )
        return analysis_dir

    def _import_excel(self, excel_path: Path, markdown_path: Path) -> None:
        route = build_conversion_command(
            str(excel_path),
            markdown_path,
            forced_type="excel",
        )
        self._run_tool(route.command)

    def _import_url(
        self,
        url: str,
        markdown_path: Path,
    ) -> None:
        route = build_conversion_command(
            url,
            markdown_path,
            forced_type="web",
        )
        self._run_tool(route.command)

    def _is_valid_imported_url_markdown(self, markdown_path: Path) -> bool:
        """Return whether web_to_md produced a usable Markdown source."""
        if not markdown_path.is_file():
            return False
        content = markdown_path.read_text(encoding="utf-8", errors="replace")
        if "[Failed URLs]:" in content:
            return False
        return bool(content.strip())

    def _archive_url_record(self, sources_dir: Path, url: str) -> Path:
        file_path = self._ensure_unique_path(sources_dir / f"{derive_url_basename(url)}.url.txt")
        file_path.write_text(
            f"URL: {url}\nImported: {datetime.now().isoformat(timespec='seconds')}\n",
            encoding="utf-8",
        )
        return file_path

    def _normalize_text_source(self, source_path: Path, sources_dir: Path) -> Path:
        target = self._ensure_unique_path(sources_dir / f"{source_path.stem}.md")
        content, encoding = decode_text_source(source_path.read_bytes(), source_path)
        if encoding != "utf-8":
            print(
                f"note: {source_path.name} decoded as {encoding}; "
                "check the converted text",
                file=sys.stderr,
            )
        target.write_text(content, encoding="utf-8")
        return target

    def _canonicalize_markdown_content(self, content: str) -> str:
        canonical = content.replace("\r\n", "\n")
        canonical = re.sub(r"(?m)^(\s*Crawled:\s+).*$", r"\1__IGNORED__", canonical)
        canonical = re.sub(r"(?m)^(\s*Imported:\s+).*$", r"\1__IGNORED__", canonical)
        canonical = re.sub(r"([^\s\]()/]+_files)/", "__ASSET_DIR__/", canonical)
        return canonical.strip()

    def _find_equivalent_markdown(self, source_path: Path, sources_dir: Path) -> Path | None:
        source_content = source_path.read_text(encoding="utf-8", errors="replace")
        canonical_source = self._canonicalize_markdown_content(source_content)

        for existing in sorted(sources_dir.iterdir()):
            if existing.suffix.lower() not in {".md", ".markdown"}:
                continue
            try:
                if existing.resolve() == source_path.resolve():
                    continue
            except FileNotFoundError:
                pass

            existing_content = existing.read_text(encoding="utf-8", errors="replace")
            if (
                self._canonicalize_markdown_content(existing_content) == canonical_source
                and self._companion_assets_match(source_path, existing)
            ):
                return existing

        return None

    def _companion_assets_match(self, first: Path, second: Path) -> bool:
        """Same-text Markdown is a duplicate only if its <stem>_files/ bytes match too.

        Canonical text ignores the asset folder name, so two exports with
        different charts behind the same references used to collapse into one.
        """
        def snapshot(markdown: Path) -> dict[str, bytes] | None:
            assets = self._companion_asset_dir(markdown)
            if assets is None:
                return None
            return {
                path.relative_to(assets).as_posix(): path.read_bytes()
                for path in assets.rglob("*")
                if path.is_file()
            }

        return snapshot(first) == snapshot(second)

    def _companion_asset_dir(self, source_path: Path) -> Path | None:
        candidate = source_path.with_name(f"{source_path.stem}_files")
        if candidate.exists() and candidate.is_dir():
            return candidate
        return None

    def _rewrite_markdown_asset_refs(
        self,
        markdown_path: Path,
        original_asset_dirname: str,
        imported_asset_dirname: str,
    ) -> None:
        if original_asset_dirname == imported_asset_dirname:
            return

        content = markdown_path.read_text(encoding="utf-8", errors="replace")
        updated = rewrite_local_asset_links(content, original_asset_dirname, imported_asset_dirname)
        if updated != content:
            markdown_path.write_text(updated, encoding="utf-8")

    def _merge_image_manifest(self, source_items: list[dict], destination_manifest: Path) -> None:
        """Merge per-source manifest items into the project-level manifest, keyed by filename."""
        _validate_image_manifest(source_items, destination_manifest)
        existing_data = _read_existing_image_manifest(destination_manifest)

        new_by_filename: dict[str, dict] = {}
        new_order: list[str] = []
        for item in source_items:
            filename = item.get("filename")
            if not isinstance(filename, str):
                continue
            normalized_filename = filename.casefold()
            if normalized_filename not in new_by_filename:
                new_order.append(normalized_filename)
            new_by_filename[normalized_filename] = item

        merged: list[dict] = []
        seen: set[str] = set()
        for item in existing_data:
            if not isinstance(item, dict):
                continue
            filename = item.get("filename")
            if not isinstance(filename, str):
                continue
            normalized_filename = filename.casefold()
            if normalized_filename in new_by_filename:
                merged.append(new_by_filename[normalized_filename])
            else:
                merged.append(item)
            seen.add(normalized_filename)

        for normalized_filename in new_order:
            if normalized_filename not in seen:
                merged.append(new_by_filename[normalized_filename])

        _validate_image_manifest(merged, destination_manifest)
        _write_json_atomic(destination_manifest, merged)

    @staticmethod
    def _namespace_from_asset_dir(asset_dir: Path) -> str:
        """Derive a per-source namespace from a `<stem>_files` companion directory name."""
        name = asset_dir.name
        suffix = "_files"
        return name[:-len(suffix)] if name.endswith(suffix) else name

    def _image_destination_name(
        self,
        images_dir: Path,
        source_file: Path,
        occupied_names: set[str],
        namespace: str = "",
        existing_manifest: dict[str, dict] | None = None,
    ) -> str:
        """Allocate a case-insensitive key, reusing an identical converter asset."""
        if not occupied_names:
            occupied_names.update(path.name.casefold() for path in images_dir.iterdir())
        candidate = images_dir / source_file.name
        counter = 2
        while candidate.name.casefold() in occupied_names:
            try:
                meta = existing_manifest.get(candidate.name, {}) if existing_manifest else {}
                if (
                    meta.get("source_namespace") == namespace
                    and not candidate.is_symlink()
                    and candidate.is_file()
                    and filecmp.cmp(source_file, candidate, shallow=False)
                ):
                    return candidate.name
            except OSError:
                pass
            candidate = images_dir / f"{source_file.stem}_{counter}{source_file.suffix}"
            counter += 1
        occupied_names.add(candidate.name.casefold())
        return candidate.name

    def _propagate_image_assets(
        self, asset_dir: Path, images_dir: Path, occupied_names: set[str],
    ) -> dict[str, str]:
        """Copy converter-generated image assets and manifest into project images/.

        Filenames are preserved when possible because source Markdown commonly
        uses short names that are meaningful in context. Only real collisions
        receive a compact numeric suffix. Return source names mapped to runtime names.
        """
        manifest_path = asset_dir / "image_manifest.json"
        if not manifest_path.is_file():
            return {}

        try:
            source_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[WARN] Cannot read image manifest {manifest_path}: {exc}")
            return {}
        try:
            source_data = _validate_image_manifest(source_payload, manifest_path)
        except RuntimeError as exc:
            print(f"[WARN] {exc}")
            return {}

        namespace = self._namespace_from_asset_dir(asset_dir)
        if images_dir.is_symlink():
            raise RuntimeError(f"Expected an unlinked images directory at {images_dir}")
        destination_manifest = images_dir / "image_manifest.json"
        existing_data = _read_existing_image_manifest(destination_manifest)
        images_dir.mkdir(parents=True, exist_ok=True)

        existing_manifest = {
            item["filename"]: item
            for item in existing_data
        }
        rename_map: dict[str, str] = {}

        for source_file in sorted(asset_dir.iterdir()):
            if not source_file.is_file():
                continue
            if source_file.suffix.lower() not in IMAGE_ASSET_SUFFIXES:
                continue
            new_name = self._image_destination_name(
                images_dir,
                source_file,
                occupied_names,
                namespace,
                existing_manifest,
            )
            destination = images_dir / new_name
            if source_file.resolve() != destination.resolve():
                shutil.copy2(source_file, destination)
            rename_map[source_file.name] = new_name

        rebased_items: list[dict] = []
        for item in source_data:
            if not isinstance(item, dict):
                continue
            original = item.get("filename")
            if not isinstance(original, str):
                continue
            new_item = dict(item)
            new_item["filename"] = rename_map.get(original, original)
            new_item["source_namespace"] = namespace
            rebased_items.append(new_item)

        self._merge_image_manifest(rebased_items, images_dir / "image_manifest.json")
        print(
            f"Propagated {len(rename_map)} image asset(s) + manifest "
            f"from {asset_dir} → images/ (source_namespace {namespace!r} recorded in image_manifest.json)"
        )
        return rename_map

    def _plan_companion_imports(
        self, items: list[str], markdowns: dict[int, Path], resolved: dict[str, Path],
    ) -> tuple[list[str], dict[Path, dict[Path, Path]]]:
        """Order Markdown before its explicit companions and retain their identities across moves."""
        if not markdowns:
            return items, {}
        order_keys = [(i, True, 0) for i in range(len(items))]
        first_input = {}
        for i, item in enumerate(items):
            if item in resolved:
                first_input.setdefault(resolved[item], i)
        overlaps = {}
        for index, markdown in markdowns.items():
            profile = markdown.with_name(f"{markdown.stem}.conversion_profile.json")
            first_companion = index
            has_companion = False
            if profile.is_file() and profile.resolve() in first_input:
                first_companion = min(first_companion, first_input[profile.resolve()])
                has_companion = True
            directory = self._companion_asset_dir(markdown)
            if directory is not None:
                root = directory.resolve()
                members = {path.relative_to(root): path for path in first_input if path.is_relative_to(root)}
                # A direct companion symlink may resolve outside the archived tree.
                for link in directory.iterdir():
                    if link.is_symlink() and link.is_file() and link.resolve() in first_input:
                        members[Path(link.name)] = link.resolve()
                if members:
                    overlaps[markdown] = members
                    first_companion = min(first_companion, min(first_input[path] for path in members.values()))
                    has_companion = True
                    # At a shared position, outer bundles must move before nested Markdown and loose members.
                    order_keys[index] = (first_companion, False, len(root.parts))
                    continue
            if has_companion:
                order_keys[index] = (first_companion, False, len(markdown.resolve().parts))

        order = sorted(range(len(items)), key=order_keys.__getitem__)
        return [items[i] for i in order], overlaps

    def _import_markdown_with_assets(
        self,
        source_path: Path,
        sources_dir: Path,
        move: bool,
    ) -> tuple[Path, Path | None, str | None]:
        archived_markdown = self._copy_or_move_file(
            source_path,
            sources_dir / source_path.name,
            move=move,
        )

        profile_src = source_path.with_name(f"{source_path.stem}.conversion_profile.json")
        if profile_src.is_file():
            self._copy_or_move_file(
                profile_src,
                sources_dir / f"{archived_markdown.stem}.conversion_profile.json",
                move=move,
            )

        asset_dir = self._companion_asset_dir(source_path)
        if asset_dir is None:
            return archived_markdown, None, None

        imported_asset_dir = self._copy_or_move_tree(
            asset_dir,
            sources_dir / f"{archived_markdown.stem}_files",
            move=move,
        )
        self._rewrite_markdown_asset_refs(
            archived_markdown,
            original_asset_dirname=asset_dir.name,
            imported_asset_dirname=imported_asset_dir.name,
        )

        note = None
        if archived_markdown.stem != source_path.stem:
            note = (
                f"{source_path}: renamed imported markdown to {archived_markdown.name} "
                f"and rewrote asset references to {imported_asset_dir.name}/"
            )
        return archived_markdown, imported_asset_dir, note

    def import_sources(
        self,
        project_path: str,
        source_items: list[str],
        move: bool = False,
        copy: bool = False,
        propagate_images: bool = True,
    ) -> dict[str, list[str]]:
        if move and copy:
            raise ValueError("--move and --copy are mutually exclusive")
        project_dir = Path(project_path)
        if not project_dir.exists() or not project_dir.is_dir():
            raise FileNotFoundError(f"Project directory not found: {project_dir}")
        if not source_items:
            raise ValueError("At least one source path or URL is required")

        with _project_import_lock(project_dir):
            return self._import_sources_unlocked(
                project_dir,
                source_items,
                move=move,
                copy=copy,
                propagate_images=propagate_images,
            )

    def _import_sources_unlocked(
        self,
        project_dir: Path,
        source_items: list[str],
        move: bool = False,
        copy: bool = False,
        propagate_images: bool = True,
    ) -> dict[str, list[str]]:
        sources_dir = self._source_dir(project_dir)
        existing_markdown = {path.resolve() for path in sources_dir.glob("*.md")}
        reserved_markdown: set[Path] = set()
        summary: dict[str, list[str]] = {
            "archived": [],
            "url_records": [],
            "markdown": [],
            "assets": [],
            "images": [],
            "analysis": [],
            "notes": [],
            "skipped": [],
            "conversion_failures": [],
            "failed_analysis": [],
        }
        moved_web_sources: dict[Path, Path] = {}

        expanded_items: list[str] = []
        supplied_dirs: list[Path] = []
        for item in source_items:
            if is_url(item):
                expanded_items.append(item)
                continue
            item_path = Path(item)
            if item_path.is_dir():
                supplied_dirs.append(item_path)
                directory_files = sorted(
                    path
                    for path in item_path.iterdir()
                    if path.is_file() and path.name != _IMPORT_LOCK_FILENAME
                )
                if directory_files:
                    expanded_items.extend(str(path) for path in directory_files)
                    summary["notes"].append(
                        f"{item}: expanded directory into {len(directory_files)} file(s)"
                    )
                else:
                    summary["skipped"].append(f"{item}: directory contains no files")
                continue
            expanded_items.append(item)

        markdowns = {
            index: Path(item)
            for index, item in enumerate(expanded_items)
            if not is_url(item)
            and Path(item).is_file()
            and Path(item).suffix.lower() in {".md", ".markdown"}
        }
        explicit_markdown_stems = {path.stem for path in markdowns.values()}
        resolved = {item: Path(item).resolve() for item in expanded_items if not is_url(item)}
        ordered, overlaps = self._plan_companion_imports(expanded_items, markdowns, resolved)
        archived_members: dict[Path, Path] = {}
        propagated_images: set[Path] = set()
        propagated_profiles: set[Path] = set()
        imported_images: set[Path] = set()
        staged: dict[str, Path] = {}
        images_dir = project_dir / "images"
        occupied_names: set[str] = set()
        if any(path.suffix.lower() in IMAGE_ASSET_SUFFIXES for path in resolved.values()):
            from .imported_images import load_sources

            # Detect damaged provenance before moving explicitly supplied originals.
            load_sources(images_dir / "image_sources.json")

        def record_companion(markdown: Path, archived: Path | None = None) -> None:
            if archived is None:
                archived = self._companion_asset_dir(markdown)
            if archived is not None:
                names = self._propagate_image_assets(archived, images_dir, occupied_names) if propagate_images else {}
                staged.update({name: archived / source for source, name in names.items()})
                for relative, original in overlaps.get(markdown, {}).items():
                    archived_members[original] = archived / relative
                    if relative.as_posix() in names:
                        propagated_images.add(original)

        for item in ordered:
            if is_url(item):
                markdown_path = self._ensure_unique_path(
                    sources_dir / f"{derive_url_basename(item)}.md"
                )
                try:
                    self._import_url(item, markdown_path)
                except Exception as exc:  # pragma: no cover - summary path
                    archived = self._archive_url_record(sources_dir, item)
                    summary["url_records"].append(str(archived))
                    summary["conversion_failures"].append(item)
                    summary["skipped"].append(f"{item}: {exc}")
                    continue

                if not self._is_valid_imported_url_markdown(markdown_path):
                    markdown_path.unlink(missing_ok=True)
                    archived = self._archive_url_record(sources_dir, item)
                    summary["url_records"].append(str(archived))
                    summary["conversion_failures"].append(item)
                    summary["skipped"].append(f"{item}: URL conversion produced no usable Markdown")
                    continue

                summary["markdown"].append(str(markdown_path))
                record_companion(markdown_path)
                continue

            input_path = Path(item)
            suffix = input_path.suffix.lower()
            original = resolved[item]
            # Its Markdown may have already moved this sidecar out of the input directory.
            if original in propagated_profiles:
                continue
            if suffix in IMAGE_ASSET_SUFFIXES and original in imported_images:
                continue
            archived_member = archived_members.get(original)
            source_path = input_path
            if archived_member is not None and not source_path.exists():
                source_path = archived_member
            if not source_path.exists():
                moved_home = next(
                    (
                        moved
                        for origin, moved in moved_web_sources.items()
                        if is_within_path(source_path, origin)
                    ),
                    None,
                )
                if moved_home is not None:
                    summary["notes"].append(
                        f"{item}: already imported with its research pair under {moved_home}"
                    )
                else:
                    summary["skipped"].append(f"{item}: path not found")
                continue
            if source_path.is_dir():
                summary["skipped"].append(f"{item}: directories are not supported")
                continue

            inside_projects = is_within_path(source_path, PROJECTS_ROOT)
            # A file inside another project's tree (projects/<other>/...) is
            # that project's material: taking it by default emptied a finished
            # project's images/ once. Copy unless --move is explicit.
            inside_other_project = (
                inside_projects
                and not is_within_path(source_path, project_dir.resolve())
                and source_path.resolve().parent != PROJECTS_ROOT.resolve()
                and _is_project_tree(source_path)
            )
            if copy or (archived_member is not None and source_path.resolve() == archived_member.resolve()):
                effective_move = False
            elif inside_other_project and not move:
                effective_move = False
                print(
                    f"note: {source_path} belongs to another project; copied "
                    f"(not moved). Pass --move to take it out of that project.",
                    file=sys.stderr,
                )
            elif inside_projects:
                effective_move = True
            else:
                effective_move = False
            if move and not inside_projects:
                print(
                    f"note: {source_path} is outside {PROJECTS_ROOT}; copied "
                    f"(not moved). Only sources under projects/ may be moved.",
                    file=sys.stderr,
                )
            elif effective_move and not inside_other_project and not move:
                print(
                    f"note: {source_path} is under projects/; moved into the target "
                    f"project. Pass --copy to preserve it.",
                    file=sys.stderr,
                )

            if suffix in BITMAP_IMAGE_SUFFIXES and original in propagated_images:
                # An equivalent archive leaves its input in place. An outside symlink
                # may resolve to that same bitmap, but its directory entry is copy-only.
                if effective_move and is_within_path(input_path.parent, PROJECTS_ROOT):
                    input_path.unlink()
                continue

            if suffix in {".md", ".markdown"}:
                duplicate_markdown = self._find_equivalent_markdown(source_path, sources_dir)
                if duplicate_markdown is not None:
                    if str(duplicate_markdown) not in summary["markdown"]:
                        summary["markdown"].append(str(duplicate_markdown))
                    record_companion(input_path, self._companion_asset_dir(duplicate_markdown))
                    # A moved source must leave projects/ even when its content
                    # already sits in the project under another name.
                    removed = ""
                    if effective_move and source_path.resolve() != duplicate_markdown.resolve():
                        source_path.unlink()
                        removed = "; the moved duplicate was removed"
                    summary["notes"].append(
                        f"{item}: skipped duplicate markdown import because equivalent content already exists as {duplicate_markdown.name}{removed}"
                    )
                    continue

                web_sources = source_path.with_name(f"{source_path.stem}_web_sources")
                profile_src = source_path.with_name(f"{source_path.stem}.conversion_profile.json")
                profile_resolved = profile_src.resolve() if profile_src.is_file() else None
                archived_markdown, asset_dir, note = self._import_markdown_with_assets(
                    source_path,
                    sources_dir,
                    move=effective_move,
                )
                if profile_resolved is not None:
                    propagated_profiles.add(profile_resolved)
                summary["archived"].append(str(archived_markdown))
                summary["markdown"].append(str(archived_markdown))
                if (
                    effective_move
                    and web_sources.is_dir()
                    and web_sources.resolve().parent == PROJECTS_ROOT.resolve()
                ):
                    # topic-research fetches pages beside its pair under
                    # projects/; they travel with the pair as provenance
                    # rather than staying behind in the shared directory.
                    target = project_dir / "analysis" / "research_web_sources" / web_sources.name
                    if target.exists():
                        summary["notes"].append(
                            f"{web_sources}: left in place; {target} already exists"
                        )
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(web_sources), str(target))
                        summary["analysis"].append(str(target))
                        moved_web_sources[web_sources] = target
                if asset_dir is not None:
                    summary["assets"].append(str(asset_dir))
                    record_companion(input_path, asset_dir)
                if note:
                    summary["notes"].append(note)
                continue

            archive_target = sources_dir / input_path.name
            if source_path.resolve() != archive_target.resolve():
                archive_target = self._ensure_unique_path(archive_target)
            canonical_markdown_path = archive_target.with_suffix(".md")
            has_explicit_markdown = archive_target.stem in explicit_markdown_stems
            if suffix in PDF_SUFFIXES | PRESENTATION_SUFFIXES | EXCEL_SUFFIXES | DOC_SUFFIXES:
                markdown_target = canonical_markdown_path
                keep_markdown = (
                    has_explicit_markdown or markdown_target.resolve() in existing_markdown
                )
                if not keep_markdown or markdown_target.resolve() in reserved_markdown:
                    # Reserve the source stem before conversion, including failed
                    # conversions that may already have written intake or assets.
                    stem = archive_target.stem
                    counter = 2
                    while (
                        markdown_target.resolve() in reserved_markdown
                        or markdown_target.exists()
                        or archive_target.stem in explicit_markdown_stems
                        or (archive_target.exists() and archive_target.resolve() != source_path.resolve())
                        or markdown_target.with_suffix(".conversion_profile.json").exists()
                        or (sources_dir / f"{archive_target.stem}_files").exists()
                        or (project_dir / "analysis" / f"{archive_target.stem}.identity.json").exists()
                        or (project_dir / "analysis" / f"{archive_target.stem}.slide_library.json").exists()
                    ):
                        archive_target = archive_target.with_name(f"{stem}_{counter}{source_path.suffix}")
                        markdown_target = archive_target.with_suffix(".md")
                        counter += 1
                # PPTX intake still writes analysis when Markdown is reused.
                reserved_markdown.add(markdown_target.resolve())
                if not keep_markdown:
                    canonical_markdown_path = markdown_target
            archived_path = self._copy_or_move_file(
                source_path,
                archive_target,
                move=effective_move,
            )
            summary["archived"].append(str(archived_path))
            if archived_path.name != source_path.name:
                summary["notes"].append(
                    f"{item}: archived as {archived_path.name} to avoid a filename or source-stem collision"
                )

            if suffix in IMAGE_ASSET_SUFFIXES and original not in propagated_images:
                images_dir.mkdir(parents=True, exist_ok=True)
                if original.parent == images_dir.resolve() and original.is_file():
                    image_path = original
                else:
                    image_path = images_dir / self._image_destination_name(images_dir, archived_path, occupied_names)
                    shutil.copy2(archived_path, image_path)
                imported_images.add(original)
                staged[image_path.name] = archived_path
                summary["images"].append(str(image_path))
                if image_path.name != archived_path.name:
                    summary["notes"].append(
                        f"{item}: copied runtime image as {image_path.name} "
                        "to avoid a filename collision"
                    )
            elif suffix in PDF_SUFFIXES:
                if has_explicit_markdown:
                    summary["notes"].append(
                        f"{item}: skipped PDF auto-conversion because a same-stem Markdown source was provided"
                    )
                    continue
                if canonical_markdown_path.exists():
                    summary["markdown"].append(str(canonical_markdown_path))
                    record_companion(canonical_markdown_path)
                    summary["notes"].append(
                        f"{item}: skipped PDF auto-conversion because {canonical_markdown_path.name} already exists"
                    )
                    continue
                markdown_path = canonical_markdown_path
                try:
                    self._import_pdf(archived_path, markdown_path)
                    summary["markdown"].append(str(markdown_path))
                    record_companion(markdown_path)
                except Exception as exc:  # pragma: no cover - summary path
                    summary["conversion_failures"].append(str(archived_path))
                    summary["skipped"].append(f"{item}: PDF conversion failed ({exc})")
            elif suffix in PRESENTATION_SUFFIXES:
                intake_str: str | None = None
                try:
                    intake_dir = self._import_pptx_intake(archived_path, project_dir)
                    intake_str = str(intake_dir)
                    if intake_str not in summary["analysis"]:
                        summary["analysis"].append(intake_str)
                except Exception as exc:  # pragma: no cover - summary path
                    summary["notes"].append(f"{item}: PPTX intake analysis failed ({exc})")
                if has_explicit_markdown:
                    summary["notes"].append(
                        f"{item}: skipped presentation auto-conversion because a same-stem Markdown source was provided"
                    )
                    continue
                if canonical_markdown_path.exists():
                    summary["markdown"].append(str(canonical_markdown_path))
                    record_companion(canonical_markdown_path)
                    summary["notes"].append(
                        f"{item}: skipped presentation auto-conversion because {canonical_markdown_path.name} already exists"
                    )
                    continue
                markdown_path = canonical_markdown_path
                try:
                    self._import_presentation(archived_path, markdown_path)
                    summary["markdown"].append(str(markdown_path))
                    record_companion(markdown_path)
                    if intake_str and intake_str in summary["failed_analysis"]:
                        summary["failed_analysis"].remove(intake_str)
                except Exception as exc:  # pragma: no cover - summary path
                    summary["conversion_failures"].append(str(archived_path))
                    if intake_str and intake_str not in summary["failed_analysis"]:
                        summary["failed_analysis"].append(intake_str)
                    summary["skipped"].append(f"{item}: presentation conversion failed ({exc})")
            elif suffix in EXCEL_SUFFIXES:
                if has_explicit_markdown:
                    summary["notes"].append(
                        f"{item}: skipped Excel auto-conversion because a same-stem Markdown source was provided"
                    )
                    continue
                if canonical_markdown_path.exists():
                    summary["markdown"].append(str(canonical_markdown_path))
                    record_companion(canonical_markdown_path)
                    summary["notes"].append(
                        f"{item}: skipped Excel auto-conversion because {canonical_markdown_path.name} already exists"
                    )
                    continue
                markdown_path = canonical_markdown_path
                try:
                    self._import_excel(archived_path, markdown_path)
                    summary["markdown"].append(str(markdown_path))
                    record_companion(markdown_path)
                except Exception as exc:  # pragma: no cover - summary path
                    summary["conversion_failures"].append(str(archived_path))
                    summary["skipped"].append(f"{item}: Excel conversion failed ({exc})")
            elif suffix in LEGACY_EXCEL_SUFFIXES:
                summary["notes"].append(
                    f"{item}: archived only; legacy .xls is not converted automatically. "
                    "Resave as .xlsx to generate Markdown."
                )
            elif suffix in TABLE_TEXT_SUFFIXES:
                summary["notes"].append(
                    f"{item}: archived as a plain-text table source; no Markdown conversion needed"
                )
            elif suffix in DOC_SUFFIXES:
                if has_explicit_markdown:
                    summary["notes"].append(
                        f"{item}: skipped document auto-conversion because a same-stem Markdown source was provided"
                    )
                    continue
                if canonical_markdown_path.exists():
                    summary["markdown"].append(str(canonical_markdown_path))
                    record_companion(canonical_markdown_path)
                    summary["notes"].append(
                        f"{item}: skipped document auto-conversion because {canonical_markdown_path.name} already exists"
                    )
                    continue
                markdown_path = canonical_markdown_path
                try:
                    self._import_doc(archived_path, markdown_path)
                    summary["markdown"].append(str(markdown_path))
                    record_companion(markdown_path)
                except Exception as exc:  # pragma: no cover - summary path
                    summary["conversion_failures"].append(str(archived_path))
                    summary["skipped"].append(f"{item}: document conversion failed ({exc})")
            elif suffix == ".txt":
                markdown_path = self._normalize_text_source(archived_path, sources_dir)
                summary["markdown"].append(str(markdown_path))
            else:
                summary["notes"].append(f"{item}: archived only, no automatic conversion")

        if staged:
            from .imported_images import register_images

            _validate_image_manifest([{"filename": name} for name in staged], images_dir / "image_sources.json")
            summary["notes"].append(register_images(project_dir, staged))

        # Cleanup: only a projects-local source directory may be removed after
        # its files move into the target project. Every other location is copied
        # and remains untouched, even when the caller passes --move.
        for directory in supplied_dirs:
            if copy or not is_within_path(directory, PROJECTS_ROOT):
                continue
            if directory.is_dir() and not any(directory.iterdir()):
                try:
                    directory.rmdir()
                except OSError:
                    continue
                summary["notes"].append(
                    f"{directory}: removed empty source directory after import"
                )

        return summary

    def validate_project(self, project_path: str) -> tuple[bool, list[str], list[str]]:
        project_path_obj = Path(project_path)
        _, errors, warnings = validate_project_structure(
            str(project_path_obj),
            validate_communication=False,
        )

        if project_path_obj.exists() and project_path_obj.is_dir():
            info = get_project_info_common(str(project_path_obj))
            artifact_errors, artifact_warnings = validate_project_artifacts(
                project_path_obj,
                info,
            )
            errors.extend(artifact_errors)
            warnings.extend(artifact_warnings)

            if info.get("svg_files"):
                svg_files = [project_path_obj / "svg_output" / name for name in info["svg_files"]]
                expected_format = info.get("format")
                if expected_format == "unknown":
                    expected_format = None
                warnings.extend(validate_svg_viewbox(svg_files, expected_format))

        return not errors, list(dict.fromkeys(errors)), warnings

    def get_project_info(self, project_path: str) -> dict[str, object]:
        shared = get_project_info_common(project_path)
        canvas_format = (
            "Not encoded in the project directory name"
            if shared.get("format") == "unknown"
            else shared.get("format_name", "Unknown")
        )
        return {
            "name": shared.get("name", Path(project_path).name),
            "path": shared.get("path", str(project_path)),
            "exists": shared.get("exists", False),
            "svg_count": shared.get("svg_count", 0),
            "has_spec": shared.get("has_spec", False),
            "has_source": shared.get("has_source", False),
            "source_count": shared.get("source_count", 0),
            "canvas_format": canvas_format,
            "create_date": shared.get("date_formatted", "Unknown"),
        }


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(
        description="PPT Master project management helpers.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python3 scripts/project_manager.py init demo
  python3 scripts/project_manager.py init widescreen --format ppt169
  python3 scripts/project_manager.py import-sources projects/demo file.md
  python3 scripts/project_manager.py inspect-reference projects/demo brand.pptx report.pdf cover.png --json
  python3 scripts/project_manager.py inspect-reference projects/demo report.pdf --pages 1,3-5
  python3 scripts/project_manager.py adapt projects/demo_ppt169_20261231 --to xiaohongshu --dry-run --json
  python3 scripts/project_manager.py quick-verify projects/demo --json
  python3 scripts/project_manager.py compile-lock projects/demo
  python3 scripts/project_manager.py validate projects/demo
  python3 scripts/project_manager.py reconstruct-spec projects/demo --json
  python3 scripts/project_manager.py info projects/demo
  python3 scripts/project_manager.py page-context projects/demo P07 --record-usage
  python3 scripts/project_manager.py page-context-report projects/demo
""",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="Create a project directory")
    init.add_argument(
        "project_name",
        help="Project name; the directory becomes <name>_<YYYYMMDD>, or "
             "<name>_<format>_<YYYYMMDD> with --format. A name already ending "
             "in _<YYYYMMDD> is used as-is.",
    )
    init.add_argument(
        "--format",
        default=None,
        help="Registered canvas format; omit to determine the canvas during authoring",
    )
    init.add_argument("--dir", default=None, help="Base directory for the project")
    init.add_argument(
        "--quick-generate",
        action="store_true",
        help=(
            "Use Quick Mode. Create svg_output/ and the validation workflow "
            "audit log and omit README.md"
        ),
    )

    import_sources = subparsers.add_parser(
        "import-sources",
        help="Import source files or URLs into a project",
    )
    import_sources.add_argument("project_path", help="Project directory")
    import_sources.add_argument("sources", nargs="+", help="Source files, directories, or URLs")
    import_sources.add_argument(
        "--no-image-propagation", action="store_true",
        help="Keep extracted companion images in sources/ without copying them into images/",
    )
    mode = import_sources.add_mutually_exclusive_group()
    mode.add_argument(
        "--move",
        action="store_true",
        help="Move local sources under projects/; sources elsewhere are copied",
    )
    mode.add_argument("--copy", action="store_true", help="Copy local source files")

    inspect = subparsers.add_parser(
        "inspect-reference", help="Inspect one-off visual references without importing content sources",
    )
    inspect.add_argument("project_path", type=Path, help="Existing project directory")
    inspect.add_argument(
        "references", type=Path, nargs="+", metavar="ref", help="Local PPTX, PDF or static PNG/JPEG/WebP",
    )
    inspect.add_argument(
        "--max-pages", metavar="N", help="Sample uniformly only when a PDF exceeds N pages (default 100)",
    )
    inspect.add_argument(
        "--pages", metavar="LIST", help="Full previews for selected pages of one PDF, e.g. 1,3-5. Excludes --max-pages",
    )
    inspect.add_argument("--skip-preview", action="store_true", help="Skip page PNGs and preview sheets")
    inspect.add_argument("--json", action="store_true", help="Print one compact JSON receipt")

    adapt_parser = subparsers.add_parser(
        "adapt",
        help="Inspect a parent project or create an isolated child project for another canvas format",
        allow_abbrev=False,
    )
    adapt_parser.add_argument(
        "parent_project",
        type=Path,
        help="Existing PPT Master parent project directory",
    )
    adapt_parser.add_argument(
        "--to",
        required=True,
        action="append",
        dest="target_formats",
        help="Target registered canvas format ID or alias (single target per run, e.g. xiaohongshu, xhs, wechat, a4)",
    )
    adapt_parser.add_argument(
        "--purpose",
        default=None,
        help="Optional target consumption purpose (e.g. carousel, cover, handout, standee)",
    )
    adapt_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read-only inventory of parent sources, candidate assets, visual observations, and gaps",
    )
    adapt_parser.add_argument(
        "--name",
        default=None,
        help="Child project base name (default derives from parent name and target format)",
    )
    adapt_parser.add_argument(
        "--dir",
        type=Path,
        default=None,
        help="Destination base directory for the new child project",
    )
    adapt_sources = adapt_parser.add_mutually_exclusive_group()
    adapt_sources.add_argument(
        "--source",
        action="append",
        dest="sources",
        default=None,
        metavar="REL_PATH",
        help="Repeatable parent-relative source file under sources/ (copies Markdown companions)",
    )
    adapt_sources.add_argument(
        "--all-sources",
        action="store_true",
        help="Copy all selectable files under parent sources/ with their companions",
    )
    adapt_assets = adapt_parser.add_mutually_exclusive_group()
    adapt_assets.add_argument(
        "--asset",
        action="append",
        dest="assets",
        default=None,
        metavar="REL_PATH",
        help="Repeatable top-level parent-relative image under images/ (preserves provenance & derived_from originals)",
    )
    adapt_assets.add_argument(
        "--all-assets",
        action="store_true",
        help="Copy all candidate image assets under parent images/ with full provenance",
    )
    adapt_icons = adapt_parser.add_mutually_exclusive_group()
    adapt_icons.add_argument(
        "--icon",
        action="append",
        dest="icons",
        default=None,
        metavar="REL_PATH",
        help="Repeatable parent-relative SVG icon under icons/",
    )
    adapt_icons.add_argument(
        "--all-icons",
        action="store_true",
        help="Copy all SVG icons under parent icons/",
    )
    adapt_parser.add_argument(
        "--supplement",
        action="append",
        dest="supplements",
        default=None,
        metavar="FILE_PATH",
        help="Repeatable external regular file (outside parent/child) imported with stem isolation and --copy semantics",
    )
    adapt_parser.add_argument(
        "--expect",
        default=None,
        metavar="SHA256",
        help="Required on child creation: parent input_digest from adapt --dry-run",
    )
    adapt_parser.add_argument(
        "--json",
        action="store_true",
        help="Print one compact JSON receipt to stdout",
    )

    adapt_uses_parser = subparsers.add_parser(
        "adapt-uses",
        help="Validate and record page-level source uses in an adapted child project's analysis/adaptation.json",
        allow_abbrev=False,
    )
    adapt_uses_parser.add_argument(
        "project_path",
        type=Path,
        help="Adapted child project directory containing analysis/adaptation.json",
    )
    adapt_uses_parser.add_argument(
        "--uses",
        required=True,
        help="JSON file path or '-' (stdin) containing an array of page-level source use objects",
    )
    adapt_uses_parser.add_argument(
        "--json",
        action="store_true",
        help="Print one compact JSON receipt to stdout",
    )

    scaffold_spec = subparsers.add_parser(
        "scaffold-spec",
        help="Create design_spec.md from the versioned scaffold",
    )
    scaffold_spec.add_argument("project_path", help="Project directory")

    scaffold_lock = subparsers.add_parser(
        "scaffold-lock",
        help="Create spec_lock.md from the versioned scaffold",
    )
    scaffold_lock.add_argument("project_path", help="Project directory")

    compile_parser = subparsers.add_parser(
        "compile-lock", help="Compile design_spec.md into spec_lock.md atomically",
    )
    compile_parser.add_argument("project_path", type=Path, help="Project directory")
    compile_parser.add_argument("--json", action="store_true", help="Print a JSON receipt")

    reconstruct = subparsers.add_parser(
        "reconstruct-spec", help="Archive observed slides as design_spec.as-built.md",
    )
    reconstruct.add_argument("project_path", type=Path, help="Project with finished svg_output slides")
    reconstruct.add_argument("--output-dir", type=Path, help="Destination directory (default: <project>/analysis)")
    reconstruct.add_argument("--json", action="store_true", help="Print a JSON receipt")

    validate = subparsers.add_parser("validate", help="Validate a project directory")
    validate.add_argument("project_path", help="Project directory")

    commands = subparsers.add_parser(
        "next-commands",
        help="Print read-only command examples for the selected stage",
        description="List command forms only. Follow the selected route's gates before running any tool.",
    )
    commands.add_argument("project_path", type=Path, help="Project directory")
    commands.add_argument("--stage", choices=COMMAND_STAGES, default="all", help="verify is an alias for finalize")

    quick_verify.add_arguments(subparsers.add_parser(
        "quick-verify", help="Check and stage a verified Quick or Guided Mode draft without publishing",
    ))

    info = subparsers.add_parser("info", help="Print project metadata")
    info.add_argument("project_path", help="Project directory")

    page_context = subparsers.add_parser(
        "page-context",
        help="Print one deterministic per-page execution view",
    )
    page_context.add_argument("project_path", help="Project directory")
    page_context.add_argument("page", help="Positive page key such as P07")
    page_context.add_argument(
        "--bundle",
        action="store_true",
        help="Deprecated compatibility flag; output remains compact",
    )
    page_context.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print the page-context JSON payload",
    )
    page_context.add_argument(
        "--record-usage",
        action="store_true",
        help="Write compact-output token telemetry under analysis/page-context/",
    )

    page_context_report = subparsers.add_parser(
        "page-context-report",
        help="Summarize fresh per-page context telemetry",
    )
    page_context_report.add_argument("project_path", help="Project directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI entry point."""
    require_skill_integrity()
    parser = build_parser()
    args = parser.parse_args(argv)
    manager = ProjectManager()

    try:
        if args.command == "init":
            from preflight import EnvironmentPreflightError

            try:
                project_path = manager.init_project(
                    args.project_name,
                    args.format,
                    base_dir=args.dir,
                    quick_generate=args.quick_generate,
                )
            except EnvironmentPreflightError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            print(f"[OK] Project initialized: {project_path}")
            print("Next:")
            if args.quick_generate:
                print("1. Generate SVG files into svg_output/")
                print("2. Run quick-verify to check and stage the Quick Mode draft")
                profile = "quick"
            else:
                print("1. Put source files into sources/ (or use import-sources)")
                print("2. In Guided Mode, save design_spec.md, then run compile-lock and validate after any review")
                print("3. Generate SVG files into svg_output/")
                profile = "default"
            try:
                canvas_note = (
                    f"; canvas={args.format}"
                    if args.format is not None
                    else ""
                )
                append_note(
                    project_path,
                    f"Project initialized: profile={profile}{canvas_note}; "
                    f"path={project_path}",
                )
            except OSError as exc:
                print(
                    f"[WARN] Workflow audit unavailable: {exc}",
                    file=sys.stderr,
                )
            print(next_commands_hint(project_path, "author" if args.quick_generate else "strategy"))
            return 0

        if args.command == "next-commands":
            if not args.project_path.is_dir():
                print(f"[ERROR] Project directory does not exist: {args.project_path}", file=sys.stderr)
                return 1
            print(next_commands(args.project_path, args.stage))
            return 0

        if args.command == "quick-verify":
            return quick_verify.run(args)

        if args.command == "import-sources":
            summary = manager.import_sources(
                args.project_path,
                args.sources,
                move=args.move,
                copy=args.copy,
                propagate_images=not args.no_image_propagation,
            )
            import_complete = _has_usable_import(summary)
            if import_complete:
                print(f"[OK] Imported sources into: {args.project_path}")
                if summary.get("conversion_failures"):
                    print(
                        f"[WARN] {len(summary['conversion_failures'])} source conversion(s) failed; "
                        "check Skipped below before continuing.",
                        file=sys.stderr,
                    )
            else:
                print(
                    f"[ERROR] No usable sources imported into: {args.project_path}",
                    file=sys.stderr,
                )
            if summary["archived"]:
                print("\nArchived originals:")
                for item in summary["archived"]:
                    print(f"  - {item}")
            if summary["url_records"]:
                print("\nArchived URL records:")
                for item in summary["url_records"]:
                    print(f"  - {item}")
            if summary["markdown"]:
                print("\nNormalized markdown:")
                for item in summary["markdown"]:
                    print(f"  - {item}")
            if summary["assets"]:
                print("\nImported asset directories:")
                for item in summary["assets"]:
                    print(f"  - {item}")
            if summary["images"]:
                print("\nRuntime image copies:")
                for item in summary["images"]:
                    print(f"  - {item}")
            if summary["analysis"]:
                print("\nAnalysis artifacts:")
                for item in summary["analysis"]:
                    print(f"  - {item}")
            if summary["notes"]:
                print("\nNotes:")
                for item in summary["notes"]:
                    print(f"  - {item}")
            if summary["skipped"]:
                print("\nSkipped:")
                for item in summary["skipped"]:
                    print(f"  - {item}")
            return 0 if import_complete else 1

        if args.command == "scaffold-spec":
            artifact_path = manager.scaffold_artifact(args.project_path, "design_spec")
            print(f"[OK] Design spec scaffold created: {artifact_path}")
            return 0

        if args.command == "scaffold-lock":
            artifact_path = manager.scaffold_artifact(args.project_path, "spec_lock")
            print(f"[OK] Execution lock scaffold created: {artifact_path}")
            return 0

        if args.command == "adapt":
            from . import adapt as project_adapt

            try:
                if len(args.target_formats) != 1:
                    raise ValueError(
                        "--to may only be specified once in Phase 1 (single-target adaptation)"
                    )
                receipt = project_adapt.adapt_project(
                    manager,
                    args.parent_project,
                    args.target_formats[0],
                    purpose=args.purpose,
                    dry_run=args.dry_run,
                    name=args.name,
                    base_dir=args.dir,
                    sources=args.sources,
                    all_sources=args.all_sources,
                    assets=args.assets,
                    all_assets=args.all_assets,
                    icons=args.icons,
                    all_icons=args.all_icons,
                    supplements=args.supplements,
                    expect_digest=args.expect,
                )
            except (ValueError, OSError, RuntimeError) as exc:
                if args.json:
                    print(json.dumps({"error": str(exc)}, ensure_ascii=False))
                else:
                    print(f"[ERROR] {exc}", file=sys.stderr)
                return 1
            if args.json:
                print(json.dumps(receipt, ensure_ascii=False))
            else:
                print(project_adapt.format_adaptation_result(receipt))
            return 0

        if args.command == "adapt-uses":
            from .adapt import record_adaptation_uses

            try:
                if args.uses == "-":
                    raw_uses = sys.stdin.read()
                else:
                    raw_uses = Path(args.uses).read_text(encoding="utf-8")
                uses_payload = json.loads(raw_uses)
                receipt = record_adaptation_uses(args.project_path, uses_payload)
            except (ValueError, OSError, RuntimeError, json.JSONDecodeError) as exc:
                if args.json:
                    print(json.dumps({"error": str(exc)}, ensure_ascii=False))
                else:
                    print(f"[ERROR] {exc}", file=sys.stderr)
                return 1
            if args.json:
                print(json.dumps(receipt, ensure_ascii=False))
            else:
                print(
                    f"[OK] Recorded {receipt['recorded_count']} source use(s) across "
                    f"{len(receipt['pages_covered'])} page(s) in {receipt['adaptation_receipt']}"
                )
            return 0

        if args.command in {"compile-lock", "reconstruct-spec", "inspect-reference"}:
            try:
                if args.command == "inspect-reference":
                    from .reference_decks import format_inspection, inspect_references

                    receipt = inspect_references(
                        args.project_path, args.references, skip_preview=args.skip_preview,
                        max_pages=args.max_pages, pages=args.pages,
                    )
                elif args.command == "reconstruct-spec":
                    from .reconstruct_spec import reconstruct_spec

                    receipt = reconstruct_spec(args.project_path, args.output_dir)
                else:
                    from .compile_lock import compile_lock

                    receipt = compile_lock(args.project_path)
            except (ValueError, OSError, RuntimeError) as exc:
                if args.json:
                    print(json.dumps({"error": str(exc)}, ensure_ascii=False))
                else:
                    print(f"[ERROR] {exc}", file=sys.stderr)
                return 1
            if args.json:
                print(json.dumps(receipt, ensure_ascii=False))
            elif args.command == "inspect-reference":
                print(format_inspection(receipt))
            elif args.command == "reconstruct-spec":
                print(f"[OK] {receipt['path']} ({receipt['page_count']} slides)")
            else:
                print(f"[OK] {receipt['path']} locked=[{', '.join(receipt['locked'])}] "
                      f"unrestricted=[{', '.join(receipt['unrestricted'])}]")
            return 0

        if args.command == "validate":
            project_path = args.project_path
            is_valid, errors, warnings = manager.validate_project(project_path)

            print(f"\nProject validation: {project_path}")
            print("=" * 60)

            if errors:
                print("\n[ERROR]")
                for error in errors:
                    print(f"  - {error}")

            if warnings:
                print("\n[WARN]")
                for warning in warnings:
                    print(f"  - {warning}")

            if is_valid and not warnings:
                print("\n[OK] Project structure is complete.")
            elif is_valid:
                print("\n[OK] Project structure is valid, with warnings.")
            else:
                print("\n[ERROR] Project structure is invalid.")
            if Path(project_path).is_dir():
                print(next_commands_hint(project_path))
            return 0 if is_valid else 1

        if args.command == "info":
            project_path = args.project_path
            info = manager.get_project_info(project_path)

            print(f"\nProject info: {info['name']}")
            print("=" * 60)
            print(f"Path: {info['path']}")
            print(f"Exists: {'Yes' if info['exists'] else 'No'}")
            print(f"SVG files: {info['svg_count']}")
            print(f"Design spec: {'Yes' if info['has_spec'] else 'No'}")
            print(f"Source materials: {'Yes' if info['has_source'] else 'No'}")
            print(f"Source count: {info['source_count']}")
            print(f"Canvas format: {info['canvas_format']}")
            print(f"Created: {info['create_date']}")
            return 0

        if args.command == "page-context":
            from .page_context import build_page_context, record_page_context_usage, render_page_context

            result = build_page_context(args.project_path, args.page)
            output, measured_reads = render_page_context(
                result,
                bundle=args.bundle,
                pretty=args.pretty,
            )
            if args.record_usage:
                _usage_path, token_status = record_page_context_usage(
                    result,
                    output,
                    measured_reads,
                )
                if token_status != "exact":
                    print(
                        "[WARN] tiktoken/o200k_base unavailable; recorded bytes "
                        "and hashes without token counts",
                        file=sys.stderr,
                    )
            print(output, end="")
            return 0

        if args.command == "page-context-report":
            from .page_context import page_context_usage_report

            report = page_context_usage_report(args.project_path)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0

        parser.error(f"Unknown command: {args.command}")
    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1
