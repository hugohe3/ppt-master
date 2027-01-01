#!/usr/bin/env python3
"""
SVG Image Embedding Tool
Converts externally referenced images in SVG files to Base64 inline format.

Usage:
    python3 scripts/svg_finalize/embed_images.py <svg_file> [svg_file2] ...
    python3 scripts/svg_finalize/embed_images.py *.svg

Examples:
    python3 scripts/svg_finalize/embed_images.py projects/ppt169_demo/svg_output/01_cover.svg
    python3 scripts/svg_finalize/embed_images.py projects/ppt169_demo/svg_output/*.svg
"""

from __future__ import annotations

import argparse
import base64
import os
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from resource_paths import is_data_uri  # noqa: E402
from svg_xml import (  # noqa: E402
    SVG_NS,
    is_svg_element,
    parse_expansion_svg,
    svg_element_spans,
)

configure_utf8_stdio()


_XLINK_NS = 'http://www.w3.org/1999/xlink'
_RASTER_MIME_TYPES = {
    'png': 'image/png',
    'jpg': 'image/jpeg',
    'jpeg': 'image/jpeg',
    'gif': 'image/gif',
    'tif': 'image/tiff',
    'tiff': 'image/tiff',
    'webp': 'image/webp',
}
_SVG_DOCUMENT_START_RE = re.compile(
    br"\A(?:\xef\xbb\xbf)?[ \t\r\n]*"
    br"(?:<\?xml(?=[ \t\r\n])(?:[^?]|\?(?!>))*\?>[ \t\r\n]*)?"
    br"(?:(?:"
    br"<!--(?:[^-]|-(?!-))*-->"
    br"|<!DOCTYPE[ \t\r\n]+svg(?=[ \t\r\n\[>])"
    br"(?:[^>\"']|\"[^\"]*\"|'[^']*')*>"
    br")[ \t\r\n]*)*"
    br"<svg(?:[ \t\r\n:]|/?>|\Z)"
)


def get_mime_type(filename: str, file_bytes: bytes | None = None) -> str:
    """Return the MIME type based on file bytes first, then extension."""
    if file_bytes:
        if file_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            return 'image/png'
        if file_bytes.startswith(b"\xff\xd8\xff"):
            return 'image/jpeg'
        if file_bytes.startswith((b"GIF87a", b"GIF89a")):
            return 'image/gif'
        if file_bytes.startswith((b"II*\x00", b"MM\x00*")):
            return 'image/tiff'
        if file_bytes.startswith(b"RIFF") and file_bytes[8:12] == b"WEBP":
            return 'image/webp'
        if _SVG_DOCUMENT_START_RE.match(file_bytes):
            return 'image/svg+xml'

    ext = filename.rsplit('.', 1)[-1].lower()
    if ext == 'svg':
        return 'image/svg+xml'
    return _RASTER_MIME_TYPES.get(ext, 'application/octet-stream')


def get_file_size_str(size_bytes: int) -> str:
    """Convert byte count to a human-readable file size string."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.1f} MB"

def _optimize_image_bytes(img_bytes: bytes, mime_type: str,
                          compress: bool = False,
                          max_dimension: int | None = None) -> bytes:
    """Optionally compress and/or downscale image bytes.

    Returns the (possibly optimized) image bytes. Falls back to the
    original bytes if PIL is not available or optimization fails.
    """
    if not compress and not max_dimension:
        return img_bytes

    try:
        from PIL import Image as PILImage
        from PIL import ImageOps
        import io
    except ImportError:
        return img_bytes

    try:
        img = PILImage.open(io.BytesIO(img_bytes))
    except (OSError, ValueError, PILImage.DecompressionBombError):
        return img_bytes

    # Multi-frame images (animated GIF / WebP / APNG): resize/re-save below
    # keeps frame 0 only, silently flattening the animation. Pass the
    # original bytes through — animations are exempt from compression and
    # the size cap.
    if getattr(img, 'is_animated', False):
        if max_dimension:
            w, h = img.size
            if w > max_dimension or h > max_dimension:
                print(f"  [WARN] Animated image kept as-is ({w}x{h} exceeds "
                      f"max dimension {max_dimension}px); animations are "
                      f"exempt from size limits")
        return img_bytes

    source_format = img.format
    img = ImageOps.exif_transpose(img)
    changed = False

    # Downscale if exceeding max_dimension
    if max_dimension:
        w, h = img.size
        if w > max_dimension or h > max_dimension:
            ratio = min(max_dimension / w, max_dimension / h)
            new_w, new_h = max(1, int(w * ratio)), max(1, int(h * ratio))
            img = img.resize((new_w, new_h), PILImage.LANCZOS)
            changed = True

    # Compress
    if compress or changed:
        buf = io.BytesIO()
        if mime_type == 'image/jpeg':
            if img.mode in ('RGBA', 'P'):
                img = img.convert('RGB')
            img.save(buf, format='JPEG', quality=85, optimize=True)
        elif mime_type == 'image/png':
            img.save(buf, format='PNG', optimize=True)
        else:
            # For other formats, just re-save
            fmt = source_format or 'PNG'
            img.save(buf, format=fmt)

        optimized = buf.getvalue()
        # Only use optimized version if it's actually smaller
        if len(optimized) < len(img_bytes):
            return optimized

    return img_bytes


def embed_images_in_svg(svg_path: str, dry_run: bool = False,
                        compress: bool = False,
                        max_dimension: int | None = None) -> tuple[int, int]:
    """
    Convert externally referenced images in an SVG file to Base64 inline format.

    Args:
        svg_path: SVG file path
        dry_run: If True, only show which images would be processed without modifying the file
        compress: If True, compress images before embedding (JPEG quality=85, PNG optimize)
        max_dimension: If set, downscale images exceeding this dimension on either axis

    Returns:
        tuple: (number of images processed, file size after embedding)
    """
    path = Path(svg_path)
    content = path.read_bytes()
    original_size = len(content)
    root = parse_expansion_svg(content, preserve_markup=True)
    images_found = []
    replacements = {}
    for image in root.iter():
        if not is_svg_element(image, 'image', root=root):
            continue
        attr = 'href' if 'href' in image.attrib else f'{{{_XLINK_NS}}}href'
        img_path = image.get(attr, '')
        if is_data_uri(img_path) or Path(img_path).suffix[1:].lower() not in _RASTER_MIME_TYPES:
            continue

        full_path = path.parent / img_path
        if not full_path.is_file():
            print(f"  [WARN] Image not found: {img_path}")
            images_found.append((img_path, "NOT FOUND", 0, None))
            continue

        img_size = full_path.stat().st_size

        if dry_run:
            images_found.append((img_path, "WILL EMBED", img_size, None))
            continue

        img_bytes = full_path.read_bytes()
        mime_type = get_mime_type(img_path, img_bytes)
        optimized_bytes = _optimize_image_bytes(
            img_bytes, mime_type, compress=compress, max_dimension=max_dimension)
        b64_data = base64.b64encode(optimized_bytes).decode('ascii')
        replacements[image] = attr, f'data:{mime_type};base64,{b64_data}'

        saved = len(img_bytes) - len(optimized_bytes)
        if saved > 0 and (compress or max_dimension):
            pct = saved / len(img_bytes) * 100
            sizes = f"{get_file_size_str(img_size)} → {get_file_size_str(len(optimized_bytes))}"
            images_found.append((img_path, "EMBEDDED", img_size, f"{sizes}, saved {pct:.0f}%"))
        else:
            images_found.append((img_path, "EMBEDDED", img_size, None))

    if replacements:
        # Preserve hyperlinks, XML declarations and all other surrounding markup verbatim.
        spans = svg_element_spans(content, root, list(replacements), 'Image references')
        ET.register_namespace('', SVG_NS)
        ET.register_namespace('xlink', _XLINK_NS)
        for image, (attr, uri) in replacements.items():
            image.set(attr, uri)
        chunks = []
        cursor = 0
        for image, span in spans.items():
            if span.start < cursor:
                continue  # Already included in a rewritten ancestor.
            image.tail = None  # The tail lies outside the replaced span.
            chunks.extend((content[cursor:span.start], ET.tostring(image, encoding='utf-8')))
            cursor = span.end
        chunks.append(content[cursor:])
        content = b''.join(chunks)
        path.write_bytes(content)
    new_size = len(content)
    
    # Print processed images
    if images_found:
        print(f"\n[FILE] {os.path.basename(svg_path)}")
        for img_path, status, size, opt_info in images_found:
            size_str = get_file_size_str(size) if size > 0 else ""
            if status == "EMBEDDED":
                if opt_info:
                    print(f"   [OK] {img_path} ({opt_info})")
                else:
                    print(f"   [OK] {img_path} ({size_str})")
            elif status == "WILL EMBED":
                print(f"   [PREVIEW] {img_path} ({size_str}) [dry-run]")
            else:
                print(f"   [FAIL] {img_path} ({status})")
        
        print(f"   [SIZE] {get_file_size_str(original_size)} -> {get_file_size_str(new_size)}")
    
    processed_count = len(images_found) if dry_run else len(replacements)
    return (processed_count, new_size)


def main(argv: list[str] | None = None) -> int:
    """Run the CLI entry point."""
    parser = argparse.ArgumentParser(
        description='Convert externally referenced images in SVG files to Base64 inline format',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  %(prog)s 01_cover.svg                # Process a single file
  %(prog)s *.svg                       # Process all SVGs in current directory
  %(prog)s --dry-run *.svg             # Preview files to be processed
        '''
    )
    parser.add_argument('files', nargs='+', help='SVG files to process')
    parser.add_argument('--dry-run', '-n', action='store_true',
                        help='Only show which images would be processed, without modifying files')
    parser.add_argument('--compress', action='store_true',
                        help='Compress images before embedding (JPEG quality=85, PNG optimize)')
    parser.add_argument('--max-dimension', type=int, default=None,
                        help='Downscale images exceeding this dimension on either axis (e.g., 2560)')

    args = parser.parse_args(argv)

    if args.dry_run:
        print("[INFO] Dry-run mode: only preview, no modification\n")
    if args.compress:
        print("[INFO] Compression enabled: JPEG quality=85, PNG optimize")
    if args.max_dimension:
        print(f"[INFO] Max dimension: {args.max_dimension}px")
    
    total_images = 0
    total_files = 0
    failed = False
    
    for svg_file in args.files:
        if not os.path.exists(svg_file):
            print(f"[ERROR] File not found: {svg_file}")
            continue
        
        if not svg_file.lower().endswith('.svg'):
            print(f"[SKIP] Skipping non-SVG file: {svg_file}")
            continue

        try:
            images, _ = embed_images_in_svg(
                svg_file, dry_run=args.dry_run, compress=args.compress, max_dimension=args.max_dimension,
            )
        except (ET.ParseError, LookupError, OSError, ValueError) as exc:
            print(f"[ERROR] {svg_file}: {exc}", file=sys.stderr)
            failed = True
            continue
        if images > 0:
            total_images += images
            total_files += 1
    
    print(f"\n{'=' * 50}")
    if args.dry_run:
        print(f"[PREVIEW] Will process {total_images} images in {total_files} files")
    else:
        print(f"[DONE] Embedded {total_images} images in {total_files} files")
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
