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
import json
import re
import shutil  # noqa: F401 — preserve the existing shell discovery patch point
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from pptx_delivery.powerpoint import (  # noqa: E402
    PowerPointUnavailable,
    export_powerpoint_pngs as _export_powerpoint,
)
from slide_roster import sort_slide_paths  # noqa: E402

configure_utf8_stdio()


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


def _mapped_pages(paths: list[Path], indices: list[int]) -> list[Path]:
    """Match full rosters by position and partial, numbered rosters by slide number."""
    numbered = _numbered(paths)
    if numbered:
        if not all(i in numbered for i in indices):
            raise ValueError("Incomplete numbered comparison directory for the mapped PDF pages.")
        return [numbered[i] for i in indices]
    if indices[-1] > len(paths):
        raise ValueError("Incomplete comparison directory for the mapped PDF pages.")
    return [paths[i - 1] for i in indices]


def _compare_pages(
    references: list[Path], actuals: list[Path], out: Path, *, slide_indices: list[int] | None = None,
) -> dict:
    from visual_diagnostics import compare_slide_pngs

    if not references and not actuals:
        raise ValueError("No slide PNGs found in either directory.")
    result = {"reference_count": len(references), "actual_count": len(actuals), "slides": []}
    indices = slide_indices if slide_indices is not None else range(1, len(references) + 1)
    pairs = list(zip(indices, references, actuals))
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
    actual_pngs: list[Path] | None = None,
    pdf_slide_indices: list[int] | None = None,
    protected_paths: list[Path] | None = None,
) -> dict:
    """Compare a fresh export or a supplied PNG directory against the reference.

    A PDF render supplies either actual_pngs (PowerPoint) or reference_pngs
    (LibreOffice). Map the other full deck to its one-based visible slide indices.
    """
    try:
        if min(width, height, timeout) < 1:
            raise ValueError("Width, height and timeout must be positive.")
        if actual_pngs is not None:
            if not actual_pngs:
                raise ValueError("No PowerPoint PNGs to compare.")
            actual_dir = actual_pngs[0].parent
            if reference_dir.resolve() == actual_dir.resolve():
                return {"status": "skipped_no_independent_reference", "slides": []}
        out = out_dir or pptx.with_name(f"{pptx.stem}_diff")
        folder = nullcontext(actual_dir) if actual_dir is not None else tempfile.TemporaryDirectory(
            prefix="ppt-master-diff-",
        )
        with folder as tmp:
            if actual_pngs is not None:
                actuals = actual_pngs
            elif actual_dir is None:
                actuals = _export_powerpoint(pptx, Path(tmp), width=width, height=height, timeout=timeout)
            else:
                actuals = slide_pngs(actual_dir)
            if out.is_symlink() or out.resolve() in (reference_dir.resolve(), Path(tmp).resolve()):
                raise ValueError("Choose a separate directory for difference PNGs.")
            out = out.resolve()
            if any(path.parent == out and path.match("diff-*.png") for path in protected_paths or []):
                raise ValueError("Choose preview paths outside the difference directory.")
            references = reference_pngs if reference_pngs is not None else slide_pngs(reference_dir)
            if pdf_slide_indices is not None:
                rendered = actuals if actual_pngs is not None else references
                if (len(rendered) != len(pdf_slide_indices) or not pdf_slide_indices
                        or sorted(set(pdf_slide_indices)) != pdf_slide_indices or pdf_slide_indices[0] < 1):
                    raise ValueError("Invalid PDF slide mapping for PowerPoint comparison.")
                if actual_pngs is not None:
                    references = _mapped_pages(references, pdf_slide_indices)
                else:
                    actuals = _mapped_pages(actuals, pdf_slide_indices)
            if actual_pngs is not None and any(ref.samefile(actual) for ref, actual in zip(references, actuals)):
                return {"status": "skipped_no_independent_reference", "slides": []}
            return _compare_pages(references, actuals, out, slide_indices=pdf_slide_indices)
    except PowerPointUnavailable as exc:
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
