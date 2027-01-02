#!/usr/bin/env python3
"""
PPT Master - Preview Renderer Discovery

Inspect local installations without starting desktop Office or a shell.

Usage:
    Import probe_preview_capabilities and select_preview_backend.

Examples:
    plan = select_preview_backend(probe_preview_capabilities(), "auto")

Dependencies:
    Standard library only.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

BACKENDS = ("auto", "libreoffice", "powerpoint")


class PreviewError(RuntimeError):
    """Attach a stable code and stage for JSON callers."""

    def __init__(self, message: str, error_code: str = "renderer_not_found", stage: str = "probe") -> None:
        super().__init__(message)
        self.error_code = error_code
        self.stage = stage


@dataclass(frozen=True)
class PreviewCapabilities:
    platform: str
    soffice: str | None = None
    powerpoint: bool = False
    powershell: str | None = None
    pdftoppm: str | None = None
    pymupdf: bool = False

    @property
    def rasterizer(self) -> str | None:
        return "pdftoppm" if self.pdftoppm else "pymupdf" if self.pymupdf else None


@dataclass(frozen=True)
class PreviewPlan:
    backend: str | None
    reason: str = ""

    @property
    def supports_impress_odp(self) -> bool:
        return self.backend == "libreoffice"


def find_soffice() -> str | None:
    """Prefer PATH, then check the platform's standard LibreOffice installs."""
    executable = shutil.which("soffice") or shutil.which("libreoffice")
    if executable:
        return executable
    candidates = []
    if sys.platform == "darwin":
        binary = "Applications/LibreOffice.app/Contents/MacOS/soffice"
        candidates = [Path("/") / binary, Path.home() / binary]
    elif sys.platform == "win32":
        for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            root = os.environ.get(name, "").strip()
            if root:
                base = Path(root) / "Programs" if name == "LOCALAPPDATA" else Path(root)
                candidates.append(base / "LibreOffice/program/soffice.exe")
    return next((str(path) for path in candidates if path.is_file()), None)


def find_powershell() -> str | None:
    """Resolve Windows PowerShell in the system directory, never the working directory."""
    if sys.platform != "win32":
        return None
    root = Path(os.environ.get("SystemRoot") or r"C:\Windows")
    return shutil.which(str(root / "System32/WindowsPowerShell/v1.0/powershell.exe"))


def powerpoint_registered() -> bool:
    """Verify the ProgID and local executable in either COM registry view."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
    except ImportError:
        return False

    def read(key: str, view: int) -> str:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, key, 0, winreg.KEY_READ | view) as handle:
            value, kind = winreg.QueryValueEx(handle, None)
            if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) or not isinstance(value, str):
                raise ValueError("Invalid COM registration")
            return os.path.expandvars(value.strip())

    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            clsid = UUID(read(r"PowerPoint.Application\CLSID", view))
            command = read(rf"CLSID\{{{str(clsid).upper()}}}\LocalServer32", view)
            match = re.match(r'(?i)(?:"([^"]+)"|(.+?\.exe))(?=\s|$)', command)
            if match:
                path = Path(match[1] or match[2])
                if (path.is_absolute() and not str(path).startswith("\\\\")
                        and path.name.lower() == "powerpnt.exe" and path.is_file()):
                    return True
        except (OSError, ValueError):
            continue
    return False


def probe_preview_capabilities(*, pymupdf_available: bool | None = None) -> PreviewCapabilities:
    """Use the caller's verified PDF import when available, otherwise inspect module specs."""
    if pymupdf_available is None:
        pymupdf_available = any(importlib.util.find_spec(name) is not None for name in ("pymupdf", "fitz"))
    return PreviewCapabilities(
        platform=sys.platform, soffice=find_soffice(), powerpoint=powerpoint_registered(),
        powershell=find_powershell(), pdftoppm=shutil.which("pdftoppm"), pymupdf=pymupdf_available,
    )


def select_preview_backend(
    capabilities: PreviewCapabilities, requested: str, *,
    require_odp: bool = False, allow_desktop_automation: bool = True,
) -> PreviewPlan:
    """Select once before rendering. Only an optional automatic request may skip."""
    if requested not in BACKENDS:
        raise ValueError(f"Unknown preview backend: {requested}")
    if require_odp and requested == "powerpoint":
        raise ValueError("--odp requires LibreOffice Impress and conflicts with --backend powerpoint.")
    if requested != "powerpoint" and capabilities.soffice:
        return PreviewPlan("libreoffice")
    install = "Install LibreOffice Impress and add soffice or libreoffice to PATH."
    if requested == "libreoffice" or require_odp:
        raise PreviewError(("--odp requires LibreOffice Impress. " if require_odp else "") + install)
    if capabilities.platform != "win32":
        reason = "PowerPoint preview requires Windows desktop PowerPoint."
    elif not allow_desktop_automation:
        reason = "Desktop automation is disabled."
    elif not capabilities.powerpoint:
        reason = "Install or repair Microsoft PowerPoint desktop on Windows."
    elif not capabilities.powershell:
        reason = "Windows PowerShell (powershell.exe) is unavailable."
    else:
        return PreviewPlan("powerpoint")
    if requested == "powerpoint":
        raise PreviewError(reason)
    return PreviewPlan(None, f"No supported PPTX renderer. {install} {reason}")
