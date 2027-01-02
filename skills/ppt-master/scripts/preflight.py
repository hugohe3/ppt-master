#!/usr/bin/env python3
"""
PPT Master - Environment Preflight Check

Verify Python interpreter identity, required package versions, and critical
native imports before a PPT Master workflow starts. Uses only the Python
standard library so it can diagnose bare or broken environments cleanly.

Usage:
    python3 scripts/preflight.py --profile quick [--source <path_or_url> ...] [--require <cap> ...] [--json]
    python3 scripts/preflight.py --all [--json]

Examples:
    python3 scripts/preflight.py --profile quick
    python3 scripts/preflight.py --profile quick --require pdf-reference
    python3 scripts/preflight.py --profile guided --source report.pdf --require live-preview
    python3 scripts/preflight.py --profile edit-native-pptx --json
    python3 scripts/preflight.py --all

Dependencies:
    Standard library only (reads skills/ppt-master/requirements.txt).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import inspect
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Iterable, Sequence
from urllib.parse import urlparse

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from pptx_delivery import renderers  # noqa: E402

_SKILL_DIR = _SCRIPTS_DIR.parent
_REQUIREMENTS_PATH = _SKILL_DIR / "requirements.txt"

_MIN_PYTHON = (3, 10)
_MAX_TESTED_PYTHON = (3, 14)

_WECHAT_HOSTS = ("mp.weixin.qq.com", "weixin.qq.com")

_PDF_SUFFIXES = {".pdf"}
_DOCX_SUFFIXES = {".docx"}
_HTML_SUFFIXES = {".html", ".htm"}
_EPUB_SUFFIXES = {".epub"}
_IPYNB_SUFFIXES = {".ipynb"}
_EXCEL_SUFFIXES = {".xlsx", ".xlsm"}
_PPTX_SUFFIXES = {".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm"}


@dataclass(frozen=True)
class PackageSpec:
    """Import and optional API verification contract for one distribution."""

    dist_name: str
    import_name: str
    api_check: Callable[[object], str | None] | None = None
    note: str = ""
    fallback_imports: tuple[str, ...] = ()


def _check_pathops_api(module: object) -> str | None:
    required = ("Path", "PathOp", "PathVerb", "FillType", "PathOpsError", "op", "simplify")
    missing = [name for name in required if not hasattr(module, name)]
    if missing:
        return f"incompatible skia-pathops (missing: {', '.join(missing)})"
    return None


def _check_google_genai_api(module: object) -> str | None:
    types_mod = getattr(module, "types", None)
    if types_mod is None:
        return "incompatible google-genai (missing 'types' submodule)"
    image_config = getattr(types_mod, "ImageConfig", None)
    if image_config is None:
        return "incompatible google-genai (missing 'types.ImageConfig')"
    if sys.version_info < (3, 11):
        return None
    fields = getattr(image_config, "model_fields", None)
    if isinstance(fields, dict):
        if "background" not in fields:
            return "google-genai ImageConfig lacks 'background' support (upgrade to >=3.8.0)"
        return None
    annotations = getattr(image_config, "__annotations__", None)
    if isinstance(annotations, dict) and "background" in annotations:
        return None
    try:
        if "background" in inspect.signature(image_config).parameters:
            return None
    except (TypeError, ValueError):
        pass
    return "google-genai ImageConfig lacks verifiable 'background' support (upgrade to >=3.8.0)"


_PACKAGE_SPECS: dict[str, PackageSpec] = {
    "python-pptx": PackageSpec("python-pptx", "pptx", note="native PPTX export and PPTX intake"),
    "pillow": PackageSpec("Pillow", "PIL.Image", note="image inspection, cropping, and export"),
    "xlsxwriter": PackageSpec("XlsxWriter", "xlsxwriter", note="native Excel chart workbooks"),
    "lxml": PackageSpec("lxml", "lxml.etree", note="OOXML XML parsing and assembly"),
    "skia-pathops": PackageSpec(
        "skia-pathops", "pathops", api_check=_check_pathops_api,
        note="clipPath validation, composition contours, and shape Booleans",
    ),
    "uharfbuzz": PackageSpec("uharfbuzz", "uharfbuzz", note="OpenType shaping and text outlines"),
    "numpy": PackageSpec("numpy", "numpy", note="image treatments and layer processing"),
    "pyyaml": PackageSpec("PyYAML", "yaml", note="template workspace registration and metadata"),
    "flask": PackageSpec("flask", "flask", note="Live Preview, Confirm UI, and Spec Review servers"),
    "requests": PackageSpec("requests", "requests", note="HTTP fetching and web/image APIs"),
    "beautifulsoup4": PackageSpec("beautifulsoup4", "bs4", note="HTML/EPUB/web Markdown conversion"),
    "curl_cffi": PackageSpec("curl_cffi", "curl_cffi", note="Chrome TLS fingerprint for WeChat/protected sites"),
    "pymupdf": PackageSpec(
        "PyMuPDF", "pymupdf", fallback_imports=("fitz",),
        note="PDF conversion and PDF preview/delivery checks (AGPL-3.0)",
    ),
    "mammoth": PackageSpec("mammoth", "mammoth", note="DOCX to Markdown conversion"),
    "markdownify": PackageSpec("markdownify", "markdownify", note="HTML/EPUB to Markdown conversion"),
    "ebooklib": PackageSpec("ebooklib", "ebooklib", note="EPUB to Markdown conversion"),
    "nbconvert": PackageSpec("nbconvert", "nbconvert", note="Jupyter Notebook conversion"),
    "openpyxl": PackageSpec("openpyxl", "openpyxl", note="XLSX/XLSM to Markdown conversion"),
    "google-genai": PackageSpec(
        "google-genai", "google.genai", api_check=_check_google_genai_api,
        note="Gemini AI image generation backend",
    ),
    "edge-tts": PackageSpec("edge-tts", "edge_tts", note="default Edge TTS narration audio"),
    "fonttools": PackageSpec(
        "fonttools", "fontTools",
        note="curated OFL font subsetting and EOT v2.1 embedding",
    ),
}

_L1_CORE = ("python-pptx", "Pillow", "XlsxWriter", "lxml")
_L2_GENERATE = ("skia-pathops", "uharfbuzz", "numpy")

PROFILES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "quick": ((*_L1_CORE, *_L2_GENERATE), ("flask", "requests", "fonttools")),
    "guided": ((*_L1_CORE, *_L2_GENERATE), ("flask", "requests", "fonttools")),
    "beautify": ((*_L1_CORE, *_L2_GENERATE), ("flask", "fonttools")),
    "image-to-pptx": ((*_L1_CORE, *_L2_GENERATE), ("fonttools",)),
    "edit-native-pptx": (_L1_CORE, ()),
    "create-template": ((*_L1_CORE, "PyYAML"), ()),
}

CAPABILITIES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "live-preview": (("flask",), ()),
    "confirm-ui": (("flask",), ()),
    "spec-review": (("flask",), ()),
    "browser": (("flask",), ()),
    "web": (("requests", "beautifulsoup4"), ("curl_cffi",)),
    "wechat": (("requests", "beautifulsoup4", "curl_cffi"), ()),
    "pdf": (("PyMuPDF",), ()),
    "pdf-reference": (("PyMuPDF",), ()),
    "pdf-audit": (("PyMuPDF",), ()),
    "pptx-preview": (("Pillow",), ()),
    "powerpoint-preview": (("Pillow",), ()),
    "impress-odp": ((), ()),
    "docx": (("mammoth",), ()),
    "html": (("markdownify", "beautifulsoup4", "requests"), ()),
    "epub": (("ebooklib", "markdownify", "beautifulsoup4"), ()),
    "ipynb": (("nbconvert",), ()),
    "excel": (("openpyxl",), ()),
    "template": (("PyYAML",), ()),
    "gemini": (("google-genai",), ()),
    "openai-image": (("requests",), ()),
    "edge-tts": (("edge-tts",), ()),
    "font-embed": (("fonttools",), ()),
    "fonts": (("fonttools",), ()),
    "boolean": (("skia-pathops", "uharfbuzz"), ()),
    "image-processing": (("Pillow", "numpy"), ()),
}


@dataclass(frozen=True)
class DependencyIssue:
    """One missing or incompatible dependency finding."""

    package: str
    required_version: str | None
    installed_version: str | None
    reason: str
    required_by: tuple[str, ...]
    note: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "package": self.package,
            "required_version": self.required_version,
            "installed_version": self.installed_version,
            "reason": self.reason,
            "required_by": list(self.required_by),
            **({"note": self.note} if self.note else {}),
        }


@dataclass
class PreflightReport:
    """Structured result of an environment preflight check."""

    profile: str
    python_executable: str
    python_version: str
    missing: list[DependencyIssue] = field(default_factory=list)
    incompatible: list[DependencyIssue] = field(default_factory=list)
    advisory: list[DependencyIssue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    install_command: str = ""
    curated_fonts: dict[str, object] | None = None
    font_install_command: str = ""
    preview: dict[str, object] | None = None

    @property
    def ok(self) -> bool:
        return not self.missing and not self.incompatible

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "status": "ok" if self.ok else "blocked",
            "profile": self.profile,
            "python": self.python_executable,
            "python_version": self.python_version,
            "missing": [item.to_dict() for item in self.missing],
            "incompatible": [item.to_dict() for item in self.incompatible],
            "advisory": [item.to_dict() for item in self.advisory],
            "warnings": list(self.warnings),
            "install_command": self.install_command,
        }
        if self.curated_fonts is not None:
            payload["curated_fonts"] = dict(self.curated_fonts)
        if self.preview is not None:
            payload["preview"] = self.preview
        if self.font_install_command:
            payload["font_install_command"] = self.font_install_command
        return payload


class EnvironmentPreflightError(RuntimeError):
    """Raised when a required environment preflight check fails."""

    def __init__(self, report: PreflightReport) -> None:
        super().__init__(format_report(report))
        self.report = report


def active_python_path() -> str:
    """Return the active Python executable path without resolving venv symlinks."""
    return sys.executable or "python3"


def format_cli_command(argv: Sequence[str], *, platform: str | None = None) -> str:
    """Quote a runnable CLI command for the host shell (POSIX shlex, Windows list2cmdline)."""
    target_platform = platform if platform is not None else sys.platform
    if target_platform.startswith("win") or target_platform == "nt":
        return subprocess.list2cmdline(list(argv))
    return shlex.join(argv)


_PEP440_BASIC_RE = re.compile(
    r"^\s*"
    r"(?:(?P<epoch>\d+)!)?"
    r"(?P<release>\d+(?:\.\d+)*)"
    r"(?:[-_.]?(?P<pre_l>a|alpha|b|beta|c|rc|pre|preview)[-_.]?(?P<pre_n>\d+)?)?"
    r"(?:[-_.]?(?:post|rev|r)[-_.]?(?P<post_n>\d+))?"
    r"(?:[-_.]?dev[-_.]?(?P<dev_n>\d+))?"
    r"(?:\+[A-Za-z0-9._-]+)?"
    r"\s*$",
    re.IGNORECASE,
)
_PRE_RANK = {
    "a": 0, "alpha": 0,
    "b": 1, "beta": 1,
    "c": 2, "rc": 2, "pre": 2, "preview": 2,
}


def _parse_pep440_basic(raw: str) -> tuple[int, tuple[int, ...], int, int, int, int, int, int, int] | None:
    match = _PEP440_BASIC_RE.fullmatch(raw or "")
    if not match:
        return None
    epoch = int(match.group("epoch") or 0)
    release = tuple(int(part) for part in match.group("release").split("."))
    pre_l = (match.group("pre_l") or "").lower()
    pre_n = int(match.group("pre_n") or 0) if pre_l else 0
    has_post = match.group("post_n") is not None
    post_n = int(match.group("post_n") or 0)
    has_dev = match.group("dev_n") is not None
    dev_n = int(match.group("dev_n") or 0)
    if pre_l:
        stage = -1
        pre_rank = _PRE_RANK[pre_l]
    elif has_post:
        stage = 1
        pre_rank = 0
    elif has_dev:
        stage = -2
        pre_rank = 0
    else:
        stage = 0
        pre_rank = 0
    post_flag = 1 if has_post else 0
    dev_flag = -1 if has_dev else 0
    return (epoch, release, stage, pre_rank, pre_n, post_flag, post_n, dev_flag, dev_n)


def _version_satisfies_min(installed: str, minimum: str) -> bool | None:
    """Return True/False for PEP 440 comparison, or None if version cannot be verified."""
    try:
        from packaging.version import InvalidVersion, Version  # type: ignore

        try:
            return Version(installed) >= Version(minimum)
        except InvalidVersion:
            return None
    except ImportError:
        pass
    inst = _parse_pep440_basic(installed)
    req = _parse_pep440_basic(minimum)
    if inst is None or req is None:
        return None
    max_len = max(len(inst[1]), len(req[1]))
    inst_norm = (inst[0], inst[1] + (0,) * (max_len - len(inst[1])), *inst[2:])
    req_norm = (req[0], req[1] + (0,) * (max_len - len(req[1])), *req[2:])
    return inst_norm >= req_norm


def _marker_matches(marker: str, py_ver: tuple[int, int]) -> bool:
    text = marker.strip()
    if not text:
        return True
    match = re.fullmatch(
        r'python_version\s*(>=|<=|>|<|==|!=)\s*["\'](\d+(?:\.\d+)?)["\']',
        text,
    )
    if not match:
        return True
    op, rhs_raw = match.groups()
    parts = [int(p) for p in rhs_raw.split(".")]
    rhs = (parts[0], parts[1] if len(parts) > 1 else 0)
    ops = {
        ">=": py_ver >= rhs,
        "<=": py_ver <= rhs,
        ">": py_ver > rhs,
        "<": py_ver < rhs,
        "==": py_ver == rhs,
        "!=": py_ver != rhs,
    }
    return ops[op]


def parse_requirements(
    requirements_path: Path = _REQUIREMENTS_PATH,
    *,
    python_version: tuple[int, int] | None = None,
) -> dict[str, tuple[str, str | None]]:
    """Read active dist requirements from requirements.txt keyed by lowercase name."""
    py_ver = python_version or (sys.version_info.major, sys.version_info.minor)
    parsed: dict[str, tuple[str, str | None]] = {}
    if not requirements_path.is_file():
        return parsed
    for raw_line in requirements_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        req_part, _, marker = line.partition(";")
        if marker and not _marker_matches(marker, py_ver):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)(?:\s*>=\s*([^\s,;]+))?", req_part.strip())
        if not match:
            continue
        dist_name, min_ver = match.group(1), match.group(2)
        parsed[dist_name.lower()] = (dist_name, min_ver)
    return parsed


def _is_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _expand_source_inputs(sources: Iterable[str]) -> list[str]:
    expanded: list[str] = []
    for item in sources:
        if _is_url(item):
            expanded.append(item)
            continue
        path = Path(item)
        if path.is_dir():
            for child in sorted(path.iterdir()):
                if child.is_file():
                    expanded.append(str(child))
        else:
            expanded.append(item)
    return expanded


def _requirements_for_sources(
    sources: Iterable[str],
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    required: dict[str, list[str]] = {}
    advisory: dict[str, list[str]] = {}

    def add(bucket: dict[str, list[str]], dist: str, reason: str) -> None:
        bucket.setdefault(dist.lower(), [])
        if reason not in bucket[dist.lower()]:
            bucket[dist.lower()].append(reason)

    def add_for_suffix(suffix: str, label: str) -> None:
        if suffix in _PDF_SUFFIXES:
            add(required, "PyMuPDF", label)
        elif suffix in _DOCX_SUFFIXES:
            add(required, "mammoth", label)
        elif suffix in _HTML_SUFFIXES:
            add(required, "markdownify", label)
            add(required, "beautifulsoup4", label)
            add(required, "requests", label)
        elif suffix in _EPUB_SUFFIXES:
            add(required, "ebooklib", label)
            add(required, "markdownify", label)
            add(required, "beautifulsoup4", label)
        elif suffix in _IPYNB_SUFFIXES:
            add(required, "nbconvert", label)
        elif suffix in _EXCEL_SUFFIXES:
            add(required, "openpyxl", label)
        elif suffix in _PPTX_SUFFIXES:
            add(required, "python-pptx", label)

    for item in _expand_source_inputs(sources):
        if _is_url(item):
            parsed = urlparse(item)
            host = (parsed.hostname or "").lower()
            reason = f"source URL ({host or 'web'})"
            add(required, "requests", reason)
            add(required, "beautifulsoup4", reason)
            if any(host == key or host.endswith("." + key) for key in _WECHAT_HOSTS):
                add(advisory, "curl_cffi", f"WeChat TLS fingerprint ({host})")
            else:
                add(advisory, "curl_cffi", reason)
            url_suffix = Path(parsed.path).suffix.lower()
            if url_suffix and url_suffix not in _HTML_SUFFIXES:
                add_for_suffix(url_suffix, f"remote source ({url_suffix})")
            continue
        suffix = Path(item).suffix.lower()
        label = f"source ({suffix})" if suffix else "source"
        add_for_suffix(suffix, label)
    return required, advisory


def _probe_package(
    dist_key: str,
    min_version: str | None,
    reasons: tuple[str, ...],
    *,
    version_getter: Callable[[str], str] = importlib.metadata.version,
    importer: Callable[[str], object] = importlib.import_module,
) -> tuple[str, DependencyIssue | None]:
    """Return ('ok'|'missing'|'incompatible', issue_or_None) for one package."""
    spec = _PACKAGE_SPECS.get(dist_key)
    display_name = spec.dist_name if spec else dist_key
    import_name = spec.import_name if spec else dist_key.replace("-", "_")
    note = spec.note if spec else ""

    installed_version: str | None = None
    try:
        installed_version = version_getter(display_name)
    except importlib.metadata.PackageNotFoundError:
        installed_version = None

    import_candidates = (import_name, *(spec.fallback_imports if spec else ()))
    module = None
    last_import_err: ImportError | None = None
    for candidate in import_candidates:
        try:
            module = importer(candidate)
            last_import_err = None
            break
        except ImportError as exc:
            last_import_err = exc
        except Exception as exc:
            return (
                "incompatible",
                DependencyIssue(
                    package=display_name,
                    required_version=f">={min_version}" if min_version else None,
                    installed_version=installed_version,
                    reason=f"failed to load '{candidate}': {exc}",
                    required_by=reasons,
                    note=note,
                ),
            )
    if last_import_err is not None:
        if installed_version is not None:
            return (
                "incompatible",
                DependencyIssue(
                    package=display_name,
                    required_version=f">={min_version}" if min_version else None,
                    installed_version=installed_version,
                    reason=f"installed distribution failed to import '{import_name}': {last_import_err}",
                    required_by=reasons,
                    note=note,
                ),
            )
        return (
            "missing",
            DependencyIssue(
                package=display_name,
                required_version=f">={min_version}" if min_version else None,
                installed_version=None,
                reason=f"module '{import_name}' not installed",
                required_by=reasons,
                note=note,
            ),
        )

    if min_version:
        if not installed_version:
            return (
                "incompatible",
                DependencyIssue(
                    package=display_name,
                    required_version=f">={min_version}",
                    installed_version=None,
                    reason=(
                        f"module '{import_name}' imported, but distribution metadata is missing; "
                        f"cannot verify required version >={min_version}"
                    ),
                    required_by=reasons,
                    note=note,
                ),
            )
        satisfied = _version_satisfies_min(installed_version, min_version)
        if satisfied is None:
            return (
                "incompatible",
                DependencyIssue(
                    package=display_name,
                    required_version=f">={min_version}",
                    installed_version=installed_version,
                    reason=(
                        f"cannot verify installed version {installed_version!r} "
                        f"against required >={min_version}"
                    ),
                    required_by=reasons,
                    note=note,
                ),
            )
        if not satisfied:
            return (
                "incompatible",
                DependencyIssue(
                    package=display_name,
                    required_version=f">={min_version}",
                    installed_version=installed_version,
                    reason=f"installed version {installed_version} is older than required >={min_version}",
                    required_by=reasons,
                    note=note,
                ),
            )

    if spec and spec.api_check is not None:
        api_error = spec.api_check(module)
        if api_error:
            return (
                "incompatible",
                DependencyIssue(
                    package=display_name,
                    required_version=f">={min_version}" if min_version else None,
                    installed_version=installed_version,
                    reason=api_error,
                    required_by=reasons,
                    note=note,
                ),
            )

    return ("ok", None)


def resolve_pdf_reference_backend(pymupdf_available: bool) -> str | None:
    """Choose a visual PDF backend without relaxing content conversion requirements."""
    if pymupdf_available:
        return "pymupdf"
    if shutil.which("pdfinfo") and shutil.which("pdftoppm"):
        return "poppler"
    return None


_PREVIEW_REQUIREMENTS = {"pptx-preview", "powerpoint-preview", "impress-odp"}


def _check_preview(report: PreflightReport, required: set[str], pymupdf: bool) -> None:
    """Separate desktop installation, PNG rendering and optional PDF/ODP checks."""
    caps = renderers.probe_preview_capabilities(pymupdf_available=pymupdf)
    requested = "powerpoint" if "powerpoint-preview" in required else "auto"
    try:
        plan = renderers.select_preview_backend(caps, requested)
    except RuntimeError as exc:
        plan = renderers.PreviewPlan(None, str(exc))
    report.preview = {
        "backend": plan.backend, "rasterizer": caps.rasterizer,
        "available": bool(plan.backend and caps.rasterizer),
        "powerpoint_installed": caps.powerpoint, "powershell": bool(caps.powershell),
        "impress_odp": bool(caps.soffice), "pdf_audit": caps.pymupdf, "pdf_bookmarks": caps.pymupdf,
    }

    def unavailable(cap: str, reason: str) -> None:
        if cap in required:
            report.missing.append(DependencyIssue(cap, None, None, reason, (cap,), note=reason))
        else:
            report.warnings.append(reason)

    preview = "powerpoint-preview" if requested == "powerpoint" else "pptx-preview"
    if not plan.backend:
        unavailable(preview, f"{plan.reason} Rendered previews and PDF delivery are unavailable.")
    elif not caps.rasterizer:
        unavailable(preview, "PPTX preview needs pdftoppm or PyMuPDF. Install one or use --skip-preview.")
    elif not caps.pymupdf:
        report.warnings.append("Install PyMuPDF for PDF text checks and bookmark generation.")
    if not caps.soffice:
        unavailable("impress-odp", "Impress ODP checks are unavailable. Install LibreOffice Impress to enable them.")


def _probe_curated_fonts(py_exec: str) -> dict[str, object]:
    """Read-only offline check of curated OFL font cache and user installation."""
    import font_assets
    from font_resolver import load_font_catalog

    font_cmd = format_cli_command([py_exec, (_SCRIPTS_DIR / "font_assets.py").as_posix(), "install"])
    entries = [
        entry for entry in load_font_catalog().values()
        if entry.get("availability") == "curated-ofl" and entry.get("license") == "OFL-1.1"
    ]
    total = len(entries)
    try:
        cache_dir = font_assets.font_cache_dir()
    except ValueError:
        cache_dir = None
    try:
        dest_dir = font_assets.user_font_dir().expanduser()
    except RuntimeError:
        dest_dir = None

    cached = 0
    installed = 0
    missing_cached: list[str] = []
    missing_installed: list[str] = []
    for entry in entries:
        filename = entry["filename"]
        if cache_dir is not None and font_assets.verify_font_file(cache_dir / filename, entry):
            cached += 1
        else:
            missing_cached.append(entry["id"])
        if dest_dir is not None and font_assets.verify_font_file(dest_dir / filename, entry):
            installed += 1
        else:
            missing_installed.append(entry["id"])

    return {
        "total": total,
        "cached": cached,
        "installed": installed,
        "missing_cached": missing_cached,
        "missing_installed": missing_installed,
        "dest_dir": str(dest_dir) if dest_dir is not None else "",
        "install_command": font_cmd,
    }


def check_environment(
    *,
    profile: str | None = "quick",
    sources: Iterable[str] = (),
    capabilities: Iterable[str] = (),
    check_all: bool = False,
    requirements_path: Path = _REQUIREMENTS_PATH,
    version_getter: Callable[[str], str] = importlib.metadata.version,
    importer: Callable[[str], object] = importlib.import_module,
    font_probe: Callable[[str], dict[str, object]] | None = None,
) -> PreflightReport:
    """Evaluate active Python interpreter against profile and task dependencies."""
    if not check_all and profile is not None and profile not in PROFILES:
        raise ValueError(f"Unsupported profile: {profile!r} (choose from {', '.join(PROFILES)})")
    capabilities = tuple(capabilities)
    for cap in capabilities:
        if cap not in CAPABILITIES:
            raise ValueError(f"Unsupported capability: {cap!r} (choose from {', '.join(sorted(CAPABILITIES))})")

    py_exec = active_python_path()
    py_ver_str = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_minor = (sys.version_info.major, sys.version_info.minor)
    install_cmd = format_cli_command([py_exec, "-m", "pip", "install", "-r", requirements_path.as_posix()])

    report = PreflightReport(
        profile="all" if check_all else (profile or "sources"),
        python_executable=py_exec,
        python_version=py_ver_str,
        install_command=install_cmd,
    )

    if not requirements_path.is_file():
        report.incompatible.append(
            DependencyIssue(
                package="requirements.txt",
                required_version=None,
                installed_version=None,
                reason=f"requirements manifest not found: {requirements_path}",
                required_by=(report.profile,),
            )
        )
        return report

    if py_minor < _MIN_PYTHON:
        report.incompatible.append(
            DependencyIssue(
                package="python",
                required_version=f">={_MIN_PYTHON[0]}.{_MIN_PYTHON[1]}",
                installed_version=py_ver_str,
                reason=f"Python {py_ver_str} is below minimum {_MIN_PYTHON[0]}.{_MIN_PYTHON[1]}",
                required_by=(report.profile,),
            )
        )
    elif py_minor > _MAX_TESTED_PYTHON:
        report.warnings.append(
            f"Python {py_ver_str} is newer than the tested range "
            f"({_MIN_PYTHON[0]}.{_MIN_PYTHON[1]}-{_MAX_TESTED_PYTHON[0]}.{_MAX_TESTED_PYTHON[1]})"
        )

    req_map = parse_requirements(requirements_path, python_version=py_minor)
    required_map: dict[str, list[str]] = {}
    advisory_map: dict[str, list[str]] = {}

    def add_req(bucket: dict[str, list[str]], dist_name: str, reason: str) -> None:
        key = dist_name.lower()
        bucket.setdefault(key, [])
        if reason not in bucket[key]:
            bucket[key].append(reason)

    if check_all:
        for key, (dist_name, _) in req_map.items():
            add_req(required_map, dist_name, "all")
        add_req(required_map, "lxml", "all")
    elif profile is not None:
        prof_req, prof_adv = PROFILES[profile]
        for dist_name in prof_req:
            add_req(required_map, dist_name, profile)
        for dist_name in prof_adv:
            add_req(advisory_map, dist_name, profile)

    for cap in capabilities:
        cap_req, cap_adv = CAPABILITIES[cap]
        for dist_name in cap_req:
            add_req(required_map, dist_name, cap)
        for dist_name in cap_adv:
            add_req(advisory_map, dist_name, cap)

    src_req, src_adv = _requirements_for_sources(sources)
    for key, reasons in src_req.items():
        for reason in reasons:
            add_req(required_map, key, reason)
    for key, reasons in src_adv.items():
        for reason in reasons:
            add_req(advisory_map, key, reason)

    pymupdf_available = None
    for key, reasons in required_map.items():
        min_ver = req_map[key][1] if key in req_map else None
        status, issue = _probe_package(
            key, min_ver, tuple(reasons), version_getter=version_getter, importer=importer,
        )
        if key == "pymupdf":
            pymupdf_available = status == "ok"
        # Any additional requirement (content PDF, --require pdf, --all) stays strict.
        if key == "pymupdf" and reasons == ["pdf-reference"]:
            backend = resolve_pdf_reference_backend(status == "ok")
            if backend == "poppler":
                report.warnings.append(
                    "PyMuPDF is missing or incompatible. Using Poppler (pdfinfo + pdftoppm) "
                    "for raster-only PDF references without vector or text paint statistics."
                )
                continue
            if backend is None and issue is not None:
                hint = "PDF references need PyMuPDF or both Poppler tools (pdfinfo and pdftoppm)."
                if status == "missing":
                    issue = replace(issue, note=hint)
                else:
                    issue = replace(issue, reason=f"{issue.reason}. {hint}")
        if status == "missing" and issue is not None:
            report.missing.append(issue)
        elif status == "incompatible" and issue is not None:
            report.incompatible.append(issue)

    for key, reasons in advisory_map.items():
        if key in required_map:
            continue
        min_ver = req_map[key][1] if key in req_map else None
        status, issue = _probe_package(
            key, min_ver, tuple(reasons), version_getter=version_getter, importer=importer,
        )
        if status != "ok" and issue is not None:
            report.advisory.append(issue)

    required_preview = _PREVIEW_REQUIREMENTS.intersection(capabilities)
    if required_preview or (not check_all and profile in {"quick", "guided", "beautify", "image-to-pptx"}):
        if pymupdf_available is None:
            min_ver = req_map["pymupdf"][1] if "pymupdf" in req_map else None
            pymupdf_status, _ = _probe_package(
                "pymupdf", min_ver, ("quick-verify preview",),
                version_getter=version_getter, importer=importer,
            )
            pymupdf_available = pymupdf_status == "ok"
        _check_preview(report, required_preview, pymupdf_available)

    if check_all or profile in {"quick", "guided", "beautify", "image-to-pptx"} or "fonts" in capabilities:
        probe_fn = font_probe or _probe_curated_fonts
        font_status = probe_fn(py_exec)
        report.curated_fonts = font_status
        font_install_cmd = str(font_status.get("install_command") or "")
        report.font_install_command = font_install_cmd
        total_fonts = int(font_status.get("total", 0))
        cached_fonts = int(font_status.get("cached", 0))
        installed_fonts = int(font_status.get("installed", 0))
        if total_fonts > 0 and installed_fonts < total_fonts:
            if "fonts" in capabilities:
                report.missing.append(
                    DependencyIssue(
                        package="curated-ofl-fonts",
                        required_version=f"{total_fonts} verified OFL TTFs",
                        installed_version=f"{installed_fonts}/{total_fonts} installed ({cached_fonts}/{total_fonts} cached)",
                        reason=f"curated OFL fonts are incomplete ({installed_fonts}/{total_fonts} installed locally)",
                        required_by=("fonts",),
                        note=f"Run: {font_install_cmd}" if font_install_cmd else "",
                    )
                )
            elif cached_fonts >= total_fonts:
                report.warnings.append(
                    f"Curated OFL fonts: {installed_fonts}/{total_fonts} installed locally "
                    f"({cached_fonts}/{total_fonts} cached). PPTX export still embeds EOT subsets; "
                    f"run '{font_install_cmd}' for 1:1 local SVG and Office parity."
                )
            else:
                report.warnings.append(
                    f"Curated OFL fonts: {installed_fonts}/{total_fonts} installed locally "
                    f"({cached_fonts}/{total_fonts} cached). Run '{font_install_cmd}' "
                    "(recommended alongside pip install) for 1:1 SVG/Office preview and offline EOT embedding."
                )

    return report


def format_report(report: PreflightReport) -> str:
    """Format a compact, actionable human-readable preflight summary."""
    lines: list[str] = []
    if report.ok:
        lines.append(f"[OK] PPT Master environment ready (profile={report.profile})")
        lines.append(f"Python: {report.python_executable} ({report.python_version})")
        if report.preview and report.preview["available"]:
            lines.append(f"[OK] PPTX preview: {report.preview['backend']} + {report.preview['rasterizer']}")
            if report.preview["backend"] == "powerpoint":
                lines.append("[INFO] PowerPoint desktop automation has not been started or verified.")
        for warning in report.warnings:
            lines.append(f"[WARN] {warning}")
        if report.advisory:
            lines.append("Optional capabilities unavailable:")
            for item in report.advisory:
                detail = f" ({item.note})" if item.note else ""
                lines.append(f"  - {item.package}: {item.reason}{detail}")
        return "\n".join(lines)

    lines.append(f"[BLOCKED] PPT Master environment is incomplete (profile={report.profile})")
    lines.append(f"Python: {report.python_executable} ({report.python_version})")
    if report.missing:
        lines.append("Missing:")
        for item in report.missing:
            ver = f" {item.required_version}" if item.required_version else ""
            by = ", ".join(item.required_by)
            note = f" — {item.note}" if item.note else ""
            lines.append(f"  - {item.package}{ver} [required by: {by}]{note}")
    if report.incompatible:
        lines.append("Incompatible:")
        for item in report.incompatible:
            ver = f" {item.required_version}" if item.required_version else ""
            by = ", ".join(item.required_by)
            lines.append(f"  - {item.package}{ver}: {item.reason} [required by: {by}]")
    if report.advisory:
        lines.append("Optional capabilities also unavailable:")
        for item in report.advisory:
            lines.append(f"  - {item.package}: {item.reason}")
    has_python_issues = any(
        item.package != "curated-ofl-fonts" and item.package not in _PREVIEW_REQUIREMENTS
        for item in (*report.missing, *report.incompatible)
    )
    has_font_issues = any(item.package == "curated-ofl-fonts" for item in report.missing)
    if has_python_issues or has_font_issues:
        lines.append("Fix:")
    if has_python_issues:
        lines.append(
            "  Verify you are invoking the intended virtual environment Python, or install dependencies:"
        )
        lines.append(f"  {report.install_command}")
    if has_font_issues and report.font_install_command:
        lines.append("  Install the curated OFL fonts for this user:")
        lines.append(f"  {report.font_install_command}")
    lines.append("No project files were created. No packages were installed.")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify required Python dependencies before starting a PPT Master workflow.",
    )
    parser.add_argument(
        "--profile",
        choices=tuple(PROFILES.keys()),
        default="quick",
        help="Workflow profile to verify (default: quick).",
    )
    parser.add_argument(
        "--source",
        action="append",
        default=[],
        metavar="PATH_OR_URL",
        help="Source file, directory, or URL to include converter requirements for (repeatable).",
    )
    parser.add_argument(
        "--require",
        action="append",
        default=[],
        choices=tuple(sorted(CAPABILITIES.keys())),
        help="Additional workflow capability required for this run (repeatable).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Verify every active package in skills/ppt-master/requirements.txt.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit compact machine-readable JSON.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    report = check_environment(
        profile=args.profile,
        sources=args.source,
        capabilities=args.require,
        check_all=args.all,
    )
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False))
    else:
        stream = sys.stdout if report.ok else sys.stderr
        print(format_report(report), file=stream)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
