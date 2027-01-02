#!/usr/bin/env python3
"""
PPT Master - Windows PowerPoint Export

Run one bounded PowerShell COM worker for preview PDFs or diagnostic PNGs.

Usage:
    Import export_powerpoint_pdf or export_powerpoint_pngs.

Examples:
    metadata = export_powerpoint_pdf(pptx, work / "preview.pdf")

Dependencies:
    Windows PowerShell and desktop PowerPoint. Optional PyMuPDF for PDF
    validation and Pillow for the diagnostic slide export.
"""

from __future__ import annotations

import base64
import json
import mmap
import os
import re
import subprocess
import sys
from pathlib import Path

from .renderers import PreviewError, find_powershell


# Keep the mutex and environment names shared with the original diff worker.
_EXPORT_SCRIPT = r"""
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$inputPath = $env:PPT_MASTER_DIFF_INPUT
$outputPath = $env:PPT_MASTER_DIFF_OUTPUT
$isPdf = $env:PPT_MASTER_DIFF_FORMAT -eq "pdf"
$timeout = [int]$env:PPT_MASTER_DIFF_TIMEOUT
$deadline = [DateTime]::UtcNow.AddSeconds($timeout)
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId

function Release-ComObject($instance) {
    if ($null -ne $instance) {
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($instance)
    }
}

function Get-OfficeProcesses {
    [Diagnostics.Process]::GetProcessesByName("POWERPNT") | Where-Object { $_.SessionId -eq $session }
}

function Test-EmptyDesktop {
    return ($powerPoint.Windows.Count -eq 0 -and $powerPoint.ProtectedViewWindows.Count -eq 0 -and
            $powerPoint.SlideShowWindows.Count -eq 0 -and $powerPoint.Visible -eq 0)
}

function Test-OwnedProcess {
    $current = @(Get-OfficeProcesses)
    return ($current.Count -eq 1 -and $current[0].Id -eq $serverId -and
            $current[0].StartTime -eq $serverStart -and (Test-EmptyDesktop))
}

function Export-Pdf {
    $method = "ExportAsFixedFormat"
    try {
        # PDF, print quality, slides only, hidden off, all pages. Keep the default IRM and tags.
        $presentation.ExportAsFixedFormat($outputPath, 2, 2, 0, 1, 1, 0, $null, 1)
    } catch {
        # DISP_E_TYPEMISMATCH, BADPARAMCOUNT, PARAMNOTFOUND or PARAMNOTOPTIONAL only.
        $hr = $_.Exception.GetBaseException().HResult
        if ($hr -notin @(0x80020005, 0x8002000E, 0x80020004, 0x8002000F)) { throw }
        if ([IO.File]::Exists($outputPath) -or [DateTime]::UtcNow -ge $deadline) { throw }
        $method = "SaveAs"
        $fallback = [IO.Path]::ChangeExtension($outputPath, "fallback.pdf")
        $presentation.SaveAs($fallback, 32)
        [IO.File]::Move($fallback, $outputPath)
    }
    $result = @{export_method=$method; backend_version=[string]$powerPoint.Version}
    if ($method -eq "SaveAs") { $result.binding_hresult = $hr }
    [Console]::Out.WriteLine(($result | ConvertTo-Json -Compress))
}

function Export-Slides {
    $width = [int]$env:PPT_MASTER_DIFF_WIDTH
    $height = [int]$env:PPT_MASTER_DIFF_HEIGHT
    $slides = $presentation.Slides
    try {
        $count = [int]$slides.Count
        if ($count -lt 1) { throw "PowerPoint returned no slides." }
        for ($i = 1; $i -le $count; $i++) {
            if ([DateTime]::UtcNow -ge $deadline) { throw "Slide export timed out." }
            $slide = $slides.Item($i)
            try {
                $path = [IO.Path]::Combine($outputPath, ("slide-{0:D2}.png" -f $i))
                $slide.Export($path, "PNG", $width, $height)
                if (!(Test-Path -LiteralPath $path) -or (Get-Item -LiteralPath $path).Length -le 0) {
                    throw "Missing PNG for slide $i."
                }
            } finally {
                Release-ComObject $slide
            }
        }
        [Console]::Out.WriteLine($count)
    } finally {
        Release-ComObject $slides
    }
}

if ($null -eq [Type]::GetTypeFromProgID("PowerPoint.Application")) {
    [Console]::Error.WriteLine("Desktop PowerPoint is not registered.")
    exit 3
}

$powerPoint = $presentations = $presentation = $null
$ownsApplication = $ownsPresentation = $locked = $false
$mutex = [Threading.Mutex]::new($false, "Local\PPTMasterPowerPointDiff")
$stage = "startup"
$code = "powerpoint_automation_denied"
try {
    if (![Environment]::UserInteractive -or $session -eq 0) { throw "Use an interactive Windows desktop." }
    if (![IO.File]::Exists($inputPath) -or [IO.Path]::GetExtension($inputPath) -ne ".pptx") {
        throw "Provide an existing .pptx file."
    }
    try {
        $wait = if ($isPdf) { [TimeSpan]::Zero } else { [TimeSpan]::FromSeconds($timeout) }
        $locked = $mutex.WaitOne($wait)
    } catch [Threading.AbandonedMutexException] {
        $locked = $true
    }
    if (!$locked) {
        $code = "powerpoint_busy"
        throw "Another PowerPoint export is still running."
    }
    $existing = @(Get-OfficeProcesses)
    if ($existing.Count -gt 0) {
        $code = "powerpoint_busy"
        if ($isPdf) { throw "PowerPoint is already running. Close it when safe and retry." }
        # Explicit slide diffs may attach, but never create a second instance on a failed ROT lookup.
        $powerPoint = [Runtime.InteropServices.Marshal]::GetActiveObject("PowerPoint.Application")
    } else {
        $started = [DateTime]::UtcNow
        $powerPoint = New-Object -ComObject PowerPoint.Application
        $created = @(Get-OfficeProcesses)
        if ($created.Count -ne 1 -or $created[0].StartTime.ToUniversalTime() -lt $started -or
            !(Test-EmptyDesktop) -or $powerPoint.Presentations.Count -ne 0) {
            $code = "powerpoint_busy"
            throw "Cannot establish a private PowerPoint session. Close PowerPoint when safe and retry."
        }
        $serverId = $created[0].Id
        $serverStart = $created[0].StartTime
        # If the COM launch cannot be confirmed, leave the empty application running.
        try {
            $server = Get-CimInstance Win32_Process -Filter "ProcessId = $serverId" -Property CommandLine
            $ownsApplication = $server.CommandLine -match '(?:^|\s)[/-]Embedding(?:\s|$)'
        } catch {
            $ownsApplication = $false
        }
    }
    $presentations = $powerPoint.Presentations
    $before = $presentations.Count
    for ($i = 1; $i -le $before; $i++) {
        $openDeck = $presentations.Item($i)
        try {
            if ($openDeck.FullName -eq $inputPath) {
                $code = "powerpoint_busy"
                throw "Close the input presentation in PowerPoint and retry."
            }
        } finally {
            Release-ComObject $openDeck
        }
    }
    if ($isPdf -and (!$ownsApplication -or $before -ne 0 -or !(Test-OwnedProcess))) {
        $code = "powerpoint_busy"
        throw "Cannot confirm a private PowerPoint session. Check desktop activity and process access."
    }
    $stage = "open"
    $code = "powerpoint_open_failed"
    $previousSecurity = $powerPoint.AutomationSecurity
    $previousAlerts = $powerPoint.DisplayAlerts
    try {
        if ($isPdf) { $powerPoint.DisplayAlerts = 1 }
        try {
            $powerPoint.AutomationSecurity = 3
            $presentation = $presentations.Open($inputPath, -1, 0, 0)
        } finally {
            $powerPoint.AutomationSecurity = $previousSecurity
        }
        if ($isPdf -and $powerPoint.ProtectedViewWindows.Count -gt 0) {
            $code = "powerpoint_protected_view"
            throw "Cannot export a presentation in Protected View."
        }
        $code = "powerpoint_document_identity_unknown"
        if ($null -eq $presentation -or $presentation.FullName -ne $inputPath -or
            $presentation.ReadOnly -ne -1 -or $presentation.Windows.Count -ne 0 -or
            $presentations.Count -ne ($before + 1)) {
            throw "Cannot verify the newly opened PowerPoint presentation."
        }
        $ownsPresentation = $true
        $stage = "export"
        $code = "powerpoint_export_failed"
        if ($isPdf) { Export-Pdf } else { Export-Slides }
    } finally {
        if ($isPdf) { $powerPoint.DisplayAlerts = $previousAlerts }
    }
} catch {
    $failure = @{error_code=$code; stage=$stage; error=$_.Exception.Message;
                 native_error=$_.Exception.GetBaseException().HResult}
    [Console]::Error.WriteLine(($failure | ConvertTo-Json -Compress))
    exit 1
} finally {
    try {
        if ($ownsPresentation -and $presentation.Windows.Count -eq 0 -and $presentation.ReadOnly -eq -1 -and
            $presentation.FullName -eq $inputPath -and $powerPoint.SlideShowWindows.Count -eq 0) {
            $presentation.Close()
        }
        if ($ownsApplication -and (Test-OwnedProcess) -and $null -ne $presentations -and $presentations.Count -eq 0) {
            $powerPoint.Quit()
        }
    } finally {
        try {
            Release-ComObject $presentation
            Release-ComObject $presentations
            Release-ComObject $powerPoint
        } finally {
            if ($locked) { $mutex.ReleaseMutex() }
            $mutex.Dispose()
        }
    }
}
"""


class PowerPointError(PreviewError):
    """Report the stage of a failed worker without retrying another backend."""

    def __init__(
        self, message: str, error_code: str = "powerpoint_export_failed",
        stage: str = "export", native_error: int | None = None,
    ) -> None:
        super().__init__(message, error_code, stage)
        self.native_error = native_error


class PowerPointUnavailable(PowerPointError):
    """Distinguish missing prerequisites from an attempted export in office-diff."""


def _run_export(
    pptx: Path, output: Path, *, timeout: int, fmt: str, width: int = 0, height: int = 0,
) -> str:
    if sys.platform != "win32":
        raise PowerPointUnavailable("Live export requires Windows desktop PowerPoint.", "renderer_not_found", "probe")
    executable = find_powershell()
    if not executable:
        raise PowerPointUnavailable("Windows PowerShell is unavailable.", "renderer_not_found", "probe")
    if timeout <= 0:
        raise ValueError("Provide a positive PowerPoint timeout.")
    env = os.environ.copy()
    env.update({
        "PPT_MASTER_DIFF_INPUT": str(pptx.resolve()),
        "PPT_MASTER_DIFF_OUTPUT": str(output.resolve()),
        "PPT_MASTER_DIFF_FORMAT": fmt,
        "PPT_MASTER_DIFF_WIDTH": str(width),
        "PPT_MASTER_DIFF_HEIGHT": str(height),
        "PPT_MASTER_DIFF_TIMEOUT": str(timeout),
    })
    encoded = base64.b64encode(_EXPORT_SCRIPT.encode("utf-16-le")).decode("ascii")
    try:
        process = subprocess.run(
            [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-STA",
             "-OutputFormat", "Text", "-EncodedCommand", encoded],
            env=env, shell=False, capture_output=True, encoding="utf-8", errors="replace",
            timeout=timeout if fmt == "pdf" else timeout + 30,
        )
    except subprocess.TimeoutExpired as exc:
        raise PowerPointError(
            "PowerPoint export timed out. PowerPoint may still be running. Check for dialogs before retrying.",
            "powerpoint_timeout",
        ) from exc
    except OSError as exc:
        raise PowerPointError(
            f"Cannot start Windows PowerShell: {exc}", "powerpoint_automation_denied", "startup",
        ) from exc
    if process.returncode == 3:
        raise PowerPointUnavailable(
            process.stderr.strip() or "Desktop PowerPoint is unavailable.", "powerpoint_not_registered", "probe",
        )
    if process.returncode:
        message = process.stderr.strip() or f"PowerShell exited with {process.returncode}."
        try:
            failure = json.loads(message)
        except ValueError:
            failure = None
        if isinstance(failure, dict) and failure.get("error_code"):
            raise PowerPointError(
                failure.get("error") or message, failure["error_code"],
                failure.get("stage", "export"), failure.get("native_error"),
            )
        raise PowerPointError(message)
    return process.stdout.strip()


def _validate_pdf(path: Path) -> None:
    """Reject incomplete and protected exports before any bookmarks or image derivatives."""
    from .pdf import load_pymupdf

    engine = load_pymupdf()
    engine_error = getattr(getattr(engine, "mupdf", None), "FzErrorBase", RuntimeError)
    try:
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError("PDF is missing or empty")
        if engine is not None:
            with engine.open(str(path)) as doc:
                if not doc.is_pdf or doc.is_repaired:
                    raise ValueError("invalid or damaged PDF")
                if (doc.needs_pass or doc.is_encrypted or doc.xref_get_key(-1, "Encrypt")[0] != "null"
                        or doc.get_sigflags() > 0):
                    raise PowerPointError("Cannot preview a protected PowerPoint PDF.", "pdf_protected", "validate")
                if not len(doc):
                    raise ValueError("PDF has no pages")
            return
        # Without PyMuPDF, Poppler will decode every page before publication.
        with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as pdf:
            if pdf[:5] != b"%PDF-":
                raise ValueError("invalid PDF header")
            match = re.search(rb"startxref\s+(\d+)\s+%%EOF\s*\Z", pdf[-4096:])
            xref = int(match[1]) if match else 0
            if xref <= 0 or not re.match(rb"(?:xref|\d+\s+\d+\s+obj)\b", pdf[xref:xref + 64]):
                raise ValueError("invalid PDF trailer")
            if pdf.find(b"/Encrypt") >= 0 or pdf.find(b"/SigFlags") >= 0:
                raise PowerPointError("Cannot preview a protected PowerPoint PDF.", "pdf_protected", "validate")
    except PowerPointError:
        raise
    except (OSError, ValueError, RuntimeError, engine_error) as exc:
        raise PowerPointError(f"Invalid PowerPoint PDF: {exc}", "pdf_invalid", "validate") from exc


def export_powerpoint_pdf(pptx: Path, target: Path, *, timeout: int = 180) -> dict:
    """Export to a fresh staging path and return the actual Office method and version."""
    fallback = target.with_suffix(".fallback.pdf")
    if target.suffix.lower() != ".pdf" or any(path.exists() or path.is_symlink() for path in (target, fallback)):
        raise ValueError("Choose a fresh PowerPoint PDF staging path.")
    raw = _run_export(pptx, target, timeout=timeout, fmt="pdf")
    _validate_pdf(target)
    try:
        metadata = json.loads(raw)
    except ValueError as exc:
        raise PowerPointError("Missing PowerPoint export receipt.") from exc
    if not isinstance(metadata, dict) or metadata.get("export_method") not in {"ExportAsFixedFormat", "SaveAs"}:
        raise PowerPointError("Invalid PowerPoint export receipt.")
    return metadata


def export_powerpoint_pngs(pptx: Path, directory: Path, *, width: int, height: int, timeout: int) -> list[Path]:
    """Export into an empty directory and validate the entire COM slide roster."""
    from PIL import Image

    from slide_roster import sort_slide_paths

    count = int(_run_export(pptx, directory, timeout=timeout, fmt="png", width=width, height=height))
    images = sort_slide_paths(directory.glob("slide-*.png"))
    if count < 1 or len(images) != count:
        raise RuntimeError(f"PowerPoint reported {count} slides but exported {len(images)} PNGs.")
    for index, path in enumerate(images, 1):
        with Image.open(path) as image:
            if (path.name != f"slide-{index:02d}.png" or image.format != "PNG"
                    or image.size != (width, height)):
                raise ValueError(f"Invalid PowerPoint slide export: {path.name}")
            image.verify()
    return images
