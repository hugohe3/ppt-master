#!/usr/bin/env python3
"""Shared image download bounds and payload-format verification for source converters.

Usage:
    Imported by source_to_md/web_to_md.py and source_to_md/doc_to_md.py.

Examples:
    ext, kind, err = detect_image_format(data, "image/png")

Dependencies:
    Standard library only.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit
from xml.etree import ElementTree as ET

from _text_encoding import bom_encoding, normalized_charset
from svg_xml import _XML_ENCODING_RE, is_svg_element

MAX_IMAGE_BYTES = 50 * 1024 * 1024  # 50 MiB per downloaded source image

# Preserve source-only formats in Markdown without staging them for native export.
BITMAP_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".tif"}
OFFICE_VECTOR_EXTENSIONS = {".emf", ".wmf"}
NATIVE_IMAGE_SUFFIXES = BITMAP_IMAGE_SUFFIXES | OFFICE_VECTOR_EXTENSIONS | {".svg"}
SOURCE_IMAGE_SUFFIXES = NATIVE_IMAGE_SUFFIXES | {".ico", ".avif", ".heic", ".heif"}

_XML_PROLOG_RE = re.compile(
    r"^(?:\s+|<\?[^?]*\?>|<!--.*?-->|<!DOCTYPE\b[^>]*>)+",
    re.IGNORECASE | re.DOTALL,
)


def image_manifest_format(suffix: str) -> dict[str, str | bool]:
    """Describe the format actually saved, including any intake conversion."""
    ext = suffix.lower()
    if ext in OFFICE_VECTOR_EXTENSIONS:
        kind = "office_vector"
    else:
        kind = "vector" if ext == ".svg" else "bitmap"
    return {
        "asset_kind": kind,
        "svg_renderable": ext in BITMAP_IMAGE_SUFFIXES or ext == ".svg",
        "pptx_native_supported": ext in NATIVE_IMAGE_SUFFIXES,
    }


def sanitize_url_for_log(url: str) -> str:
    """Strip userinfo, query string, and fragment before logging a URL."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = f"{host}:{parsed.port}" if parsed.port else host
        return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))
    except ValueError:
        return "<invalid-url>"


def _has_explicit_iter_content(response: object) -> bool:
    """Return True when response defines iter_content rather than synthesizing mock attrs."""
    if getattr(type(response), "iter_content", None) is not None:
        return True
    return "iter_content" in getattr(response, "__dict__", {})


def read_bounded_response(response: object, *, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    """Read an HTTP response body up to max_bytes and ensure the response is closed."""
    try:
        headers = getattr(response, "headers", None) or {}
        raw_len = headers.get("Content-Length") or headers.get("content-length")
        if raw_len is not None:
            try:
                declared = int(str(raw_len).strip())
            except ValueError:
                declared = -1
            if declared > max_bytes:
                raise ValueError(f"image exceeds {max_bytes} byte limit (Content-Length={declared})")

        if _has_explicit_iter_content(response):
            mod = type(response).__module__
            iterator = None
            if mod.startswith("curl_cffi"):
                if getattr(response, "queue", None) is not None and getattr(response, "curl", None) is not None:
                    iterator = response.iter_content()  # type: ignore[attr-defined]
            elif mod.startswith("requests."):
                if getattr(response, "raw", None) is not None or getattr(response, "_content_consumed", False):
                    iterator = response.iter_content(chunk_size=65536)  # type: ignore[attr-defined]
            else:
                iterator = response.iter_content(chunk_size=65536)  # type: ignore[attr-defined]

            if iterator is not None:
                chunks: list[bytes] = []
                total = 0
                for chunk in iterator:
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"image exceeds {max_bytes} byte limit")
                    chunks.append(chunk)
                return b"".join(chunks)

        body = getattr(response, "content", b"") or b""
        if len(body) > max_bytes:
            raise ValueError(f"image exceeds {max_bytes} byte limit")
        return bytes(body)
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()


def _detect_svg(body: bytes) -> bool:
    """Return True when body is a well-formed, entity-free SVG document."""
    encoding = bom_encoding(body) or "utf-8"
    try:
        text = body.decode(encoding)
    except UnicodeDecodeError:
        return False
    # Reject embedded NULs so byte-level XML autodetection cannot bypass the entity check.
    if "\x00" in text or re.search(r"<!ENTITY", text, re.IGNORECASE):
        return False
    # Expat cannot read raw UTF-32 and ignores declarations on Unicode input.
    # Check the declaration against the BOM before passing decoded text.
    wide = encoding in ("utf-16", "utf-32")
    if wide and (declaration := _XML_ENCODING_RE.match(text)):
        endian = "-le" if body.startswith(b"\xff\xfe") else "-be"
        if normalized_charset(declaration[1], html=False) not in (encoding, encoding + endian):
            return False
    try:
        root = ET.fromstring(text if wide else body)
    except (ET.ParseError, LookupError, ValueError):
        return False
    return is_svg_element(root, "svg")


def detect_image_format(
    body: bytes,
    content_type: str = "",
) -> tuple[str | None, str | None, str | None]:
    """Verify real image bytes and return (extension, asset_kind, error_reason).

    Recognizes PNG, JPEG, GIF, WebP, BMP, TIFF, ICO, AVIF/HEIF, and valid SVG.
    Rejects empty responses, HTML (even with BOM or leading comments), PDF, JSON,
    and unrecognized payloads.
    """
    if not body:
        return None, None, "empty response body"

    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "bitmap", None
    if body.startswith(b"\xff\xd8\xff"):
        return ".jpg", "bitmap", None
    if body.startswith((b"GIF87a", b"GIF89a")):
        return ".gif", "bitmap", None
    if len(body) >= 12 and body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return ".webp", "bitmap", None
    if body.startswith(b"BM") and len(body) >= 14:
        return ".bmp", "bitmap", None
    if body.startswith((b"II*\x00", b"MM\x00*")):
        return ".tif", "bitmap", None
    if body.startswith(b"\x00\x00\x01\x00"):
        return ".ico", "bitmap", None
    if len(body) >= 12 and body[4:8] == b"ftyp" and body[8:12] in {
        b"avif", b"avis", b"heic", b"heix", b"heif", b"mif1",
    }:
        ext = ".avif" if body[8:12] in {b"avif", b"avis"} else ".heic"
        return ext, "bitmap", None

    if _detect_svg(body):
        return ".svg", "vector", None

    if body.startswith(b"%PDF-"):
        return None, None, "PDF document returned instead of image bytes"

    unbom = body[3:] if body.startswith(b"\xef\xbb\xbf") else body
    preview = unbom[:1024].decode("utf-8", errors="ignore")
    stripped = _XML_PROLOG_RE.sub("", preview).lstrip().lower()
    if stripped.startswith(("<!doctype html", "<html", "<head", "<body", "<script")):
        return None, None, "HTML document returned instead of image bytes"
    if stripped.startswith(("{", "[")):
        return None, None, "JSON/text payload returned instead of image bytes"

    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type.startswith("text/") or media_type in {
        "application/xhtml+xml", "application/json", "application/javascript", "application/pdf",
    }:
        return None, None, f"non-image Content-Type ({media_type})"
    return None, None, "unrecognized or non-image payload bytes"
