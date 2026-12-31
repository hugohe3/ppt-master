#!/usr/bin/env python3
"""Web image search CLI.

Sister tool to ``image_gen.py``: search openly-licensed providers, either
download one metadata-ranked original or prepare a thumbnail-only visual
shortlist and defer originals until ``--promote`` or ``--promote-batch``.

Workflow:
    1. Build an :class:`ImageSearchRequest` from CLI args.
    2. Quality-first license search:
       - Default: ask each provider for ``all`` allowed matches (CC0,
         Public Domain, Pexels, Pixabay, CC BY, CC BY-SA), pick the
         highest-scoring downloadable candidate, and record whether it
         needs attribution.
       - Strict mode: when ``--strict-no-attribution`` is set, ask only
         for ``no-attribution-only`` matches and fail if none can be
         downloaded.
    3. Best-only mode downloads the chosen original into ``--output``.
       Thumbnail mode saves provider previews and stops for visual selection.
    4. Best-only / promotion appends a record to ``image_sources.json``
       (the single source of truth for downstream credit rendering).

Direct URLs use the same license tiers when supplied with explicit terms.
See references/image-searcher.md for selection and on-slide attribution.

Examples:
    # Default: zero-config, quality-first across allowed licenses
    python3 scripts/image_search.py "offshore wind farm" \
        --filename cover_bg.jpg --slide 01_cover \
        --orientation landscape -o projects/demo/images

    # Strict mode: refuse anything that would require attribution
    python3 scripts/image_search.py "abstract gradient" \
        --filename hero.jpg --strict-no-attribution \
        -o projects/demo/images

    # Pin a specific provider (useful when an API key is set)
    python3 scripts/image_search.py "executive meeting" \
        --filename team.jpg --provider pexels \
        --orientation landscape -o projects/demo/images

    # Promote reviewed candidates and reconcile their query rows
    python3 scripts/image_search.py --promote-batch selections.json \
        --batch projects/demo/images/image_queries.json -o projects/demo/images
"""

from __future__ import annotations

import argparse
import concurrent.futures
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import warnings
from contextlib import redirect_stdout
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit

import requests

# Make sibling modules importable when this script is invoked directly.
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio, read_utf8_stdin  # noqa: E402
from config import load_prefixed_env_file  # noqa: E402
from image_backends.backend_common import download_image, save_image_bytes  # noqa: E402
from image_sources.provider_common import (  # noqa: E402
    AssetCandidate,
    ImageSearchRequest,
    LICENSE_TIER_ATTRIBUTION_REQUIRED,
    LICENSE_TIER_NO_ATTRIBUTION,
    USER_AGENT,
    build_attribution_text,
    classify_license,
    ensure_json_parent,
    missing_required_terms,
    normalize_license_name,
    score_candidate,
    score_review_candidate,
)
from public_http import validate_url  # noqa: E402
from svg_write_guard import directory_write_lock  # noqa: E402

configure_utf8_stdio()


# ---------------------------------------------------------------------------
# Provider registry
# ---------------------------------------------------------------------------

PROVIDER_MODULES: dict[str, str] = {
    "openverse": "image_sources.provider_openverse",
    "wikimedia": "image_sources.provider_wikimedia",
    "pexels": "image_sources.provider_pexels",
    "pixabay": "image_sources.provider_pixabay",
}

# Providers that work without configuration. ``image_search.py`` defaults
# to these so a fresh clone can search immediately.
ZERO_CONFIG_PROVIDERS: tuple[str, ...] = ("openverse", "wikimedia")
KEYED_PROVIDERS: tuple[str, ...] = ("pexels", "pixabay")
ALL_PROVIDERS: tuple[str, ...] = ZERO_CONFIG_PROVIDERS + KEYED_PROVIDERS

ORIENTATION_CHOICES = ("any", "landscape", "portrait", "square")

# --- Batch mode (`--batch image_queries.json`) -----------------------------
# Web providers are politeness-sensitive (Wikimedia/Openverse expect a modest
# rate), so the default concurrency is deliberately low. Sister-tool
# `image_gen.py` hits a paid API and defaults higher; here 3 keeps several
# rows in flight without hammering any single free provider. Set to 1 to
# restore strict one-at-a-time pacing.
DEFAULT_SEARCH_CONCURRENCY = 3
DEFAULT_CANDIDATE_PAGE_SIZE = 8

SEARCH_STATUS_PENDING = "Pending"
SEARCH_STATUS_SOURCED = "Sourced"
SEARCH_STATUS_FAILED = "Failed"
SEARCH_STATUS_NEEDS_SELECTION = "Needs-Selection"
SEARCH_STATUS_NEEDS_MANUAL = "Needs-Manual"
SEARCH_VALID_STATUSES = {
    SEARCH_STATUS_PENDING,
    SEARCH_STATUS_SOURCED,
    SEARCH_STATUS_FAILED,
    SEARCH_STATUS_NEEDS_SELECTION,
    SEARCH_STATUS_NEEDS_MANUAL,
}
# Selection and manual rows are terminal until the agent promotes a candidate
# or materially changes the query; only Pending/Failed rows auto-retry.
SEARCH_RETRYABLE_STATUSES = {SEARCH_STATUS_PENDING, SEARCH_STATUS_FAILED}
SEARCH_REQUIRED_ITEM_FIELDS = ("filename", "query", "status")
SEARCH_FAILURE_NO_MATCH = "no-match"
SEARCH_FAILURE_RETRYABLE = "retryable"
_CANDIDATE_SELECTION_OUTPUT_FIELDS = (
    "review_sheet",
    "candidate_count",
    "candidate_total",
    "has_more_candidates",
    "next_candidate_page",
)

_WEAK_REQUIRED_TERM_PARTS = frozenset({
    "ancient town",
    "bridge",
    "canyon",
    "cave",
    "city",
    "floating bridge",
    "forest",
    "gate",
    "grand canyon",
    "ground fissure",
    "lake",
    "monastery",
    "monument",
    "river",
    "shrine",
    "square",
    "station",
    "stone forest",
    "stone pillar",
    "stream",
    "temple",
    "valley",
    "village",
    "古城",
    "古镇",
    "地缝",
    "大峡谷",
    "寺",
    "峡谷",
    "广场",
    "桥",
    "洞",
    "溪",
    "石林",
    "石柱",
})


def _parse_required_terms(raw: object) -> tuple[str, ...]:
    """Parse entity-safety terms from CLI / batch JSON.

    Multiple groups are ANDed. Alternatives inside one group are separated by
    ``|``; comma splitting is accepted as CLI convenience. Examples:
    ``["Chongqing", "Jiefangbei|Liberation Monument"]``.
    """
    if raw is None:
        return ()
    values: list[str]
    if isinstance(raw, str):
        values = [raw]
    elif isinstance(raw, (list, tuple)):
        values = []
        for item in raw:
            if not isinstance(item, str):
                raise ValueError("required_terms items must be strings")
            values.append(item)
    else:
        raise ValueError("required_terms must be a string or list of strings")

    terms: list[str] = []
    for value in values:
        for part in value.split(","):
            part = part.strip()
            if part:
                terms.append(part)
    return tuple(terms)


def _parse_query_variants(raw: object) -> tuple[str, ...]:
    """Parse optional material query variants while preserving order."""
    if raw is None:
        return ()
    if isinstance(raw, str):
        values = [raw]
    elif isinstance(raw, (list, tuple)):
        values = list(raw)
    else:
        raise ValueError("query_variants must be a string or list of strings")

    variants: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("query_variants items must be non-empty strings")
        normalized = value.strip()
        key = normalized.casefold()
        if key not in seen:
            seen.add(key)
            variants.append(normalized)
    return tuple(variants)


def _search_request_variants(
    request: ImageSearchRequest,
) -> list[ImageSearchRequest]:
    """Expand one intent into explicit provider queries without duplicates."""
    queries = _parse_query_variants((request.query, *request.query_variants))
    return [
        replace(request, query=query, query_variants=())
        for query in queries
    ]


def _warn_weak_required_terms(required_terms: tuple[str, ...]) -> None:
    """Warn when required_terms contain generic category words.

    These terms are useful in the query but dangerous as identity gates:
    broadening a small Chinese attraction from its proper name to "canyon" /
    "stone pillar" raises coverage while admitting wrong entities.
    """
    weak: list[str] = []
    for group in required_terms:
        for part in group.split("|"):
            normalized = part.strip().lower()
            if normalized in _WEAK_REQUIRED_TERM_PARTS:
                weak.append(part.strip())
    if weak:
        print(
            "  warning: required_terms contains generic category term(s) "
            f"{weak}; keep proper-name / geography anchors too, and prefer "
            "Needs-Manual or --from-url over loosening identity gates.",
            file=sys.stderr,
        )


# ---------------------------------------------------------------------------
# .env loading
# ---------------------------------------------------------------------------


def _load_search_env_file() -> None:
    """Load image-search keys from the shared PPT Master .env locations."""
    load_prefixed_env_file(("PEXELS_", "PIXABAY_"))


# ---------------------------------------------------------------------------
# Provider dispatch
# ---------------------------------------------------------------------------


def _load_provider(name: str):
    return importlib.import_module(PROVIDER_MODULES[name])


def _is_keyed_provider_unconfigured(provider_name: str, exc: Exception) -> bool:
    """Treat 'API key missing' as a non-fatal skip so the default provider
    chain can keep going."""
    if provider_name not in KEYED_PROVIDERS:
        return False
    return "API_KEY" in str(exc)


@dataclass
class SearchDownloadResult:
    """Carry one search result without collapsing no-match and retryable failures."""

    candidate: Optional[AssetCandidate] = None
    provider_name: Optional[str] = None
    stage: Optional[str] = None
    actual_dimensions: Optional[tuple[int, int]] = None
    staged_path: Optional[Path] = None
    output_path: Optional[Path] = None
    selection_required: bool = False
    candidate_count: int = 0
    candidate_total: int = 0
    candidate_page: int = 1
    has_more_candidates: bool = False
    review_sheet: Optional[Path] = None
    failure_kind: Optional[str] = None
    error: Optional[str] = None


class DownloadQualityError(ValueError):
    """Signal a readable candidate that fails the requested image contract."""


def _clear_candidate_selection_outputs(item: dict) -> None:
    """Remove stale shortlist results while preserving query inputs."""
    for field_name in _CANDIDATE_SELECTION_OUTPUT_FIELDS:
        item.pop(field_name, None)


def _mark_sourced(row: dict, source: dict) -> None:
    """Clear review outputs without turning a direct URL into a provider pin."""
    row["status"] = SEARCH_STATUS_SOURCED
    row["license_tier"] = source["license_tier"]
    if source["provider"] in PROVIDER_MODULES:
        row["provider"] = source["provider"]
    row.pop("last_error", None)
    _clear_candidate_selection_outputs(row)


def _load_query_row(path: Path, filename: str) -> tuple[dict, dict]:
    """Match exactly once. The manifest loader rejects case-insensitive collisions."""
    manifest = load_search_manifest(str(path))
    for row in manifest["items"]:
        if row["filename"] == filename:
            return manifest, row
    raise ValueError(f"no exact query row for {filename!r} in {path}. Check --filename and --batch.")


def _query_for_download(path: Optional[Path], target: Path, sources: Path) -> dict:
    """Resolve the row and its restrictions before fetching a selected original."""
    if path is None:
        return {}
    if path.resolve() in {sources.resolve(), target.resolve()}:
        raise ValueError("Use separate files for the query manifest, provenance and target image.")
    _, row = _load_query_row(path, target.name)
    return row


def _reconcile_query(path: Path, source: dict) -> None:
    """Re-read after the download so other rows keep their latest status."""
    manifest, row = _load_query_row(path, source["filename"])
    _mark_sourced(row, source)
    save_search_manifest(str(path), manifest)
    print(f"  query status updated: {path}", file=sys.stderr)


def _is_pillow_decompression_error(exc: BaseException) -> bool:
    """Recognize Pillow's safety exception without making Pillow a hard import."""
    cls = type(exc)
    return (
        cls.__name__ == "DecompressionBombError"
        and cls.__module__.startswith("PIL.")
    )


def _is_recoverable_image_error(exc: BaseException) -> bool:
    """Return whether a provider/download/image failure can be reported cleanly."""
    return isinstance(
        exc,
        (
            requests.RequestException,
            OSError,
            RuntimeError,
            SyntaxError,
            ValueError,
        ),
    ) or _is_pillow_decompression_error(exc)


def _try_provider(
    name: str,
    request: ImageSearchRequest,
    license_tier_filter: str,
    *,
    provider_is_explicit: bool = False,
) -> tuple[Optional[list[AssetCandidate]], Optional[str]]:
    """Run one provider while preserving whether it errored or returned no rows.

    An explicitly selected provider is required; a missing key is retryable
    instead of an optional-provider skip.
    """
    try:
        module = _load_provider(name)
        return module.search(request, license_tier_filter=license_tier_filter), None
    except RuntimeError as exc:
        if (
            not provider_is_explicit
            and _is_keyed_provider_unconfigured(name, exc)
        ):
            print(
                f"  [{name}] skipped: {exc}",
                file=sys.stderr,
            )
            return None, None
        else:
            print(f"  [{name}] error: {exc}", file=sys.stderr)
        return None, f"{name}: {exc}"
    except (requests.RequestException, OSError, ValueError) as exc:
        detail = str(exc)
        if name == "pixabay":
            # HTTP and transport errors can include Pixabay's query-string credential.
            detail = re.sub(r"""([?&]key=)[^&#\s'")]+""", r"\1REDACTED", detail)
        print(f"  [{name}] error: {detail}", file=sys.stderr)
        return None, f"{name}: {detail}"
    except ImportError as exc:
        print(f"  [{name}] error: {exc}", file=sys.stderr)
        return None, f"{name}: provider import failed: {exc}"


# ---------------------------------------------------------------------------
# Post-download quality validation
# ---------------------------------------------------------------------------

_MIN_DOWNLOAD_PIXELS = 800 * 600  # absolute floor for automated originals
_DEFAULT_MINIMUM = (1200, 800)
_ORIENTATION_MINIMUMS = {"portrait": (800, 1200), "square": (900, 900)}
_ARCHIVAL_MIN_WIDTH, _ARCHIVAL_MIN_HEIGHT = 320, 240


def _minimum_dimensions(
    width: Optional[int], height: Optional[int], *, archival: bool = False,
    orientation: str = "", row: Optional[dict] = None,
) -> tuple[int, int]:
    """Honor both explicit minima per axis before filling in unspecified defaults."""
    if row:
        if "min_width" in row:
            width = max(row["min_width"], width or 0)
        if "min_height" in row:
            height = max(row["min_height"], height or 0)
    if archival:
        default_width, default_height = _ARCHIVAL_MIN_WIDTH, _ARCHIVAL_MIN_HEIGHT
    else:
        default_width, default_height = _ORIENTATION_MINIMUMS.get(orientation, _DEFAULT_MINIMUM)
    if width is None:
        width = default_width
    if height is None:
        height = default_height
    return width, height


def _validate_downloaded_quality(
    path: Path,
    *,
    min_width: int = 0,
    min_height: int = 0,
    enforce_thumbnail_floor: bool = True,
) -> bool:
    """Reject unreadable images and actual EXIF-oriented dimensions below contract.

    Upstream metadata can be inaccurate (e.g. Openverse aggregates rawpixel
    which only exposes a preview). This function checks what was actually
    written to disk. Automated paths also reject thumbnails/previews; explicit
    manual paths may disable that absolute floor while retaining their own
    requested dimensions.
    """
    try:
        from PIL import Image, ImageOps  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Pillow is required to validate downloaded image dimensions. "
            "Install it with: pip install Pillow"
        ) from exc
    try:
        with Image.open(path) as im:
            oriented = ImageOps.exif_transpose(im)
            oriented.load()
            w, h = oriented.size
            if oriented is not im:
                oriented.close()
            if w < min_width or h < min_height:
                print(
                    f"    rejected: downloaded image dimensions {w}x{h} are below "
                    f"the requested minimum {min_width}x{min_height}",
                    file=sys.stderr,
                )
                return False
            if enforce_thumbnail_floor and w * h < _MIN_DOWNLOAD_PIXELS:
                print(
                    f"    rejected: downloaded image too small "
                    f"({w}x{h} = {w*h:,} px < {_MIN_DOWNLOAD_PIXELS:,} px minimum)",
                    file=sys.stderr,
                )
                return False
            return True
    except Exception as exc:
        if not _is_recoverable_image_error(exc):
            raise
        print(
            f"    rejected: downloaded file is not a readable image ({exc})",
            file=sys.stderr,
        )
        return False


def _normalize_multi_frame_jpeg(path: Path) -> bool:
    """Rewrite a camera MPO (multi-picture JPEG) as its primary frame in place.

    Photo hosts serve stereo/multi-frame camera originals under a ``.jpg``
    extension. ``image_treat.py``, the quality checker, and the PPTX exporter
    all expect a single-frame JPEG, so the primary frame is re-encoded at high
    quality with its EXIF and ICC data and the sibling frames are dropped.
    Returns ``True`` when the file was rewritten.
    """
    if path.suffix.lower() not in {".jpg", ".jpeg"}:
        return False
    try:
        from PIL import Image, ImageOps  # type: ignore
    except ImportError:
        return False
    try:
        with Image.open(path) as source:
            multi_frame = (
                (source.format or "").upper() == "MPO"
                or int(getattr(source, "n_frames", 1)) != 1
            )
            if not multi_frame:
                return False
            source.seek(0)
            frame = ImageOps.exif_transpose(source).convert("RGB")
            save_kwargs: dict[str, object] = {"quality": 95}
            for key in ("exif", "icc_profile"):
                value = frame.info.get(key)
                if value:
                    save_kwargs[key] = value
    except (OSError, ValueError, SyntaxError):
        return False
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{path.stem}.frame0.",
        suffix=path.suffix,
        dir=str(path.parent),
    )
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        frame.save(temp_path, "JPEG", **save_kwargs)
        os.replace(temp_path, path)
    except (OSError, ValueError):
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    finally:
        frame.close()
    return True


def _fit_pixel_budget(path: Path) -> Optional[tuple[tuple[int, int], tuple[int, int]]]:
    """Halve in place an original above Pillow's decompression-warning size.

    Wikimedia and similar hosts serve 100+ megapixel originals. Every later
    Pillow reader (checker, finalizer, exporter) would warn and decode hundreds
    of megabytes for a picture no slide shows at that size. The saved copy is
    reduced by the smallest power of two that fits — decoded at that scale for
    JPEG — keeping its format, EXIF, and ICC data. Returns the old and new sizes
    when the file was rewritten.
    """
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return None
    limit = Image.MAX_IMAGE_PIXELS
    if not limit:
        return None
    try:
        with Image.open(path) as source:
            width, height = source.size
            if width * height <= limit:
                return None
            factor = 2
            while (width // factor) * (height // factor) > limit:
                factor *= 2
            fmt = source.format or "JPEG"
            save_kwargs: dict[str, object] = {"quality": 90} if fmt in ("JPEG", "WEBP") else {}
            for key in ("exif", "icc_profile"):
                value = source.info.get(key)
                if value:
                    save_kwargs[key] = value
            source.draft(source.mode, (width // factor, height // factor))
            reduced = source.reduce(max(1, source.size[0] // (width // factor)))
    except (OSError, ValueError, SyntaxError):
        return None
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.stem}.fit.", suffix=path.suffix, dir=str(path.parent))
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        reduced.save(temp_path, fmt, **save_kwargs)
        os.replace(temp_path, path)
    except (OSError, ValueError):
        temp_path.unlink(missing_ok=True)
        return None
    finally:
        reduced.close()
    return (width, height), reduced.size


def _stage_and_validate_image(
    output_path: Path,
    materialize: Callable[[Path], object],
    *,
    min_width: int,
    min_height: int,
    enforce_thumbnail_floor: bool = True,
    metadata_dimensions: Optional[tuple[int, int]] = None,
) -> tuple[Path, tuple[int, int]]:
    """Materialize and validate beside the target without changing the canonical."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{output_path.stem}.",
        suffix=output_path.suffix,
        dir=str(output_path.parent),
    )
    os.close(fd)
    temp_path = Path(temp_name)
    keep_temp = False
    try:
        materialize(temp_path)
        with warnings.catch_warnings():
            # The oversized original is exactly what the next call removes.
            warnings.filterwarnings("ignore", message=r"Image size \(\d+ pixels\) exceeds limit")
            fitted = _fit_pixel_budget(temp_path)
        if fitted is not None:
            (old_w, old_h), (new_w, new_h) = fitted
            print(
                f"    downscaled a {old_w}x{old_h} original to {new_w}x{new_h}: "
                "above Pillow's decompression-warning size",
                file=sys.stderr,
            )
        if _normalize_multi_frame_jpeg(temp_path):
            print(
                "    normalized a multi-frame camera JPEG (MPO) to its primary frame",
                file=sys.stderr,
            )
        if not _validate_downloaded_quality(
            temp_path,
            min_width=min_width,
            min_height=min_height,
            enforce_thumbnail_floor=enforce_thumbnail_floor,
        ):
            actual_dimensions = _measure_actual_image(temp_path)
            if actual_dimensions is None:
                measured = "measured dimensions unavailable (file unreadable)"
            else:
                measured = (
                    f"measured {actual_dimensions[0]}x{actual_dimensions[1]}"
                )
            details = [
                measured,
                f"required minimum {min_width}x{min_height}",
            ]
            if (
                metadata_dimensions is not None
                and metadata_dimensions != actual_dimensions
            ):
                details.append(
                    "metadata claimed "
                    f"{metadata_dimensions[0]}x{metadata_dimensions[1]}"
                )
            raise DownloadQualityError(
                "downloaded image did not satisfy the requested "
                f"dimensions/readability: {'; '.join(details)}"
            )
        actual_dimensions = _measure_actual_image(temp_path)
        if actual_dimensions is None:
            raise DownloadQualityError(
                "downloaded image dimensions could not be measured"
            )
        keep_temp = True
        return temp_path, actual_dimensions
    finally:
        if not keep_temp:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _stage_validated_image(
    url: str,
    output_path: Path,
    *,
    min_width: int,
    min_height: int,
    enforce_thumbnail_floor: bool = True,
    metadata_dimensions: Optional[tuple[int, int]] = None,
    public_only: bool = True,
    referer: Optional[str] = None,
) -> tuple[Path, tuple[int, int]]:
    """Download and validate beside the target without changing the canonical."""
    headers = {"User-Agent": USER_AGENT}
    if referer is not None:
        headers["Referer"] = referer
    return _stage_and_validate_image(
        output_path,
        lambda temp_path: download_image(
            url,
            str(temp_path),
            headers=headers,
            public_only=public_only,
        ),
        min_width=min_width,
        min_height=min_height,
        enforce_thumbnail_floor=enforce_thumbnail_floor,
        metadata_dimensions=metadata_dimensions,
    )


def _stage_validated_candidate_copy(
    source_path: Path,
    output_path: Path,
    *,
    min_width: int,
    min_height: int,
    enforce_thumbnail_floor: bool = True,
    metadata_dimensions: Optional[tuple[int, int]] = None,
) -> tuple[Path, tuple[int, int]]:
    """Stage a saved pool candidate, preserving target-extension correctness."""
    return _stage_and_validate_image(
        output_path,
        lambda temp_path: save_image_bytes(
            source_path.read_bytes(),
            str(temp_path),
        ),
        min_width=min_width,
        min_height=min_height,
        enforce_thumbnail_floor=enforce_thumbnail_floor,
        metadata_dimensions=metadata_dimensions,
    )


def _commit_staged_image(
    staged_path: Path,
    target_path: Path,
    manifest_writer: Callable[[], Path],
) -> Path:
    """Install a staged image and roll it back if provenance cannot be written."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Optional[Path] = None
    installed = False

    try:
        if target_path.exists():
            if not target_path.is_file():
                raise RuntimeError(
                    f"image target exists but is not a regular file: {target_path}"
                )
            fd, backup_name = tempfile.mkstemp(
                prefix=f".{target_path.stem}.backup.",
                suffix=target_path.suffix,
                dir=str(target_path.parent),
            )
            os.close(fd)
            reserved_backup_path = Path(backup_name)
            reserved_backup_path.unlink()
            os.replace(target_path, reserved_backup_path)
            backup_path = reserved_backup_path

        os.replace(staged_path, target_path)
        installed = True
        written = manifest_writer()
    except Exception as exc:
        rollback_errors: list[str] = []
        if installed:
            try:
                target_path.unlink(missing_ok=True)
            except OSError as rollback_exc:
                rollback_errors.append(f"cannot remove new target: {rollback_exc}")
        if backup_path is not None and backup_path.exists():
            try:
                os.replace(backup_path, target_path)
            except OSError as rollback_exc:
                rollback_errors.append(f"cannot restore prior target: {rollback_exc}")
        if rollback_errors:
            raise RuntimeError(
                f"{exc}; image rollback also failed: {'; '.join(rollback_errors)}"
            ) from exc
        raise
    else:
        if backup_path is not None:
            try:
                backup_path.unlink(missing_ok=True)
            except OSError as exc:
                print(
                    f"  warning: could not remove image backup {backup_path}: {exc}",
                    file=sys.stderr,
                )
        return written
    finally:
        try:
            staged_path.unlink(missing_ok=True)
        except OSError:
            pass


def _write_review_copy(
    src: Path, dest_dir: Path, name: str, max_side: int = 1024
) -> Optional[Path]:
    """Write a downscaled JPEG review copy of ``src`` into ``dest_dir``.

    The placed / promoted asset is always the full-resolution original; this
    bounded copy exists only so the agent can Read a sanely-sized image to
    confirm suitability regardless of how large the source is. Best-effort —
    returns None (non-fatal) if Pillow or the source is unavailable.
    """
    try:
        from PIL import Image, ImageOps  # type: ignore
    except ImportError:
        return None
    review_path: Optional[Path] = None
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        review_path = dest_dir / f"{Path(name).stem}.jpg"
        with Image.open(src) as im:
            oriented = ImageOps.exif_transpose(im)
            review = oriented.convert("RGB")
            review.thumbnail((max_side, max_side))
            review.save(review_path, "JPEG", quality=85)
            review.close()
            if oriented is not im:
                oriented.close()
        return review_path
    except Exception as exc:
        if not _is_recoverable_image_error(exc):
            raise
        if review_path is not None:
            try:
                review_path.unlink(missing_ok=True)
            except OSError:
                pass
        return None


def _write_candidate_review_sheet(
    cand_dir: Path,
    pool: list[dict],
) -> Optional[Path]:
    """Build a contact sheet from only the current candidate pool reviews."""
    review_paths: list[Path] = []
    for entry in pool:
        review = entry.get("review")
        if not isinstance(review, str):
            continue
        review_path = cand_dir / review
        if review_path.is_file():
            review_paths.append(review_path)
    if not review_paths:
        return None

    try:
        from rotate_images import ImageRotator
    except ImportError:
        return None

    output_path = cand_dir / "review_sheet.jpg"
    with tempfile.TemporaryDirectory(
        prefix=".candidate-review-",
        dir=str(cand_dir),
    ) as temporary_dir:
        staging_dir = Path(temporary_dir)
        for review_path in review_paths:
            shutil.copy2(review_path, staging_dir / review_path.name)
        staged_sheet = staging_dir / output_path.name
        ImageRotator().generate_contact_sheet(staging_dir, staged_sheet)
        os.replace(staged_sheet, output_path)
    return output_path


def _candidate_dedupe_key(
    provider_name: str,
    candidate: AssetCandidate,
) -> str:
    """Return a stable-enough key for one search window's cross-provider pool."""
    original_url = candidate.download_url.split("?", 1)[0].rstrip("/").casefold()
    if original_url:
        return original_url
    return f"{provider_name}:{candidate.asset_id or candidate.source_page_url}"


def _dedupe_ranked_candidates(
    ranked: list[tuple[float, str, AssetCandidate]],
) -> list[tuple[float, str, AssetCandidate]]:
    """Keep the highest-scoring occurrence of each cross-query asset."""
    deduped: list[tuple[float, str, AssetCandidate]] = []
    seen: set[str] = set()
    for item in sorted(ranked, key=lambda entry: entry[0], reverse=True):
        _score, provider_name, candidate = item
        key = _candidate_dedupe_key(provider_name, candidate)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _retained_pool_candidates(
    meta_path: Path,
    review_dir: Path,
    request: ImageSearchRequest,
    *,
    current_ranks: set[int],
) -> tuple[list[dict], list[int]]:
    """Keep earlier pages of the same pool so any saved thumbnail stays promotable.

    A pool belongs together while the target filename and query are unchanged;
    a new query replaces it. Entries whose review file disappeared are dropped.
    """
    if not meta_path.is_file():
        return [], []
    try:
        existing = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return [], []
    if not isinstance(existing, dict):
        return [], []
    prior_request = existing.get("request")
    if (
        existing.get("target_filename") != request.filename
        or not isinstance(prior_request, dict)
        or str(prior_request.get("query") or "") != request.query
    ):
        return [], []
    retained: list[dict] = []
    for entry in existing.get("candidates") or []:
        if not isinstance(entry, dict):
            continue
        rank = entry.get("rank")
        review = entry.get("review")
        if (
            not isinstance(rank, int)
            or isinstance(rank, bool)
            or rank in current_ranks
            or not isinstance(review, str)
            or not (review_dir / Path(review).name).is_file()
        ):
            continue
        retained.append(entry)
    saved_pages = [
        page
        for page in existing.get("saved_pages") or [existing.get("candidate_page")]
        if isinstance(page, int) and not isinstance(page, bool) and page > 0
    ]
    return retained, saved_pages


def _save_candidate_thumbnails(
    ranked: list[tuple[float, str, AssetCandidate]],
    output_dir: Path,
    stem: str,
    request: ImageSearchRequest,
    license_stage: str,
    max_candidates: int = DEFAULT_CANDIDATE_PAGE_SIZE,
    candidate_page: int = 1,
) -> tuple[list[dict], Optional[Path], list[str], int, bool]:
    """Save one ranked page of previews without downloading originals."""
    cand_dir = output_dir / "candidates" / stem
    cand_dir.mkdir(parents=True, exist_ok=True)
    review_dir = cand_dir / "review"
    review_dir.mkdir(parents=True, exist_ok=True)

    eligible: list[tuple[float, str, AssetCandidate]] = []
    seen_candidates: set[str] = set()
    for ranked_item in ranked:
        _score, provider_name, candidate = ranked_item
        dedupe_key = _candidate_dedupe_key(provider_name, candidate)
        if dedupe_key in seen_candidates:
            continue
        if (
            request.min_width
            and candidate.width
            and candidate.width < request.min_width
        ):
            continue
        if (
            request.min_height
            and candidate.height
            and candidate.height < request.min_height
        ):
            continue
        if not candidate.preview_url.strip():
            continue
        seen_candidates.add(dedupe_key)
        eligible.append(ranked_item)

    candidate_total = len(eligible)
    if max_candidates == 0:
        page_start = 0
        page_items = eligible
        has_more_candidates = False
    else:
        page_start = (candidate_page - 1) * max_candidates
        page_end = page_start + max_candidates
        page_items = eligible[page_start:page_end]
        has_more_candidates = page_end < candidate_total

    pool: list[dict] = []
    preview_errors: list[str] = []
    for global_rank, (score, provider_name, candidate) in enumerate(
        page_items,
        start=page_start + 1,
    ):
        preview_url = candidate.preview_url.strip()
        cand_filename = f"candidate_{global_rank:02d}.jpg"
        review_path = review_dir / cand_filename
        staged_path: Optional[Path] = None
        try:
            staged_path, preview_dimensions = _stage_validated_image(
                preview_url,
                review_path,
                min_width=1,
                min_height=1,
                enforce_thumbnail_floor=False,
            )
            os.replace(staged_path, review_path)
            staged_path = None
            missing_terms = missing_required_terms(
                candidate,
                request.required_terms,
            )
            pool.append({
                "rank": global_rank,
                "score": round(score, 2),
                "filename": cand_filename,
                "review": f"review/{review_path.name}",
                "provider": provider_name,
                "title": candidate.title,
                "author": candidate.author,
                "source_page_url": candidate.source_page_url,
                "download_url": candidate.download_url,
                "preview_url": preview_url,
                "matched_query": candidate.discovery_query or request.query,
                "identity_evidence": (
                    "metadata-verified"
                    if not missing_terms
                    else "visual-verification-required"
                ),
                "missing_required_terms": missing_terms,
                "license_name": candidate.license_name,
                "license_url": candidate.license_url,
                "license_tier": candidate.license_tier,
                "attribution_required": (
                    candidate.license_tier == "attribution-required"
                ),
                "attribution_text": build_attribution_text(
                    request.filename,
                    candidate,
                ),
                "width": candidate.width,
                "height": candidate.height,
                "preview_width": preview_dimensions[0],
                "preview_height": preview_dimensions[1],
            })
        except Exception as exc:
            if not _is_recoverable_image_error(exc):
                raise
            preview_errors.append(
                f"{provider_name}/{candidate.title}: preview failed: {exc}"
            )
        finally:
            if staged_path is not None:
                try:
                    staged_path.unlink(missing_ok=True)
                except OSError:
                    pass

    meta_path = cand_dir / "candidates.json"
    retained, saved_pages = _retained_pool_candidates(
        meta_path,
        review_dir,
        request,
        current_ranks={entry["rank"] for entry in pool},
    )
    saved_pages = sorted(set(saved_pages) | {candidate_page})
    meta = {
        "schema_version": 3,
        "candidate_storage": "thumbnail-only",
        "target_filename": request.filename,
        "selected": None,
        "searched_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "license_stage": license_stage,
        "candidate_page": candidate_page,
        "saved_pages": saved_pages,
        "page_size": max_candidates,
        "candidate_total": candidate_total,
        "has_more_candidates": has_more_candidates,
        "request": {
            "query": request.query,
            "query_variants": list(request.query_variants),
            "purpose": request.purpose,
            "slide": request.slide,
            "orientation": request.orientation or "any",
            "required_terms": list(request.required_terms),
            "min_width": request.min_width,
            "min_height": request.min_height,
        },
        "candidates": sorted(retained + pool, key=lambda entry: entry["rank"]),
    }
    _write_json_atomic(meta_path, meta)

    review_sheet: Optional[Path] = None
    if pool:
        print(
            f"  candidate thumbnails: {cand_dir}/ ({len(pool)} saved)",
            file=sys.stderr,
        )
        try:
            review_sheet = _write_candidate_review_sheet(cand_dir, pool)
        except Exception as exc:
            if not _is_recoverable_image_error(exc):
                raise
            print(
                f"  warning: candidate review sheet could not be generated: {exc}",
                file=sys.stderr,
            )
        else:
            if review_sheet is not None:
                print(
                    f"[REPORT] Web image candidate review sheet: {review_sheet}",
                    file=sys.stderr,
                )
    return (
        pool,
        review_sheet,
        preview_errors,
        candidate_total,
        has_more_candidates,
    )


def search_and_download(
    providers: list[str],
    request: ImageSearchRequest,
    *,
    output_path: Path,
    strict_no_attribution: bool,
    save_candidates: bool = False,
    max_candidates: int = DEFAULT_CANDIDATE_PAGE_SIZE,
    candidate_page: int = 1,
    provider_is_explicit: bool = False,
) -> SearchDownloadResult:
    """Search candidates, then either shortlist previews or download one image.

    By default the best metadata match is downloaded. When ``save_candidates``
    is true, only metadata-qualified preview thumbnails are saved; the original
    is deferred until the reviewer selects it with ``--promote``.

    Returns a structured result so batch mode can keep transient/provider
    failures retryable while treating a complete no-match as terminal.
    ``provider_is_explicit`` distinguishes a required provider from an optional
    member of the default fallback chain.
    """
    if max_candidates < 0:
        raise ValueError("max_candidates must be zero or a positive integer")
    if candidate_page < 1:
        raise ValueError("candidate_page must be a positive integer")
    if max_candidates == 0 and candidate_page != 1:
        raise ValueError("candidate_page must be 1 when max_candidates is 0")

    license_filters: list[str] = (
        ["no-attribution-only"] if strict_no_attribution else ["all"]
    )

    provider_errors: list[str] = []
    download_errors: list[str] = []
    quality_rejections = 0
    request_variants = _search_request_variants(request)
    scorer = score_review_candidate if save_candidates else score_candidate

    for stage in license_filters:
        ranked: list[tuple[float, str, AssetCandidate]] = []
        for provider_name in providers:
            provider_ranked: list[tuple[float, str, AssetCandidate]] = []
            for query_request in request_variants:
                print(
                    f"  -> trying {provider_name} ({stage}): "
                    f"{query_request.query!r}",
                    file=sys.stderr,
                )
                candidates, provider_error = _try_provider(
                    provider_name,
                    query_request,
                    stage,
                    provider_is_explicit=provider_is_explicit,
                )
                if provider_error:
                    provider_errors.append(provider_error)
                    break
                if candidates is None:
                    break
                for candidate in candidates:
                    if strict_no_attribution and candidate.license_tier != LICENSE_TIER_NO_ATTRIBUTION:
                        continue
                    candidate.discovery_query = query_request.query
                    score = scorer(candidate, query_request)
                    if score != float("-inf"):
                        provider_ranked.append(
                            (score, provider_name, candidate)
                        )
            else:
                # Only clean exhaustion establishes a no-match. Keep candidates
                # already found if the provider failed on a later variant.
                if not provider_ranked:
                    reason = "query"
                    if request.required_terms:
                        reason += f" / required_terms={list(request.required_terms)}"
                    print(
                        f"    no candidate matched {reason}; trying next provider/stage",
                        file=sys.stderr,
                    )
            ranked.extend(provider_ranked)

        sorted_ranked = _dedupe_ranked_candidates(ranked)

        # --- Thumbnail-only visual selection (no original download) ---
        if save_candidates and sorted_ranked:
            stem = Path(output_path).stem
            try:
                (
                    pool,
                    review_sheet,
                    preview_errors,
                    candidate_total,
                    has_more_candidates,
                ) = _save_candidate_thumbnails(
                    sorted_ranked,
                    output_path.parent,
                    stem,
                    request,
                    stage,
                    max_candidates=max_candidates,
                    candidate_page=candidate_page,
                )
            except Exception as exc:
                if not _is_recoverable_image_error(exc):
                    raise
                print(
                    f"  warning: candidate pool could not be saved: {exc}",
                    file=sys.stderr,
                )
            else:
                download_errors.extend(preview_errors)
                if pool:
                    return SearchDownloadResult(
                        stage=stage,
                        output_path=output_path,
                        selection_required=True,
                        candidate_count=len(pool),
                        candidate_total=candidate_total,
                        candidate_page=candidate_page,
                        has_more_candidates=has_more_candidates,
                        review_sheet=review_sheet,
                    )
                if candidate_total and not preview_errors:
                    return SearchDownloadResult(
                        stage=stage,
                        output_path=output_path,
                        candidate_total=candidate_total,
                        candidate_page=candidate_page,
                        failure_kind=SEARCH_FAILURE_NO_MATCH,
                        error=(
                            f"candidate page {candidate_page} is past the "
                            f"{candidate_total} available candidate(s)"
                        ),
                    )
            continue

        # --- Pick the best downloadable candidate ---
        for _score, provider_name, candidate in sorted_ranked:
            try:
                staged_path, actual_dimensions = _stage_validated_image(
                    candidate.download_url,
                    output_path,
                    min_width=request.min_width,
                    min_height=request.min_height,
                )
                return SearchDownloadResult(
                    candidate=candidate,
                    provider_name=provider_name,
                    stage=stage,
                    actual_dimensions=actual_dimensions,
                    staged_path=staged_path,
                    output_path=output_path,
                )
            except DownloadQualityError:
                quality_rejections += 1
                continue
            except Exception as exc:
                if not _is_recoverable_image_error(exc):
                    raise
                print(
                    f"    download failed for {candidate.title!r}: {exc}",
                    file=sys.stderr,
                )
                download_errors.append(f"{provider_name}/{candidate.title}: {exc}")
                continue

    retryable_errors = provider_errors + download_errors
    if retryable_errors:
        return SearchDownloadResult(
            failure_kind=SEARCH_FAILURE_RETRYABLE,
            error="; ".join(retryable_errors)[:500],
        )

    detail = "no acceptable candidate across all providers/stages"
    if quality_rejections:
        detail += f" ({quality_rejections} candidate(s) failed actual-size/readability gates)"
    return SearchDownloadResult(
        failure_kind=SEARCH_FAILURE_NO_MATCH,
        error=detail,
    )


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def default_manifest_path(output_dir: str) -> Path:
    return Path(output_dir) / "image_sources.json"


def _validate_bare_filename(value: str, *, field_name: str = "filename") -> str:
    """Require a bare filename with no absolute or parent path components."""
    if (
        not value.strip()
        or value in {".", ".."}
        or "/" in value
        or "\\" in value
        or ":" in value
        or Path(value).is_absolute()
    ):
        raise ValueError(
            f"{field_name} must be a bare filename without path components: {value!r}"
        )
    return value


def _measure_actual_image(path: Path) -> Optional[tuple[int, int]]:
    """Return ``(width, height)`` of the file actually saved at ``path``.

    Upstream metadata (``candidate.width``/``height``) describes the
    original image on the provider's server, which may differ from what
    we are allowed to download — for example, second-tier sources
    aggregated by Openverse (rawpixel etc.) often only expose a
    1024px-wide preview. The Executor needs to know what is actually on
    disk for layout purposes; this function provides that ground truth.

    Returns ``None`` if Pillow is unavailable or the file is unreadable.
    """
    try:
        from PIL import Image, ImageOps  # type: ignore
    except ImportError:
        return None
    try:
        with Image.open(path) as im:
            oriented = ImageOps.exif_transpose(im)
            try:
                return int(oriented.width), int(oriented.height)
            finally:
                if oriented is not im:
                    oriented.close()
    except Exception as exc:
        if not _is_recoverable_image_error(exc):
            raise
        return None


def _candidate_to_manifest_item(
    candidate: AssetCandidate,
    args: argparse.Namespace,
    *,
    provider_name: str,
    stage: str,
    actual_dimensions: Optional[tuple[int, int]] = None,
    selection_method: str = "metadata-ranked",
) -> dict:
    """Build the manifest entry.

    ``width`` / ``height`` reflect the file actually saved to disk
    (measured by Pillow after download). The upstream-claimed dimensions
    are only kept under ``metadata_dimensions`` when they disagree with
    reality, which is the only case where this distinction matters.
    """
    if actual_dimensions is not None:
        width, height = actual_dimensions
    else:
        width, height = candidate.width, candidate.height

    item = {
        "filename": args.filename,
        "slide": args.slide,
        "purpose": args.purpose,
        "search_query": args.query,
        "matched_query": candidate.discovery_query or args.query,
        "orientation": args.orientation,
        "provider": provider_name,
        "stage": stage,
        "title": candidate.title,
        "author": candidate.author,
        "source_page_url": candidate.source_page_url,
        "download_url": candidate.download_url,
        "license_name": candidate.license_name,
        "license_url": candidate.license_url,
        "license_tier": candidate.license_tier,
        "attribution_required": candidate.license_tier == "attribution-required",
        "width": width,
        "height": height,
        "attribution_text": build_attribution_text(args.filename, candidate),
        "selection_method": selection_method,
        "status": "sourced",
    }
    required_terms = _parse_required_terms(
        getattr(args, "required_terms", None) or getattr(args, "require_terms", None)
    )
    if required_terms:
        item["required_terms"] = list(required_terms)
    query_variants = _parse_query_variants(
        getattr(args, "query_variants", None)
        or getattr(args, "query_variant", None)
    )
    if query_variants:
        item["query_variants"] = list(query_variants)

    # Only carry upstream-claimed dimensions when they differ — this flags
    # cases where the provider returned a preview rather than the original.
    if (
        actual_dimensions is not None
        and candidate.width
        and candidate.height
        and (candidate.width, candidate.height) != actual_dimensions
    ):
        item["metadata_dimensions"] = {
            "width": candidate.width,
            "height": candidate.height,
            "note": "upstream-reported size; actual downloaded file is smaller (likely a preview)",
        }

    return item


def _read_existing_manifest(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"existing image sources manifest is unreadable: {path} ({exc}); "
            "repair or restore it before continuing"
        ) from exc
    if not isinstance(payload, dict):
        raise RuntimeError(
            f"existing image sources manifest must be a JSON object: {path}"
        )
    items = payload.get("items")
    if not isinstance(items, list):
        raise RuntimeError(
            f"existing image sources manifest must contain an 'items' array: {path}"
        )
    if any(not isinstance(item, dict) for item in items):
        raise RuntimeError(
            f"existing image sources manifest contains a non-object item: {path}"
        )
    seen_filenames: dict[str, str] = {}
    for index, item in enumerate(items):
        filename = item.get("filename")
        if not isinstance(filename, str):
            raise RuntimeError(
                f"existing image sources manifest items[{index}].filename "
                f"must be a non-empty bare filename: {path}"
            )
        try:
            _validate_bare_filename(filename)
        except ValueError as exc:
            raise RuntimeError(
                f"existing image sources manifest items[{index}]: {exc}: {path}"
            ) from exc
        normalized_filename = filename.casefold()
        if normalized_filename in seen_filenames:
            raise RuntimeError(
                f"existing image sources manifest filename {filename!r} conflicts "
                f"with {seen_filenames[normalized_filename]!r} "
                f"(case-insensitive): {path}"
            )
        seen_filenames[normalized_filename] = filename
    return payload


def _write_json_atomic(path: str | Path, payload: dict) -> Path:
    """Write JSON through a same-directory temporary file and atomic rename."""
    target = ensure_json_parent(path)
    fd, tmp_path = tempfile.mkstemp(
        prefix=target.stem + ".", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_path, target)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return target


def write_sources_manifest(path: Path, item: dict, *, replace_existing: bool = True) -> Path:
    """Serialize the read-modify-write so concurrent derivatives keep each other's records."""
    manifest_path = ensure_json_parent(path)
    with directory_write_lock(manifest_path.parent, lock_name=".image-sources.lock"):
        return _update_sources_manifest(manifest_path, item, replace_existing=replace_existing)


def _update_sources_manifest(manifest_path: Path, item: dict, *, replace_existing: bool) -> Path:
    if manifest_path.is_symlink():
        raise ValueError(f"image source manifest must not be a symlink: {manifest_path}")
    payload = _read_existing_manifest(manifest_path)
    filename = item.get("filename")
    if not isinstance(filename, str):
        raise RuntimeError("new image source item requires a string filename")
    try:
        _validate_bare_filename(filename)
    except ValueError as exc:
        raise RuntimeError(f"new image source item: {exc}") from exc

    items: list[dict] = list(payload.get("items") or [])
    normalized_filename = filename.casefold()
    for existing in items:
        name = existing["filename"]
        if name.casefold() != normalized_filename:
            continue
        if not replace_existing:
            raise RuntimeError(f"output already has an image_sources.json record: {name!r}")
        if name != filename:
            raise RuntimeError(
                f"new image source filename {filename!r} conflicts with existing "
                f"{name!r} (case-insensitive)"
            )
        items.remove(existing)
        break
    items.append(item)

    payload["items"] = items
    payload["generated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    if "derived_from" not in item or "license_tier" in item or "provider" in item:
        payload.setdefault(
            "license_verification",
            "provider metadata used; manual review recommended for external delivery",
        )

    return _write_json_atomic(manifest_path, payload)


# ---------------------------------------------------------------------------
# Promote: replace primary image with a candidate
# ---------------------------------------------------------------------------


def _load_saved_candidate_request(
    output_dir: Path,
    target_filename: str,
) -> Optional[dict]:
    """Return the ``request`` block of an existing candidate pool, if any."""
    stem = Path(target_filename).stem
    meta_path = output_dir / "candidates" / stem / "candidates.json"
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(meta, dict):
        return None
    if meta.get("target_filename") != target_filename:
        return None
    request = meta.get("request")
    return request if isinstance(request, dict) else None


def promote_candidate(
    output_dir: Path,
    target_filename: str,
    candidate_filename: str,
    manifest_path: Optional[Path] = None,
    queries_manifest_path: Optional[Path] = None,
    *,
    purpose: str = "",
    slide: str = "",
    strict_no_attribution: bool = False,
) -> int:
    """Run a single promotion and report any failure to stderr."""
    try:
        _promote_candidate(
            output_dir, target_filename, candidate_filename,
            manifest_path=manifest_path, queries_manifest_path=queries_manifest_path,
            purpose=purpose, slide=slide, strict_no_attribution=strict_no_attribution,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def _promote_candidate(
    output_dir: Path,
    target_filename: str,
    candidate_filename: str,
    *,
    manifest_path: Optional[Path],
    queries_manifest_path: Optional[Path],
    purpose: str,
    slide: str,
    strict_no_attribution: bool,
) -> None:
    """Download one selected candidate original and commit its provenance.

    Steps:
        1. Resolve the selected thumbnail's original URL from candidates.json
        2. Download and validate exactly that one original
        3. Replace the canonical image and its provenance as one rollback unit
        4. Advance ``candidates.json`` only after provenance succeeds
    """
    target_filename = _validate_bare_filename(
        target_filename, field_name="target filename"
    )
    candidate_filename = _validate_bare_filename(
        candidate_filename, field_name="candidate filename"
    )
    mpath = manifest_path or default_manifest_path(str(output_dir))
    dst_path = output_dir / target_filename
    row = _query_for_download(queries_manifest_path, dst_path, mpath)
    strict_no_attribution = strict_no_attribution or row.get("strict_no_attribution", False)
    stem = Path(target_filename).stem
    cand_dir = output_dir / "candidates" / stem
    cand_meta_path = cand_dir / "candidates.json"

    if not cand_meta_path.is_file():
        raise ValueError(f"{cand_meta_path} not found.")

    try:
        meta = json.loads(cand_meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {cand_meta_path}: {exc}") from exc
    if not isinstance(meta, dict) or not isinstance(meta.get("candidates"), list):
        raise ValueError(f"{cand_meta_path} must contain a candidates array.")
    candidates = meta.get("candidates", [])

    entry = next(
        (
            candidate
            for candidate in candidates
            if isinstance(candidate, dict)
            and candidate.get("filename") == candidate_filename
        ),
        None,
    )
    if entry is None:
        names = [
            str(candidate.get("filename"))
            for candidate in candidates
            if isinstance(candidate, dict) and candidate.get("filename")
        ]
        raise ValueError(f"'{candidate_filename}' not found. Available: {', '.join(names)}")

    declared_target = meta.get("target_filename")
    if declared_target != target_filename:
        raise ValueError(
            f"candidate pool targets {declared_target!r}, not {target_filename!r}."
        )

    request_meta = meta.get("request")
    if not isinstance(request_meta, dict):
        request_meta = {}
    try:
        min_width = int(request_meta.get("min_width") or 0)
        min_height = int(request_meta.get("min_height") or 0)
        width = int(entry.get("width") or 0)
        height = int(entry.get("height") or 0)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"invalid dimensions in {cand_meta_path}: {exc}") from exc
    selected_candidate = AssetCandidate(
        provider=str(entry.get("provider") or ""),
        title=str(entry.get("title") or ""),
        source_page_url=str(entry.get("source_page_url") or ""),
        license_name=str(entry.get("license_name") or ""),
        license_url=str(entry.get("license_url") or ""),
        license_tier=str(entry.get("license_tier") or ""),
        width=width,
        height=height,
        download_url=str(entry.get("download_url") or ""),
        preview_url=str(entry.get("preview_url") or ""),
        discovery_query=str(entry.get("matched_query") or ""),
        author=str(entry.get("author") or ""),
    )
    if not selected_candidate.download_url:
        raise ValueError(f"{candidate_filename} has no original download URL.")
    if not selected_candidate.license_tier:
        selected_candidate.license_tier = classify_license(
            selected_candidate.license_name, selected_candidate.license_url, selected_candidate.provider
        ) or ""
    if strict_no_attribution or meta.get("license_stage") == "no-attribution-only":
        if selected_candidate.license_tier != LICENSE_TIER_NO_ATTRIBUTION or entry.get("attribution_required"):
            raise ValueError(
                f"{candidate_filename} lacks a no-attribution license. Select a different candidate."
            )

    metadata_dimensions = (
        (selected_candidate.width, selected_candidate.height)
        if selected_candidate.width > 0 and selected_candidate.height > 0
        else None
    )

    staged_path: Optional[Path] = None
    try:
        legacy_src_path = cand_dir / candidate_filename
        if (
            meta.get("candidate_storage") != "thumbnail-only"
            and legacy_src_path.is_file()
        ):
            staged_path, actual_dimensions = _stage_validated_candidate_copy(
                legacy_src_path,
                dst_path,
                min_width=min_width,
                min_height=min_height,
                metadata_dimensions=metadata_dimensions,
            )
        else:
            staged_path, actual_dimensions = _stage_validated_image(
                selected_candidate.download_url,
                dst_path,
                min_width=min_width,
                min_height=min_height,
                metadata_dimensions=metadata_dimensions,
            )

        if selected_candidate.license_tier not in (LICENSE_TIER_NO_ATTRIBUTION, LICENSE_TIER_ATTRIBUTION_REQUIRED):
            raise ValueError("Missing or unknown candidate license tier. Refresh the candidate pool.")
        if entry.get("attribution_required") and selected_candidate.license_tier == LICENSE_TIER_NO_ATTRIBUTION:
            raise ValueError("Conflicting attribution evidence. Refresh the candidate pool.")
        item_args = argparse.Namespace(
            filename=target_filename,
            slide=slide or str(request_meta.get("slide") or ""),
            purpose=purpose or str(request_meta.get("purpose") or ""),
            query=str(request_meta.get("query") or ""),
            orientation=str(request_meta.get("orientation") or "any"),
            required_terms=_parse_required_terms(
                request_meta.get("required_terms")
            ),
            query_variants=_parse_query_variants(
                request_meta.get("query_variants")
            ),
        )
        source_item = _candidate_to_manifest_item(
            selected_candidate,
            item_args,
            provider_name=selected_candidate.provider,
            stage=str(meta.get("license_stage") or "all"),
            actual_dimensions=actual_dimensions,
            selection_method="visual-thumbnail",
        )
        source_item["status"] = "promoted"

        _commit_staged_image(
            staged_path,
            dst_path,
            lambda: write_sources_manifest(mpath, source_item),
        )
    except Exception as exc:
        if not _is_recoverable_image_error(exc):
            raise
        raise RuntimeError(f"candidate promotion failed: {exc}") from exc
    finally:
        if staged_path is not None:
            try:
                staged_path.unlink(missing_ok=True)
            except OSError:
                pass

    print(f"  promoted: {candidate_filename} → {target_filename}", file=sys.stderr)
    print(f"  manifest updated: {mpath}", file=sys.stderr)

    # The selection marker must never move ahead of canonical provenance.
    meta["selected"] = candidate_filename
    try:
        _write_json_atomic(cand_meta_path, meta)
    except OSError as exc:
        raise RuntimeError(
            f"image was promoted, but {cand_meta_path} could not be updated: {exc}"
        ) from exc

    if queries_manifest_path is not None:
        try:
            _reconcile_query(queries_manifest_path, source_item)
        except (OSError, RuntimeError, ValueError) as exc:
            raise RuntimeError(
                f"image was promoted, but query status could not be updated: {exc}"
            ) from exc

    review = _write_review_copy(dst_path, output_dir / ".review", target_filename)
    if review is not None:
        print(f"  review copy: {review}", file=sys.stderr)


def _promote_batch(args: argparse.Namespace) -> int:
    """Commit reviewed selections serially so each item sees the latest provenance."""
    try:
        source = args.promote_batch
        data = json.loads(read_utf8_stdin() if source == "-" else Path(source).read_text(encoding="utf-8"))
        items = data.get("items") if isinstance(data, dict) else data
        if not isinstance(items, list) or not items:
            raise ValueError("expected a non-empty array or an object with an 'items' array")
    except (OSError, ValueError) as exc:
        print(f"Error: --promote-batch {args.promote_batch}: {exc}", file=sys.stderr)
        return 1

    output_dir = Path(args.output)
    manifest = Path(args.manifest) if args.manifest else None
    queries = Path(args.batch) if args.batch else None
    targets: set[str] = set()
    results = []
    for item in items:
        result = {"filename": None, "candidate": None, "status": "ok"}
        try:
            if not isinstance(item, dict):
                raise ValueError("each selection must be an object")
            for key in ("filename", "candidate", "purpose"):
                value = item.get(key)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{key} must be a non-empty string")
                if key in result:
                    result[key] = value
            slide = item.get("slide", "")
            if isinstance(slide, int) and not isinstance(slide, bool) and slide > 0:
                slide = str(slide)
            if "slide" in item and (not isinstance(slide, str) or not slide.strip()):
                raise ValueError("slide must be a non-empty identifier or positive integer")
            strict = item.get("strict_no_attribution", False)
            if not isinstance(strict, bool):
                raise ValueError("strict_no_attribution must be a boolean")
            target = item["filename"].casefold()
            if target in targets:
                raise ValueError("duplicate target filename (case-insensitive)")
            targets.add(target)
            # The shared image saver prints paths and dimensions to stdout.
            with redirect_stdout(sys.stderr):
                _promote_candidate(
                    output_dir, item["filename"], item["candidate"],
                    manifest_path=manifest, queries_manifest_path=queries,
                    purpose=item["purpose"], slide=slide,
                    strict_no_attribution=args.strict_no_attribution or strict,
                )
        except (OSError, ValueError, RuntimeError) as exc:
            result.update(status="error", error=str(exc))
        results.append(result)
    print(json.dumps({"items": results}, ensure_ascii=False, separators=(",", ":")))
    return int(any(row["status"] == "error" for row in results))


# ---------------------------------------------------------------------------
# Direct URL ingestion
# ---------------------------------------------------------------------------


def _manual_page_url(url: str, option: str) -> str:
    """Validate the public page and keep credentials out of headers and manifests."""
    try:
        if urlsplit(url).username is not None:
            raise ValueError("Use a URL without embedded credentials.")
        prepared, _ = validate_url(url)
        return prepared
    except ValueError as exc:
        raise ValueError(f"{option}: {exc}") from exc


def _direct_url_candidate(
    url: str,
    *,
    source_page: Optional[str],
    author: str,
    license_name: Optional[str],
    license_url: Optional[str],
    attribution: str,
    strict_no_attribution: bool,
) -> AssetCandidate:
    """Resolve explicit terms before downloading. Only omission permits manual review."""
    tier = "manual"
    name = "unverified — direct URL"
    if license_name is not None:
        name = normalize_license_name(license_name)
        tier = classify_license(name)
        if not tier:
            raise ValueError(f"Rejected or unknown --license {license_name!r}. Supply verified open terms.")
        # A URL cannot rescue an unknown name, override a credit, or add restrictions.
        if license_url and (
            classify_license(name, license_url) != tier
            or classify_license("", license_url) not in (None, tier)
        ):
            raise ValueError("Conflicting or prohibited --license-url. Check the terms for this image.")
    if strict_no_attribution and tier != LICENSE_TIER_NO_ATTRIBUTION:
        raise ValueError("--strict-no-attribution requires an explicit no-attribution --license for --from-url.")

    author = author.strip()
    if tier == LICENSE_TIER_ATTRIBUTION_REQUIRED:
        if not author and attribution:
            # Keep the credited byline separate from the CC token for the SVG checker.
            byline = re.split(r"\bCC[ -]BY\b", attribution, maxsplit=1, flags=re.IGNORECASE)[0]
            author = re.sub(r"^(?:photo )?by\s+", "", byline, flags=re.IGNORECASE).strip(" ,;:/|–—-(")
        if not author or not (source_page or attribution):
            raise ValueError("Provide a named --attribution or both --author and --source-page for CC BY images.")

    if source_page is not None:
        _manual_page_url(source_page, "--source-page")
    if license_url is not None:
        _manual_page_url(license_url, "--license-url")
    return AssetCandidate(
        provider="manual" if tier == "manual" else "direct-url",
        title="",
        source_page_url=source_page or url,
        download_url=url,
        author=author,
        license_name=name,
        license_url=license_url or "",
        license_tier=tier,
    )


def fetch_url_replace(
    output_dir: Path,
    target_filename: str,
    url: str,
    manifest_path: Optional[Path] = None,
    *,
    queries_manifest_path: Optional[Path] = None,
    slide: str = "",
    purpose: str = "",
    search_query: str = "",
    orientation: str = "",
    required_terms: tuple[str, ...] = (),
    min_width: Optional[int] = None,
    min_height: Optional[int] = None,
    archival: bool = False,
    referer: Optional[str] = None,
    source_page: Optional[str] = None,
    attribution: str = "",
    author: str = "",
    license_name: Optional[str] = None,
    license_url: Optional[str] = None,
    strict_no_attribution: bool = False,
) -> int:
    """Validate a selected public original and replace the image with its provenance."""
    target_filename = _validate_bare_filename(
        target_filename, field_name="target filename"
    )
    mpath = manifest_path or default_manifest_path(str(output_dir))
    dst_path = output_dir / target_filename
    try:
        row = _query_for_download(queries_manifest_path, dst_path, mpath)
        strict_no_attribution = strict_no_attribution or row.get("strict_no_attribution", False)
        candidate = _direct_url_candidate(
            url, source_page=source_page, author=author, license_name=license_name,
            license_url=license_url, attribution=attribution.strip(),
            strict_no_attribution=strict_no_attribution,
        )
        if referer is not None:
            referer = _manual_page_url(referer, "--referer").partition("#")[0]
        existing_manifest = _read_existing_manifest(mpath)
    except (RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    prior = next(
        (
            item
            for item in existing_manifest.get("items", [])
            if isinstance(item.get("filename"), str)
            and item["filename"].casefold() == target_filename.casefold()
        ),
        {},
    )
    if prior and prior["filename"] != target_filename:
        print(
            f"Error: target filename casing {target_filename!r} conflicts with "
            f"provenance filename {prior['filename']!r}.",
            file=sys.stderr,
        )
        return 1
    try:
        inherited_required_terms = _parse_required_terms(
            prior.get("required_terms")
        )
    except ValueError as exc:
        print(
            f"Error: existing provenance has invalid required_terms: {exc}",
            file=sys.stderr,
        )
        return 1
    row_terms = _parse_required_terms(row.get("required_terms"))
    final_required_terms = tuple(dict.fromkeys((*inherited_required_terms, *row_terms, *required_terms)))
    orientation = prior.get("orientation") or orientation or row.get("orientation", "")
    min_width, min_height = _minimum_dimensions(
        min_width, min_height, archival=archival, orientation=orientation, row=row,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        staged_path, actual_dim = _stage_validated_image(
            url,
            dst_path,
            min_width=min_width,
            min_height=min_height,
            enforce_thumbnail_floor=False,
            public_only=True,
            referer=referer,
        )
    except (
        DownloadQualityError,
        requests.RequestException,
        OSError,
        RuntimeError,
        ValueError,
    ) as exc:
        print(f"Error: failed to download {url}: {exc}", file=sys.stderr)
        return 1

    item_args = argparse.Namespace(
        filename=target_filename,
        slide=prior.get("slide") or slide or row.get("slide", ""),
        purpose=prior.get("purpose") or purpose or row.get("purpose", ""),
        query=prior.get("search_query") or search_query or row.get("query", ""),
        orientation=orientation,
        required_terms=final_required_terms,
        query_variants=row.get("query_variants"),
    )
    item = _candidate_to_manifest_item(
        candidate, item_args, provider_name=candidate.provider,
        stage="no-attribution-only" if strict_no_attribution else "all",
        actual_dimensions=actual_dim, selection_method="direct-url",
    )
    if candidate.license_tier == "manual":
        item["status"] = "manual"
        item["attribution_text"] = attribution
        item["note"] = "Direct image URL; verifying usage rights is the user's responsibility."
    elif attribution.strip():
        credit = attribution.strip()
        if candidate.license_tier == LICENSE_TIER_ATTRIBUTION_REQUIRED:
            if candidate.author.casefold() not in credit.casefold():
                credit = f"{candidate.author} — {credit}"
            if candidate.license_name.casefold() not in credit.casefold():
                credit = f"{credit} — {candidate.license_name}"
        item["attribution_text"] = credit
    if archival:
        item["archival"] = True
    if archival or (min_width, min_height) != _DEFAULT_MINIMUM:
        item.update(min_width=min_width, min_height=min_height)

    try:
        written = _commit_staged_image(
            staged_path,
            dst_path,
            lambda: write_sources_manifest(mpath, item),
        )
    except (
        OSError,
        RuntimeError,
        ValueError,
    ) as exc:
        print(
            f"Error: failed to replace {target_filename} and record provenance: {exc}",
            file=sys.stderr,
        )
        return 1
    finally:
        try:
            staged_path.unlink(missing_ok=True)
        except OSError:
            pass

    print(f"  fetched: {url} -> {target_filename}", file=sys.stderr)
    print(f"  manifest updated: {written}", file=sys.stderr)
    if queries_manifest_path is not None:
        try:
            _reconcile_query(queries_manifest_path, item)
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"Error: image was saved, but query status could not be updated: {exc}", file=sys.stderr)
            return 1
    review = _write_review_copy(dst_path, output_dir / ".review", target_filename)
    if review is not None:
        print(f"  review copy: {review}", file=sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# Batch mode (`--batch image_queries.json`)
# ---------------------------------------------------------------------------


def load_search_manifest(path: str) -> dict:
    """Load and validate an ``image_queries.json`` batch manifest.

    Schema (top level): ``{"items": [ ... ]}``. Each item requires
    ``filename``, ``query``, ``status``. Optional per-item overrides:
    ``required_terms``, ``query_variants``, ``candidate_page``, ``slide``, ``purpose``,
    ``orientation``, ``provider``, ``strict_no_attribution``, ``min_width``,
    ``min_height``, ``last_error``.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"Cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON in {path}: {exc.msg} "
            f"(line {exc.lineno}, col {exc.colno})"
        ) from exc

    if not isinstance(data, dict):
        raise ValueError(
            f"{path}: top level must be a JSON object, got {type(data).__name__}"
        )

    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError(f"{path}: 'items' must be a non-empty array")

    seen_filenames: dict[str, str] = {}
    for i, item in enumerate(items):
        prefix = f"{path}: items[{i}]"
        if not isinstance(item, dict):
            raise ValueError(f"{prefix} must be an object")
        for field in SEARCH_REQUIRED_ITEM_FIELDS:
            if field not in item:
                hint = f'. Start new items with "status": "{SEARCH_STATUS_PENDING}".' if field == "status" else ""
                raise ValueError(f"{prefix} missing required field '{field}'{hint}")
            if not isinstance(item[field], str) or not item[field].strip():
                raise ValueError(
                    f"{prefix} field '{field}' must be a non-empty string"
                )
        if item["status"] not in SEARCH_VALID_STATUSES:
            raise ValueError(
                f"{prefix} status '{item['status']}' is invalid. "
                f"Valid: {sorted(SEARCH_VALID_STATUSES)}"
            )
        if not isinstance(item.get("strict_no_attribution", False), bool):
            raise ValueError(f"{prefix} strict_no_attribution must be a boolean")
        if "required_terms" in item:
            try:
                _parse_required_terms(item["required_terms"])
            except ValueError as exc:
                raise ValueError(f"{prefix} {exc}") from exc
        if "query_variants" in item:
            try:
                _parse_query_variants(item["query_variants"])
            except ValueError as exc:
                raise ValueError(f"{prefix} {exc}") from exc
        if "candidate_page" in item:
            candidate_page = item["candidate_page"]
            if (
                not isinstance(candidate_page, int)
                or isinstance(candidate_page, bool)
                or candidate_page < 1
            ):
                raise ValueError(
                    f"{prefix} field 'candidate_page' must be a positive integer"
                )
        for dimension_field in ("min_width", "min_height"):
            if dimension_field not in item:
                continue
            value = item[dimension_field]
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
            ):
                raise ValueError(
                    f"{prefix} field '{dimension_field}' must be a positive integer"
                )
        fname = item["filename"]
        try:
            _validate_bare_filename(fname)
        except ValueError as exc:
            raise ValueError(f"{prefix} {exc}") from exc
        normalized_filename = fname.casefold()
        if normalized_filename in seen_filenames:
            raise ValueError(
                f"{prefix} filename {fname!r} conflicts with "
                f"{seen_filenames[normalized_filename]!r} (case-insensitive)"
            )
        seen_filenames[normalized_filename] = fname

    return data


def save_search_manifest(path: str, data: dict) -> None:
    """Atomically write the batch manifest back (tmp file + rename)."""
    try:
        _write_json_atomic(path, data)
    except OSError as exc:
        raise RuntimeError(
            f"cannot update image query manifest {path}: {exc}"
        ) from exc


def _resolve_search_concurrency(cli_value: Optional[int]) -> int:
    """CLI value wins over IMAGE_SEARCH_CONCURRENCY env; default 3."""
    if cli_value is not None:
        return max(1, cli_value)
    env_val = os.environ.get("IMAGE_SEARCH_CONCURRENCY", "").strip()
    if env_val.isdigit():
        return max(1, int(env_val))
    return DEFAULT_SEARCH_CONCURRENCY


def _search_one_item(
    item: dict,
    *,
    output_dir: Path,
    save_candidates: bool,
    max_candidates: int,
    default_candidate_page: int,
    default_provider: Optional[str],
    default_strict: bool,
    default_min_width: Optional[int],
    default_min_height: Optional[int],
) -> tuple[
    Optional[dict],
    Optional[str],
    bool,
    bool,
    Optional[Path],
    Optional[Path],
]:
    """Run one batch item's search or thumbnail-shortlist stage.

    Returns ``(manifest_item, message, retryable, selection_required,
    staged_path, output_path)``.
    Only network and staged-file work happens here; canonical replacement and
    all manifest writes are serialized by the caller.
    """
    filename = _validate_bare_filename(item["filename"])
    orientation = item.get("orientation", "any") or "any"
    strict = bool(default_strict or item.get("strict_no_attribution"))
    required_terms = _parse_required_terms(item.get("required_terms"))
    candidate_page = int(item.get("candidate_page", default_candidate_page))
    if max_candidates == 0 and candidate_page != 1:
        raise ValueError(
            "candidate_page must be 1 when max_candidates is 0"
        )
    _warn_weak_required_terms(required_terms)
    width, height = _minimum_dimensions(
        item.get("min_width", default_min_width), item.get("min_height", default_min_height),
        orientation=orientation,
    )
    request = ImageSearchRequest(
        query=item["query"],
        purpose=item.get("purpose", ""),
        orientation="" if orientation == "any" else orientation,
        filename=filename,
        slide=item.get("slide", ""),
        min_width=width,
        min_height=height,
        required_terms=required_terms,
        query_variants=_parse_query_variants(item.get("query_variants")),
    )

    pinned = item.get("provider") or default_provider
    providers = [pinned] if pinned else _default_provider_chain()
    output_path = output_dir / filename

    result = search_and_download(
        providers,
        request,
        output_path=output_path,
        strict_no_attribution=strict,
        save_candidates=save_candidates,
        max_candidates=max_candidates,
        candidate_page=candidate_page,
        provider_is_explicit=bool(pinned),
    )
    if result.selection_required:
        sheet = result.review_sheet or (
            output_dir / "candidates" / Path(filename).stem / "review_sheet.jpg"
        )
        return (
            {
                "candidate_page": result.candidate_page,
                "candidate_count": result.candidate_count,
                "candidate_total": result.candidate_total,
                "has_more_candidates": result.has_more_candidates,
                "next_candidate_page": (
                    result.candidate_page + 1
                    if result.has_more_candidates
                    else None
                ),
                "review_sheet": (
                    f"candidates/{Path(filename).stem}/{sheet.name}"
                ),
            },
            (
                f"{result.candidate_count}/{result.candidate_total} thumbnail "
                f"candidate(s), page {result.candidate_page}: {sheet}"
                + (
                    f"; next page: {result.candidate_page + 1}"
                    if result.has_more_candidates
                    else "; pool exhausted"
                )
            ),
            False,
            True,
            None,
            None,
        )
    if result.candidate is None:
        return (
            None,
            result.error or "search failed",
            result.failure_kind == SEARCH_FAILURE_RETRYABLE,
            False,
            None,
            None,
        )
    if result.staged_path is None or result.output_path is None:
        return (
            None,
            "search succeeded without a staged output",
            True,
            False,
            None,
            None,
        )

    try:
        item_args = argparse.Namespace(
            filename=filename,
            slide=item.get("slide", ""),
            purpose=item.get("purpose", ""),
            query=item["query"],
            orientation=orientation,
            required_terms=request.required_terms,
            query_variants=request.query_variants,
        )
        manifest_item = _candidate_to_manifest_item(
            result.candidate,
            item_args,
            provider_name=result.provider_name or "",
            stage=result.stage or "",
            actual_dimensions=result.actual_dimensions,
        )
        return (
            manifest_item,
            None,
            False,
            False,
            result.staged_path,
            result.output_path,
        )
    except Exception:
        if result.staged_path is not None:
            try:
                result.staged_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def _validate_sourced_image(
    path: Path, row: dict, source: dict,
    default_min_width: Optional[int], default_min_height: Optional[int],
) -> bool:
    """Replay direct URL size contracts without exempting provider originals."""
    direct = source.get("provider") in ("direct-url", "manual")
    archival = source.get("archival") is True
    orientation = row.get("orientation") or source.get("orientation", "")
    dimensions = ("min_width", "min_height")
    if direct and (archival or any(key in source or key in row for key in dimensions)):
        for key in dimensions:
            value = source.get(key)
            if value is not None and (type(value) is not int or value < 1):
                raise RuntimeError(f"invalid {key} in image_sources.json for {path.name}")
        width, height = _minimum_dimensions(
            source.get("min_width"), source.get("min_height"), archival=archival, orientation=orientation, row=row,
        )
        return _validate_downloaded_quality(
            path, min_width=width, min_height=height, enforce_thumbnail_floor=False,
        )
    width, height = _minimum_dimensions(
        row.get("min_width", default_min_width), row.get("min_height", default_min_height),
        orientation=orientation,
    )
    return _validate_downloaded_quality(path, min_width=width, min_height=height)


def run_search_manifest(
    manifest: dict,
    manifest_path: str,
    *,
    output_dir: Path,
    sources_manifest_path: Path,
    concurrency: int,
    save_candidates: bool,
    max_candidates: int,
    candidate_page: int,
    default_provider: Optional[str],
    default_strict: bool,
    default_min_width: Optional[int],
    default_min_height: Optional[int],
) -> tuple[int, int, int, int, int]:
    """Process all Pending/Failed rows concurrently with a bounded pool.

    On success the rich provenance entry is appended to ``image_sources.json``
    (the credit source of truth) and the row's status flips to ``Sourced``.
    Thumbnail-only rows become ``Needs-Selection`` until promoted or re-queried.
    A row that exhausts the provider/stage chain becomes ``Needs-Manual``.
    Status is written back after each completion, so an interrupt preserves
    finished rows. Returns
    ``(sourced, needs_selection, needs_manual, failed, skipped)``.
    """
    sources_manifest = _read_existing_manifest(sources_manifest_path)
    items = manifest["items"]

    sources = {item["filename"].casefold(): item for item in sources_manifest.get("items", [])}
    repaired_sourced = False
    for item in items:
        if item["status"] != SEARCH_STATUS_SOURCED:
            continue
        filename = item["filename"]
        target_path = output_dir / filename
        reasons: list[str] = []
        source = sources.get(filename.casefold(), {})
        if not source:
            reasons.append("image_sources.json has no matching provenance entry")
        elif source["filename"] != filename:
            reasons.append(
                "image_sources.json filename casing does not match "
                f"({source['filename']!r} vs {filename!r})"
            )
        elif (default_strict or item.get("strict_no_attribution")) and (
            source.get("license_tier") != LICENSE_TIER_NO_ATTRIBUTION or source.get("attribution_required")
        ):
            reasons.append("strict mode requires a no-attribution license")
        if not target_path.is_file():
            reasons.append("target file is missing")
        else:
            try:
                target_is_valid = _validate_sourced_image(
                    target_path, item, source, default_min_width, default_min_height,
                )
            except RuntimeError as exc:
                reasons.append(f"target validation unavailable: {exc}")
            else:
                if not target_is_valid:
                    reasons.append(
                        "target file is unreadable or below requested dimensions"
                    )
        if reasons:
            item["status"] = SEARCH_STATUS_FAILED
            item["last_error"] = (
                "Sourced state validation failed: " + "; ".join(reasons)
            )[:500]
            repaired_sourced = True
            print(f"  [RETRY] {filename} — {item['last_error']}")
    if repaired_sourced:
        save_search_manifest(manifest_path, manifest)

    if candidate_page > 1:
        # An explicit page on the command line continues every shortlisted
        # row; Needs-Selection is otherwise terminal, so without this the
        # flag would silently do nothing.
        advanced = 0
        for item in items:
            if item["status"] != SEARCH_STATUS_NEEDS_SELECTION:
                continue
            item["candidate_page"] = candidate_page
            item["status"] = SEARCH_STATUS_PENDING
            advanced += 1
        if advanced:
            print(
                f"[Batch] --candidate-page {candidate_page}: {advanced} "
                "Needs-Selection row(s) rerun at that page; set one row's "
                "candidate_page in the manifest instead to advance only it."
            )
            save_search_manifest(manifest_path, manifest)

    pending_idx = [
        i for i, it in enumerate(items)
        if it["status"] in SEARCH_RETRYABLE_STATUSES
    ]
    total = len(pending_idx)
    skipped = len(items) - total

    if total == 0:
        print(
            f"[Batch] Nothing to do — all {len(items)} row(s) already in a "
            "terminal state (Sourced / Needs-Selection / Needs-Manual)."
        )
        return 0, 0, 0, 0, skipped

    print(
        f"\n[Batch] {total} row(s) to search, {skipped} already done. "
        f"concurrency={concurrency}\n"
    )

    sourced_count = 0
    needs_selection_count = 0
    needs_manual_count = 0
    failed_count = 0
    write_lock = threading.Lock()

    def _one(idx: int):
        try:
            manifest_item, error, retryable, selection_required, staged_path, target_path = (
                _search_one_item(
                    items[idx],
                    output_dir=output_dir,
                    save_candidates=save_candidates,
                    max_candidates=max_candidates,
                    default_candidate_page=candidate_page,
                    default_provider=default_provider,
                    default_strict=default_strict,
                    default_min_width=default_min_width,
                    default_min_height=default_min_height,
                )
            )
            return (
                idx,
                manifest_item,
                error,
                retryable,
                selection_required,
                staged_path,
                target_path,
            )
        except Exception as exc:  # noqa: BLE001 — provider code raises freely
            return idx, None, str(exc)[:500], True, False, None, None

    futures: list[concurrent.futures.Future] = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
            futures = [ex.submit(_one, i) for i in pending_idx]
            for fut in concurrent.futures.as_completed(futures):
                (
                    idx,
                    manifest_item,
                    error,
                    retryable,
                    selection_required,
                    staged_path,
                    target_path,
                ) = fut.result()
                item = items[idx]
                with write_lock:
                    if (
                        manifest_item is not None
                        and staged_path is not None
                        and target_path is not None
                    ):
                        try:
                            _commit_staged_image(
                                staged_path,
                                target_path,
                                lambda: write_sources_manifest(
                                    sources_manifest_path,
                                    manifest_item,
                                ),
                            )
                        except Exception as exc:
                            if not _is_recoverable_image_error(exc):
                                raise
                            item["status"] = SEARCH_STATUS_FAILED
                            item["last_error"] = (
                                f"canonical/provenance commit failed: {exc}"
                            )[:500]
                            _clear_candidate_selection_outputs(item)
                            failed_count += 1
                            print(
                                f"  [FAIL] {item['filename']} — "
                                f"{item['last_error']}"
                            )
                        else:
                            _mark_sourced(item, manifest_item)
                            sourced_count += 1
                            review = _write_review_copy(
                                target_path,
                                output_dir / ".review",
                                target_path.name,
                            )
                            if review is not None:
                                print(
                                    f"  review copy: {review}",
                                    file=sys.stderr,
                                )
                            print(
                                f"  [OK]   {item['filename']} "
                                f"({item['provider']})"
                            )
                    elif selection_required:
                        item["status"] = SEARCH_STATUS_NEEDS_SELECTION
                        _clear_candidate_selection_outputs(item)
                        # The row's own `provider` is the caller's pin; the
                        # next candidate page must search the same provider.
                        pinned_provider = item.get("provider")
                        if manifest_item is not None:
                            item.update(manifest_item)
                        item.pop("last_error", None)
                        item.pop("provider", None)
                        item.pop("license_tier", None)
                        if pinned_provider:
                            item["provider"] = pinned_provider
                        needs_selection_count += 1
                        print(f"  [REVIEW] {item['filename']} — {error}")
                    elif retryable:
                        item["status"] = SEARCH_STATUS_FAILED
                        item["last_error"] = error or "provider/download failure"
                        _clear_candidate_selection_outputs(item)
                        failed_count += 1
                        print(
                            f"  [FAIL] {item['filename']} — {item['last_error']}"
                        )
                    else:
                        item["status"] = SEARCH_STATUS_NEEDS_MANUAL
                        item["last_error"] = error or "search failed"
                        _clear_candidate_selection_outputs(item)
                        needs_manual_count += 1
                        print(
                            f"  [MANUAL] {item['filename']} — "
                            f"{item['last_error']}"
                        )
                    save_search_manifest(manifest_path, manifest)
    finally:
        # Workers only stage files. Any result not committed because of an
        # interrupt or a later manifest error must not leave candidate residue.
        for future in futures:
            if not future.done():
                continue
            try:
                outcome = future.result()
            except BaseException:
                continue
            staged_path = outcome[5]
            if staged_path is not None:
                try:
                    staged_path.unlink(missing_ok=True)
                except OSError:
                    pass

    print(
        f"\n[Batch] Done: {sourced_count} sourced / "
        f"{needs_selection_count} needs-selection / {failed_count} failed / "
        f"{needs_manual_count} needs-manual ({skipped} pre-skipped). "
        f"Manifest: {manifest_path}"
    )
    return (
        sourced_count,
        needs_selection_count,
        needs_manual_count,
        failed_count,
        skipped,
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class _ImageSearchParser(argparse.ArgumentParser):
    def _validate_batch_options(self, args: argparse.Namespace) -> None:
        """Reject unused overrides before filling defaults, even for explicit default values."""
        promoting = args.promote is not None or args.promote_batch is not None
        if promoting and args.from_url:
            self.error("--from-url cannot be combined with --promote or --promote-batch")

        # Direct URL ingestion merges terms and dimensions with the matching row.
        # Promotion reads search settings from the saved candidate pool.
        fields = {"query_variant": "query_variants"}
        if not args.from_url:
            fields.update(query="query", orientation="orientation", require_terms="required_terms")
        if promoting:
            fields.update(min_width="min_width", min_height="min_height")
        if promoting or args.from_url:
            fields.update(provider="provider", candidate_page="candidate_page")
            if args.save_candidates or args.max_candidates is not None or args.concurrency is not None:
                self.error(
                    "--save-candidates, --max-candidates and --concurrency apply only to provider searches "
                    "in --batch mode. Remove them when downloading a selected image."
                )
        else:
            fields.update(filename="filename", purpose="purpose", slide="slide")
        conflicts = []
        for name, field in fields.items():
            if getattr(args, name) is not None:
                option = "positional query" if name == "query" else "--" + name.replace("_", "-")
                conflicts.append(f"{option} -> '{field}'")
        if conflicts:
            self.error(
                "Unused arguments in this --batch mode. Set the corresponding JSON fields on the "
                f"relevant manifest rows before searching ({', '.join(conflicts)})."
            )

    def parse_args(
        self,
        args: Optional[list[str]] = None,
        namespace: Optional[argparse.Namespace] = None,
    ) -> argparse.Namespace:
        """Keep numeric defaults for parser callers and honor either flag order."""
        parsed = super().parse_args(args, namespace)
        if parsed.batch:
            self._validate_batch_options(parsed)
            if parsed.output == ".":
                parsed.output = str(Path(parsed.batch).parent)
        parsed.orientation = parsed.orientation or "any"
        parsed.purpose = parsed.purpose or ""
        parsed.slide = parsed.slide or ""
        if parsed.max_candidates is None:
            parsed.max_candidates = DEFAULT_CANDIDATE_PAGE_SIZE
        if parsed.candidate_page is None:
            parsed.candidate_page = 1
        parsed.explicit_min_width = parsed.min_width
        parsed.explicit_min_height = parsed.min_height
        parsed.min_width, parsed.min_height = _minimum_dimensions(
            parsed.min_width, parsed.min_height, archival=parsed.archival, orientation=parsed.orientation,
        )
        return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = _ImageSearchParser(
        description=(
            "Search openly-licensed web images, shortlist thumbnails, or "
            "download selected originals. Sister to image_gen.py."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "query",
        nargs="?",
        default=None,
        help="Search query (1-4 concrete keywords work best). Omit in --batch mode.",
    )
    parser.add_argument(
        "--query-variant",
        action="append",
        default=None,
        metavar="QUERY",
        help=(
            "Add a materially different spelling, translation, or entity "
            "query. Repeatable; results are aggregated and deduplicated."
        ),
    )
    parser.add_argument(
        "--filename",
        default=None,
        help=(
            "Local filename for the chosen image (e.g. cover_bg.jpg). "
            "Required for single-query, --promote, and --from-url modes; "
            "supply per item in batch modes."
        ),
    )
    parser.add_argument(
        "-o",
        "--output",
        default=".",
        help="Output directory (default: --batch manifest directory or current directory). "
             "Provenance defaults to <output>/image_sources.json.",
    )
    parser.add_argument(
        "--provider",
        choices=ALL_PROVIDERS,
        default=None,
        help=(
            "Pin one provider. Default: try zero-config providers (openverse, "
            "wikimedia) plus any keyed provider whose API key is set."
        ),
    )
    parser.add_argument(
        "--orientation",
        choices=ORIENTATION_CHOICES,
        help="Default minimums are 1200x800 for landscape/any, 800x1200 for portrait and 900x900 for square.",
    )
    parser.add_argument(
        "--purpose",
        help="Purpose tag stored in the manifest (e.g. background, hero, side).",
    )
    parser.add_argument(
        "--slide",
        help="Slide identifier the image belongs to (e.g. 01_cover).",
    )
    parser.add_argument(
        "--strict-no-attribution",
        action="store_true",
        help=(
            "Accept only no-attribution licenses, including for --from-url. "
            "A batch row cannot disable this requirement."
        ),
    )
    parser.add_argument(
        "--min-width",
        type=int,
        help="Override the minimum image width in pixels.",
    )
    parser.add_argument(
        "--min-height",
        type=int,
        help="Override the minimum image height in pixels.",
    )
    parser.add_argument(
        "--require-terms",
        action="append",
        default=None,
        metavar="TERM[,TERM...]",
        help=(
            "Entity-safety gate: require each metadata term group before a "
            "candidate can be accepted. Repeatable; comma separates groups; "
            "'A|B' means aliases within one group. Example: "
            "--require-terms Chongqing --require-terms 'Jiefangbei|Liberation Monument'."
        ),
    )
    parser.add_argument(
        "--manifest",
        default=None,
        help="Override manifest path. Defaults to <output>/image_sources.json.",
    )
    parser.add_argument(
        "--batch",
        default=None,
        metavar="QUERIES_JSON",
        help=(
            "Process a batch of search requests from an image_queries.json "
            "manifest concurrently, writing provenance into image_sources.json "
            "and status back into the queries manifest. With --from-url, "
            "--promote or --promote-batch, reconcile selected rows to Sourced."
        ),
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help=(
            "Max concurrent searches in --batch mode. Defaults to "
            f"IMAGE_SEARCH_CONCURRENCY env or {DEFAULT_SEARCH_CONCURRENCY}. "
            "Keep modest — free providers are rate-sensitive; use 1 for "
            "strict one-at-a-time pacing."
        ),
    )
    parser.add_argument(
        "--save-candidates",
        action="store_true",
        help=(
            "Thumbnail-selection mode: save one ranked page of review-eligible "
            "previews and a labeled contact sheet, but download no original. "
            "Use --promote or --promote-batch after visual selection."
        ),
    )
    parser.add_argument(
        "--max-candidates",
        type=int,
        help=(
            "Thumbnail page size with --save-candidates (default: "
            f"{DEFAULT_CANDIDATE_PAGE_SIZE}); 0 explicitly keeps every "
            "qualified candidate."
        ),
    )
    parser.add_argument(
        "--candidate-page",
        type=int,
        help=(
            "Ranked thumbnail page to fetch with --save-candidates "
            "(default: 1). Batch items may override this with candidate_page."
        ),
    )
    parser.add_argument(
        "--promote",
        default=None,
        metavar="CANDIDATE_FILE",
        help=(
            "Download one selected candidate original and make it primary. "
            "Example: --promote candidate_03.jpg --filename 05_wulong.jpg -o images/"
        ),
    )
    parser.add_argument(
        "--promote-batch",
        metavar="JSON_FILE_OR_DASH",
        help=(
            "Promote a JSON array of reviewed selections (or an items object) "
            "from a file or '-' for stdin. Each row needs candidate, filename, "
            "and purpose. Optional fields are slide and strict_no_attribution."
        ),
    )
    parser.add_argument(
        "--from-url",
        default=None,
        metavar="URL",
        help=(
            "Download one public image into --filename. Supply verified terms "
            "with --license or leave the license unverified (manual)."
        ),
    )
    parser.add_argument(
        "--referer", metavar="URL",
        help="Send this public HTTP(S) page as the Referer header for --from-url only.",
    )
    parser.add_argument(
        "--source-page", metavar="URL",
        help="Record the public source page for --from-url. No Referer is sent unless explicitly set.",
    )
    parser.add_argument(
        "--author", metavar="NAME",
        help="Record the image creator or credited organization for --from-url.",
    )
    parser.add_argument(
        "--license", dest="license_name", metavar="NAME",
        help="Classify the explicit --from-url license, e.g. CC0 or 'CC BY 4.0'. Reject unknown terms.",
    )
    parser.add_argument(
        "--license-url", metavar="URL",
        help="Record the public terms URL for --from-url. Does not replace --license.",
    )
    parser.add_argument(
        "--attribution", metavar="TEXT",
        help="Record a named credit for --from-url. For CC BY, supply this or --author and --source-page.",
    )
    parser.add_argument(
        "--archival", action="store_true",
        help=(
            f"Use {_ARCHIVAL_MIN_WIDTH}x{_ARCHIVAL_MIN_HEIGHT} minimums for --from-url. "
            "Explicit --min-width and --min-height override each axis."
        ),
    )
    return parser


def _default_provider_chain() -> list[str]:
    """Keyed high-quality providers first; zero-config providers as fallback.
    This is the search order when ``--provider`` is unset."""
    chain: list[str] = []
    if os.environ.get("PEXELS_API_KEY"):
        chain.append("pexels")
    if os.environ.get("PIXABAY_API_KEY"):
        chain.append("pixabay")
    chain.extend(ZERO_CONFIG_PROVIDERS)
    return chain


def main(argv: Optional[list[str]] = None) -> int:
    _load_search_env_file()

    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.filename:
            args.filename = _validate_bare_filename(args.filename)
        if args.promote:
            args.promote = _validate_bare_filename(
                args.promote, field_name="--promote candidate filename"
            )
    except ValueError as exc:
        parser.error(str(exc))
    direct_options = (
        args.referer, args.source_page, args.attribution, args.author, args.license_name, args.license_url,
    )
    if args.archival or any(value is not None for value in direct_options):
        if not args.from_url or args.promote or args.promote_batch is not None:
            parser.error(
                "--referer, --source-page, --author, --license, --license-url, "
                "--attribution and --archival require --from-url mode"
            )
    if args.min_width < 1 or args.min_height < 1:
        parser.error("--min-width and --min-height must both be positive integers")
    if args.max_candidates < 0:
        parser.error("--max-candidates must be zero or a positive integer")
    if args.candidate_page < 1:
        parser.error("--candidate-page must be a positive integer")
    if args.max_candidates == 0 and args.candidate_page != 1:
        parser.error("--candidate-page must be 1 when --max-candidates is 0")

    output_dir = Path(args.output)

    # --- Promote mode ---
    if args.promote_batch is not None:
        if args.query or args.promote or args.from_url or args.save_candidates:
            parser.error("--promote-batch cannot be combined with search or single-image modes")
        if args.filename or args.purpose or args.slide:
            parser.error("--promote-batch takes filename, purpose and optional slide per item")
        return _promote_batch(args)
    if args.promote:
        if not args.filename:
            parser.error("--filename is required in --promote mode")
        return promote_candidate(
            output_dir,
            args.filename,
            args.promote,
            manifest_path=Path(args.manifest) if args.manifest else None,
            queries_manifest_path=Path(args.batch) if args.batch else None,
            purpose=args.purpose,
            slide=args.slide,
            strict_no_attribution=args.strict_no_attribution,
        )

    # --- Direct URL ingestion ---
    if args.from_url:
        if not args.filename:
            parser.error("--filename is required with --from-url")
        return fetch_url_replace(
            output_dir,
            args.filename,
            args.from_url,
            manifest_path=Path(args.manifest) if args.manifest else None,
            queries_manifest_path=Path(args.batch) if args.batch else None,
            slide=args.slide,
            purpose=args.purpose,
            search_query=args.query or "",
            orientation="" if args.orientation == "any" else args.orientation,
            required_terms=_parse_required_terms(args.require_terms),
            min_width=args.explicit_min_width,
            min_height=args.explicit_min_height,
            archival=args.archival,
            referer=args.referer,
            source_page=args.source_page,
            attribution=args.attribution or "",
            author=args.author or "",
            license_name=args.license_name,
            license_url=args.license_url,
            strict_no_attribution=args.strict_no_attribution,
        )

    # --- Batch mode ---
    if args.batch:
        if not os.path.isfile(args.batch):
            print(f"Error: queries manifest not found: {args.batch}", file=sys.stderr)
            return 1
        try:
            manifest = load_search_manifest(args.batch)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        output_dir.mkdir(parents=True, exist_ok=True)
        sources_manifest_path = (
            Path(args.manifest) if args.manifest
            else default_manifest_path(str(output_dir))
        )
        try:
            _, needs_selection, needs_manual, failed, _ = run_search_manifest(
                manifest,
                args.batch,
                output_dir=output_dir,
                sources_manifest_path=sources_manifest_path,
                concurrency=_resolve_search_concurrency(args.concurrency),
                save_candidates=args.save_candidates,
                max_candidates=args.max_candidates,
                candidate_page=args.candidate_page,
                default_provider=args.provider,
                default_strict=args.strict_no_attribution,
                default_min_width=args.explicit_min_width,
                default_min_height=args.explicit_min_height,
            )
        except KeyboardInterrupt:
            print("\n\nInterrupted by user. Partial progress preserved in manifest.")
            return 130
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if needs_selection:
            print(
                f"[Batch] {needs_selection} row(s) await thumbnail selection."
            )
        # A successfully prepared shortlist is an intermediate success. Only
        # provider failures or exhausted/manual rows make acquisition fail.
        return 1 if needs_manual or failed else 0

    # --- Single-query search mode ---
    if not args.query:
        parser.error("query is required unless --batch, --promote, --promote-batch or --from-url is used")
    if not args.filename:
        parser.error("--filename is required in single-query mode")

    saved_request = _load_saved_candidate_request(output_dir, args.filename)
    if args.candidate_page > 1 and saved_request is None:
        parser.error(
            f"--candidate-page {args.candidate_page} continues an existing "
            f"candidate pool, but none was saved for {args.filename!r}; run "
            "page 1 with --save-candidates first"
        )
    if saved_request is not None and args.candidate_page > 1:
        saved_query = str(saved_request.get("query") or "")
        if saved_query and saved_query != args.query:
            parser.error(
                f"--candidate-page {args.candidate_page} must keep the pool's "
                f"query {saved_query!r}; a changed query starts a new page-1 "
                "pool instead"
            )
    required_terms = _parse_required_terms(args.require_terms)
    query_variants = _parse_query_variants(args.query_variant)
    orientation = "" if args.orientation == "any" else args.orientation
    min_width = args.min_width
    min_height = args.min_height
    if saved_request is not None and args.candidate_page > 1:
        inherited: list[str] = []
        if not required_terms and saved_request.get("required_terms"):
            required_terms = _parse_required_terms(saved_request["required_terms"])
            inherited.append(f"required_terms={list(required_terms)}")
        if not query_variants and saved_request.get("query_variants"):
            query_variants = _parse_query_variants(saved_request["query_variants"])
            inherited.append(f"query_variants={list(query_variants)}")
        saved_orientation = str(saved_request.get("orientation") or "any")
        if not orientation and saved_orientation != "any":
            orientation = saved_orientation
            min_width, min_height = _minimum_dimensions(
                args.explicit_min_width, args.explicit_min_height, orientation=orientation,
            )
            inherited.append(f"orientation={orientation}")
        for field in ("min_width", "min_height"):
            saved_value = saved_request.get(field)
            if (
                isinstance(saved_value, int)
                and not isinstance(saved_value, bool)
                and saved_value > 0
                and getattr(args, f"explicit_{field}") is None
                and saved_value != (min_width if field == "min_width" else min_height)
            ):
                if field == "min_width":
                    min_width = saved_value
                else:
                    min_height = saved_value
                inherited.append(f"{field}={saved_value}")
        if inherited:
            print(
                "  continuing the saved candidate pool; inherited "
                + ", ".join(inherited),
                file=sys.stderr,
            )
    request = ImageSearchRequest(
        query=args.query,
        purpose=args.purpose,
        orientation=orientation,
        filename=args.filename,
        slide=args.slide,
        min_width=min_width,
        min_height=min_height,
        required_terms=required_terms,
        query_variants=query_variants,
    )
    _warn_weak_required_terms(request.required_terms)

    providers = [args.provider] if args.provider else _default_provider_chain()

    manifest_path = (
        Path(args.manifest) if args.manifest else default_manifest_path(args.output)
    )
    try:
        _read_existing_manifest(manifest_path)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / args.filename

    print(f"Searching providers: {', '.join(providers)}", file=sys.stderr)
    result = search_and_download(
        providers,
        request,
        output_path=output_path,
        strict_no_attribution=args.strict_no_attribution,
        save_candidates=args.save_candidates,
        max_candidates=args.max_candidates,
        candidate_page=args.candidate_page,
        provider_is_explicit=bool(args.provider),
    )

    if result.selection_required:
        continuation = (
            f" Next page: --candidate-page {result.candidate_page + 1}."
            if result.has_more_candidates
            else " Candidate pool exhausted."
        )
        print(
            f"  [REVIEW] {result.candidate_count}/{result.candidate_total} "
            f"thumbnail candidate(s), page {result.candidate_page}: "
            f"{result.review_sheet}.{continuation}",
            file=sys.stderr,
        )
        print(
            "  No original image or provenance record was written. "
            "Select one with --promote, or change the query and shortlist again.",
            file=sys.stderr,
        )
        return 0

    if result.candidate is None:
        advice = (
            "Try a shorter query, use default attribution mode if strict mode "
            "is enabled, or set an API key for a keyed provider."
            if result.failure_kind == SEARCH_FAILURE_NO_MATCH
            else "Check the provider or download error before retrying."
        )
        print(f"{result.error or 'Image search failed'}. {advice}", file=sys.stderr)
        return 1

    print(
        f"  picked: {result.candidate.title!r} from {result.provider_name} "
        f"({result.candidate.license_name or 'no license string'}, "
        f"{result.candidate.license_tier})",
        file=sys.stderr,
    )

    # The staged file has already been measured; upstream metadata can still be
    # off (e.g. Openverse aggregates rawpixel which only exposes previews).
    actual_dimensions = result.actual_dimensions
    if (
        actual_dimensions is not None
        and result.candidate.width
        and result.candidate.height
        and actual_dimensions[0] * actual_dimensions[1]
        < 0.5 * result.candidate.width * result.candidate.height
    ):
        print(
            f"\n[!] Downloaded image is much smaller than upstream metadata "
            f"({actual_dimensions[0]}x{actual_dimensions[1]} vs "
            f"{result.candidate.width}x{result.candidate.height}). The provider "
            f"likely only exposes a preview here. Layout based on the manifest's "
            f"width/height will be accurate; the metadata_dimensions field "
            f"is preserved for reference.",
            file=sys.stderr,
        )

    if result.staged_path is None or result.output_path is None:
        print("Error: image search returned no staged output.", file=sys.stderr)
        if result.staged_path is not None:
            try:
                result.staged_path.unlink(missing_ok=True)
            except OSError:
                pass
        return 1
    try:
        item = _candidate_to_manifest_item(
            result.candidate,
            args,
            provider_name=result.provider_name or "",
            stage=result.stage or "",
            actual_dimensions=actual_dimensions,
        )
        written = _commit_staged_image(
            result.staged_path,
            result.output_path,
            lambda: write_sources_manifest(manifest_path, item),
        )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            result.staged_path.unlink(missing_ok=True)
        except OSError:
            pass
    print(f"  manifest: {written}", file=sys.stderr)
    review = _write_review_copy(
        result.output_path,
        result.output_path.parent / ".review",
        result.output_path.name,
    )
    if review is not None:
        print(f"  review copy: {review}", file=sys.stderr)

    if result.candidate.license_tier == "attribution-required":
        print(
            "\n[!] This image requires on-slide attribution. "
            "Executor should add a small credit element to the slide using "
            "the 'attribution_text' field in the manifest.",
            file=sys.stderr,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
