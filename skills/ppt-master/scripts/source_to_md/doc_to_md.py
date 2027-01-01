#!/usr/bin/env python3
"""
Document to Markdown Converter (hybrid Python + Pandoc fallback)

Primary formats (pure Python, no external tools required):
    .docx   → mammoth (tables and embedded chart data as Markdown tables;
              OMML equations rewritten to inline LaTeX)
    .html   → markdownify + BeautifulSoup
    .epub   → ebooklib + markdownify
    .ipynb  → nbconvert

Fallback formats (require pandoc installed):
    .doc .odt .rtf .tex .latex .rst .org .typ
    (.typ keeps its text with headings mapped when pandoc is absent or cannot
    evaluate a file that imports a template, package, or custom function)

All paths produce the same output convention:
    <input>.md                     Markdown file
    <input>_files/<asset>          Extracted media (relative references in MD)
"""

import argparse
import base64
import binascii
import hashlib
import json
import mimetypes
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path
from urllib.parse import (
    quote,
    unquote,
    urljoin,
    urlparse,
    urlsplit,
    urlunsplit,
)
from urllib.request import url2pathname
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from _batch import run_path_batch  # noqa: E402
from _conversion_profile import write_conversion_profile_best_effort  # noqa: E402
from _image_validation import (  # noqa: E402
    MAX_IMAGE_BYTES,
    detect_image_format,
    read_bounded_response,
    sanitize_url_for_log,
)
from _markdown_links import _target_spans  # noqa: E402
from _markdown_text import _HTML_SYNTAX_RE, escape_html_syntax, escape_markdown_text  # noqa: E402
from _omml_latex import _m_pr_val, _omml_to_latex  # noqa: E402
from _text_encoding import (  # noqa: E402
    bom_encoding,
    declared_html_charset,
    decode_charset,
    normalized_charset,
    read_json_text,
)

configure_utf8_stdio()

# ─────────────────────────────────────────────────────────────
# Format registry
# ─────────────────────────────────────────────────────────────

# Formats handled by pure-Python paths
NATIVE_FORMATS = {".docx", ".html", ".htm", ".epub", ".ipynb"}

# Formats handled by pandoc fallback: suffix → (pandoc input format, description)
PANDOC_FORMATS = {
    ".doc":   ("doc",    "Microsoft Word 97-2003"),
    ".odt":   ("odt",    "OpenDocument Text"),
    ".rtf":   ("rtf",    "Rich Text Format"),
    ".tex":   ("latex",  "LaTeX"),
    ".latex": ("latex",  "LaTeX"),
    ".rst":   ("rst",    "reStructuredText"),
    ".org":   ("org",    "Emacs Org-mode"),
    ".typ":   ("typst",  "Typst"),
}

OFFICE_VECTOR_EXTENSIONS = {".emf", ".wmf"}
IMAGE_ASSET_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".tif",
    ".emf", ".wmf", ".svg",
}

DOCX_NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "v": "urn:schemas-microsoft-com:vml",
    "o": "urn:schemas-microsoft-com:office:office",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
}
EMU_PER_INCH = 914400
CHART_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
# Word's built-in Title / Subtitle styles carry the cover heading; mammoth
# leaves them as plain paragraphs unless mapped.
DOCX_STYLE_MAP = """
p[style-name='Title'] => h1:fresh
p[style-name='Subtitle'] => h2:fresh
"""
MATH_NS = DOCX_NS["m"]
W_NS = DOCX_NS["w"]
XML_SPACE_ATTR = "{http://www.w3.org/XML/1998/namespace}space"



# ─────────────────────────────────────────────────────────────
# Shared helpers
# ─────────────────────────────────────────────────────────────

def _format_size(size: int) -> str:
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _ensure_media_dir(out_file: Path) -> tuple[Path, str]:
    """Return (absolute media dir, relative dir name) and create the dir."""
    rel_media_dir = f"{out_file.stem}_files"
    media_dir = out_file.parent / rel_media_dir
    media_dir.mkdir(parents=True, exist_ok=True)
    return media_dir, rel_media_dir


_HTML_IMG_RE = re.compile(r"""<img(?=\s)(?:[^<>"']|"[^"]*"|'[^']*')*>""", re.IGNORECASE)
_HTML_ATTR_RE = re.compile(
    r"""([^\s/=<>"']+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s<>"']+)))?"""
)


def _html_img_to_md(markdown_content: str) -> str:
    """Convert any leftover <img> HTML tags to ![alt](src) syntax."""
    def _repl(match: re.Match[str]) -> str:
        attrs = {}
        inner = match[0][4:-1].rstrip("/")
        for attr in _HTML_ATTR_RE.finditer(inner):
            attrs.setdefault(attr[1].lower(), attr[2] or attr[3] or attr[4] or "")
        src = attrs.get("src")
        if not src:
            return match[0]
        alt = attrs.get("alt", Path(src).stem)
        return f"![{alt}]({src})"

    return _HTML_IMG_RE.sub(_repl, markdown_content)


def _report_result(out_file: Path, media_dir: Path | None) -> None:
    size = out_file.stat().st_size
    print(f"[OK] Saved Markdown to: {out_file} ({_format_size(size)})")
    if media_dir and media_dir.exists():
        files = [f for f in media_dir.rglob("*") if f.is_file()]
        if files:
            print(f"   Extracted {len(files)} media file(s) → {media_dir}")


def _normalize_ext(ext: str | None) -> str:
    """Return a normalized image extension, including the leading dot."""
    if not ext:
        return ".bin"
    ext = ext.lower()
    if not ext.startswith("."):
        ext = f".{ext}"
    if ext == ".jpe":
        return ".jpg"
    return ext


def _image_size(path: Path) -> tuple[int | None, int | None]:
    """Return bitmap dimensions when Pillow can read the file."""
    try:
        from PIL import Image
    except ImportError:
        return None, None
    try:
        with Image.open(path) as img:
            return img.width, img.height
    except (OSError, ValueError):
        return None, None


def _is_office_vector(ext: str) -> bool:
    """Return whether an extension is an Office vector preview format."""
    return ext.lower() in OFFICE_VECTOR_EXTENSIONS


def _write_generic_image_manifest(
    media_dir: Path,
    rel_media_dir: str,
    markdown: str,
    source_kind: str,
) -> None:
    """Write lightweight image metadata for non-DOCX converter paths."""
    if not media_dir.exists():
        return

    prefixes = "|".join(re.escape(prefix) for prefix in {rel_media_dir, quote(rel_media_dir)})
    ref_pattern = re.compile(rf"(?:{prefixes})/([^)\s>]+)")
    refs = [unquote(urlsplit(match.group(1)).path) for match in ref_pattern.finditer(markdown)]
    occurrence_map: dict[str, list[dict[str, object]]] = {}
    for index, filename in enumerate(refs, 1):
        occurrence_map.setdefault(filename, []).append({
            "occurrence_index": index,
            "source_ref": f"{rel_media_dir}/{filename}",
        })

    manifest: list[dict[str, object]] = []
    for file_path in sorted(path for path in media_dir.rglob("*") if path.is_file()):
        ext = _normalize_ext(file_path.suffix)
        if ext not in IMAGE_ASSET_SUFFIXES:
            continue
        width, height = _image_size(file_path)
        ratio = width / height if width and height else None
        asset_kind = (
            "office_vector"
            if _is_office_vector(ext)
            else ("vector" if ext == ".svg" else "bitmap")
        )
        filename = file_path.relative_to(media_dir).as_posix()
        occurrences = occurrence_map.get(filename, [])
        entry: dict[str, object] = {
            "index": len(manifest) + 1,
            "filename": filename,
            "original_filename": file_path.name,
            "asset_kind": asset_kind,
            "svg_renderable": asset_kind != "office_vector",
            "pptx_native_supported": True,
            "source_kind": source_kind,
            "source_ext": ext,
            "pixel_width": width,
            "pixel_height": height,
            "pixel_ratio": round(ratio, 6) if ratio else None,
            "display_ratio": round(ratio, 6) if ratio else None,
            "occurrences": occurrences,
            "usage_count": len(occurrences) if occurrences else 1,
        }
        manifest.append(entry)

    if manifest:
        (media_dir / "image_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


def _local_name(elem: ET.Element) -> str:
    """Return an XML element local name without its namespace."""
    return elem.tag.rsplit("}", 1)[-1]


def _relationship_target_path(target: str) -> str:
    """Normalize a Word relationship target to a DOCX zip path."""
    target = unquote(target)
    if target.startswith("/"):
        normalized = posixpath.normpath(target.lstrip("/"))
    else:
        normalized = posixpath.normpath(posixpath.join("word", target))
    return normalized


def _zip_sha256_for_target(media_hashes: dict[str, str], target: str) -> str | None:
    """Return the SHA-256 digest for an embedded DOCX part target."""
    if not target:
        return None
    return media_hashes.get(_relationship_target_path(target))


def _length_to_emu(value: str) -> int | None:
    """Parse a VML CSS length into EMU."""
    match = re.match(r"^\s*([\d.]+)\s*([a-zA-Z]*)\s*$", value)
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or "pt").lower()
    factors = {
        "in": EMU_PER_INCH,
        "cm": EMU_PER_INCH / 2.54,
        "mm": EMU_PER_INCH / 25.4,
        "pt": EMU_PER_INCH / 72,
        "px": EMU_PER_INCH / 96,
    }
    factor = factors.get(unit)
    if factor is None:
        return None
    return int(round(number * factor))


def _vml_display_size_emu(shape: ET.Element | None) -> tuple[int, int]:
    """Read VML shape width/height from its style attribute."""
    if shape is None:
        return 0, 0
    style = shape.attrib.get("style", "")
    values: dict[str, str] = {}
    for part in style.split(";"):
        if ":" not in part:
            continue
        key, value = part.split(":", 1)
        values[key.strip().lower()] = value.strip()
    width = _length_to_emu(values.get("width", "")) or 0
    height = _length_to_emu(values.get("height", "")) or 0
    return width, height


def _occurrence_entry(
    *,
    rel_id: str | None,
    target: str,
    width_emu: int,
    height_emu: int,
    source_sha256: str | None,
    source_kind: str,
) -> dict[str, object]:
    """Build one image metadata occurrence row."""
    display_ratio = (
        width_emu / height_emu
        if width_emu > 0 and height_emu > 0
        else None
    )
    return {
        "relationship_id": rel_id,
        "source_target": target,
        "source_path": _relationship_target_path(target) if target else "",
        "source_ext": _normalize_ext(Path(target).suffix),
        "source_sha256": source_sha256,
        "source_kind": source_kind,
        "display_width_emu": width_emu,
        "display_height_emu": height_emu,
        "display_width_in": round(width_emu / EMU_PER_INCH, 4) if width_emu else None,
        "display_height_in": round(height_emu / EMU_PER_INCH, 4) if height_emu else None,
        "display_ratio": round(display_ratio, 6) if display_ratio else None,
    }


def _docx_image_occurrences(input_file: Path) -> list[dict[str, object]]:
    """Read DOCX drawing order and Word display dimensions."""
    try:
        with zipfile.ZipFile(input_file) as docx:
            rels_root = ET.fromstring(docx.read("word/_rels/document.xml.rels"))
            doc_root = ET.fromstring(docx.read("word/document.xml"))
            media_hashes = {
                name: hashlib.sha256(docx.read(name)).hexdigest()
                for name in docx.namelist()
                if name.startswith("word/media/")
            }
    except (KeyError, ET.ParseError, zipfile.BadZipFile, OSError):
        return []

    rels: dict[str, str] = {}
    for rel in rels_root.findall("rel:Relationship", DOCX_NS):
        rel_id = rel.attrib.get("Id")
        target = rel.attrib.get("Target")
        if rel_id and target:
            rels[rel_id] = target

    parent_map = {child: parent for parent in doc_root.iter() for child in parent}

    def _inside_mc_choice(elem: ET.Element) -> bool:
        parent = parent_map.get(elem)
        while parent is not None:
            if _local_name(parent) == "Choice":
                return True
            parent = parent_map.get(parent)
        return False

    occurrences: list[dict[str, object]] = []
    for elem in doc_root.iter():
        if _inside_mc_choice(elem):
            continue
        local = _local_name(elem)
        if local == "drawing":
            container = elem.find(".//wp:inline", DOCX_NS)
            if container is None:
                container = elem.find(".//wp:anchor", DOCX_NS)
            if container is None:
                continue
            extent = container.find("wp:extent", DOCX_NS)
            blip = container.find(".//a:blip", DOCX_NS)
            if extent is None or blip is None:
                continue

            rel_id = blip.attrib.get(f"{{{DOCX_NS['r']}}}embed")
            if not rel_id:
                rel_id = blip.attrib.get(f"{{{DOCX_NS['r']}}}link")
            target = rels.get(rel_id or "", "")
            if not target:
                continue

            try:
                width_emu = int(extent.attrib.get("cx", "0"))
                height_emu = int(extent.attrib.get("cy", "0"))
            except ValueError:
                width_emu = 0
                height_emu = 0

            occurrences.append(_occurrence_entry(
                rel_id=rel_id,
                target=target,
                width_emu=width_emu,
                height_emu=height_emu,
                source_sha256=_zip_sha256_for_target(media_hashes, target),
                source_kind="drawing",
            ))
        elif local == "imagedata":
            rel_id = elem.attrib.get(f"{{{DOCX_NS['r']}}}id")
            if not rel_id:
                rel_id = elem.attrib.get(f"{{{DOCX_NS['r']}}}pict")
            target = rels.get(rel_id or "", "")
            if not target:
                continue
            width_emu, height_emu = _vml_display_size_emu(parent_map.get(elem))
            occurrences.append(_occurrence_entry(
                rel_id=rel_id,
                target=target,
                width_emu=width_emu,
                height_emu=height_emu,
                source_sha256=_zip_sha256_for_target(media_hashes, target),
                source_kind="vml",
            ))
    return occurrences


def _match_occurrence(
    occurrences: list[dict[str, object]],
    used_indexes: set[int],
    index: int,
    image_bytes: bytes,
) -> dict[str, object] | None:
    """Match a Mammoth image callback to DOCX metadata."""
    image_hash = hashlib.sha256(image_bytes).hexdigest()
    for occurrence_index, occurrence in enumerate(occurrences):
        if occurrence_index in used_indexes:
            continue
        if occurrence.get("source_sha256") == image_hash:
            used_indexes.add(occurrence_index)
            return occurrence

    fallback_index = index - 1
    if fallback_index < len(occurrences) and fallback_index not in used_indexes:
        used_indexes.add(fallback_index)
        return occurrences[fallback_index]
    return None


def _manifest_entry(
    index: int,
    filename: str,
    meta: dict[str, object] | None,
    file_path: Path,
    *,
    original_filename: str | None = None,
    asset_kind: str = "bitmap",
    svg_renderable: bool = True,
    pptx_native_supported: bool = True,
) -> dict[str, object]:
    width, height = _image_size(file_path)
    pixel_ratio = width / height if width and height else None
    entry: dict[str, object] = {
        "index": index,
        "filename": filename,
        "original_filename": original_filename or filename,
        "asset_kind": asset_kind,
        "svg_renderable": svg_renderable,
        "pptx_native_supported": pptx_native_supported,
        "pixel_width": width,
        "pixel_height": height,
        "pixel_ratio": round(pixel_ratio, 6) if pixel_ratio else None,
    }
    if meta:
        entry.update(meta)
    if entry.get("display_ratio") is None and pixel_ratio:
        entry["display_ratio"] = round(pixel_ratio, 6)
    return entry


# ─────────────────────────────────────────────────────────────
# OMML (Office Math) → LaTeX
# ─────────────────────────────────────────────────────────────
#
# mammoth drops all math content, so Word-native equations and MathType
# formulas saved as Office Math (OMML) vanish from the output. This pure-Python
# converter rewrites each <m:oMath> into inline `$...$` LaTeX before mammoth
# runs, so formulas survive into the Markdown in document order. The OMML →
# LaTeX conversion itself is shared with ppt_to_md in _omml_latex.py.
#
# Scope: OMML only. Classic MathType OLE objects (Equation.DSMT4 / MTEF binary)
# carry no OMML — they expose only a WMF/EMF preview image, which mammoth still
# emits as a picture. Decoding MTEF is out of scope.


def _make_text_run(text: str) -> ET.Element:
    """Build a <w:r><w:t xml:space="preserve">text</w:t></w:r> element."""
    run = ET.Element(f"{{{W_NS}}}r")
    t = ET.SubElement(run, f"{{{W_NS}}}t")
    t.set(XML_SPACE_ATTR, "preserve")
    t.text = text
    return run


def _make_text_paragraph(text: str) -> ET.Element:
    """Build a simple Word paragraph containing text."""
    paragraph = ET.Element(f"{{{W_NS}}}p")
    paragraph.append(_make_text_run(text))
    return paragraph


DOCX_TEXT_PARTS = ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml")


def _docx_rewrite_parts(input_file: Path, patched: dict[str, bytes]) -> Path:
    """Copy a DOCX to a temp file with the given package parts replaced."""
    tmp = tempfile.NamedTemporaryFile(suffix=".docx", delete=False)
    tmp.close()
    out_path = Path(tmp.name)
    with zipfile.ZipFile(input_file) as zin, \
            zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, patched.get(item.filename) or zin.read(item.filename))
    return out_path


def _docx_read_text_parts(input_file: Path) -> dict[str, ET.Element]:
    """Parse the body, footnote and endnote parts that mammoth renders."""
    roots: dict[str, ET.Element] = {}
    try:
        with zipfile.ZipFile(input_file) as docx:
            for name in DOCX_TEXT_PARTS:
                try:
                    roots[name] = ET.fromstring(docx.read(name))
                except (KeyError, ET.ParseError):
                    continue
    except (zipfile.BadZipFile, OSError):
        return {}
    return roots


def _docx_serialize(root: ET.Element) -> bytes:
    for prefix, uri in DOCX_NS.items():
        if prefix != "rel":
            ET.register_namespace(prefix, uri)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _docx_show_visible_run_text(
    input_file: Path,
    warnings: list[str] | None = None,
) -> Path | None:
    """Make mammoth read text the way Word displays it, in a temp DOCX.

    mammoth ignores ``w:fldSimple``, dropping its displayed result (caption
    numbers, document properties), yet keeps runs Word hides with ``w:vanish``.
    Unwrap simple fields to their result runs and drop directly hidden runs.
    """
    patched: dict[str, bytes] = {}
    hidden_runs = 0
    for name, root in _docx_read_text_parts(input_file).items():
        changed = False
        # Normalize descendants before moving field results into their parent.
        for parent in reversed(list(root.iter())):
            for child in list(parent):
                local = _local_name(child)
                if local == "fldSimple":
                    position = list(parent).index(child)
                    parent.remove(child)
                    for offset, run in enumerate(list(child)):
                        parent.insert(position + offset, run)
                    changed = True
                elif local == "r":
                    vanish = child.find("w:rPr/w:vanish", DOCX_NS)
                    if vanish is not None and vanish.get(f"{{{W_NS}}}val") not in {"0", "false", "off"}:
                        parent.remove(child)
                        hidden_runs += 1
                        changed = True
        if changed:
            patched[name] = _docx_serialize(root)
    if hidden_runs:
        warning = f"{hidden_runs} hidden-text run(s) omitted; Word does not display them."
        print(f"[WARN] {warning}", file=sys.stderr)
        if warnings is not None:
            warnings.append(warning)
    return _docx_rewrite_parts(input_file, patched) if patched else None


def _docx_inject_math_latex(
    input_file: Path,
    warnings: list[str] | None = None,
) -> tuple[Path, dict[str, str]] | None:
    """Replace OMML equations with alphanumeric placeholders in a temp DOCX.

    Returns ``(temp_file, {placeholder: latex})`` or None when the document has
    no OMML math. Body, footnote and endnote math are all rewritten. Placeholders
    are plain ``[A-Za-z0-9]`` tokens so mammoth never markdown-escapes the LaTeX;
    the caller swaps each token for its `$...$` value after mammoth has produced
    the Markdown.
    """
    token_base = uuid.uuid4().hex
    replacements: dict[str, str] = {}
    patched: dict[str, bytes] = {}
    for name, root in _docx_read_text_parts(input_file).items():
        before = len(replacements)
        _docx_replace_math(root, token_base, replacements, warnings)
        if len(replacements) > before:
            patched[name] = _docx_serialize(root)
    if not replacements:
        return None
    return _docx_rewrite_parts(input_file, patched), replacements


def _docx_replace_math(
    root: ET.Element,
    token_base: str,
    replacements: dict[str, str],
    warnings: list[str] | None,
) -> None:
    """Swap each OMML zone in one part for a placeholder run."""
    parent_map = {child: parent for parent in root.iter() for child in parent}
    targets: list[tuple[ET.Element, bool]] = []
    for elem in root.iter():
        local = _local_name(elem)
        if local == "oMathPara":
            targets.append((elem, True))
        elif local == "oMath":
            parent = parent_map.get(elem)
            if parent is None or _local_name(parent) != "oMathPara":
                targets.append((elem, False))
    for elem, display in targets:
        parent = parent_map.get(elem)
        if parent is None:
            continue
        for group in elem.iter(f"{{{MATH_NS}}}groupChr"):
            char = _m_pr_val(group, "chr")
            char = "⏟" if char is None else char
            pos = _m_pr_val(group, "pos") or "bot"
            if (char, pos) not in {("⏞", "top"), ("⏟", "bot")}:
                warning = (f"OMML group character {char!r} at {pos}: retained as positioned text; "
                           "review the original equation.")
                print(f"[WARN] {warning}", file=sys.stderr)
                if warnings is not None:
                    warnings.append(warning)
        latex = _omml_to_latex(elem).strip()
        position = list(parent).index(elem)
        parent.remove(elem)
        if latex:
            token = f"MATHEQ{token_base}{len(replacements):04d}"
            delim = "$$" if display else "$"
            replacements[token] = f"{delim}{latex}{delim}"
            parent.insert(position, _make_text_run(token))


# ─────────────────────────────────────────────────────────────
# DOCX tables → pipe Markdown
# ─────────────────────────────────────────────────────────────

def _docx_link_target(target: str) -> str:
    """Preserve bare link destinations across Mammoth and CommonMark versions."""
    return (
        target.replace(" ", "%20")
        .replace("(", "%28")
        .replace(")", "%29")
        .replace("<", "%3C")
        .replace(">", "%3E")
    )


def _docx_paragraph_text(paragraph: ET.Element, links: dict[str, str] | None = None) -> str:
    """Extract readable text from one Word paragraph."""
    parts: list[str] = []
    text_parts: list[str] = []

    def flush_text():
        if text_parts:
            parts.append(escape_markdown_text("".join(text_parts)))
            text_parts.clear()

    def visit(elem):
        local = _local_name(elem)
        if local == "hyperlink" and links is not None:
            flush_text()
            label = _docx_paragraph_text(elem)
            target = links.get(elem.get(f"{{{DOCX_NS['r']}}}id", ""), "")
            anchor = elem.get(f"{{{W_NS}}}anchor", "")
            if anchor:
                target += "#" + anchor
            target = _docx_link_target(target)
            parts.append(f"[{label}]({target})" if target else label)
        elif local == "t":
            text_parts.append(elem.text or "")
        elif local == "tab":
            text_parts.append("\t")
        elif local in {"br", "cr"}:
            text_parts.append(" ")
        elif local in {"footnoteReference", "endnoteReference"}:
            flush_text()
            prefix = "endnote-" if local == "endnoteReference" else ""
            parts.append(f"[^{prefix}{elem.get(f'{{{W_NS}}}id')}]")
        else:
            for child in elem:
                visit(child)
    visit(paragraph)
    flush_text()
    return "".join(parts).strip()


def _docx_note_texts(docx: zipfile.ZipFile, kind: str) -> dict[str, str | None]:
    """Return footnote/endnote ids and readable text from their package part."""
    try:
        root = ET.fromstring(docx.read(f"word/{kind}s.xml"))
    except (KeyError, ET.ParseError):
        return {}
    return {
        note.get(f"{{{W_NS}}}id", ""): None if note.get(f"{{{W_NS}}}type") in {
            "separator", "continuationSeparator", "continuationNotice",
        } else " ".join(
            _docx_paragraph_text(paragraph)
            for paragraph in note.findall(".//w:p", DOCX_NS)
        ).strip()
        for note in root.findall(f"w:{kind}", DOCX_NS)
    }


def _docx_table_needs_mammoth(table: ET.Element) -> bool:
    """Keep media and nested tables out of the pipe-table projection."""
    return any(
        _local_name(elem) in {"drawing", "imagedata"}
        or (elem is not table and _local_name(elem) == "tbl")
        for elem in table.iter()
    )


def _docx_table_cell_text(cell: ET.Element, links: dict[str, str] | None = None) -> str:
    """Extract table-cell text, preserving paragraph breaks as Markdown breaks."""
    paragraphs: list[str] = []
    for child in cell:
        if _local_name(child) == "p":
            text = _docx_paragraph_text(child, links)
            if text:
                paragraphs.append(text)
    return "<br>".join(paragraphs)


def _markdown_table_cell(text: str) -> str:
    """Escape Markdown table delimiters in one cell."""
    text = re.sub(r"[ \t\r\n]+", " ", text).strip()
    return text.replace("|", r"\|")


def _restore_table_math(cell_text: str, math_replacements: dict[str, str] | None) -> str:
    """Expand OMML placeholders in one table cell before pipe-table escaping."""
    if not math_replacements:
        return cell_text
    for token, latex in math_replacements.items():
        if token in cell_text:
            cell_text = cell_text.replace(token, latex)
    return cell_text


def _docx_table_to_markdown(
    table: ET.Element,
    links: dict[str, str] | None = None,
    math_replacements: dict[str, str] | None = None,
) -> str:
    """Convert a Word table XML node to a pipe Markdown table."""
    rows: list[list[str]] = []
    for row in table.findall("w:tr", DOCX_NS):
        cells = [
            _markdown_table_cell(
                _restore_table_math(_docx_table_cell_text(cell, links), math_replacements),
            )
            for cell in row.findall("w:tc", DOCX_NS)
        ]
        if cells:
            rows.append(cells)
    if not rows:
        return ""

    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    header, body = rows[0], rows[1:]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in range(width)) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return "\n".join(lines)


def _docx_inject_tables_markdown(
    input_file: Path,
    warnings: list[str] | None = None,
    math_replacements: dict[str, str] | None = None,
) -> tuple[Path, dict[str, str]] | None:
    """Replace text-only DOCX tables with Markdown placeholders in a temp DOCX."""
    try:
        with zipfile.ZipFile(input_file) as docx:
            document_xml = docx.read("word/document.xml")
            notes = {kind: _docx_note_texts(docx, kind) for kind in ("footnote", "endnote")}
            try:
                rels = ET.fromstring(docx.read("word/_rels/document.xml.rels"))
            except (KeyError, ET.ParseError):
                rels = ET.Element("relationships")
            links = {
                rel.get("Id", ""): rel.get("Target", "")
                for rel in rels
                if rel.get("Type", "").endswith("/hyperlink")
            }
    except (KeyError, zipfile.BadZipFile, OSError):
        return None
    try:
        root = ET.fromstring(document_xml)
    except ET.ParseError:
        return None

    parent_map = {child: parent for parent in root.iter() for child in parent}
    controls = list(root.iter(f"{{{W_NS}}}sdt"))
    # Mammoth skips content controls. Unwrap only their displayed content,
    # including nested controls, while leaving runs, tables, and links intact.
    for control in reversed(controls):
        parent = parent_map.get(control)
        content = control.find("w:sdtContent", DOCX_NS)
        if parent is None or content is None:
            continue
        position = list(parent).index(control)
        parent.remove(control)
        for offset, child in enumerate(content):
            parent.insert(position + offset, child)
    if controls:
        warning = (f"DOCX content controls: {len(controls)} flattened to displayed content; "
                   "interactive properties omitted.")
        print(f"[WARN] {warning}", file=sys.stderr)
        if warnings is not None:
            warnings.append(warning)
    parent_map = {child: parent for parent in root.iter() for child in parent}
    token_base = uuid.uuid4().hex
    replacements: dict[str, str] = {}
    for index, table in enumerate(root.findall(".//w:tbl", DOCX_NS)):
        if _docx_table_needs_mammoth(table):
            continue
        markdown = _docx_table_to_markdown(table, links, math_replacements)
        if not markdown:
            continue
        # Projected tables never reach Mammoth; retain their notes here.
        for kind, texts in notes.items():
            prefix = "endnote-" if kind == "endnote" else ""
            for reference in table.iter(f"{{{W_NS}}}{kind}Reference"):
                note_id = reference.get(f"{{{W_NS}}}id", "")
                if note_id in texts and texts[note_id] is None:
                    continue  # Structural separators are not missing note bodies.
                if texts.get(note_id):
                    markdown += f"\n\n[^{prefix}{note_id}]: {texts[note_id]}"
                else:
                    warning = f"DOCX {kind} {note_id}: note body unavailable; retain the original DOCX."
                    markdown += f"\n\n> {warning}"
                    print(f"[WARN] {warning}", file=sys.stderr)
                    if warnings is not None:
                        warnings.append(warning)
        parent = parent_map.get(table)
        if parent is None:
            continue
        position = list(parent).index(table)
        token = f"MARKDOWNTABLE{token_base}{index:04d}"
        parent.remove(table)
        parent.insert(position, _make_text_paragraph(token))
        replacements[token] = markdown
    if not replacements and not controls:
        return None

    for prefix, uri in DOCX_NS.items():
        if prefix != "rel":
            ET.register_namespace(prefix, uri)
    patched_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    tmp = tempfile.NamedTemporaryFile(suffix=".docx", delete=False)
    tmp.close()
    out_path = Path(tmp.name)
    with zipfile.ZipFile(input_file) as zin, \
            zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = patched_xml if item.filename == "word/document.xml" else zin.read(item.filename)
            zout.writestr(item, data)
    return out_path, replacements


def _docx_chart_markdown(chart_xml: bytes, name: str) -> str:
    """Render one embedded Word chart's cached data as a Markdown table."""
    import importlib.util

    if importlib.util.find_spec("pptx") is None:
        return f"> [Chart] {name} — data unavailable (python-pptx is not installed)"
    from pptx.chart.chart import Chart
    from pptx.oxml import parse_xml
    from ppt_to_md import chart_to_markdown

    return chart_to_markdown(Chart(parse_xml(chart_xml), None), name)


def _docx_inject_charts_markdown(
    input_file: Path,
) -> tuple[Path, dict[str, str], list[str]] | None:
    """Place each embedded chart's cached data after its paragraph in a temp DOCX.

    Mammoth drops ``c:chart`` drawings entirely, so the chart values — often
    the only copy of a report's numbers — would vanish from the Markdown.
    """
    try:
        with zipfile.ZipFile(input_file) as docx:
            document_xml = docx.read("word/document.xml")
            rels_root = ET.fromstring(docx.read("word/_rels/document.xml.rels"))
            chart_parts = {
                name: docx.read(name)
                for name in docx.namelist()
                if name.startswith("word/charts/") and name.endswith(".xml")
            }
    except (KeyError, ET.ParseError, zipfile.BadZipFile, OSError):
        return None
    try:
        root = ET.fromstring(document_xml)
    except ET.ParseError:
        return None
    charts = list(root.iter(f"{{{CHART_NS}}}chart"))
    if not charts:
        return None

    rels = {
        rel.attrib.get("Id"): rel.attrib.get("Target", "")
        for rel in rels_root.findall("rel:Relationship", DOCX_NS)
    }
    parent_map = {child: parent for parent in root.iter() for child in parent}
    token_base = uuid.uuid4().hex
    replacements: dict[str, str] = {}
    warnings: list[str] = []
    seen: set[str] = set()
    for chart in charts:
        rel_id = chart.get(f"{{{DOCX_NS['r']}}}id")
        paragraph = parent_map.get(chart)
        while paragraph is not None and _local_name(paragraph) != "p":
            paragraph = parent_map.get(paragraph)
        if not rel_id or rel_id in seen or paragraph is None:
            continue
        seen.add(rel_id)
        name = f"Chart {len(replacements) + 1}"
        part_name = posixpath.normpath(posixpath.join("word", rels.get(rel_id, ""))).lstrip("/")
        try:
            markdown = _docx_chart_markdown(chart_parts[part_name], name)
        except Exception as exc:  # a malformed cache must not sink the document
            markdown = f"> [Chart] {name} — data unavailable ({exc.__class__.__name__})"
        if "data unavailable" in markdown:
            warnings.append(f"{name} ({part_name}): chart data unavailable")
        parent = parent_map[paragraph]
        token = f"MARKDOWNCHART{token_base}{len(replacements):04d}"
        parent.insert(list(parent).index(paragraph) + 1, _make_text_paragraph(token))
        replacements[token] = markdown
    if not replacements:
        return None

    for prefix, uri in DOCX_NS.items():
        if prefix != "rel":
            ET.register_namespace(prefix, uri)
    patched_xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    tmp = tempfile.NamedTemporaryFile(suffix=".docx", delete=False)
    tmp.close()
    out_path = Path(tmp.name)
    with zipfile.ZipFile(input_file) as zin, \
            zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = patched_xml if item.filename == "word/document.xml" else zin.read(item.filename)
            zout.writestr(item, data)
    return out_path, replacements, warnings


_EMAIL_AUTOLINK_RE = re.compile(
    r"<[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*>"
)
_CONTAINER_MARKER_RE = r"(?:>[ \t]*|[-*+][ \t]+|\d+[.)][ \t]+)"
# Only the preceding marker consumes inter-marker whitespace.
_LIST_NUMBER_PREFIX_RE = re.compile(rf"[ \t]*{_CONTAINER_MARKER_RE}*\d+")
_BLOCKQUOTE_PREFIX_RE = re.compile(rf"(?: {{0,3}}|[ \t]*{_CONTAINER_MARKER_RE}+)")


def _starts_email_autolink(markdown: str, start: int) -> bool:
    """Return True if unescaping `<` at `start` would form a CommonMark email autolink."""
    line_end = markdown.find("\n", start)
    tail = markdown[start:] if line_end == -1 else markdown[start:line_end]
    unescaped = re.sub(
        r"\\([\\.(),:&>])",
        lambda m: m.group(0) if m.group(1) == "\\" else m.group(1),
        tail,
    )
    return bool(_EMAIL_AUTOLINK_RE.match(unescaped))


def _clean_mammoth_markdown(markdown: str) -> str:
    """Remove Mammoth escapes for punctuation that is safe as literal text."""
    target_spans = _target_spans(markdown)

    def _repl(match: re.Match[str]) -> str:
        char = match.group(1)
        if char == "\\":
            return match.group(0)
        if char in "<&" and _HTML_SYNTAX_RE.match(markdown, match.start(1)):
            return match.group(0)  # notes, alt text, and link targets have no other HTML escaping
        if char == "<" and _starts_email_autolink(markdown, match.start(1)):
            return match.group(0)  # numeric-start emails would become mailto autolinks
        if char in "()<>" and any(start <= match.start() < end for start, end in target_spans):
            return match.group(0)
        if char in ".)":
            line_start = markdown.rfind("\n", 0, match.start()) + 1
            line_prefix = markdown[line_start:match.start()]
            if _LIST_NUMBER_PREFIX_RE.fullmatch(line_prefix):
                return match.group(0)
        if char == ">":
            line_start = markdown.rfind("\n", 0, match.start()) + 1
            line_prefix = markdown[line_start:match.start()]
            if _BLOCKQUOTE_PREFIX_RE.fullmatch(line_prefix):
                return match.group(0)  # would start a block quote
        return char

    return re.sub(r"\\([\\.(),:<>&])", _repl, markdown)


# ─────────────────────────────────────────────────────────────
# DOCX → Markdown (mammoth)
# ─────────────────────────────────────────────────────────────

def _convert_docx(
    input_file: Path, out_file: Path, warnings: list[str] | None = None,
) -> str:
    try:
        import mammoth
    except ImportError:
        print("[ERROR] mammoth not installed. Run: pip install mammoth")
        return ""

    media_dir, rel_media_dir = _ensure_media_dir(out_file)
    counter = {"n": 0}
    occurrences = _docx_image_occurrences(input_file)
    used_occurrence_indexes: set[int] = set()
    manifest: list[dict[str, object]] = []

    def _save_image(image):
        counter["n"] += 1
        index = counter["n"]
        with image.open() as stream:
            image_bytes = stream.read()

        meta = _match_occurrence(
            occurrences,
            used_occurrence_indexes,
            index,
            image_bytes,
        )
        source_ext = meta.get("source_ext") if meta else None
        ext = _normalize_ext(source_ext if isinstance(source_ext, str) else None)
        if ext == ".bin":
            ext = _normalize_ext(mimetypes.guess_extension(image.content_type))

        original_filename = f"image_{index:03d}{ext}"
        original_path = media_dir / original_filename
        original_path.write_bytes(image_bytes)

        filename = original_filename
        output_path = original_path
        asset_kind = (
            "office_vector"
            if _is_office_vector(ext)
            else ("vector" if ext == ".svg" else "bitmap")
        )
        svg_renderable = asset_kind != "office_vector"
        pptx_native_supported = True

        manifest.append(_manifest_entry(
            index,
            filename,
            meta,
            output_path,
            original_filename=original_filename,
            asset_kind=asset_kind,
            svg_renderable=svg_renderable,
            pptx_native_supported=pptx_native_supported,
        ))
        return {"src": quote(f"{rel_media_dir}/{filename}", safe="/")}

    # Rewrite OMML equations to LaTeX placeholders before mammoth (which would
    # otherwise drop them); the placeholders are swapped back below.
    visible_file = _docx_show_visible_run_text(input_file, warnings)
    math_injection = _docx_inject_math_latex(visible_file or input_file, warnings)
    if math_injection is not None:
        math_file, math_replacements = math_injection
    else:
        math_file, math_replacements = None, {}
    table_file = None
    table_replacements: dict[str, str] = {}
    mammoth_source = math_file or visible_file or input_file
    table_injection = _docx_inject_tables_markdown(
        mammoth_source, warnings, math_replacements=math_replacements,
    )
    if table_injection is not None:
        table_file, table_replacements = table_injection
        mammoth_source = table_file
    chart_file = None
    chart_replacements: dict[str, str] = {}
    chart_injection = _docx_inject_charts_markdown(mammoth_source)
    if chart_injection is not None:
        chart_file, chart_replacements, chart_warnings = chart_injection
        mammoth_source = chart_file
        if warnings is not None:
            warnings.extend(chart_warnings)
    literal_replacements: dict[str, str] = {}

    def protect_paragraph_text(paragraph):
        texts = mammoth.transforms.get_descendants_of_type(paragraph, mammoth.documents.Text)
        protected = {}
        following = ""
        for text in reversed(texts):
            protected[id(text)] = escape_html_syntax(text.value, literal_replacements, following=following)
            following = text.value + following
        paragraph = mammoth.transforms.element_of_type(
            mammoth.documents.Text, lambda text: text.copy(value=protected[id(text)]),
        )(paragraph)
        return mammoth.transforms.element_of_type(
            mammoth.documents.Hyperlink,
            lambda link: link.copy(href=_docx_link_target(link.href)) if link.href else link,
        )(paragraph)

    try:
        with mammoth_source.open("rb") as f:
            result = mammoth.convert_to_markdown(
                f,
                convert_image=mammoth.images.img_element(_save_image),
                style_map=DOCX_STYLE_MAP,
                transform_document=mammoth.transforms.paragraph(protect_paragraph_text),
            )
    finally:
        if chart_file is not None:
            try:
                chart_file.unlink()
            except OSError:
                pass
        if table_file is not None:
            try:
                table_file.unlink()
            except OSError:
                pass
        for temp_file in (math_file, visible_file):
            if temp_file is None:
                continue
            try:
                temp_file.unlink()
            except OSError:
                pass

    # Clean only Mammoth output, before restoring protected literal text and
    # generated tables whose escaped HTML must never be interpreted as images.
    markdown = _clean_mammoth_markdown(_html_img_to_md(result.value))
    for token, table_markdown in table_replacements.items():
        markdown = markdown.replace(token, table_markdown)
    for token, chart_markdown in chart_replacements.items():
        markdown = markdown.replace(token, chart_markdown)
    for token, latex in math_replacements.items():
        markdown = markdown.replace(token, latex)
    for token, literal in literal_replacements.items():
        markdown = markdown.replace(token, literal)
    # A logo set in a heading style is an image, not a heading.
    markdown = re.sub(r"^#{1,6} (!\[[^\]]*\]\([^)]*\))[ \t]*$", r"\1", markdown, flags=re.M)
    out_file.write_text(markdown, encoding="utf-8")

    if manifest:
        (media_dir / "image_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    if not any(media_dir.iterdir()):
        media_dir.rmdir()
        media_dir = None  # type: ignore[assignment]

    if chart_replacements:
        print(f"   Charts: {len(chart_replacements)} rendered from their cached data")
    for msg in result.messages:
        if msg.type == "warning":
            print(f"   [warn] {msg.message}", file=sys.stderr)
            if warnings is not None:
                warnings.append(msg.message)

    _report_result(out_file, media_dir)
    return markdown


# ─────────────────────────────────────────────────────────────
# HTML → Markdown (markdownify + BeautifulSoup)
# ─────────────────────────────────────────────────────────────

def _escape_html_link_targets(soup) -> None:
    """Encode parentheses in destinations before markdownify emits bare targets."""
    for tag, attr in (("a", "href"), ("img", "src")):
        for element in soup.find_all(tag, attrs={attr: True}):
            element[attr] = element[attr].replace("(", "%28").replace(")", "%29")


_NON_IMAGE_DATA_MIMES = frozenset({
    "application/xhtml+xml",
    "application/json",
    "application/javascript",
    "application/pdf",
})


def _is_data_uri(value: str) -> bool:
    """Return True when value starts with the data: scheme (case-insensitive)."""
    return value[:5].lower() == "data:"


def _decode_base64_image(payload: str, mime: str) -> tuple[bytes, str]:
    """Decode a bounded image and return its bytes and verified extension."""
    if not isinstance(payload, str):
        raise ValueError("expected a base64 string")
    compact = "".join(payload.split())
    if not compact:
        raise ValueError("empty base64 payload")
    if len(compact) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
        raise ValueError(f"image exceeds {MAX_IMAGE_BYTES} byte limit")
    if len(compact) % 4 in (2, 3) and "=" not in compact.rstrip("="):
        compact += "=" * (-len(compact) % 4)
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"invalid base64 payload ({exc})") from exc
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"image exceeds {MAX_IMAGE_BYTES} byte limit")
    ext, _, invalid = detect_image_format(data, mime)
    if invalid or not ext:
        raise ValueError(invalid or "unknown image format")
    return data, ext


def _save_data_uri(data_uri: str, media_dir: Path, index: int) -> str | None:
    """Decode a validated base64 image data URI into media_dir; return filename or None."""
    uri_body, _, _ = data_uri.strip().partition("#")
    if not _is_data_uri(uri_body):
        return None
    header, sep, payload = uri_body[5:].partition(",")
    if not sep:
        return None
    tokens = [part.strip() for part in header.split(";")]
    if len(tokens) < 2 or tokens[-1].lower() != "base64":
        return None
    mime = tokens[0].lower()
    if not mime or any(ch.isspace() for ch in mime):
        return None
    if mime.startswith("text/") or mime in _NON_IMAGE_DATA_MIMES:
        print(
            f"[WARN] Skipping HTML data URI image #{index}: non-image MIME type ({mime})",
            file=sys.stderr,
        )
        return None
    try:
        raw_bytes, detected_ext = _decode_base64_image(unquote(payload), mime)
    except ValueError as exc:
        print(f"[WARN] Skipping HTML data URI image #{index}: {exc}", file=sys.stderr)
        return None
    filename = f"image_{index:03d}{detected_ext}"
    try:
        (media_dir / filename).write_bytes(raw_bytes)
    except OSError as exc:
        print(
            f"[WARN] Skipping HTML data URI image #{index}: cannot write {filename} ({exc})",
            file=sys.stderr,
        )
        return None
    return filename


def _copy_local_image(src: str, base_dir: Path, media_dir: Path, index: int) -> str | None:
    """Copy a local image (relative or file://) inside base_dir into media_dir."""
    parsed = urlsplit(src)
    if parsed.scheme not in ("", "file") or parsed.netloc not in ("", "localhost"):
        return None
    path_str = url2pathname(parsed.path) if parsed.scheme == "file" else unquote(parsed.path)
    candidate = Path(path_str)
    base_root = base_dir.resolve()
    candidate = candidate.resolve() if candidate.is_absolute() else (base_root / candidate).resolve()
    try:
        candidate.relative_to(base_root)
    except ValueError:
        print(
            f"[WARN] Refusing local HTML image outside source directory: {src}",
            file=sys.stderr,
        )
        return None
    if not candidate.is_file():
        return None
    ext = candidate.suffix or ".bin"
    filename = f"image_{index:03d}{ext}"
    shutil.copy2(candidate, media_dir / filename)
    return filename


def _download_remote_image(url: str, media_dir: Path, index: int) -> str | None:
    """Download a public remote image via public_http with bounded streaming and format check."""
    try:
        import public_http
        import requests
    except ImportError as exc:
        print(
            f"[WARN] Skipping remote HTML image {sanitize_url_for_log(url)}: missing dependency ({exc})",
            file=sys.stderr,
        )
        return None
    safe_url = sanitize_url_for_log(url)
    try:
        resp = public_http.get(url, timeout=10, stream=True)
        try:
            resp.raise_for_status()
        except Exception:
            close = getattr(resp, "close", None)
            if callable(close):
                close()
            raise
        content_type = resp.headers.get("Content-Type", "").split(";")[0].strip()
        body = read_bounded_response(resp)
    except public_http.UnsafeUrlError as exc:
        print(f"[WARN] Refusing remote HTML image {safe_url}: {exc}", file=sys.stderr)
        return None
    except (requests.RequestException, OSError, ValueError) as exc:
        print(f"[WARN] Skipping remote HTML image {safe_url}: {exc}", file=sys.stderr)
        return None
    detected_ext, _, invalid = detect_image_format(body, content_type)
    if invalid or not detected_ext:
        print(f"[WARN] Skipping remote HTML image {safe_url}: {invalid}", file=sys.stderr)
        return None
    filename = f"image_{index:03d}{detected_ext}"
    (media_dir / filename).write_bytes(body)
    return filename


_LAZY_PLACEHOLDER_NAMES = frozenset({
    "blank.gif", "spacer.gif", "pixel.gif", "1x1.gif", "transparent.gif", "loading.gif",
})


def _html_image_candidates(img, base_url: str) -> list[str]:
    """Return ordered, sanitized image URL candidates with valid fallback to src."""
    raw_pairs: list[tuple[str, str]] = []
    for attr in ("data-src", "data-original", "data-lazy-src", "data-actualsrc", "src"):
        val = img.get(attr)
        if not isinstance(val, str):
            continue
        cleaned = val.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        prefix = cleaned[:11].lower()
        if prefix.startswith(("javascript:", "mailto:", "about:", "blob:")):
            continue
        if attr != "src" and _is_data_uri(cleaned):
            continue
        raw_pairs.append((attr, cleaned))

    def _is_placeholder(attr: str, value: str) -> bool:
        if attr == "src":
            return False
        name = Path(urlsplit(value).path).name.lower()
        return name in _LAZY_PLACEHOLDER_NAMES

    non_placeholders = [item for item in raw_pairs if not _is_placeholder(*item)]
    ordered = non_placeholders or raw_pairs
    candidates: list[str] = []
    seen: set[str] = set()
    for _, value in ordered:
        resolved = value if _is_data_uri(value) else urljoin(base_url, value)
        if resolved not in seen:
            seen.add(resolved)
            candidates.append(resolved)
    return candidates


def _media_image_ref(src: str, rel_media_dir: str, filename: str) -> str:
    """Relocate an image path while retaining its query and fragment."""
    if _is_data_uri(src):
        _, sep, fragment = src.partition("#")
        return urlunsplit(("", "", quote(f"{rel_media_dir}/{filename}"), "", fragment if sep else ""))
    parsed = urlsplit(src)
    return urlunsplit(("", "", quote(f"{rel_media_dir}/{filename}"), parsed.query, parsed.fragment))


def _process_html_images(
    html: str, base_dir: Path, media_dir: Path, rel_media_dir: str, *, base_url: str = "",
) -> str:
    """Extract & rewrite all <img> srcs in an HTML string."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        print("[ERROR] beautifulsoup4 not installed. Run: pip install beautifulsoup4")
        return html

    soup = BeautifulSoup(html, "html.parser")
    index = 0
    for img in soup.find_all("img"):
        candidates = _html_image_candidates(img, base_url)
        if not candidates:
            continue
        index += 1
        chosen_src = candidates[0]
        filename = None
        for src in candidates:
            if _is_data_uri(src):
                filename = _save_data_uri(src, media_dir, index)
            elif urlparse(src).scheme in ("http", "https"):
                filename = _download_remote_image(src, media_dir, index)
            else:
                filename = _copy_local_image(src, base_dir, media_dir, index)
            if filename:
                chosen_src = src
                break
        if filename:
            img["src"] = _media_image_ref(chosen_src, rel_media_dir, filename)
        elif not (img.get("src") or "").strip():
            img["src"] = chosen_src
    return str(soup)


def _decode_markup(raw: bytes, name: str, *, xhtml: bool = False) -> str:
    """Try BOM, declared charset and UTF-8 before inferring a legacy encoding."""
    from bs4.dammit import EncodingDetector

    declared = bom_encoding(raw)
    if not declared and xhtml:
        # Without a BOM, an XML prolog still identifies the byte order.
        for codec in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            if raw.startswith("<?xml".encode(codec)):
                declared = codec
                break
        else:
            declared = normalized_charset(EncodingDetector.find_declared_encoding(raw), html=False)
    if not declared:
        declared = normalized_charset(declared_html_charset(raw), html=True)
    # Filter every guess too. UnicodeDammit can independently rediscover a
    # rejected meta or XML declaration and run it as a Python codec.
    detector = EncodingDetector(raw, known_definite_encodings=[enc for enc in (declared, "utf-8") if enc])
    for label in detector.encodings:
        charset = normalized_charset(label, html=not xhtml)
        if not charset:
            continue
        try:
            text = decode_charset(raw, charset)
        except UnicodeError:
            continue
        if charset not in (declared, "utf-8"):
            print(
                f"[WARN] {name}: inferred {charset} after strict decoding failed. "
                "Check the text or save the source as UTF-8.",
                file=sys.stderr,
            )
        return text
    print(f"[WARN] {name}: invalid markup encoding. Save the source as UTF-8.", file=sys.stderr)
    return raw.decode("utf-8", errors="replace")


def _convert_html(input_file: Path, out_file: Path) -> str:
    try:
        from markdownify import markdownify
    except ImportError:
        print("[ERROR] markdownify not installed. Run: pip install markdownify")
        return ""

    try:
        from bs4 import BeautifulSoup
    except ImportError:
        print("[ERROR] beautifulsoup4 not installed. Run: pip install beautifulsoup4")
        return ""

    media_dir, rel_media_dir = _ensure_media_dir(out_file)
    raw_html = _decode_markup(input_file.read_bytes(), input_file.name)

    # Strip non-content elements (head/style/script/template) so metadata and
    # never-rendered markup don't leak into MD
    soup = BeautifulSoup(raw_html, "html.parser")
    base = soup.find("base", href=True)
    base_url = urljoin(input_file.resolve().as_uri(), base["href"] if base else "")
    for tag in soup(["head", "style", "script", "noscript", "template"]):
        tag.decompose()
    _escape_html_link_targets(soup)
    html = str(soup)
    html = _process_html_images(
        html, input_file.parent, media_dir, rel_media_dir, base_url=base_url,
    )

    markdown = markdownify(html, heading_style="ATX", bullets="-")
    # Collapse 3+ blank lines to 2 for tidier output
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip() + "\n"
    out_file.write_text(markdown, encoding="utf-8")
    _write_generic_image_manifest(media_dir, rel_media_dir, markdown, "html_image")

    if not any(media_dir.iterdir()):
        media_dir.rmdir()
        media_dir = None  # type: ignore[assignment]

    _report_result(out_file, media_dir)
    return markdown


# ─────────────────────────────────────────────────────────────
# EPUB → Markdown (ebooklib + markdownify)
# ─────────────────────────────────────────────────────────────

def _sanitize_epub_manifest(src: Path) -> tuple[Path, bool]:
    """Return an EPUB path that ebooklib can read.

    Some EPUBs contain OPF manifest entries pointing at files that are missing
    from the ZIP archive. ebooklib reads every manifest item eagerly, so one
    stale entry can abort the whole conversion. When broken entries are found,
    this writes a temporary EPUB with those manifest items and matching spine
    refs removed.
    """
    OPF_NS = "http://www.idpf.org/2007/opf"
    CONT_NS = "urn:oasis:names:tc:opendocument:xmlns:container"

    try:
        with zipfile.ZipFile(src, "r") as zin:
            names = set(zin.namelist())
            if "META-INF/container.xml" not in names:
                return src, False

            container_root = ET.fromstring(zin.read("META-INF/container.xml"))
            rootfile_el = container_root.find(f".//{{{CONT_NS}}}rootfile")
            if rootfile_el is None:
                return src, False

            opf_path = rootfile_el.get("full-path")
            if not opf_path or opf_path not in names:
                return src, False

            opf_root = ET.fromstring(zin.read(opf_path))
            manifest_el = opf_root.find(f"{{{OPF_NS}}}manifest")
            if manifest_el is None:
                return src, False

            opf_dir = posixpath.dirname(opf_path)
            bad_ids: list[str] = []
            bad_hrefs: list[str] = []
            for item_el in list(manifest_el.findall(f"{{{OPF_NS}}}item")):
                href = item_el.get("href", "")
                if not href:
                    continue
                rel = unquote(href)
                zpath = posixpath.normpath(
                    posixpath.join(opf_dir, rel) if opf_dir else rel
                )
                if zpath in names:
                    continue

                item_id = item_el.get("id", "")
                if item_id:
                    bad_ids.append(item_id)
                bad_hrefs.append(href)
                manifest_el.remove(item_el)

            if not bad_hrefs:
                return src, False

            spine_el = opf_root.find(f"{{{OPF_NS}}}spine")
            if spine_el is not None and bad_ids:
                for itemref in list(spine_el.findall(f"{{{OPF_NS}}}itemref")):
                    if itemref.get("idref") in bad_ids:
                        spine_el.remove(itemref)

            ET.register_namespace("", OPF_NS)
            ET.register_namespace("dc", "http://purl.org/dc/elements/1.1/")
            new_opf = ET.tostring(opf_root, encoding="utf-8", xml_declaration=True)

            tmp = tempfile.NamedTemporaryFile(suffix=".epub", delete=False)
            tmp.close()
            out_path = Path(tmp.name)

            with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
                if "mimetype" in names:
                    zout.writestr(
                        zipfile.ZipInfo("mimetype"),
                        zin.read("mimetype"),
                        compress_type=zipfile.ZIP_STORED,
                    )
                for name in zin.namelist():
                    if name == "mimetype":
                        continue
                    if name == opf_path:
                        zout.writestr(name, new_opf)
                    else:
                        zout.writestr(name, zin.read(name))

            preview = ", ".join(bad_hrefs[:3])
            if len(bad_hrefs) > 3:
                preview += " ..."
            print(
                f"[INFO] EPUB manifest sanitized: removed "
                f"{len(bad_hrefs)} broken item(s) [{preview}]"
            )
            return out_path, True
    except (zipfile.BadZipFile, ET.ParseError, OSError) as exc:
        print(
            f"[WARN] EPUB sanitize skipped "
            f"({exc.__class__.__name__}: {exc}); using original file"
        )
        return src, False


def _epub_image_candidates(src: str, document_name: str) -> list[str]:
    """Prefer the chapter-relative path, then an explicit archive path."""
    parsed = urlsplit(src)
    if parsed.scheme or parsed.netloc or not parsed.path:
        return []
    decoded_path = unquote(parsed.path)
    normalized_path = posixpath.normpath(decoded_path).lstrip("/")
    document_dir = posixpath.dirname(document_name)
    relative_path = posixpath.normpath(
        posixpath.join(document_dir, decoded_path)
    ).lstrip("/")

    candidates = [relative_path]
    if "/" in normalized_path and normalized_path != relative_path:
        candidates.append(normalized_path)
    return candidates


def _convert_epub(input_file: Path, out_file: Path) -> str:
    try:
        import ebooklib
        from ebooklib import epub
        from markdownify import markdownify
        from bs4 import BeautifulSoup
    except ImportError as e:
        print(f"[ERROR] Missing dependency: {e.name}. "
              f"Run: pip install ebooklib markdownify beautifulsoup4")
        return ""

    media_dir, rel_media_dir = _ensure_media_dir(out_file)
    sanitized_path, is_temp_copy = _sanitize_epub_manifest(input_file)
    try:
        book = epub.read_epub(str(sanitized_path))
    finally:
        if is_temp_copy:
            try:
                sanitized_path.unlink()
            except OSError:
                pass

    # A basename is usable only when exactly one archive path owns it.
    img_map: dict[str, str] = {}
    basenames: dict[str, str | None] = {}
    for item in book.get_items():
        if item.get_type() not in (ebooklib.ITEM_IMAGE, ebooklib.ITEM_COVER):
            continue
        path = posixpath.normpath(item.file_name).lstrip("/")
        if path in img_map:
            continue
        ext = Path(path).suffix or ".bin"
        filename = f"image_{len(img_map) + 1:03d}{ext}"
        (media_dir / filename).write_bytes(item.get_content())
        img_map[path] = filename
        basename = posixpath.basename(path)
        basenames[basename] = None if basename in basenames else filename

    # Keep the reading order, then retain supplemental documents (e.g. linked
    # footnotes) that an EPUB reader can open outside the linear spine.
    html_parts: list[str] = []
    spine_ids = [sid for sid, _ in book.spine]
    id_to_item = {it.get_id(): it for it in book.get_items_of_type(ebooklib.ITEM_DOCUMENT)}
    # The EPUB 3 navigation document is the book's table of contents, not text.
    extra_ids = [
        sid for sid, item in id_to_item.items()
        if sid not in spine_ids and not isinstance(item, epub.EpubNav)
    ]
    if extra_ids:
        print(
            f"[WARN] EPUB: retaining {len(extra_ids)} document(s) outside the reading spine "
            "after the main text.",
            file=sys.stderr,
        )
    for sid in spine_ids + extra_ids:
        item = id_to_item.get(sid)
        if item is None:
            continue
        # EpubHtml.get_content() reparses the chapter as UTF-8 before returning it.
        chapter = _decode_markup(item.content, item.file_name, xhtml=True)
        soup = BeautifulSoup(chapter, "html.parser")
        inert = soup.find_all(["script", "style", "template"])
        if inert:
            print(
                f"[WARN] EPUB {item.file_name}: omitted {len(inert)} non-rendered "
                "script/style/template element(s).",
                file=sys.stderr,
            )
            for element in inert:
                element.decompose()
        for img in soup.find_all("img"):
            src = img.get("src", "")
            if not src:
                continue
            candidates = _epub_image_candidates(src, item.file_name)
            resolved = next((img_map[c] for c in candidates if c in img_map), None)
            if not resolved and candidates:
                resolved = basenames.get(posixpath.basename(candidates[0]))
            if resolved:
                img["src"] = _media_image_ref(src, rel_media_dir, resolved)
        _escape_html_link_targets(soup)
        body = soup.find("body") or soup
        html_parts.append(str(body))

    combined_html = "\n\n".join(html_parts)
    markdown = markdownify(combined_html, heading_style="ATX", bullets="-")
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip() + "\n"
    out_file.write_text(markdown, encoding="utf-8")
    _write_generic_image_manifest(media_dir, rel_media_dir, markdown, "epub_image")

    if not any(media_dir.iterdir()):
        media_dir.rmdir()
        media_dir = None  # type: ignore[assignment]

    _report_result(out_file, media_dir)
    return markdown


# ─────────────────────────────────────────────────────────────
# IPYNB → Markdown (nbconvert)
# ─────────────────────────────────────────────────────────────

_CANONICAL_IMAGE_MIMES: dict[str, set[str]] = {
    ".png": {"image/png"},
    ".jpg": {"image/jpeg", "image/jpg"},
    ".gif": {"image/gif"},
    ".webp": {"image/webp"},
    ".bmp": {"image/bmp", "image/x-ms-bmp"},
    ".tif": {"image/tiff", "image/tif"},
    ".ico": {"image/x-icon", "image/vnd.microsoft.icon", "image/ico"},
    ".avif": {"image/avif"},
    ".heic": {"image/heic", "image/heif"},
    ".svg": {"image/svg+xml"},
}


def _rewrite_attachment_refs(source: str, paths: dict[str, str]) -> str:
    """Replace attachment destinations without touching prose, code or link titles."""
    parts = []
    cursor = 0
    for start, end in _target_spans(source):
        target = source[start:end]
        match = re.match(r"attachment:([^?#]*)", target, re.IGNORECASE)
        if not match:
            continue
        path = paths.get(unquote(match[1]))
        if path:
            parts.extend((source[cursor:start], path + target[match.end():]))
            cursor = end
    parts.append(source[cursor:])
    return "".join(parts)


def _convert_ipynb(input_file: Path, out_file: Path) -> str:
    try:
        import nbformat
        from nbconvert import MarkdownExporter
        from nbconvert.writers import FilesWriter
    except ImportError:
        print("[ERROR] nbconvert not installed. Run: pip install nbconvert")
        return ""

    # Extract attachments once with notebook-wide names; nbconvert's own
    # attachment extractor can reuse names from different Markdown cells.
    nb = nbformat.reads(read_json_text(input_file), as_version=4)
    extra_outputs: dict[str, bytes] = {}
    rel_media_dir = f"{out_file.stem}_files"
    output_stems = {
        Path(output.metadata["filename"]).stem.casefold()
        for cell in nb.cells
        for output in cell.get("outputs", [])
        if output.get("metadata", {}).get("filename")
    }

    attach_counter = 0
    for cell in nb.cells:
        if cell.cell_type != "markdown":
            continue
        attachments = cell.pop("attachments", None) or {}
        if not attachments:
            continue
        attachment_refs: dict[str, str] = {}
        for att_name, mime_data in attachments.items():
            for mime, b64 in mime_data.items():
                mime = mime.lower()
                if not mime.startswith("image/"):
                    continue
                try:
                    data, ext = _decode_base64_image(b64, mime)
                    allowed_mimes = _CANONICAL_IMAGE_MIMES.get(ext, set())
                    if (
                        mime not in allowed_mimes
                        and ext not in mimetypes.guess_all_extensions(mime)
                        and mime != f"image/{ext[1:]}"
                    ):
                        raise ValueError(f"declared MIME type does not match detected {ext} image")
                except ValueError as exc:
                    print(f"[WARN] Skipping attachment {att_name!r} ({mime}): {exc}", file=sys.stderr)
                    continue
                attach_counter += 1
                filename = f"attachment_{attach_counter:03d}{ext}"
                while Path(filename).stem.casefold() in output_stems:
                    attach_counter += 1
                    filename = f"attachment_{attach_counter:03d}{ext}"
                out_path = f"{rel_media_dir}/{filename}"
                extra_outputs[out_path] = data
                attachment_refs[att_name] = quote(out_path, safe="/")
                break

        if attachment_refs:
            cell.source = _rewrite_attachment_refs(cell.source, attachment_refs)

    exporter = MarkdownExporter()
    body, resources = exporter.from_notebook_node(
        nb, resources={"output_files_dir": rel_media_dir},
    )

    # Merge attachment outputs with whatever nbconvert collected
    resources.setdefault("outputs", {}).update(extra_outputs)
    resources["output_extension"] = ".md"

    writer = FilesWriter(build_directory=str(out_file.parent))
    writer.write(body, resources, notebook_name=out_file.stem)

    markdown = out_file.read_text(encoding="utf-8") if out_file.exists() else body
    media_dir = out_file.parent / rel_media_dir
    _write_generic_image_manifest(media_dir, rel_media_dir, markdown, "ipynb_image")
    _report_result(out_file, media_dir if media_dir.exists() else None)
    return markdown


# ─────────────────────────────────────────────────────────────
# Pandoc fallback
# ─────────────────────────────────────────────────────────────

def _check_pandoc() -> bool:
    return shutil.which("pandoc") is not None


def _prepare_odt_for_pandoc(input_file: Path) -> Path:
    """Expose text containers skipped by Pandoc's ODT reader in a temporary copy."""
    text_ns = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    table_ns = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    draw_ns = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
    try:
        with zipfile.ZipFile(input_file) as source:
            root = ET.fromstring(source.read("content.xml"))
            headers = textboxes = conditional = hidden = 0
            for parent in list(root.iter()):
                for child in list(parent):
                    if child.tag == f"{{{table_ns}}}table-header-rows":
                        index = list(parent).index(child)
                        parent.remove(child)
                        for row in reversed(list(child)):
                            parent.insert(index, row)
                        headers += 1
                    elif child.tag == f"{{{draw_ns}}}frame":
                        textbox = child.find(f"{{{draw_ns}}}text-box")
                        if textbox is None:
                            continue
                        # Keep inline runs, links and line boundaries; geometry
                        # has no Markdown representation. Other frame children
                        # (for example images) remain available to Pandoc.
                        span = ET.Element(f"{{{text_ns}}}span")
                        span.text = textbox.text
                        span.tail = child.tail
                        child.tail = None
                        for index, paragraph in enumerate(list(textbox)):
                            if index:
                                ET.SubElement(span, f"{{{text_ns}}}line-break")
                            if paragraph.tag in {f"{{{text_ns}}}p", f"{{{text_ns}}}h"}:
                                paragraph.tag = f"{{{text_ns}}}span"
                            span.append(paragraph)
                        parent.insert(list(parent).index(child) + 1, span)
                        child.remove(textbox)
                        textboxes += 1
                    elif child.tag == f"{{{text_ns}}}hidden-text":
                        if child.get(f"{{{text_ns}}}is-hidden") in {"true", "1"}:
                            child.text = None
                            child[:] = []
                            hidden += 1
                        child.tag = f"{{{text_ns}}}span"
                        conditional += 1
            if not (headers or textboxes or conditional):
                return input_file
            print(
                f"[WARN] ODT: exposed {headers} table header container(s), flattened "
                f"{textboxes} text box(es), and resolved {conditional} conditional-text "
                f"field(s) for Pandoc; {hidden} author-hidden field(s) omitted. "
                "Text-box geometry is retained only in the source ODT.",
                file=sys.stderr,
            )
            with tempfile.NamedTemporaryFile(suffix=".odt", delete=False) as temporary:
                prepared = Path(temporary.name)
            with zipfile.ZipFile(prepared, "w") as destination:
                for item in source.infolist():
                    content = (
                        ET.tostring(root, encoding="utf-8", xml_declaration=True)
                        if item.filename == "content.xml" else source.read(item.filename)
                    )
                    destination.writestr(item, content)
            return prepared
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        print(f"[WARN] ODT text preparation skipped: {exc}; using original file.", file=sys.stderr)
        return input_file


def _prepare_rtf_for_pandoc(input_file: Path) -> Path:
    """Keep flat fields that Pandoc otherwise silently skips."""
    content = input_file.read_text(encoding="latin-1")
    if any(
        re.fullmatch(r"\\v(?:-?[1-9]\d*)? ?", token.group())
        for token in re.finditer(r"\\(?:[a-zA-Z]+-?\d* ?|[^a-zA-Z])", content)
    ):
        print("[WARN] RTF: author-hidden text is omitted by Pandoc.", file=sys.stderr)
    normalized, count = re.subn(
        r"(?<!\\)(\{(?:\\\*)?\\(?:fldrslt|fldinst)\s+)(?=\S)((?:\\[\s\S]|[^{}\\])+)(\})",
        lambda match: match[1] + "{" + match[2] + "}" + match[3],
        content,
    )
    if not count:
        return input_file
    print(f"[WARN] RTF: normalized {count} flat field container(s) for Pandoc.", file=sys.stderr)
    with tempfile.NamedTemporaryFile(suffix=".rtf", delete=False) as temporary:
        temporary.write(normalized.encode("latin-1"))
        return Path(temporary.name)


def _convert_with_pandoc(
    input_file: Path, out_file: Path, suffix: str, warnings: list[str],
) -> str:
    if not _check_pandoc():
        print(f"[ERROR] Format '{suffix}' requires pandoc. Install it:")
        print("   macOS:   brew install pandoc")
        print("   Ubuntu:  sudo apt install pandoc")
        print("   Windows: https://pandoc.org/installing.html")
        return ""

    input_format, _ = PANDOC_FORMATS[suffix]
    rel_media_dir = f"{out_file.stem}_files"
    media_dir = out_file.parent / rel_media_dir

    prepared = input_file
    if suffix == ".odt":
        prepared = _prepare_odt_for_pandoc(input_file)
    elif suffix == ".rtf":
        prepared = _prepare_rtf_for_pandoc(input_file)
    cmd = [
        "pandoc",
        "-f", input_format,
        "-t", "gfm",
        str(prepared.resolve()),
        "-o", str(out_file.resolve()),
        "--wrap", "none",
        "--strip-comments",
        "--extract-media", str(media_dir.resolve()),
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True,
                                encoding="utf-8", errors="replace",
                                cwd=str(input_file.resolve().parent))
    finally:
        if prepared != input_file:
            prepared.unlink()
    if result.returncode != 0:
        print(f"[ERROR] Pandoc conversion failed:\n{result.stderr}")
        return ""
    if result.stderr.strip():
        diagnostic = result.stderr.strip()
        print(diagnostic, file=sys.stderr)
        warnings.append(diagnostic)
    if not out_file.exists():
        print("[ERROR] Conversion completed but no output file was generated")
        return ""

    markdown = out_file.read_text(encoding="utf-8")

    # Pandoc may URL-encode an absolute media path containing spaces.
    absolute_media = media_dir.resolve().as_posix()
    for absolute in (quote(absolute_media, safe="/:"), absolute_media, str(media_dir.resolve())):
        markdown = markdown.replace(absolute, quote(rel_media_dir))

    # Flatten nested media/ subdir that pandoc creates
    nested_media = media_dir / "media"
    if nested_media.exists():
        for f in nested_media.iterdir():
            destination = media_dir / f.name
            if f.is_file() and not destination.exists() and not destination.is_symlink():
                old_refs = "|".join(
                    re.escape(f"{quote(rel_media_dir)}/media/{name}")
                    for name in {f.name, quote(f.name)}
                )
                new_ref = f"{quote(rel_media_dir)}/{quote(f.name)}"
                rewritten, count = re.subn(
                    rf"(?P<prefix>\]\(<?|src=[\"'])(?:{old_refs})(?=[\s)>\"'])",
                    lambda match: match.group("prefix") + new_ref,
                    markdown,
                )
                if count:
                    shutil.move(str(f), str(destination))
                    markdown = rewritten
        try:
            nested_media.rmdir()
        except OSError:
            pass

    markdown = _html_img_to_md(markdown)
    out_file.write_text(markdown, encoding="utf-8")
    _write_generic_image_manifest(media_dir, rel_media_dir, markdown, "pandoc_image")

    _report_result(out_file, media_dir if media_dir.exists() else None)
    return markdown


_TYPST_HEADING_RE = re.compile(r"^(=+)\s+(.*)$")
_TYPST_FENCE_RE = re.compile(r"`{3,}")


def _typst_text_to_markdown(source: str) -> str:
    """Map Typst headings to Markdown and keep everything else as written.

    Pandoc's Typst reader evaluates the document, so a real project file that
    imports its template, a package, or a custom function fails as a whole.
    This pass evaluates nothing: headings become ``#`` headings, while raw
    blocks (opened anywhere on a line, as in ``#code(```typ``), markup, and
    code calls stay verbatim.
    """
    lines = []
    fence: str | None = None
    for line in source.splitlines():
        heading = _TYPST_HEADING_RE.match(line) if fence is None else None
        for run in _TYPST_FENCE_RE.findall(line):
            if fence is None:
                fence = run
            elif run == fence:
                fence = None
        lines.append(f"{'#' * len(heading.group(1))} {heading.group(2)}" if heading else line)
    return "\n".join(lines) + "\n"


def _convert_typst(input_file: Path, out_file: Path, warnings: list[str]) -> str:
    """Convert through pandoc, falling back to the non-evaluating text pass."""
    if _check_pandoc():
        markdown = _convert_with_pandoc(input_file, out_file, ".typ", warnings)
        if markdown:
            return markdown
        reason = "pandoc could not evaluate the Typst source (imports, packages, or custom functions)"
    else:
        reason = "pandoc is not installed"
    print(f"[INFO] {reason}; keeping the Typst text with headings mapped")
    warnings.append(
        f"{reason}: kept the source text with headings mapped to Markdown; "
        "code calls, show/set rules, and math stay as written Typst"
    )
    markdown = _typst_text_to_markdown(input_file.read_text(encoding="utf-8"))
    out_file.write_text(markdown, encoding="utf-8")
    _report_result(out_file, None)
    return markdown


# ─────────────────────────────────────────────────────────────
# Dispatcher
# ─────────────────────────────────────────────────────────────

_FORMAT_DESC = {
    ".docx":  "Microsoft Word (mammoth)",
    ".html":  "HTML (markdownify)",
    ".htm":   "HTML (markdownify)",
    ".epub":  "EPUB (ebooklib)",
    ".ipynb": "Jupyter Notebook (nbconvert)",
}


def convert_to_markdown(input_path: str, output_path: str | None = None) -> str:
    input_file = Path(input_path)
    if not input_file.exists():
        print(f"[ERROR] File not found: {input_path}")
        return ""

    suffix = input_file.suffix.lower()
    if suffix not in NATIVE_FORMATS and suffix not in PANDOC_FORMATS:
        supported = ", ".join(sorted(NATIVE_FORMATS | PANDOC_FORMATS.keys()))
        print(f"[ERROR] Unsupported format: {suffix}")
        print(f"   Supported: {supported}")
        return ""

    out_file = Path(output_path) if output_path else input_file.with_suffix(".md")
    out_file.parent.mkdir(parents=True, exist_ok=True)

    if suffix in NATIVE_FORMATS:
        desc = _FORMAT_DESC[suffix]
        print(f"[INFO] Converting {desc}: {input_file.name}")
        warnings: list[str] = []
        if suffix == ".docx":
            markdown = _convert_docx(input_file, out_file, warnings)
        elif suffix in (".html", ".htm"):
            markdown = _convert_html(input_file, out_file)
        elif suffix == ".epub":
            markdown = _convert_epub(input_file, out_file)
        elif suffix == ".ipynb":
            markdown = _convert_ipynb(input_file, out_file)
        else:
            markdown = ""
        if markdown:
            profile_path = write_conversion_profile_best_effort(
                input_path=str(input_file),
                markdown_path=out_file,
                converter="doc_to_md.py",
                conversion_type=suffix.lstrip("."),
                warnings=warnings,
            )
            if profile_path:
                print(f"   Wrote conversion profile -> {profile_path}")
        return markdown

    _, format_desc = PANDOC_FORMATS[suffix]
    print(f"[INFO] Converting {format_desc} via pandoc: {input_file.name}")
    warnings = []
    if suffix == ".typ":
        markdown = _convert_typst(input_file, out_file, warnings)
    else:
        markdown = _convert_with_pandoc(input_file, out_file, suffix, warnings)
    if markdown:
        profile_path = write_conversion_profile_best_effort(
            input_path=str(input_file),
            markdown_path=out_file,
            converter="doc_to_md.py",
            conversion_type=suffix.lstrip("."),
            warnings=warnings,
        )
        if profile_path:
            print(f"   Wrote conversion profile -> {profile_path}")
    return markdown


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Convert documents to Markdown "
                    "(pure-Python for common formats, pandoc fallback for the rest)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python doc_to_md.py lecture.docx                # Word → Markdown (mammoth)
  python doc_to_md.py lecture.docx notes.html     # Convert multiple files
  python doc_to_md.py ./docs -o ./markdown        # Convert supported files in a directory
  python doc_to_md.py article.html                # HTML → Markdown (markdownify)
  python doc_to_md.py book.epub                   # EPUB → Markdown (ebooklib)
  python doc_to_md.py notebook.ipynb              # Jupyter → Markdown (nbconvert)
  python doc_to_md.py manuscript.tex              # LaTeX → Markdown (pandoc fallback)

Native formats (no pandoc required):
  .docx  .html/.htm  .epub  .ipynb

Pandoc fallback formats (require system pandoc):
  .doc  .odt  .rtf  .tex/.latex  .rst  .org  .typ
        """,
    )
    parser.add_argument("inputs", nargs="+", help="Input document file(s) or directories")
    parser.add_argument(
        "-o",
        "--output",
        help="Output Markdown file for one input, or output directory for multiple inputs/directories",
    )
    args = parser.parse_args()

    supported_suffixes = set(NATIVE_FORMATS) | set(PANDOC_FORMATS)
    return run_path_batch(
        args.inputs,
        supported_suffixes,
        args.output,
        lambda source, output: bool(convert_to_markdown(str(source), str(output))),
    )


if __name__ == "__main__":
    raise SystemExit(main())
