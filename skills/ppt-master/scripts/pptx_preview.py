#!/usr/bin/env python3
"""
PPT Master - PPTX Preview

Render a finished presentation into a PDF, numbered PNGs, a contact sheet and
an optional Impress presentation for round-trip checks.

Usage:
    python3 scripts/pptx_preview.py <presentation.pptx> [options]

Examples:
    python3 scripts/pptx_preview.py deck.pptx --out-dir review --odp --json

Dependencies:
    LibreOffice or Windows PowerPoint, Pillow, and either pdftoppm or PyMuPDF.
    PyMuPDF also enables PDF bookmarks.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext, redirect_stdout
from functools import partial
from pathlib import Path
from types import ModuleType
from xml.etree import ElementTree as ET

from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()

from contact_sheet import build_contact_sheet  # noqa: E402
from font_assets import fontconfig_env  # noqa: E402
from pptx_delivery import renderers  # noqa: E402
from pptx_delivery.pdf import load_pymupdf, resolve_pdf_page_map  # noqa: E402
from pptx_delivery.powerpoint import PowerPointError, export_powerpoint_pdf  # noqa: E402
from pptx_delivery.renderers import find_soffice as _find_soffice  # noqa: E402,F401
from pptx_ooxml.ooxml import (  # noqa: E402
    NS,
    _parse_slide_refs,
    _read_xml,
    _remove_author_hidden_shapes,
    _text_containers,
)
from pptx_to_svg.ooxml_loader import _parse_rels, parse_ooxml_boolean  # noqa: E402
from slide_roster import discover_slide_svgs, sort_slide_paths  # noqa: E402
from svg_write_guard import directory_write_lock, reject_svg_symlinks  # noqa: E402


def _slide_title(slide: ET.Element) -> str:
    """Prefer title placeholders, then prominent text over small running labels."""
    _remove_author_hidden_shapes(slide)
    heading = ""
    prominence = -1
    for shape in _text_containers(slide):
        placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
        kind = placeholder.get("type") if placeholder is not None else None
        if kind in {"sldNum", "dt", "ftr", "hdr"}:
            continue
        paragraphs = [
            "".join(t.text or "" for t in p.iterfind(".//a:t", NS))
            for p in shape.iterfind("p:txBody/a:p", NS)
        ]
        text = " ".join(" ".join(paragraphs).split())[:120]
        if text and kind in {"title", "ctrTitle"}:
            return text
        if not any(char.isalpha() for char in text):
            continue
        # Prefer the first heading-sized text. Large decorative glyphs and
        # pull quotes later on the page should not displace it.
        sizes = (node.get("sz", "") for node in shape.iterfind(".//a:rPr", NS))
        size = max((int(value) for value in sizes if value.isdecimal()), default=0)
        score = min(size, 2000)  # DrawingML uses hundredths of a point.
        if score > prominence:
            prominence, heading = score, text
    return heading


def _check_desktop_links(archive: zipfile.ZipFile) -> None:
    """Reject automatic external loads before COM opens a file. Click hyperlinks remain inert."""
    for name in archive.namelist():
        if not name.endswith(".rels"):
            continue
        for rel in _read_xml(archive, name):
            if (rel.get("TargetMode", "").strip().lower() == "external"
                    and not rel.get("Type", "").endswith("/hyperlink")):
                raise PowerPointError(
                    f"Embed linked content in {name} before desktop preview.", "powerpoint_external_content", "open",
                )


def _slide_roster(pptx: Path, *, read_titles: bool, native: bool) -> tuple[list[str], list[int], list[int]]:
    """Read the presentation order even when no PDF bookmark engine is installed."""
    titles = []
    hidden = []
    chartex = []
    with zipfile.ZipFile(pptx) as archive:
        if native:
            _check_desktop_links(archive)
        parts = {name for name in archive.namelist()
                 if name.startswith("ppt/charts/chartEx") and name.endswith(".xml")}
        for ref in _parse_slide_refs(archive, strict=True):
            slide = _read_xml(archive, ref.part_name)
            if not parse_ooxml_boolean(slide.get("show"), default=True, context=f"{ref.part_name} show"):
                hidden.append(ref.index)
            elif parts and any(
                not rel.get("external") and rel["type"].endswith("/chartEx") and rel["target"] in parts
                for rel in _parse_rels(archive, ref.rels_name).values()
            ):
                chartex.append(ref.index)
            title = _slide_title(slide) if read_titles else ""
            titles.append(title or f"Slide {ref.index:02d}")
    if len(hidden) == len(titles):
        raise ValueError("The presentation has no visible slides to preview.")
    return titles, hidden, chartex


def _add_bookmarks(
    pdf: Path, engine: ModuleType, titles: list[str], *, preserve_native: bool,
) -> tuple[int, str]:
    """Keep valid PowerPoint outlines byte-for-byte. Never strip PDF protection."""
    rewritten = pdf.with_suffix(".toc.pdf")
    with engine.open(str(pdf)) as doc:
        if doc.needs_pass or doc.is_encrypted or doc.xref_get_key(-1, "Encrypt")[0] != "null":
            raise ValueError("Cannot rewrite a protected PDF.")
        if len(doc) != len(titles):
            raise ValueError("PDF page count changed during preview.")
        if preserve_native:
            toc = doc.get_toc()
            if toc and all(title.strip() and 1 <= page <= len(doc) for _, title, page in toc):
                return len(toc), "native"
        doc.set_toc([[1, title, i] for i, title in enumerate(titles, 1)])
        doc.save(str(rewritten), garbage=1)
    rewritten.replace(pdf)
    return len(titles), "generated"


def _libreoffice_env(work: Path) -> dict[str, str] | None:
    """Isolate Linux desktop state while keeping HOME for user-installed fonts."""
    if not sys.platform.startswith("linux"):
        return None
    env = os.environ.copy()
    for key, folder in (
        ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("XDG_RUNTIME_DIR", "runtime"),
    ):
        path = work / folder
        path.mkdir(mode=0o700, exist_ok=True)
        env[key] = str(path)
    return env


def _run(command: list[str], *, env: dict[str, str] | None = None) -> None:
    result = subprocess.run(command, env=env, capture_output=True, text=True, errors="replace", timeout=300)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"{command[0]} exited with {result.returncode}: {detail}")


def _needs_libreofficekit(soffice: str) -> bool:
    """Use the selected installation's embedded engine if Linux denies local IPC."""
    if not sys.platform.startswith("linux"):
        return False
    if not Path(soffice).resolve().with_name("libmergedlo.so").is_file():
        return False
    try:
        # Linux autobind leaves no filesystem entry and needs no listener.
        with socket.socket(socket.AF_UNIX) as probe:
            probe.bind("")
    except PermissionError:
        return True
    except OSError:
        return False
    return False


def _convert(
    soffice: str, pptx: Path, work: Path, fmt: str, *, fonts: dict[str, str] | None = None,
) -> Path:
    """Require a fresh result even when LibreOffice reports success without a file."""
    path = work / f"{pptx.stem}.{fmt}"
    if _needs_libreofficekit(soffice):
        worker = _SCRIPTS_DIR / "pptx_delivery/libreofficekit.py"
        command = [sys.executable, str(worker), soffice, str(pptx), str(path)]
    else:
        command = [
            soffice, "--headless", f"-env:UserInstallation={(work / 'profile').as_uri()}",
            "--convert-to", fmt, "--outdir", str(work), str(pptx),
        ]
    env = _libreoffice_env(work)
    if fonts:
        env = {**(env or fonts), "FONTCONFIG_FILE": fonts["FONTCONFIG_FILE"]}
    _run(command, env=env)
    if not path.is_file() or not path.stat().st_size:
        raise RuntimeError(f"LibreOffice produced no {fmt.upper()}. Check that {pptx} opens in Impress.")
    return path


def _cleanup_work(work: Path) -> None:
    """Allow Windows a moment to release the renderer's remaining file handles."""
    for attempt in range(4):
        try:
            shutil.rmtree(work)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            if sys.platform != "win32":
                raise
            if attempt == 3:
                print(f"Warning: could not remove preview directory {work}: {exc}", file=sys.stderr)
                return
            time.sleep(0.1)


def _encode_ppm(ppm: Path, dpi: int) -> None:
    """Keep Poppler's RGB samples and resolution, using fast lossless PNG compression."""
    try:
        with Image.open(ppm, formats=["PPM"]) as image:
            # Poppler truncates PNG resolution to whole pixels per metre.
            resolution = int(dpi / 0.0254) * 0.0254
            image.save(ppm.with_suffix(".png"), compress_level=1, dpi=(resolution, resolution))
    finally:
        ppm.unlink(missing_ok=True)


def _render_pngs(
    pdf: Path, dpi: int, engine: ModuleType | None, *, fonts: dict[str, str] | None = None,
    pdftoppm: str | None = None,
) -> list[Path]:
    """Rasterize in a fresh directory so previous runs cannot add stale pages."""
    if pdftoppm:
        run = partial(_run, env=fonts) if fonts else _run
        command = [pdftoppm, "-r", str(dpi)]
        if engine is None:
            # Poppler can enumerate the pages itself when PyMuPDF is unavailable.
            run([*command, str(pdf), str(pdf.parent / "slide")])
            for ppm in pdf.parent.glob("slide-*.ppm"):
                _encode_ppm(ppm, dpi)
        else:
            with engine.open(str(pdf)) as doc:
                pages = len(doc)

            def render_page(index: int) -> None:
                stem = pdf.parent / f"slide-{index:02d}"
                run([*command, "-f", str(index), "-l", str(index), "-singlefile", str(pdf), str(stem)])
                ppm = stem.with_suffix(".ppm")
                if not ppm.is_file():
                    raise RuntimeError(f"pdftoppm produced no image for page {index} of {pages}. Check the PDF.")
                _encode_ppm(ppm, dpi)

            # Bound temporary storage to two pages, even for long presentations.
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(render_page, range(1, pages + 1)))
    elif engine is not None:
        with engine.open(str(pdf)) as doc:
            for i, page in enumerate(doc, 1):
                page.get_pixmap(dpi=dpi).save(str(pdf.parent / f"slide-{i:02d}.png"))
    else:
        raise RuntimeError("Install Poppler (pdftoppm) or PyMuPDF to render slide PNGs.")
    images = sort_slide_paths(pdf.parent.glob("slide-*.png"))
    if not images:
        raise RuntimeError("No PNGs were rendered. Check the PDF and rasterizer installation.")
    if any(int(path.stem.removeprefix("slide-")) != i for i, path in enumerate(images, 1)):
        raise RuntimeError("Nonconsecutive PDF page images. Check the rasterizer output.")
    return images


def _prune_stale_pngs(png_dir: Path, keep: set[Path], *, draft: bool) -> None:
    """Remove superseded numbered pages, leaving unrelated files in shared directories."""
    for path in png_dir.glob("slide-*.png"):
        if path in keep or not path.stem.removeprefix("slide-").isdecimal():
            continue
        if path.is_symlink() or not path.is_file():
            continue
        if not draft:
            # Only the draft staging directory is reserved exclusively for previews.
            with path.open("rb") as stream:
                if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                    continue
        path.unlink()


def _publish_file(staged: Path, target: Path) -> None:
    """Replace a file without ever writing through an existing link, including across volumes."""
    try:
        staged.replace(target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".pptx-preview-") as tmp:
            copy = Path(tmp) / staged.name
            shutil.copyfile(staged, copy)
            copy.replace(target)


def _draft_svgs(pptx: Path, count: int, pages: list[int]) -> dict[int, Path]:
    """Match the draft to its authoring roster. Never borrow a previous svg_final."""
    from delivery_artifacts import file_sha256
    from svg_to_pptx.pptx_package.export_artifacts import _check_fingerprint, _read_json
    from svg_write_guard import reject_svg_symlinks

    project = pptx.parents[2]
    source = project / "svg_output"
    reject_svg_symlinks(source)
    slides = discover_slide_svgs(source)
    if len(slides) != count or pages[-1] > count:
        return {}
    meta_path = pptx.with_name("draft_meta.json")
    if meta_path.exists():
        meta = _read_json(meta_path)
        if meta.get("svg_dir") != source.name or meta.get("draft_sha256") != file_sha256(pptx):
            return {}
        _check_fingerprint(project, meta)
    return {page: slides[page - 1] for page in pages}


def _render_reference(svg: Path, png: Path) -> None:
    """Inline local assets on a temporary copy, then publish only a valid SVG raster."""
    from finalize_svg import _process_candidate_directory
    from resource_paths import SVG_FINAL_CANDIDATE_PREFIX, icon_dir_for_svg
    from svg_draft import _preview as render_svg
    from svg_write_guard import reject_svg_symlinks

    reject_svg_symlinks(svg)
    # A sibling of svg_output keeps relative image links inside the same project.
    with tempfile.TemporaryDirectory(dir=svg.parent.parent, prefix=SVG_FINAL_CANDIDATE_PREFIX) as tmp:
        candidate = Path(tmp) / svg.name
        shutil.copyfile(svg, candidate)
        with redirect_stdout(sys.stderr):
            ready = _process_candidate_directory(
                candidate.parent, options={"embed_icons": True, "align_images": True}, quiet=True,
                compress=False, max_dimension=None, image_scale=1.0, icons_dir=icon_dir_for_svg(svg),
            )
        if not ready:
            raise ValueError("Could not prepare SVG assets")
        with fontconfig_env() as env:
            if env.get("FONTCONFIG_FILE") == os.environ.get("FONTCONFIG_FILE"):
                render_svg(candidate, png, "#FFFFFF", 1.0)
                return
            # Initialize rsvg-convert or CairoSVG with the overlay before loading Fontconfig.
            _run([
                sys.executable, str(_SCRIPTS_DIR / "svg_draft.py"), "preview", str(candidate),
                "-o", str(png), "--bg", "#FFFFFF", "--scale", "1",
            ], env=env)


def _chartex_preview(
    pptx: Path, out: Path, png_dir: Path, targets: list[Path], *,
    draft: bool, backend: str, pages: list[int], count: int,
) -> dict:
    """Keep SVG references separate from every LibreOffice output and delivery check."""
    directory = out / "chartex_svg"
    references = []
    # An explicit output path or a linked directory must never alias a reference.
    if draft and directory not in (png_dir, *targets) and not directory.is_symlink():
        try:
            slides = _draft_svgs(pptx, count, pages) if pages and backend == "libreoffice" else {}
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            print(f"ChartEx SVG references unavailable: {exc}", file=sys.stderr)
            slides = {}
        for page, svg in slides.items():
            path = directory / f"slide-{page:02d}.png"
            if path in targets:
                continue
            try:
                reject_svg_symlinks(path)
                _render_reference(svg, path)
            except (ImportError, OSError, RuntimeError, ValueError, ET.ParseError) as exc:
                print(f"SVG reference unavailable for slide {page}: {exc}", file=sys.stderr)
            else:
                references.append(path)
        try:
            _prune_stale_pngs(directory, {*references, *targets}, draft=out == pptx.parent)
        except OSError as exc:
            print(f"Could not prune stale SVG references: {exc}", file=sys.stderr)
    if not pages:
        return {}
    if backend == "powerpoint":
        return {"chartex_slides": pages}
    note = "LibreOffice Impress cannot render Office 2016+ ChartEx (cx:chart)."
    if references:
        folder = "validation/preview/chartex_svg" if out == pptx.parent else str(directory)
        note += f" Review available SVG references at {folder}/slide-NN.png."
    if len(references) < len(pages):
        note += " Review slides without SVG references in PowerPoint."
    return {
        "chartex_slides": pages, "chartex_svg_previews": [str(path) for path in references],
        "chartex_preview_note": note,
    }


def _office_diff(
    pptx: Path, out: Path, pngs: list[Path], targets: list[Path], reference: Path | bool, *,
    backend: str, rasterizer: str, pdf_slide_indices: list[int] | None,
) -> dict:
    """Require an independent reference when the primary render already used PowerPoint."""
    try:
        from powerpoint_diff import compare_with_powerpoint, slide_pngs

        native = backend == "powerpoint"
        automatic = reference is True
        if automatic:
            project = pptx.parent
            if pptx.match("validation/preview/draft.pptx"):
                project = pptx.parents[2]
            elif project.name == "exports":
                project = project.parent
            reference = project / ".preview"
        same_directory = reference.resolve() == pngs[0].parent.resolve()
        selected = slide_pngs(reference) if reference.is_dir() and not same_directory else []
        if native and not selected:
            return {"status": "skipped_no_independent_reference"}
        if same_directory or (automatic and not selected):
            reference, selected = pngs[0].parent, pngs
        result = compare_with_powerpoint(
            pptx, reference, out_dir=out / "office_diff", reference_pngs=selected or None, protected_paths=targets,
            actual_pngs=pngs if native else None,
            pdf_slide_indices=pdf_slide_indices if native or selected is pngs else None,
        )
        if result.get("slides"):
            result["actual_source"] = f"powerpoint-pdf-{rasterizer}" if native else "powerpoint-slide-export"
        return {
            **{key: value for key, value in result.items() if key != "slides"},
            "reference_dir": str(reference),
            "review_slides": [page["slide"] for page in result.get("slides", []) if page["needs_review"]],
        }
    except Exception as exc:  # noqa: BLE001 — optional comparison cannot invalidate a saved preview
        return {"status": "render_failed", "reason": str(exc) or type(exc).__name__}


def _preview(args: argparse.Namespace, engine: ModuleType | None) -> dict:
    source = args.pptx.absolute()
    draft = source.match("validation/preview/draft.pptx")
    pptx = source.resolve()
    if pptx.suffix.lower() != ".pptx" or not pptx.is_file():
        raise ValueError(f"Provide an existing .pptx file: {pptx}")
    caps = renderers.probe_preview_capabilities(pymupdf_available=engine is not None)
    plan = renderers.select_preview_backend(caps, args.backend, require_odp=args.odp is not None)
    if plan.backend is None:
        raise renderers.PreviewError(plan.reason)
    if not caps.rasterizer:
        raise renderers.PreviewError("Install pdftoppm or PyMuPDF to render slide PNGs.", "rasterizer_not_found")
    native = plan.backend == "powerpoint"
    if draft or native:
        reject_svg_symlinks(source)

    def resolve_output(path: Path) -> Path:
        if draft or native:
            reject_svg_symlinks(path.absolute())
        if path.is_file() and path.stat().st_nlink > 1:
            raise ValueError(f"Use a preview output without hard links: {path}")
        return path.resolve()

    default_out = pptx.parent if draft else pptx.with_name(f"{pptx.stem}_preview")
    out = resolve_output(args.out_dir or default_out)
    pdf = resolve_output(args.pdf or out / f"{pptx.stem}.pdf")
    png_dir = resolve_output(args.png_dir or out / "png")
    sheet = None if args.no_contact_sheet else resolve_output(args.contact_sheet or out / "contact_sheet.png")
    odp = out / f"{pptx.stem}.odp" if args.odp is True else args.odp
    if odp is not None:
        odp = resolve_output(odp)
    targets = [pdf]
    if sheet is not None:
        targets.append(sheet)
    if odp is not None:
        targets.append(odp)
    if any(path.is_dir() for path in targets) or png_dir.is_file():
        raise ValueError("Provide file paths for PDF, ODP and contact sheet, and a directory for PNGs.")
    if len({pptx, png_dir, *targets}) != len(targets) + 2:
        raise ValueError("Choose distinct input and preview output paths.")
    if draft and not (out / "chartex_svg").is_symlink():
        reject_svg_symlinks(out / "chartex_svg")

    add_toc = not args.no_pdf_toc and engine is not None
    titles, hidden, chartex = _slide_roster(pptx, read_titles=add_toc, native=native)
    summary = {
        "status": "passed", "backend_requested": args.backend, "backend": plan.backend,
        "renderer": "powerpoint-com" if native else "libreoffice-impress", "backend_platform": caps.platform,
        "rasterizer": caps.rasterizer, "slide_count": len(titles), "hidden_slides": hidden,
        "pptx": str(pptx), "pdf": str(pdf), "png_dir": str(png_dir),
        "contact_sheet": str(sheet) if sheet is not None else None,
        "odp_status": "not_supported" if native else "not_requested",
    }
    pdf.parent.mkdir(parents=True, exist_ok=True)
    # Keep the staged PDF on the destination filesystem for atomic replacement.
    work = Path(tempfile.mkdtemp(prefix=".pptx-preview-", dir=pdf.parent))
    try:
        with nullcontext() if native else fontconfig_env() as env:
            fonts = env if env and env.get("FONTCONFIG_FILE") != os.environ.get("FONTCONFIG_FILE") else None
            if native:
                rendered = work / "preview.pdf"
                summary.update(export_powerpoint_pdf(pptx, rendered, timeout=args.timeout))
            else:
                (work / "profile").mkdir()
                rendered = _convert(caps.soffice, pptx, work, "pdf", fonts=fonts)
                if odp is not None:
                    impress = _convert(caps.soffice, pptx, work, "odp", fonts=fonts)
            images = _render_pngs(rendered, args.dpi, engine, fonts=fonts, pdftoppm=caps.pdftoppm)

        # Poppler enumerates PDF pages even on hosts without PyMuPDF.
        try:
            scope, indices = resolve_pdf_page_map(len(titles), hidden, len(images), expected_scope="visible")
        except ValueError as exc:
            raise renderers.PreviewError(str(exc), "pdf_page_mapping_mismatch", "validate") from exc
        toc_entries, toc_source = 0, "disabled" if args.no_pdf_toc else "unavailable"
        if add_toc:
            toc_entries, toc_source = _add_bookmarks(
                rendered, engine, [titles[i - 1] for i in indices], preserve_native=native,
            )
        # Sheet badges and PNG names use original presentation positions.
        if hidden:
            mapped = work / "visible"
            mapped.mkdir()
            images = [image.rename(mapped / f"slide-{i:02d}.png") for image, i in zip(images, indices)]
        pngs = [png_dir / f"slide-{i:02d}.png" for i in indices]
        if any(path.is_dir() or resolve_output(path) in (pptx, *targets) for path in pngs):
            raise ValueError("Choose output paths distinct from the numbered PNG files.")
        summary.update(
            pdf_toc_entries=toc_entries, pdf_toc_source=toc_source, pdf_page_count=len(indices),
            page_scope=scope, pdf_slide_indices=indices, png_count=len(pngs), pngs=[str(path) for path in pngs],
        )
        if sheet is not None:
            staged_sheet = build_contact_sheet(images, work / "contact_sheet.png", title="Presentation preview")
        with ExitStack() as locks:
            for directory in sorted({png_dir, *(target.parent for target in targets)}):
                directory.mkdir(parents=True, exist_ok=True)
                locks.enter_context(directory_write_lock(directory, lock_name=".pptx-preview.lock"))
            if png_dir == out / "png":
                _prune_stale_pngs(png_dir, {*pngs, *targets}, draft=draft and out == pptx.parent)
            if sheet is not None:
                _publish_file(staged_sheet, sheet)
            for image, destination in zip(images, pngs):
                _publish_file(image, destination)
            if odp is not None:
                _publish_file(impress, odp)
                summary.update(odp=str(odp), odp_status="exported")
            rendered.replace(pdf)
            summary.update(_chartex_preview(
                pptx, out, png_dir, targets, draft=draft, backend=plan.backend, pages=chartex, count=len(titles),
            ))
            if args.office_diff is not None:
                summary["office_diff"] = _office_diff(
                    pptx, out, pngs, targets, args.office_diff, backend=plan.backend, rasterizer=caps.rasterizer,
                    pdf_slide_indices=indices if hidden else None,
                )
    finally:
        _cleanup_work(work)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render visible PPTX slides with LibreOffice or Windows desktop PowerPoint.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("pptx", type=Path, help="Finished .pptx presentation.")
    parser.add_argument("--backend", choices=renderers.BACKENDS, default="auto",
                        help="Auto prefers LibreOffice, then Windows PowerPoint. Explicit choices never switch.")
    parser.add_argument("--timeout", type=int, default=180, help="PowerPoint worker timeout in seconds.")
    parser.add_argument(
        "--out-dir", type=Path,
        help="Default: beside PPTX as <stem>_preview, or in place for validation/preview/draft.pptx.",
    )
    parser.add_argument(
        "--pdf", type=Path, nargs="?", metavar="PATH", help="PDF path (default: <out-dir>/<stem>.pdf).",
    )
    parser.add_argument("--png-dir", type=Path, help="Slide PNG directory (default: <out-dir>/png).")
    sheets = parser.add_mutually_exclusive_group()
    sheets.add_argument(
        "--contact-sheet", type=Path, nargs="?", metavar="PATH",
        help="Sheet path (default: <out-dir>/contact_sheet.png).",
    )
    sheets.add_argument("--no-contact-sheet", action="store_true", help="Leave sheet assembly to the caller.")
    parser.add_argument(
        "--odp", type=Path, nargs="?", const=True, metavar="PATH",
        help="Require LibreOffice Impress ODP export (default: <out-dir>/<stem>.odp).",
    )
    parser.add_argument("--dpi", type=int, default=150, help="PNG resolution (default: 150).")
    parser.add_argument("--no-pdf-toc", action="store_true", help="Skip adding slide bookmarks with PyMuPDF.")
    parser.add_argument(
        "--office-diff", type=Path, nargs="?", const=True, metavar="REF_DIR",
        help="Compare PowerPoint with REF_DIR, project .preview or the current LibreOffice PNGs.",
    )
    parser.add_argument("--json", action="store_true", help="Print a compact JSON summary.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.dpi < 1 or args.timeout < 1:
        parser.error("--dpi and --timeout must be positive")
    if args.backend == "powerpoint" and args.odp is not None:
        parser.error("--odp requires LibreOffice Impress and conflicts with --backend powerpoint")
    engine = load_pymupdf()
    engine_error = getattr(getattr(engine, "mupdf", None), "FzErrorBase", RuntimeError)
    try:
        summary = _preview(args, engine)
    except (
        OSError, RuntimeError, ValueError, zipfile.BadZipFile, ET.ParseError,
        subprocess.TimeoutExpired, engine_error,
    ) as exc:
        if args.json:
            error = {
                "status": "failed", "backend_requested": args.backend, "error": str(exc),
                "backend": "powerpoint" if isinstance(exc, PowerPointError) else (
                    args.backend if args.backend != "auto" else None
                ),
                "error_code": getattr(exc, "error_code", "preview_failed"),
                "stage": getattr(exc, "stage", "preview"),
            }
            if getattr(exc, "native_error", None) is not None:
                error["native_error"] = exc.native_error
            print(json.dumps(error, ensure_ascii=False, separators=(",", ":")))
        print(f"Preview failed: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    else:
        print(f"Renderer: {summary['renderer']} + {summary['rasterizer']}")
        print(f"PDF ({summary['pdf_toc_entries']} bookmarks): {summary['pdf']}")
        print(f"PNGs ({summary['png_count']}): {summary['png_dir']}")
        if summary["contact_sheet"]:
            print(f"Contact sheet: {summary['contact_sheet']}")
        if "chartex_preview_note" in summary:
            print(f"Slides {summary['chartex_slides']}: {summary['chartex_preview_note']}")
        if "odp" in summary:
            print(f"ODP: {summary['odp']}")
        if "office_diff" in summary:
            diff = summary["office_diff"]
            print(f"PowerPoint: {diff['status']}", diff.get("reason") or diff.get("out_dir", ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
