#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
web_to_md.py - Web Page to Markdown Converter (Python Version)

Usage:
    python scripts/source_to_md/web_to_md.py <url>
    python scripts/source_to_md/web_to_md.py <url1> <url2> ...
    python scripts/source_to_md/web_to_md.py -f urls.txt
    python scripts/source_to_md/web_to_md.py <url> -o output.md
    python scripts/source_to_md/web_to_md.py <url> --inspect-images
    python scripts/source_to_md/web_to_md.py <url> --select-images 1,3 --image-timeout 10

Dependencies:
    pip install requests beautifulsoup4

TLS fingerprint handling:
    Some sites (e.g., WeChat mp.weixin.qq.com) block Python's default 'requests'
    library based on TLS fingerprints (JA3). If 'curl_cffi' is installed, this script
    uses it to impersonate a modern Chrome fingerprint and bypass such blocks. If
    'curl_cffi' is unavailable, it silently falls back to plain 'requests' — so
    non-blocking sites still work without the extra dependency.

    Public-only requests pin validated addresses: curl_cffi uses CURLOPT_RESOLVE
    while requests uses connection-local validation and numeric socket targets.
    Both retain the URL hostname for TLS verification. Environment proxies are
    disabled in this mode because a proxy could resolve the target again;
    --allow-private-hosts restores proxy use and unrestricted address resolution.

    Install for WeChat / Chinese-portal coverage:
        pip install curl_cffi

    If curl_cffi is unavailable on your platform, the Node.js counterpart
    (scripts/source_to_md/web_to_md.cjs) remains available as a fallback.
"""

from __future__ import annotations

import argparse
import datetime
import io
import ipaddress
import json
import math
import os
import re
import unicodedata
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from email.message import Message
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from _batch import unique_output_path  # noqa: E402
from _text_encoding import (  # noqa: E402
    bom_encoding, content_type_charset, declared_html_charset, decode_charset, normalized_charset,
)
from _dispatcher import (  # noqa: E402
    DOC_SUFFIXES,
    EXCEL_SUFFIXES,
    LEGACY_EXCEL_SUFFIXES,
    PDF_SUFFIXES,
    PRESENTATION_SUFFIXES,
    build_conversion_command,
)
from _conversion_profile import (  # noqa: E402
    profile_path_for,
    record_source_url,
    write_conversion_profile_best_effort,
)

configure_utf8_stdio()

# Help must not depend on the optional conversion packages: a stdlib-only
# interpreter still gets the argparse usage (docs/rules/code-style.md §4).
_HELP_REQUESTED = __name__ == "__main__" and any(
    arg in {"-h", "--help"} for arg in sys.argv[1:]
)
if not _HELP_REQUESTED:
    try:
        import requests
        from bs4 import BeautifulSoup, Comment, NavigableString, Tag
        from urllib3.util import parse_url
    except ImportError:
        print("Error: This script requires 'requests' and 'beautifulsoup4'.", file=sys.stderr)
        print("Please run: pip install requests beautifulsoup4", file=sys.stderr)
        sys.exit(1)

# Prefer curl_cffi for TLS-fingerprint impersonation (bypasses JA3 blocking on
# sites like WeChat). Fall back to plain requests when it's not installed.
try:
    from curl_cffi import CurlOpt  # type: ignore
    from curl_cffi import requests as curl_requests  # type: ignore
    _CURL_IMPERSONATE = "chrome120"
except ImportError:
    CurlOpt = None
    curl_requests = None
    _CURL_IMPERSONATE = None


class _UnsafeUrlError(ValueError):
    """Reject a URL that cannot be verified as a public HTTP(S) target."""


_NON_PUBLIC_IPV4_NETWORKS = tuple(ipaddress.ip_network(network) for network in (
    "0.0.0.0/8", "100.64.0.0/10", "240.0.0.0/4",
))


def _check_url_characters(url: str) -> None:
    """Reject characters clients could strip or reinterpret before parsing."""
    if "\\" in url or any(char.isspace() or unicodedata.category(char) == "Cc" for char in url):
        raise _UnsafeUrlError("Refusing URL containing backslash, whitespace, or control characters")


def _prepare_url(url: str) -> str:
    """Return the client's URL only when both parsers agree on its hostname."""
    _check_url_characters(url)
    try:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise _UnsafeUrlError("Only HTTP(S) URLs with a hostname are allowed")
        prepared = requests.PreparedRequest()
        prepared.prepare_url(url, None)
        hostname = parse_url(prepared.url).host
        # The raw hostname must survive preparation unchanged, so a host the
        # client decodes differently (percent-encoded labels) is refused. An IDN
        # host legitimately becomes punycode; compare its IDNA form. urllib3
        # keeps IPv6 brackets; urlparse does not.
        raw_host = parsed.hostname
        if not raw_host.isascii():
            try:
                raw_host = raw_host.encode("idna").decode("ascii")
            except UnicodeError as exc:
                raise _UnsafeUrlError(f"Invalid internationalized hostname: {exc}") from exc
        if not hostname or raw_host.lower() != hostname.strip("[]").lower():
            raise _UnsafeUrlError("Refusing URL with inconsistent parsed hostnames")
        return prepared.url
    except (ValueError, requests.exceptions.RequestException) as exc:
        if isinstance(exc, _UnsafeUrlError):
            raise
        raise _UnsafeUrlError(f"Invalid URL: {exc}") from exc


def _resolve_public_addresses(hostname: str) -> list:
    """Resolve once and validate every address before any socket is created."""
    try:
        addresses = [ipaddress.ip_address(hostname)]
    except ValueError:
        try:
            addresses = [
                ipaddress.ip_address(info[4][0])
                for info in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
            ]
        except (OSError, ValueError) as exc:
            raise _UnsafeUrlError(f"Cannot validate URL hostname {hostname}: {exc}") from exc
    if not addresses:
        raise _UnsafeUrlError(f"Cannot resolve URL hostname {hostname}")
    if CONFIG["allow_private_hosts"]:
        return addresses
    for address in addresses:
        scoped = getattr(address, "scope_id", None)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        if (address.is_loopback or address.is_link_local
                or address.is_private or address.is_unspecified
                or address.is_multicast or address.is_reserved
                or scoped
                or any(address in network for network in _NON_PUBLIC_IPV4_NETWORKS)):
            raise _UnsafeUrlError(
                f"Refusing non-public URL target: {hostname} resolves to {address} "
                "(pass --allow-private-hosts for intranet or localhost pages)"
            )
    return list(dict.fromkeys(addresses))


def _validate_public_url(url: str) -> tuple[str, list]:
    """Return the prepared URL and its validated addresses for transport use."""
    prepared = _prepare_url(url)
    hostname = parse_url(prepared).host.strip("[]")
    return prepared, _resolve_public_addresses(hostname)


class _PublicConnectionMixin:
    """Keep urllib3's hostname/TLS handling but connect only to checked IPs."""

    def _new_conn(self):
        from urllib3.exceptions import ConnectTimeoutError, NewConnectionError
        from urllib3.util import Timeout

        addresses = _resolve_public_addresses(self._dns_host)
        error = None
        for address in addresses:
            sock = None
            try:
                family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
                sock = socket.socket(family, socket.SOCK_STREAM)
                for option in self.socket_options or ():
                    sock.setsockopt(*option)
                if self.timeout is not Timeout.DEFAULT_TIMEOUT:
                    sock.settimeout(self.timeout)
                if self.source_address:
                    sock.bind(self.source_address)
                # Numeric addresses go straight to connect; no second DNS lookup.
                sock.connect((str(address), self.port))
                sys.audit("http.client.connect", self, self.host, self.port)
                return sock
            except OSError as exc:
                error = exc
                if sock is not None:
                    sock.close()
        if isinstance(error, socket.timeout):
            raise ConnectTimeoutError(self, f"Connection to {self.host} timed out") from error
        raise NewConnectionError(self, f"Failed to establish a new connection: {error}") from error


def _public_http_adapter():
    """Build isolated pools without patching requests or urllib3 globally."""
    from urllib3.connection import HTTPConnection, HTTPSConnection
    from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

    class PublicHTTPConnection(_PublicConnectionMixin, HTTPConnection):
        pass

    class PublicHTTPSConnection(_PublicConnectionMixin, HTTPSConnection):
        pass

    class PublicHTTPConnectionPool(HTTPConnectionPool):
        ConnectionCls = PublicHTTPConnection

    class PublicHTTPSConnectionPool(HTTPSConnectionPool):
        ConnectionCls = PublicHTTPSConnection

    adapter = requests.adapters.HTTPAdapter()
    adapter.poolmanager.pool_classes_by_scheme = {
        "http": PublicHTTPConnectionPool,
        "https": PublicHTTPSConnectionPool,
    }
    return adapter


def _validate_response_redirect(response, **kwargs) -> None:
    """Check requests redirects before its redirect engine sends the next hop."""
    try:
        response_url, _ = _validate_public_url(response.url)
        if response.is_redirect:
            # Match requests' decoding of the HTTP Location header.
            location = response.headers["location"].encode("latin1").decode("utf8")
            _check_url_characters(location)
            next_url, _ = _validate_public_url(urljoin(response_url, location))
            response.headers["location"] = next_url
    except _UnsafeUrlError:
        response.close()
        raise


def _curl_http_get(url: str, *, headers: dict | None, timeout: float | None,
                   verify: bool, stream: bool):
    """Pin each curl hop with CURLOPT_RESOLVE, retaining Chrome impersonation."""
    cookies = requests.cookies.RequestsCookieJar()
    headers = requests.structures.CaseInsensitiveDict(headers or {})
    max_redirects = requests.models.DEFAULT_REDIRECT_LIMIT
    for redirect_count in range(max_redirects + 1):
        url, addresses = _validate_public_url(url)
        curl_options = {}
        if not CONFIG["allow_private_hosts"]:
            target = parse_url(url)
            port = target.port if target.port is not None else (443 if target.scheme == "https" else 80)
            # IPv6 addresses need brackets in libcurl's host:port:address list.
            pinned = ",".join(f"[{ip}]" if ip.version == 6 else str(ip) for ip in addresses)
            curl_options = {CurlOpt.RESOLVE: [f"{target.host}:{port}:{pinned}"], CurlOpt.PROXY: ""}
        response = curl_requests.get(
            url, headers=headers, timeout=timeout, verify=verify,
            impersonate=_CURL_IMPERSONATE, stream=stream,
            allow_redirects=False, cookies=cookies, curl_options=curl_options, quote=False,
        )
        try:
            _validate_public_url(response.url)
        except _UnsafeUrlError:
            response.close()
            raise
        if response.status_code not in (301, 302, 303, 307, 308):
            return response
        location = response.headers.get("Location")
        if not location:
            return response
        try:
            _check_url_characters(location)
            next_url, _ = _validate_public_url(urljoin(response.url, location))
            if redirect_count >= max_redirects:
                raise requests.exceptions.TooManyRedirects(
                    f"Exceeded {max_redirects} redirects.", response=response,
                )
            cookie_headers = Message()
            for value in response.headers.get_list("Set-Cookie"):
                cookie_headers.add_header("Set-Cookie", value)
            cookies.extract_cookies(
                requests.cookies.MockResponse(cookie_headers), Request(response.url),
            )
            if requests.Session().should_strip_auth(response.url, next_url):
                headers = headers.copy()
                for name in ("Authorization", "Cookie", "Host"):
                    headers.pop(name, None)
            url = next_url
        finally:
            response.close()


def _http_get(url: str, *, headers: dict | None = None, timeout: float | None = None,
              verify: bool = True, stream: bool = False):
    """HTTP GET with curl_cffi preferred, requests fallback.

    Using curl_cffi lets this script fetch sites that reject Python's default
    TLS fingerprint (notably mp.weixin.qq.com). Signature mirrors the subset of
    requests.get() this script actually uses.
    """
    if curl_requests is not None:
        return _curl_http_get(
            url, headers=headers, timeout=timeout, verify=verify, stream=stream,
        )
    url, _ = _validate_public_url(url)
    with requests.Session() as session:
        if not CONFIG["allow_private_hosts"]:
            session.trust_env = False
            adapter = _public_http_adapter()
            session.mount("http://", adapter)
            session.mount("https://", adapter)
        response = session.get(
            url, headers=headers, timeout=timeout, verify=verify, stream=stream,
            hooks={"response": _validate_response_redirect},
        )
    try:
        _validate_public_url(response.url)
    except _UnsafeUrlError:
        response.close()
        raise
    return response


BODY_SHORTFALL_MIN_CHARS = 200
BODY_SHORTFALL_RATIO = 0.25


def _page_visible_text(soup) -> str:
    """Return the page's rendered text with scripts, styles, and noscript removed."""
    for node in soup(["script", "style", "noscript", "template"]):
        node.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ")).strip()


def _body_shortfall_warning(markdown_text: str, page_text: str) -> str | None:
    """Warn when the extracted body is a sliver of the text the page shows.

    A content container that the extractor did not recognise yields a short,
    plausible-looking Markdown file; comparing it against the page's visible
    text turns that silent loss into a warning the caller can act on.
    """
    body_chars = len(re.sub(r"\s+", "", markdown_text))
    page_chars = len(re.sub(r"\s+", "", page_text))
    if body_chars >= BODY_SHORTFALL_MIN_CHARS or page_chars < BODY_SHORTFALL_MIN_CHARS * 2:
        return None
    if body_chars > page_chars * BODY_SHORTFALL_RATIO:
        return None
    return (
        f"body extraction kept {body_chars} characters while the page shows "
        f"{page_chars}; the content container was not recognised, so verify "
        "the Markdown against the page before using it as a source"
    )


def _decode_quality_score(text: str) -> int:
    """Score obvious decode artifacts; lower is better."""
    mojibake_markers = [
        "�", "锟", "Ã", "Â", "â€", "â€™", "â€œ", "â€\x9d",
        "琚", "佸", "鍦", "涓", "鏄", "寤", "骞", "鏈", "鏃", "鈥",
    ]
    marker_hits = sum(text.count(marker) for marker in mojibake_markers)
    control_hits = sum(1 for ch in text if ord(ch) < 32 and ch not in "\t\n\r")
    return marker_hits * 20 + control_hits * 10 + text.count("\ufffd") * 50


def _decode_response_text(response) -> str:
    """Decode HTTP response bytes without letting guessed encodings override declarations."""
    raw = response.content
    content_type = response.headers.get("Content-Type") or response.headers.get("content-type") or ""
    media_type = content_type.partition(";")[0].strip().lower()
    is_html = media_type in ("text/html", "application/xhtml+xml")
    if not media_type:
        is_html = not is_plain_text_document(getattr(response, "url", ""), raw[:4096].decode("latin-1"))
    labels = [bom_encoding(raw), content_type_charset(content_type)]
    if is_html:
        labels.append(declared_html_charset(raw))
    declared = []
    for label in labels:
        enc = normalized_charset(label, html=is_html)
        if not enc or enc in declared:
            continue
        declared.append(enc)
        try:
            return decode_charset(raw, enc)
        except UnicodeDecodeError:
            continue

    candidates = []
    for enc in [
        getattr(response, "encoding", None),
        getattr(response, "apparent_encoding", None),
        "utf-8",
        "gb18030",
        "big5",
    ]:
        enc = normalized_charset(enc, html=is_html)
        if enc and enc not in candidates:
            candidates.append(enc)

    decoded = []
    for enc in candidates:
        try:
            text = decode_charset(raw, enc)
        except UnicodeDecodeError:
            continue
        decoded.append((_decode_quality_score(text), enc, text))

    if decoded:
        decoded.sort(key=lambda item: item[0])
        return decoded[0][2]

    # Every strict decode failed: the page carries a few bad bytes. Keep the
    # declared charset in the running instead of dropping to UTF-8, and let
    # the artifact score pick the lossy decode that damages the least text.
    lossy = []
    for enc in declared + [enc for enc in candidates if enc not in declared]:
        try:
            text = decode_charset(raw, enc, errors="replace")
        except LookupError:
            continue
        lossy.append((_decode_quality_score(text), enc, text))
    if lossy:
        lossy.sort(key=lambda item: item[0])
        return lossy[0][2]
    return raw.decode("utf-8", errors="replace")

try:
    from PIL import Image, ImageOps
    PILLOW_AVAILABLE = True
except ImportError:
    PILLOW_AVAILABLE = False
    if not _HELP_REQUESTED:
        print("[WARN] Pillow not installed. WebP images will not be converted to PNG.", file=sys.stderr)
        print("       Run: pip install Pillow", file=sys.stderr)

# ============ Config ============
CONFIG = {
    "output_dir": "./projects",
    "timeout": 30,
    "insecure": False,
    "allow_private_hosts": False,
    "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    # Specific content identifiers often found in Chinese CMS (Gov/News)
    "content_selectors": [
        {"class_": re.compile(r"tys-main-zt-show", re.I)},
        {"class_": re.compile(r"tys-main", re.I)},
        {"class_": "TRS_Editor"},
        {"class_": "TRS_UEDITOR"},
        {"class_": "ucontent"},
        {"class_": "article-content"},
        {"class_": "news-content"},
        {"class_": "detail-content"},
        {"class_": "content-text"},
        {"class_": "pages_content"},
        {"class_": "zwgk_content"},
        {"class_": "content_detail"},
        {"class_": "text_content"},
        {"class_": "main-content"},
        {"class_": "main_content"},
        {"class_": "view-content"},
        {"class_": "info-content"},
        {"id": "Zoom"},
        {"id": "content"},
        {"id": "article"},
        {"class_": "content"},
        {"name": "article"},  # tag name
        {"name": "main"},    # tag name
    ]
}


def fetch_response(url: str):
    """Fetch a URL with explicit headers and return the raw HTTP response."""
    headers = {
        "User-Agent": CONFIG["user_agent"],
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"
    }

    try:
        response = _http_get(url, headers=headers,
                             timeout=CONFIG["timeout"], verify=not CONFIG["insecure"])
        response.raise_for_status()
        return response
    except Exception as e:
        raise Exception(f"Failed to fetch {url}: {str(e)}")


def fetch_url(url: str) -> tuple[str, str]:
    """Fetch a web page as decoded text plus the final URL after redirects."""
    response = fetch_response(url)
    return _decode_response_text(response), response.url


def clean_title(title: str, site_name: str = "") -> str:
    """Remove only a trailing site name verified by page metadata."""
    if not title:
        return ""
    if site_name.strip():
        title = re.sub(r"\s*[-_|]\s*" + re.escape(site_name.strip()) + r"\s*$", "", title)
    return title.strip()


_FILENAME_TRANSLITERATIONS = str.maketrans({
    'đ': 'd', 'Đ': 'D', 'ø': 'o', 'Ø': 'O', 'ł': 'l', 'Ł': 'L',
    'ß': 'ss', 'æ': 'ae', 'Æ': 'AE', 'œ': 'oe', 'Œ': 'OE', 'ı': 'i',
})


def sanitize_filename(name: str) -> str:
    """Sanitize a string for filesystem-safe filenames.

    Accented Latin letters fold to their base letter (``Khát vọng`` ->
    ``Khat_vong``) instead of vanishing; letters of any script and digits
    stay, everything else is dropped.
    """
    folded = unicodedata.normalize('NFKD', name.translate(_FILENAME_TRANSLITERATIONS))
    folded = ''.join(ch for ch in folded if not unicodedata.combining(ch))
    # Replace whitespace with underscore first
    clean = re.sub(r'\s+', '_', folded)
    # Keep letters and digits of any script, underscore, hyphen
    clean = ''.join(ch for ch in clean if ch.isalnum() or ch in '_-')
    # Collapse repeating underscores
    clean = re.sub(r'_+', '_', clean)
    return clean[:80]  # Truncate


def derive_base_name(title: str, url: str) -> str:
    """Derive a safe, non-empty basename from a title or URL."""
    base = sanitize_filename(title or "")
    if base:
        return base

    parsed = urlparse(url)
    path = parsed.path.strip('/')
    if path:
        candidate = f"{parsed.netloc}_{path}"
    else:
        candidate = parsed.netloc or "untitled"
    base = sanitize_filename(candidate)
    if base:
        return base

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"untitled_{ts}"


def build_image_filename(abs_url: str, seq: int, content_type: str | None = None) -> str:
    """Build a safe image filename from URL metadata."""
    parsed = urlparse(abs_url)
    basename = os.path.basename(parsed.path).split('?')[0]
    stem, ext = os.path.splitext(basename)
    if not ext or len(ext) > 5 or '/' in ext:
        ext = ""
    if not ext and content_type:
        ctype = content_type.split(';')[0].lower()
        ext_map = {
            "image/jpeg": ".jpg",
            "image/jpg": ".jpg",
            "image/png": ".png",
            "image/gif": ".gif",
            "image/webp": ".webp",
        }
        ext = ext_map.get(ctype, "")
    if not ext:
        ext = ".jpg"
    stem = sanitize_filename(stem) if stem else f"image_{seq}"
    return f"{stem}{ext}"


def resolve_content_image_url(img: Tag, page_url: str) -> str | None:
    """Resolve one content image, preferring real lazy-load URLs."""
    candidates = [
        img.get("data-src"),
        img.get("data-original"),
        img.get("data-lazy-src"),
        img.get("data-actualsrc"),
        img.get("src"),
    ]
    for value in candidates:
        if not isinstance(value, str):
            continue
        src = value.strip()
        if not src or src.startswith(("data:", "javascript:", "blob:", "#")):
            continue
        _check_url_characters(src)
        resolved = urljoin(page_url, src)
        parsed = urlparse(resolved)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            img["src"] = resolved
            return resolved
    return None


@dataclass(frozen=True)
class ImageOptions:
    inspect: bool = False
    indices: tuple[int, ...] = ()
    limit: int | None = None
    timeout: float | None = None


def _image_caption(img):
    figure = img.find_parent("figure")
    caption = figure.find("figcaption") if figure else None
    if not caption:
        sibling = img.find_next_sibling()
        if sibling is None and img.parent.name in ("a", "p", "picture"):
            sibling = img.parent.find_next_sibling()
        if sibling and (sibling.name in ("figcaption", "p", "small")
                        or "caption" in " ".join(sibling.get("class", [])).lower()):
            caption = sibling
    if not caption and img.parent.name in ("p", "figure"):
        caption = img.parent
    if not caption and isinstance(img.next_sibling, NavigableString) and img.next_sibling.strip():
        caption = img.next_sibling
    snippet = (caption.get_text(" ", strip=True) if caption else "") or img.get("title", "")
    return " ".join(snippet.split())[:180]


def _image_candidates(content, base_url):
    """Keep inspection and selection in the same first-occurrence order."""
    candidates = {}
    for img in content.find_all("img"):
        url = resolve_content_image_url(img, base_url)
        if not url or urlparse(url).path.lower().endswith((".svg", ".svgz")):
            continue
        if any(re.fullmatch(r"\s*[01](?:px)?\s*", img.get(dim, ""), re.I)
               for dim in ("width", "height")) or re.search(
                r"(?:^|;)\s*(?:width|height)\s*:\s*[01]px\b", img.get("style", ""), re.I):
            continue
        url = url.partition("#")[0]
        item = candidates.setdefault(url, dict(index=len(candidates) + 1, url=url, alt="", caption=""))
        item["alt"] = item["alt"] or img.get("alt", "").strip()
        item["caption"] = item["caption"] or _image_caption(img)
    return list(candidates.values())


def rewrite_images_to_remote_urls(content_element: Tag | None, page_url: str) -> int:
    """Retain remote image links without downloading image bytes."""
    if content_element is None:
        return 0
    return sum(
        resolve_content_image_url(img, page_url) is not None
        for img in content_element.find_all("img")
    )


def download_and_rewrite_images(
    content_element: Tag | None,
    page_url: str,
    image_dir: str,
    rel_prefix: str,
    *, selected: set[str] | None = None, timeout: float | None = None,
) -> int:
    """Download images under the main content node and rewrite `src` paths."""
    if content_element is None:
        return 0
    images = list(content_element.find_all("img"))
    if not images or (selected is not None and not selected):
        return 0

    os.makedirs(image_dir, exist_ok=True)
    pending = selected.copy() if selected is not None else None
    downloaded = {}
    manifest_by_filename: dict[str, dict[str, object]] = {}
    saved = 0

    for idx, img in enumerate(images):
        if pending is None:
            abs_url = resolve_content_image_url(img, page_url)
            if abs_url is None:
                continue
        else:
            # Candidate discovery already resolved lazy and relative URLs against <base>.
            abs_url = img.get("src", "").partition("#")[0]
            if abs_url not in pending and abs_url not in downloaded:
                continue
            pending.discard(abs_url)  # Do not retry a failed URL for every occurrence.
        content_type = ""
        converted_from = ""
        if abs_url in downloaded:
            saved_name = downloaded[abs_url]
        else:
            try:
                resp = _http_get(
                    abs_url,
                    headers={"User-Agent": CONFIG["user_agent"]},
                    timeout=timeout if timeout is not None else CONFIG["timeout"],
                    verify=not CONFIG["insecure"],
                )
                resp.raise_for_status()
                filename = build_image_filename(
                    abs_url, idx, resp.headers.get("Content-Type"))

                # Check if image is webp and convert to png
                stem, ext = os.path.splitext(filename)
                content_type = resp.headers.get("Content-Type", "").lower()
                is_webp = ext.lower() == ".webp" or "webp" in content_type

                if is_webp and PILLOW_AVAILABLE:
                    # Convert webp to png (optimized)
                    try:
                        img_data = io.BytesIO(resp.content)
                        with Image.open(img_data) as source:
                            pil_image = ImageOps.exif_transpose(source)

                        # Update filename to .png
                        converted_from = filename
                        filename = f"{stem}.png"
                        local_path = os.path.join(image_dir, filename)

                        # Avoid accidental overwrites if filenames collide
                        counter = 1
                        while os.path.exists(local_path):
                            local_path = os.path.join(
                                image_dir, f"{stem}_{counter}.png")
                            filename = os.path.basename(local_path)
                            counter += 1

                        # Save as PNG directly (Pillow auto-converts, no need for explicit mode conversion)
                        pil_image.save(local_path, 'PNG', optimize=False)
                        pil_image.close()
                        print(f"   [INFO] Converted webp to png: {filename}")
                    except Exception as convert_err:
                        print(
                            f"   [WARN] Failed to convert webp: {convert_err}, saving as-is")
                        local_path = os.path.join(image_dir, filename)
                        counter = 1
                        stem, ext = os.path.splitext(filename)
                        while os.path.exists(local_path):
                            local_path = os.path.join(
                                image_dir, f"{stem}_{counter}{ext}")
                            filename = os.path.basename(local_path)
                            counter += 1
                        with open(local_path, "wb") as f:
                            f.write(resp.content)
                else:
                    local_path = os.path.join(image_dir, filename)

                    # Avoid accidental overwrites if filenames collide
                    counter = 1
                    stem, ext = os.path.splitext(filename)
                    while os.path.exists(local_path):
                        local_path = os.path.join(
                            image_dir, f"{stem}_{counter}{ext}")
                        filename = os.path.basename(local_path)
                        counter += 1

                    with open(local_path, "wb") as f:
                        f.write(resp.content)
                downloaded[abs_url] = filename
                saved_name = filename
                manifest_by_filename[saved_name] = {
                    "index": len(manifest_by_filename) + 1,
                    "filename": saved_name,
                    "original_filename": converted_from or saved_name,
                    "asset_kind": "bitmap",
                    "svg_renderable": True,
                    "pptx_native_supported": True,
                    "source_kind": "web_image",
                    "source_url": abs_url,
                    "source_page_url": page_url,
                    "content_type": content_type.split(";")[0] if content_type else "",
                    "occurrences": [],
                }
                saved += 1
            except _UnsafeUrlError:
                raise
            except Exception as e:
                print(f"   [WARN] Skip image {abs_url}: {e}")
                continue

        # Markdown links are URL paths; os.path.join would emit "\" on Windows.
        rel_path = f"{rel_prefix}/{saved_name}" if rel_prefix else saved_name
        img["src"] = rel_path
        manifest_item = manifest_by_filename.get(saved_name)
        if manifest_item is not None:
            occurrences = manifest_item.setdefault("occurrences", [])
            if isinstance(occurrences, list):
                occurrences.append({
                    "occurrence_index": idx + 1,
                    "source_url": abs_url,
                    "alt_text": img.get("alt", ""),
                })
                manifest_item["usage_count"] = len(occurrences)

    if manifest_by_filename:
        manifest_path = os.path.join(image_dir, "image_manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(
                list(manifest_by_filename.values()),
                f,
                ensure_ascii=False,
                indent=2,
            )
            f.write("\n")

    return saved


def extract_metadata(soup: BeautifulSoup, url: str) -> dict[str, str]:
    """Extract page metadata such as title, date, description, and author."""

    # 1. Title
    title_tag = soup.title
    title = title_tag.get_text() if title_tag else ""

    # 2. Meta tags
    metas = {}
    for meta in soup.find_all("meta"):
        name = meta.get("name") or meta.get("property")
        content = meta.get("content")
        if name and content:
            metas[name.lower()] = content.strip()
    title = clean_title(title, metas.get("og:site_name", ""))

    # 3. Date Extraction Strategies
    date = (
        metas.get("article:published_time") or
        metas.get("og:published_time") or
        metas.get("pubdate") or
        metas.get("publishdate") or
        metas.get("date")
    )

    if not date:
        # Try matching date patterns in the text
        text_content = soup.get_text()
        date_patterns = [
            r"发布[时日]间[：:]\s*(\d{4}[-\/年]\d{1,2}[-\/月]\d{1,2}[日]?)",
            r"日期[：:]\s*(\d{4}[-\/年]\d{1,2}[-\/月]\d{1,2}[日]?)",
            r"(\d{4}[-\/年]\d{1,2}[-\/月]\d{1,2}[日]?)\s*(?:发布|来源)",
            r"时间[：:]\s*(\d{4}[-\/]\d{1,2}[-\/]\d{1,2})"
        ]
        for pattern in date_patterns:
            match = re.search(pattern, text_content)
            if match:
                date = match.group(1).replace(
                    "年", "-").replace("月", "-").replace("日", "")
                break

    if not date:
        # Try URL matching
        # Only a plausible year and month: a handle or record number such as
        # ".../10665/379812/..." is not May 3798.
        match = re.search(r"(?<!\d)((?:19|20)\d{2})(0[1-9]|1[0-2])[\/_](?:t\d+_)?", url)
        if match:
            date = f"{match.group(1)}-{match.group(2)}"
        else:
            match = re.search(r"(?<!\d)((?:19|20)\d{2})[-\/](0[1-9]|1[0-2])[-\/](\d{2})", url)
            if match:
                date = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"

    # 4. Description
    description = (
        metas.get("description") or
        metas.get("og:description") or
        metas.get("twitter:description") or
        ""
    )

    # 5. Author/Source
    author = metas.get("author") or metas.get("article:author")
    if not author:
        # Try common patterns
        source_patterns = [
            r"来源[：:]\s*([^\s<]+)",
            r"发布(?:单位|机构)[：:]\s*([^\s<]+)"
        ]
        for pattern in source_patterns:
            match = re.search(pattern, soup.get_text())
            if match:
                author = match.group(1)
                break

    return {
        "title": title or metas.get("og:title") or "Untitled",
        "date": date or "",
        "description": description,
        "author": author or "",
        "source_url": url
    }


def find_main_content(soup: BeautifulSoup) -> Tag | None:
    """Find the most likely main content container in a page."""
    # Identify explicit body containers before removing page-shell semantics.
    candidates = []
    for selector in CONFIG["content_selectors"]:
        elements = soup.find_all(selector["name"]) if "name" in selector else soup.find_all(**selector)
        for element in elements:
            if not any(element is existing for existing in candidates):
                candidates.append(element)
    for tag in soup(["script", "style", "nav", "noscript", "template", "iframe"]):
        tag.decompose()
    for tag in soup(["header", "footer", "aside"]):
        if not any(tag is body or body in tag.parents for body in candidates):
            tag.decompose()

    # Keep the original length/score gates: selector matches can be breadcrumbs
    # or related-story cards. Merge only independently qualified body roots.
    qualified = []
    for element in candidates:
        if element.parent is None:
            continue
        text = element.get_text(strip=True)
        score = len(text) + 2 * len(re.findall(r'[\u4e00-\u9fa5]', text))
        if len(text) >= 100 and score >= 200:
            qualified.append(element)
    candidates = qualified
    roots = [element for element in candidates if element.parent is not None
             and not any(parent is other for parent in element.parents for other in candidates)]
    if roots:
        if len(roots) == 1:
            return roots[0]
        combined = soup.new_tag("div")
        # find_all gives document order, regardless of selector priority.
        for element in list(soup.find_all(True)):
            if any(element is root for root in roots):
                combined.append(element.extract())
        return combined

    best_element = None
    max_score = 0

    # Without explicit containers, retain the existing dense-text fallback.
    if not best_element or max_score < 200:
        for div in soup.find_all("div"):
            p_count = len(div.find_all("p", recursive=False))
            # recursive=False ensures we don't just pick the top-level body by accident
            # but sometimes content is nested deep
            if p_count == 0:
                # Check if it has lots of text even without p tags (br tags?)
                pass

            text = div.get_text(strip=True)
            if len(text) > 200 and p_count >= 1:
                # Recalculate deep score
                chinese_count = len(re.findall(r'[\u4e00-\u9fa5]', text))
                score = len(text) + (chinese_count * 2) + (p_count * 50)
                if score > max_score:
                    max_score = score
                    best_element = div

    # Fallback to body
    return best_element if best_element else soup.body


def element_to_markdown(element: Tag | NavigableString | None) -> str:
    """Recursively convert a BeautifulSoup node to Markdown."""
    if element is None:
        return ""

    if isinstance(element, NavigableString):
        text = str(element).strip()
        return text if text else ""

    tag_name = element.name.lower()

    # Skip hidden/unwanted tags
    if tag_name in ['script', 'style', 'meta', 'link', 'input', 'button', 'select']:
        return ""

    content = ""
    for child in element.children:
        content += element_to_markdown(child)
        # Add spacing logic here if needed, but usually block elements handle it

    # Block handlers
    if tag_name in ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
        level = int(tag_name[1])
        return f"\n{'#' * level} {content}\n\n"

    elif tag_name == 'p':
        # Clean up internal whitespace
        content = re.sub(r'\s+', ' ', content).strip()
        return f"\n{content}\n\n" if content else ""

    elif tag_name == 'br':
        return "  \n"

    elif tag_name == 'hr':
        return "\n---\n"

    elif tag_name == 'div':
        return f"\n{content}\n"

    elif tag_name == 'blockquote':
        lines = content.strip().split('\n')
        quoted = '\n'.join([f"> {line}" for line in lines if line.strip()])
        return f"\n{quoted}\n\n"

    elif tag_name in ['ul', 'ol']:
        # This is tricky without "state" (knowing we are in a list)
        # For simplicity in this recursive version, we rely on LI handling
        return f"\n{content}\n"

    elif tag_name == 'li':
        # Simple list handling
        clean_content = content.strip()
        return f"- {clean_content}\n"

    elif tag_name == 'pre':
        return f"\n```\n{content}\n```\n\n"

    elif tag_name == 'code':
        # If parent is pre, handle in pre. If inline:
        parent = element.parent
        if parent and parent.name == 'pre':
            return content
        return f"`{content}`"

    elif tag_name == 'a':
        href = element.get('href', '')
        if href and not href.startswith('javascript:'):
            return f"[{content}]({href})"
        return content

    elif tag_name == 'img':
        src = element.get('src', '')
        alt = element.get('alt', '')
        if src:
            return f"![{alt}]({src})"
        return ""

    elif tag_name == 'table':
        # Basic table text extraction, full markdown table support is complex
        # Leaving as raw text or simplistic conversion for now
        # Ideally, we'd parse TRs and TDs
        return f"\n{content}\n"

    elif tag_name == 'tr':
        return f"{content}|\n"

    elif tag_name in ['td', 'th']:
        return f"| {content.strip()} "

    # Style formatting
    elif tag_name in ['strong', 'b']:
        return f"**{content}**"
    elif tag_name in ['em', 'i']:
        return f"*{content}*"
    elif tag_name in ['del', 's', 'strike']:
        return f"~~{content}~~"

    # Default for span, section, etc.
    return f"{content} "


def simple_html_to_markdown_traversal(
    soup: Tag | BeautifulSoup | None, page_url: str = "",
) -> str:
    """Convert HTML content to Markdown using BeautifulSoup traversal."""
    lines = []

    def fold(node: Tag) -> str:
        """Convert a cell or caption like body text, folded onto one line."""
        text = ''.join(traverse(child) for child in node.children)
        return re.sub(r'\s+', ' ', text).strip().replace('|', '\\|')

    def span(cell: Tag, name: str) -> int:
        try:
            return min(max(int(cell.get(name) or 1), 1), 50)
        except ValueError:
            return 1

    def row_cells(row: Tag, carried: dict[int, int] | None = None) -> list[str]:
        """Return one row's cells on the table grid.

        A colspan pads empty cells to its right; ``carried`` maps a column to
        the rows a rowspan above still covers, which take an empty cell here.
        """
        carried = {} if carried is None else carried
        cells: list[str] = []

        def fill_carried() -> None:
            while carried.get(len(cells), 0) > 0:
                carried[len(cells)] -= 1
                cells.append('')

        for cell in row.find_all(['td', 'th'], recursive=False):
            fill_carried()
            rowspan = span(cell, 'rowspan')
            for offset in range(span(cell, 'colspan')):
                if rowspan > 1:
                    carried[len(cells)] = rowspan - 1
                cells.append(fold(cell) if offset == 0 else '')
        while any(count > 0 for column, count in carried.items() if column >= len(cells)):
            if carried.get(len(cells), 0) > 0:
                carried[len(cells)] -= 1
            cells.append('')
        return cells

    def traverse(node: Tag | NavigableString) -> str:
        if isinstance(node, Comment):
            # ``Comment`` is a ``NavigableString`` subclass: without this
            # branch SSR markers such as ``<!--lit-node 1-->`` would be
            # emitted as body text and even land inside headings.
            return ""
        if isinstance(node, NavigableString):
            text = str(node)
            # Normalize whitespace but keep single spaces
            return re.sub(r'\s+', ' ', text)

        if node.name in ['script', 'style', 'comment', 'meta', 'link']:
            return ""

        if node.name in {'ol', 'ul'}:
            items = node.find_all('li', recursive=False)
            ordered = node.name == 'ol'
            reversed_list = ordered and node.has_attr('reversed')
            try:
                counter = int(node.get('start', len(items) if reversed_list else 1))
            except (ValueError, TypeError):
                counter = 1
            step = -1 if reversed_list else 1
            numbers = []
            for item in items:
                try:
                    counter = int(item.get('value', counter))
                except (ValueError, TypeError):
                    pass
                numbers.append(counter)
                counter += step
            if ordered and (reversed_list or node.get('type', '1') != '1'
                            or any(b != a + 1 for a, b in zip(numbers, numbers[1:]))):
                # Markdown cannot represent jumps, reversal, or letter styles.
                # Resolve links/images first, then retain HTML list semantics.
                for link in node.find_all('a', href=True):
                    href = link['href']
                    if href.lower().startswith('javascript:'):
                        del link['href']
                    elif not href.startswith('#') and urlparse(href).scheme.lower() not in {'mailto', 'tel'}:
                        link['href'] = urljoin(page_url, href)
                return '\n\n' + str(node) + '\n\n'
            rendered = []
            for number, item in zip(numbers, items):
                body = ''.join(traverse(child) for child in item.children).strip()
                body_lines = body.splitlines()
                marker = f'{number}. ' if ordered else '- '
                indent = ' ' * len(marker)
                rendered.append(marker + ('\n' + indent).join(body_lines))
            return '\n\n' + '\n'.join(rendered) + '\n\n'

        # Handle Block Elements
        is_block = node.name in ['p', 'div', 'h1', 'h2', 'h3', 'h4',
                                 'h5', 'h6', 'li', 'blockquote', 'pre', 'hr', 'table', 'tr',
                                 'section', 'article', 'main', 'header', 'footer', 'nav',
                                 'aside', 'ul', 'ol', 'dl', 'dt', 'dd', 'figure',
                                 'figcaption', 'address', 'details', 'summary']

        # Pre-processing
        prefix = ""
        suffix = ""

        if node.name in ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
            level = int(node.name[1])
            prefix = f"\n\n{'#' * level} "
            suffix = "\n\n"
        elif node.name == 'p':
            prefix = "\n\n"
            suffix = "\n\n"
        elif node.name == 'li':
            prefix = "\n- "
        elif node.name == 'blockquote':
            prefix = "\n> "
            suffix = "\n"
        elif node.name == 'hr':
            return "\n\n---\n\n"
        elif node.name == 'br':
            return "  \n"
        elif node.name == 'pre':
            # Extract raw text from pre to preserve formatting
            return f"\n\n```\n{node.get_text()}\n```\n\n"
        elif is_block:
            prefix, suffix = "\n\n", "\n\n"

        # Inline formatting
        if node.name in ['strong', 'b']:
            prefix, suffix = "**", "**"
        elif node.name in ['em', 'i']:
            prefix, suffix = "*", "*"
        elif node.name == 'code' and node.parent.name != 'pre':
            prefix, suffix = "`", "`"
        elif node.name == 'a':
            href = node.get('href')
            if href and not href.lower().startswith('javascript:'):
                if not href.startswith('#') and urlparse(href).scheme.lower() not in {'mailto', 'tel'}:
                    href = urljoin(page_url, href)
                prefix = "["
                suffix = f"]({href})"
            else:
                prefix, suffix = "", ""
        elif node.name == 'img':
            src = node.get('src')
            alt = node.get('alt', '')
            if src:
                return f"![{alt}]({src})"
            return ""

        # Recurse
        inner_text = ""
        for child in node.children:
            res = traverse(child)
            if res:
                if isinstance(child, NavigableString) and not res.strip():
                    if inner_text and not inner_text.endswith((' ', '\n')):
                        inner_text += ' '
                else:
                    if res.startswith('\n'):
                        inner_text = inner_text.rstrip(' ')
                    elif inner_text.endswith((' ', '\n')) and child.name != 'br':
                        res = res.lstrip(' ')
                    inner_text += res

        if is_block:
            inner_text = inner_text.strip()

        if node.name == 'tr':
            return f"| {' | '.join(row_cells(node))} |\n"
        if node.name == 'table':
            carried: dict[int, int] = {}
            rows = [
                cells for cells in (
                    row_cells(tr, carried) for tr in node.find_all('tr')
                    if tr.find_parent('table') is node
                ) if cells
            ]
            if not rows:
                return f"\n\n{inner_text}\n\n"
            width = max(len(cells) for cells in rows)
            rows = [cells + [''] * (width - len(cells)) for cells in rows]
            lines = [f"| {' | '.join(cells)} |" for cells in rows]
            lines.insert(1, '| ' + ' | '.join(['---'] * width) + ' |')
            caption = node.find('caption')
            caption_text = (
                fold(caption) if caption is not None and caption.find_parent('table') is node
                else ''
            )
            lead = f"{caption_text}\n\n" if caption_text else ''
            return f"\n\n{lead}" + '\n'.join(lines) + "\n\n"

        return f"{prefix}{inner_text}{suffix}"

    # Actually, a simpler approach for this script is "just get string" but with markers?
    # Let's use a simplified approach: use get_text but with 'separator' logic?
    # text = soup.get_text(separator='\n\n')
    # But that loses links and boldness.

    # Recommendation: Let's stick to the traversal above which constructs a string.
    md = traverse(soup)

    # Cleanup Markdown
    if md:
        # Remove excessive newlines
        md = re.sub(r'\n{3,}', '\n\n', md)
        md = md.strip()
    return md or ""


PLAIN_TEXT_SUFFIXES = (".md", ".markdown", ".txt")


def is_plain_text_document(url: str, body: str) -> bool:
    """Return whether a fetched URL is raw Markdown / plain text, not HTML.

    A raw file such as ``.../CHANGELOG.md`` on raw.githubusercontent.com is
    already Markdown; running it through the HTML extractor loses the file or
    fails on a missing body. The URL suffix decides, unless the body itself
    opens as an HTML document.
    """
    path = urlparse(url).path.lower()
    if not path.endswith(PLAIN_TEXT_SUFFIXES):
        return False
    # An HTML page starts as one; a README whose code fence shows "<body>" or
    # "<html>" further down is still Markdown.
    start = body[:4096].lstrip("\ufeff \t\r\n").lower()
    return not start.startswith(("<!doctype html", "<html", "<head", "<body"))


def _save_plain_text_document(
    url: str, body: str, output_file: str | None,
) -> tuple[bool, str, str | None, str | None]:
    stem = os.path.splitext(os.path.basename(urlparse(url).path))[0]
    output_path = output_file or os.path.join(
        CONFIG["output_dir"], f"{derive_base_name(stem, url)}.md",
    )
    output_dirname = os.path.dirname(output_path) or "."
    os.makedirs(output_dirname, exist_ok=True)
    header = (
        "<!--\n"
        f"  Source: {url}\n"
        f"  Crawled: {datetime.datetime.now().isoformat()}\n"
        "  Format: raw Markdown / plain text saved verbatim\n"
        "-->\n\n"
    )
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(header + body)
    profile_path = write_conversion_profile_best_effort(
        input_path=url,
        markdown_path=output_path,
        converter="web_to_md.py",
        conversion_type="web",
        asset_dir=None,
    )
    print(f"   [OK] Raw Markdown / plain text: {len(body)} chars saved verbatim")
    print(f"   [OK] Saved: {output_path}")
    if profile_path:
        print(f"   [OK] Conversion profile: {profile_path}")
    return True, url, None, output_path


_DOCUMENT_CONTENT_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/msword": ".doc",
    "application/vnd.ms-excel": ".xls",
    "application/epub+zip": ".epub",
}
_DOCUMENT_URL_SUFFIXES = frozenset(
    PDF_SUFFIXES | EXCEL_SUFFIXES | LEGACY_EXCEL_SUFFIXES | PRESENTATION_SUFFIXES
    | (DOC_SUFFIXES - {".html", ".htm"})
)


def remote_document_suffix(url: str, content_type: str, head: bytes) -> str | None:
    """Return the file suffix when a fetched URL is a document, not an HTML page.

    A ``.pdf`` URL (or a suffix-less download that answers ``application/pdf``)
    has no HTML body; the HTML extractor would fail on it. The body magic and
    the Content-Type decide first, then the URL suffix, unless the server
    explicitly answered with HTML (a viewer page at a document-looking URL).
    """
    if head.startswith(b"%PDF-"):
        return ".pdf"
    ctype = content_type.split(";")[0].strip().lower()
    if ctype in _DOCUMENT_CONTENT_TYPES:
        return _DOCUMENT_CONTENT_TYPES[ctype]
    if ctype.startswith("text/html") or ctype == "application/xhtml+xml":
        return None
    suffix = os.path.splitext(urlparse(url).path)[1].lower()
    return suffix if suffix in _DOCUMENT_URL_SUFFIXES else None


def _convert_remote_document(
    url: str, body: bytes, suffix: str, output_file: str | None,
    download_images: bool = True,
) -> tuple[bool, str, str | None, str | None]:
    """Save a downloaded document beside its Markdown and run its own converter."""
    stem = os.path.splitext(os.path.basename(urlparse(url).path))[0]
    output_path = output_file or os.path.join(
        CONFIG["output_dir"], f"{derive_base_name(stem, url)}.md",
    )
    output_dirname = os.path.dirname(output_path) or "."
    os.makedirs(output_dirname, exist_ok=True)
    base_name = os.path.splitext(os.path.basename(output_path))[0]
    local_path = os.path.join(output_dirname, f"{base_name}{suffix}")
    with open(local_path, "wb") as f:
        f.write(body)
    print(f"   [OK] Document: {len(body)} bytes saved to {local_path}")

    route = build_conversion_command(
        local_path, output_path,
        pdf_image_mode=None if download_images else "none",
    )
    print(f"   [>>] {route.script_name} {local_path}")
    sys.stdout.flush()
    rc = subprocess.run(route.command).returncode
    if rc != 0 or not os.path.isfile(output_path):
        return False, url, f"{route.script_name} exited with {rc}", None
    record_source_url(output_path, url)
    return True, url, None, output_path


_META_REFRESH_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*[;,]\s*url\s*=\s*['\"]?([^'\"]+)", re.IGNORECASE)


def _meta_refresh_target(soup: BeautifulSoup, base_url: str) -> str | None:
    """Return the http(s) target of an immediate `<meta http-equiv="refresh">`."""
    meta = soup.find("meta", attrs={"http-equiv": re.compile(r"^refresh$", re.IGNORECASE)})
    match = _META_REFRESH_RE.match(meta.get("content", "")) if meta else None
    if not match or float(match.group(1)) > 5:
        return None
    target = urljoin(base_url, match.group(2).strip())
    return target if urlparse(target).scheme in {"http", "https"} else None


# Auto-named outputs claimed in this run; explicit -o paths are not tracked.
_AUTO_NAMED_OUTPUTS: set[Path] = set()


def process_url(
    url: str,
    output_file: str | None = None,
    *,
    download_images: bool = True,
    images: ImageOptions = ImageOptions(),
    _refresh_hops: int = 0,
) -> tuple[bool, str, str | None, str | None]:
    """Fetch, convert, and save one web page as Markdown.

    Returns (success, url, error, output_path). output_path is the actual saved
    Markdown path (derived from the article title when no output_file is given),
    so a caller can locate a title-named file it did not choose upfront.
    """
    if not images.inspect:
        print(f"\n[Fetching] {url}")
    try:
        response = fetch_response(url)
        suffix = remote_document_suffix(
            response.url, response.headers.get("Content-Type", ""), response.content[:8])
        selective = images.inspect or bool(images.indices) or images.limit is not None
        if suffix:
            if selective:
                raise ValueError("Image selection requires an HTML page")
            return _convert_remote_document(
                url, response.content, suffix, output_file, download_images,
            )
        html, page_url = _decode_response_text(response), response.url
        if is_plain_text_document(url, html):
            if selective:
                raise ValueError("Image selection requires an HTML page")
            return _save_plain_text_document(url, html, output_file)
        soup = BeautifulSoup(html, 'html.parser')
        base = soup.find('base', href=True)
        base_url = urljoin(page_url, base['href']) if base else page_url
        refresh_url = _meta_refresh_target(soup, base_url)
        if refresh_url and refresh_url != page_url and _refresh_hops < 3:
            if not images.inspect:
                print(f"   [>>] Meta refresh: {refresh_url}")
            ok, _, error, saved = process_url(
                refresh_url, output_file,
                download_images=download_images, images=images, _refresh_hops=_refresh_hops + 1,
            )
            return ok, url, error, saved

        # Extract Metadata
        metadata = extract_metadata(soup, url)
        content_div = find_main_content(soup)
        selected = None
        if selective:
            content_div = content_div or soup
            candidates = _image_candidates(content_div, base_url)
            if images.inspect:
                print(json.dumps(dict(url=page_url, title=metadata["title"], count=len(candidates),
                                      images=candidates), ensure_ascii=False, separators=(",", ":")))
                return True, url, None, None
            if images.indices:
                if max(images.indices) > len(candidates):
                    raise ValueError(f"Only {len(candidates)} image candidates. Run --inspect-images again")
                candidates = [candidates[i - 1] for i in images.indices]
            selected = {item["url"] for item in candidates[:images.limit]}
        print(f"   [OK] Title: {metadata['title']}")
        if metadata['date']:
            print(f"   [OK] Date: {metadata['date']}")

        # Determine output path and image directory upfront
        if output_file:
            output_path = output_file
        else:
            base_name = derive_base_name(metadata['title'], url)
            default_path = os.path.join(CONFIG["output_dir"], f"{base_name}.md")
            # Two pages titled "Report" in one batch used to share Report.md.
            output_path = str(unique_output_path(
                Path(CONFIG["output_dir"]), base_name, _AUTO_NAMED_OUTPUTS,
            ))
            if output_path != default_path:
                print(f"   [INFO] Renamed output for {url}: {default_path} -> {output_path} "
                      "(title collision)")

        output_dirname = os.path.dirname(output_path) or "."
        os.makedirs(output_dirname, exist_ok=True)
        base_name = os.path.splitext(os.path.basename(output_path))[0]
        image_dir = os.path.join(output_dirname, f"{base_name}_files")
        rel_image_prefix = os.path.relpath(image_dir, output_dirname)

        # Download images and rewrite src before markdown conversion
        image_count = 0
        if download_images:
            image_count = download_and_rewrite_images(
                content_div, page_url if selective else base_url, image_dir, rel_image_prefix,
                selected=selected, timeout=images.timeout)
        else:
            rewrite_images_to_remote_urls(content_div, base_url)
        if image_count:
            print(f"   [OK] Images: {image_count} saved to {image_dir}")

        # Convert to MD
        # Note: We pass the element to our traversal function
        markdown_text = simple_html_to_markdown_traversal(content_div, base_url)
        print(f"   [OK] Content: {len(markdown_text)} chars")
        warnings = []
        if not markdown_text.strip():
            warnings.append(
                "no readable body text extracted; the page may render its "
                "content with scripts or link to it elsewhere")
            print(f"   [WARN] {warnings[0]}")
        else:
            shortfall = _body_shortfall_warning(markdown_text, _page_visible_text(soup))
            if shortfall:
                warnings.append(shortfall)
                print(f"   [WARN] {shortfall}")

        # Construct content
        final_output = []
        final_output.append("<!--")
        final_output.append(f"  Source: {url}")
        final_output.append(
            f"  Crawled: {datetime.datetime.now().isoformat()}")
        if metadata['date']:
            final_output.append(f"  Published: {metadata['date']}")
        if metadata['author']:
            final_output.append(f"  Author: {metadata['author']}")
        final_output.append("-->\n")

        if metadata['title']:
            final_output.append(f"# {metadata['title']}\n")

        if metadata['description']:
            final_output.append(f"> {metadata['description']}\n")

        final_output.append(markdown_text)

        full_content = "\n".join(final_output)

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(full_content)
        profile_path = write_conversion_profile_best_effort(
            input_path=url,
            markdown_path=output_path,
            converter="web_to_md.py",
            conversion_type="web",
            asset_dir=image_dir if image_count else None,
            warnings=warnings,
        )

        print(f"   [OK] Saved: {output_path}")
        if profile_path:
            print(f"   [OK] Conversion profile: {profile_path}")
        return True, url, None, output_path

    except Exception as e:
        print(f"   [ERROR] {str(e)}", file=sys.stderr if images.inspect else sys.stdout)
        return False, url, str(e), None


def _write_emit_result(result_file: str, url: str, markdown_path: str) -> None:
    """Write the actual saved path as JSON so a caller can locate the output."""
    md = Path(markdown_path).resolve()
    profile = profile_path_for(md)
    payload = {
        "input": url,
        "markdown": str(md),
        "conversion_profile": str(profile) if profile.is_file() else "",
    }
    try:
        Path(result_file).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        print(f"   [WARN] Could not write --emit-result: {exc}")


def main(argv: list[str] | None = None) -> int:
    """Run the CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Web to Markdown Converter (Python)")
    parser.add_argument("urls", nargs="*", help="URLs to process")
    parser.add_argument(
        "-f", "--file", help="File containing URLs (one per line)")
    parser.add_argument("-o", "--output", help="Output file (single URL only)")
    parser.add_argument("-d", "--dir", help="Output directory")
    parser.add_argument("--inspect-images", action="store_true", help="List HTML image candidates as JSON only")
    parser.add_argument("--select-images", metavar="1,3", help="Download these 1-based inspection indices")
    parser.add_argument("--max-images", type=int, metavar="N", help="Limit distinct image candidates per page")
    parser.add_argument("--image-timeout", type=float, metavar="SECS", help="HTTP timeout per image")
    parser.add_argument("--reserved-output", action="append", default=[], help=argparse.SUPPRESS)
    parser.add_argument(
        "--emit-result",
        help="On success, write the saved output path as JSON to this file "
             "(single-URL dispatcher use, so a title-named file can be located)")
    parser.add_argument(
        "--no-images",
        action="store_true",
        help="Keep remote image links without downloading image files",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Disable TLS certificate verification (only for self-signed development targets)",
    )
    parser.add_argument(
        "--allow-private-hosts",
        action="store_true",
        help="Allow pages, images, and redirect targets on loopback, link-local, "
             "and private networks (intranet or localhost pages you trust)",
    )

    args = parser.parse_args(argv)
    _AUTO_NAMED_OUTPUTS.clear()
    _AUTO_NAMED_OUTPUTS.update(Path(path).resolve() for path in args.reserved_output)
    CONFIG["insecure"] = args.insecure
    CONFIG["allow_private_hosts"] = args.allow_private_hosts
    if args.insecure:
        print("[WARN] TLS certificate verification disabled (--insecure)", file=sys.stderr)

    if args.dir:
        CONFIG["output_dir"] = args.dir

    targets = []
    if args.urls:
        targets.extend(args.urls)

    if args.file:
        if os.path.exists(args.file):
            with open(args.file, 'r', encoding='utf-8') as f:
                lines = [l.strip() for l in f if l.strip()
                         and not l.strip().startswith("#")]
                targets.extend(lines)
        else:
            print(f"Error: File {args.file} not found", file=sys.stderr)
            return 1

    if not targets:
        parser.print_usage(sys.stderr)
        print(
            "web_to_md.py: error: at least one URL or --file is required",
            file=sys.stderr,
        )
        return 2

    if args.output and len(targets) > 1:
        print(
            "web_to_md.py: error: -o/--output names one Markdown file and takes "
            "one URL; for several URLs pass --dir <output directory> instead",
            file=sys.stderr,
        )
        return 2

    indices = ()
    if args.select_images is not None:
        if not re.fullmatch(r"[1-9]\d*(?:,\s*[1-9]\d*)*", args.select_images):
            parser.error("--select-images expects positive indices such as 1,3")
        indices = tuple(dict.fromkeys(map(int, args.select_images.split(","))))
    if args.max_images is not None and args.max_images < 0:
        parser.error("--max-images must be non-negative")
    if args.image_timeout is not None and (not math.isfinite(args.image_timeout) or args.image_timeout <= 0):
        parser.error("--image-timeout must be finite and positive")
    if (args.inspect_images or indices) and len(targets) != 1:
        parser.error("Inspection and selection require one URL")
    if args.inspect_images or args.no_images:
        if indices or args.max_images is not None or args.image_timeout is not None:
            parser.error("Image download options conflict with --inspect-images or --no-images")
    options = ImageOptions(args.inspect_images, indices, args.max_images, args.image_timeout)
    results = []
    for i, url in enumerate(targets):
        out = args.output or None
        success, url, err, out_path = process_url(
            url,
            out,
            download_images=not args.no_images, images=options,
        )
        if args.inspect_images:
            return 0 if success else 1
        results.append((success, url, err))
        if args.emit_result and success and out_path:
            _write_emit_result(args.emit_result, url, out_path)

    # Summary
    success_count = sum(1 for r in results if r[0])
    fail_count = len(results) - success_count

    print("\n" + "="*50)
    print(
        f"[Done] Success: {success_count}/{len(results)}, Failed: {fail_count}")

    if fail_count > 0:
        print("\n[Failed URLs]:")
        for r in results:
            if not r[0]:
                print(f"   - {r[1]}: {r[2]}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
