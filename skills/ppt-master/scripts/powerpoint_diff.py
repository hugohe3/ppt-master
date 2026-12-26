#!/usr/bin/env python3
"""
PPT Master - PowerPoint Slide Differences

Compare slide PNGs against a reference directory. Use an existing render on
any platform or export the deck with Windows desktop PowerPoint.

Usage:
    python3 scripts/powerpoint_diff.py <presentation.pptx> --reference-dir <dir> [options]

Examples:
    python3 scripts/powerpoint_diff.py deck.pptx --reference-dir .preview --json
    python3 scripts/powerpoint_diff.py deck.pptx --reference-dir .preview --actual-dir png

Dependencies:
    Pillow. Live export requires Windows PowerShell and desktop PowerPoint.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from slide_roster import sort_slide_paths  # noqa: E402

configure_utf8_stdio()


_EXPORT_SCRIPT = r"""
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$inputPath = $env:PPT_MASTER_DIFF_INPUT
$outputDir = $env:PPT_MASTER_DIFF_OUTPUT
$width = [int]$env:PPT_MASTER_DIFF_WIDTH
$height = [int]$env:PPT_MASTER_DIFF_HEIGHT
$timeout = [int]$env:PPT_MASTER_DIFF_TIMEOUT
$deadline = [DateTime]::UtcNow.AddSeconds($timeout)

function Release-ComObject($instance) {
    if ($null -ne $instance) {
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($instance)
    }
}

if ($null -eq [Type]::GetTypeFromProgID("PowerPoint.Application")) {
    [Console]::Error.WriteLine("Desktop PowerPoint is not registered.")
    exit 3
}

$powerPoint = $presentations = $presentation = $slides = $null
$ownsApplication = $locked = $false
$mutex = [Threading.Mutex]::new($false, "Local\PPTMasterPowerPointDiff")
try {
    # AutomationSecurity belongs to the application, not a single presentation.
    try {
        $locked = $mutex.WaitOne([TimeSpan]::FromSeconds($timeout))
    } catch [Threading.AbandonedMutexException] {
        $locked = $true
    }
    if (!$locked) { throw "Another PowerPoint export is still running." }
    if (![IO.File]::Exists($inputPath) -or [IO.Path]::GetExtension($inputPath) -ne ".pptx") {
        throw "Provide an existing .pptx file."
    }
    try {
        $powerPoint = [Runtime.InteropServices.Marshal]::GetActiveObject("PowerPoint.Application")
    } catch {
        # COM may reuse a process that has not registered its active object yet.
        $existing = [Diagnostics.Process]::GetProcessesByName("POWERPNT").Length
        $powerPoint = New-Object -ComObject PowerPoint.Application
        $ownsApplication = $existing -eq 0
    }
    $presentations = $powerPoint.Presentations
    for ($i = 1; $i -le $presentations.Count; $i++) {
        $openDeck = $presentations.Item($i)
        try {
            if ($openDeck.FullName -eq $inputPath) {
                throw "Close the input presentation in PowerPoint and retry."
            }
        } finally {
            Release-ComObject $openDeck
        }
    }
    $previousSecurity = $powerPoint.AutomationSecurity
    try {
        $powerPoint.AutomationSecurity = 3
        $presentation = $presentations.Open($inputPath, -1, 0, 0)
    } finally {
        $powerPoint.AutomationSecurity = $previousSecurity
    }
    $slides = $presentation.Slides
    $count = [int]$slides.Count
    if ($count -lt 1) { throw "PowerPoint returned no slides." }
    for ($i = 1; $i -le $count; $i++) {
        if ([DateTime]::UtcNow -ge $deadline) { throw "Slide export timed out." }
        $slide = $slides.Item($i)
        try {
            $path = [IO.Path]::Combine($outputDir, ("slide-{0:D2}.png" -f $i))
            $slide.Export($path, "PNG", $width, $height)
            if (!(Test-Path -LiteralPath $path) -or (Get-Item -LiteralPath $path).Length -le 0) {
                throw "Missing PNG for slide $i."
            }
        } finally {
            Release-ComObject $slide
        }
    }
    [Console]::Out.WriteLine($count)
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    try {
        Release-ComObject $slides
        if ($null -ne $presentation) {
            try { $presentation.Close() } finally { Release-ComObject $presentation }
        }
        if ($ownsApplication -and $null -ne $presentations -and $presentations.Count -eq 0) {
            $powerPoint.Quit()
        }
    } finally {
        Release-ComObject $presentations
        Release-ComObject $powerPoint
        if ($locked) { $mutex.ReleaseMutex() }
        $mutex.Dispose()
    }
}
"""


class _PowerPointUnavailable(RuntimeError):
    """Identify missing prerequisites separately from failed exports."""


def _export_powerpoint(pptx: Path, directory: Path, *, width: int, height: int, timeout: int) -> list[Path]:
    """Export into an empty directory and validate the entire COM slide roster."""
    if sys.platform != "win32":
        raise _PowerPointUnavailable("Live export requires Windows desktop PowerPoint.")
    executable = shutil.which("powershell.exe") or shutil.which("powershell")
    if not executable:
        raise _PowerPointUnavailable("Windows PowerShell is unavailable.")
    env = os.environ.copy()
    env.update({
        "PPT_MASTER_DIFF_INPUT": str(pptx.resolve()),
        "PPT_MASTER_DIFF_OUTPUT": str(directory.resolve()),
        "PPT_MASTER_DIFF_WIDTH": str(width),
        "PPT_MASTER_DIFF_HEIGHT": str(height),
        "PPT_MASTER_DIFF_TIMEOUT": str(timeout),
    })
    encoded = base64.b64encode(_EXPORT_SCRIPT.encode("utf-16-le")).decode("ascii")
    try:
        process = subprocess.run(
            [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-STA",
             "-OutputFormat", "Text", "-EncodedCommand", encoded],
            env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout + 30,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("PowerPoint export timed out. Close any PowerPoint dialog and retry.") from exc
    if process.returncode == 3:
        raise _PowerPointUnavailable(process.stderr.strip() or "Desktop PowerPoint is unavailable.")
    if process.returncode:
        raise RuntimeError(process.stderr.strip() or f"PowerShell exited with {process.returncode}.")

    from PIL import Image

    count = int(process.stdout.strip())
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


def slide_pngs(directory: Path) -> list[Path]:
    """Read a single render directory without counting the visual review contact sheet."""
    return sort_slide_paths(
        path for path in directory.iterdir()
        if path.suffix.lower() == ".png" and path.name.lower() != "contact_sheet.png" and path.is_file()
    )


def _numbered(paths: list[Path]) -> dict[int, Path]:
    """Recognize unambiguous slide numbers for partial render directories."""
    numbered = {}
    for path in paths:
        match = re.match(r"(?:slide[-_]?)?(\d+)", path.stem, re.IGNORECASE)
        if not match or int(match[1]) in numbered:
            return {}
        numbered[int(match[1])] = path
    return numbered


def _compare_pages(references: list[Path], actuals: list[Path], out: Path) -> dict:
    from visual_diagnostics import compare_slide_pngs

    if not references and not actuals:
        raise ValueError("No slide PNGs found in either directory.")
    result = {"reference_count": len(references), "actual_count": len(actuals), "slides": []}
    pairs = [(i, ref, actual) for i, (ref, actual) in enumerate(zip(references, actuals), 1)]
    if len(references) != len(actuals):
        result["slide_count_mismatch"] = {"reference": len(references), "actual": len(actuals)}
        # A missing middle page must not shift every later comparison.
        by_ref, by_actual = _numbered(references), _numbered(actuals)
        if by_ref and by_actual:
            pairs = [(i, ref, by_actual[i]) for i, ref in by_ref.items() if i in by_actual]

    for index, reference, actual in pairs:
        diff = out / f"diff-{index:02d}.png"
        if diff.is_symlink():
            raise ValueError(f"Use a difference output without symlinks: {diff}")
        metrics = compare_slide_pngs(reference, actual, diff_out=diff)
        result["slides"].append({
            "slide": index, "reference": reference.name, "actual": actual.name, **metrics,
        })
    review = "slide_count_mismatch" in result or any(page["needs_review"] for page in result["slides"])
    result["status"] = "differences_found" if review else "passed"
    result["out_dir"] = str(out)
    return result


def compare_with_powerpoint(
    pptx: Path,
    reference_dir: Path,
    *,
    out_dir: Path | None = None,
    actual_dir: Path | None = None,
    width: int = 1280,
    height: int = 720,
    timeout: int = 180,
    reference_pngs: list[Path] | None = None,
    protected_paths: list[Path] | None = None,
) -> dict:
    """Compare a fresh export or a supplied PNG directory against the reference.

    Preview callers can restrict a shared reference directory to the PNGs
    published by the current run and reserve their other output paths.
    """
    try:
        if min(width, height, timeout) < 1:
            raise ValueError("Width, height and timeout must be positive.")
        out = out_dir or pptx.with_name(f"{pptx.stem}_diff")
        folder = nullcontext(actual_dir) if actual_dir is not None else tempfile.TemporaryDirectory(
            prefix="ppt-master-diff-",
        )
        with folder as tmp:
            if actual_dir is None:
                actuals = _export_powerpoint(pptx, Path(tmp), width=width, height=height, timeout=timeout)
            else:
                actuals = slide_pngs(actual_dir)
            if out.is_symlink() or out.resolve() in (reference_dir.resolve(), Path(tmp).resolve()):
                raise ValueError("Choose a separate directory for difference PNGs.")
            out = out.resolve()
            if any(path.parent == out and path.match("diff-*.png") for path in protected_paths or []):
                raise ValueError("Choose preview paths outside the difference directory.")
            references = reference_pngs if reference_pngs is not None else slide_pngs(reference_dir)
            return _compare_pages(references, actuals, out)
    except _PowerPointUnavailable as exc:
        return {"status": "skipped_no_powerpoint", "reason": str(exc), "slides": []}
    except Exception as exc:  # noqa: BLE001 — report backend and image decoder failures to both callers
        return {"status": "render_failed", "reason": str(exc) or type(exc).__name__, "slides": []}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compare slide PNGs with an optional Windows PowerPoint export.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("pptx", type=Path, help="Presentation to export or name the output after.")
    parser.add_argument("--reference-dir", type=Path, required=True, help="Reference slide PNG directory.")
    parser.add_argument("--out-dir", type=Path, help="Difference PNGs (default: <pptx-stem>_diff).")
    parser.add_argument("--actual-dir", type=Path, help="Compare these PNGs without starting PowerPoint.")
    parser.add_argument("--width", type=int, default=1280, help="PowerPoint export width in pixels.")
    parser.add_argument("--height", type=int, default=720, help="PowerPoint export height in pixels.")
    parser.add_argument("--timeout", type=int, default=180, help="PowerPoint export timeout in seconds.")
    parser.add_argument("--json", action="store_true", help="Print the full comparison as JSON.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = compare_with_powerpoint(
        args.pptx, args.reference_dir, out_dir=args.out_dir, actual_dir=args.actual_dir,
        width=args.width, height=args.height, timeout=args.timeout,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    elif "reason" in result:
        print(f"{result['status']}: {result['reason']}", file=sys.stderr)
    else:
        print(f"{result['status']}: {len(result['slides'])} slides compared in {result['out_dir']}")
        if "slide_count_mismatch" in result:
            print(f"slide_count_mismatch: {result['slide_count_mismatch']}")
        for page in result["slides"]:
            if page["needs_review"]:
                print(f"Review slide {page['slide']}: {page['diff_path']}")
    return int(result["status"] == "render_failed")


if __name__ == "__main__":
    raise SystemExit(main())
