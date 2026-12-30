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
import json
import re
import shlex
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlparse

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402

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
    required = ("Path", "PathOp", "PathVerb", "op", "simplify")
    missing = [name for name in required if not hasattr(module, name)]
    if missing:
        return f"incompatible skia-pathops (missing: {', '.join(missing)})"
    return None


def _check_google_genai_api(module: object) -> str | None:
    if sys.version_info < (3, 11):
        return None
    types_mod = getattr(module, "types", None)
    image_config = getattr(types_mod, "ImageConfig", None)
    fields = getattr(image_config, "model_fields", None)
    if fields is not None and "background" not in fields:
        return "google-genai ImageConfig lacks 'background' support (upgrade to >=3.8.0)"
    return None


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
}

_L1_CORE = ("python-pptx", "Pillow", "XlsxWriter", "lxml")
_L2_GENERATE = ("skia-pathops", "uharfbuzz", "numpy")

PROFILES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "quick": ((*_L1_CORE, *_L2_GENERATE), ("flask", "requests")),
    "guided": ((*_L1_CORE, *_L2_GENERATE), ("flask", "requests")),
    "beautify": ((*_L1_CORE, *_L2_GENERATE), ("flask",)),
    "image-to-pptx": ((*_L1_CORE, *_L2_GENERATE), ()),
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
    "docx": (("mammoth",), ()),
    "html": (("markdownify", "beautifulsoup4", "requests"), ()),
    "epub": (("ebooklib", "markdownify", "beautifulsoup4"), ()),
    "ipynb": (("nbconvert",), ()),
    "excel": (("openpyxl",), ()),
    "template": (("PyYAML",), ()),
    "gemini": (("google-genai",), ()),
    "openai-image": (("requests",), ()),
    "edge-tts": (("edge-tts",), ()),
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

    @property
    def ok(self) -> bool:
        return not self.missing and not self.incompatible

    def to_dict(self) -> dict[str, object]:
        return {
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


def active_python_path() -> str:
    """Return the active Python executable path without resolving venv symlinks."""
    return sys.executable or "python3"


def _parse_version_tuple(raw: str) -> tuple[int, ...]:
    match = re.match(r"^\s*(\d+(?:\.\d+)*)", raw or "")
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def _version_satisfies_min(installed: str, minimum: str) -> bool:
    try:
        from packaging.version import Version  # type: ignore

        return Version(installed) >= Version(minimum)
    except Exception:
        inst = _parse_version_tuple(installed)
        req = _parse_version_tuple(minimum)
        if not inst or not req:
            return True
        length = max(len(inst), len(req))
        return inst + (0,) * (length - len(inst)) >= req + (0,) * (length - len(req))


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

    for item in _expand_source_inputs(sources):
        if _is_url(item):
            host = urlparse(item).netloc.lower()
            reason = f"source URL ({host or 'web'})"
            add(required, "requests", reason)
            add(required, "beautifulsoup4", reason)
            if any(key in host for key in _WECHAT_HOSTS):
                add(advisory, "curl_cffi", f"WeChat TLS fingerprint ({host})")
            else:
                add(advisory, "curl_cffi", reason)
            continue
        suffix = Path(item).suffix.lower()
        label = f"source ({suffix})" if suffix else "source"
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

    if min_version and installed_version and not _version_satisfies_min(installed_version, min_version):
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


def check_environment(
    *,
    profile: str = "quick",
    sources: Iterable[str] = (),
    capabilities: Iterable[str] = (),
    check_all: bool = False,
    requirements_path: Path = _REQUIREMENTS_PATH,
    version_getter: Callable[[str], str] = importlib.metadata.version,
    importer: Callable[[str], object] = importlib.import_module,
) -> PreflightReport:
    """Evaluate active Python interpreter against profile and task dependencies."""
    if not check_all and profile not in PROFILES:
        raise ValueError(f"Unsupported profile: {profile!r} (choose from {', '.join(PROFILES)})")
    for cap in capabilities:
        if cap not in CAPABILITIES:
            raise ValueError(f"Unsupported capability: {cap!r} (choose from {', '.join(sorted(CAPABILITIES))})")

    py_exec = active_python_path()
    py_ver_str = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_minor = (sys.version_info.major, sys.version_info.minor)
    install_cmd = shlex.join([py_exec, "-m", "pip", "install", "-r", requirements_path.as_posix()])

    report = PreflightReport(
        profile="all" if check_all else profile,
        python_executable=py_exec,
        python_version=py_ver_str,
        install_command=install_cmd,
    )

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
    else:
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

    for key, reasons in required_map.items():
        min_ver = req_map[key][1] if key in req_map else None
        status, issue = _probe_package(
            key, min_ver, tuple(reasons), version_getter=version_getter, importer=importer,
        )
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

    return report


def format_report(report: PreflightReport) -> str:
    """Format a compact, actionable human-readable preflight summary."""
    lines: list[str] = []
    if report.ok:
        lines.append(f"[OK] PPT Master environment ready (profile={report.profile})")
        lines.append(f"Python: {report.python_executable} ({report.python_version})")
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
    lines.append("Fix:")
    lines.append(
        "  Verify you are invoking the intended virtual environment Python, or install dependencies:"
    )
    lines.append(f"  {report.install_command}")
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
