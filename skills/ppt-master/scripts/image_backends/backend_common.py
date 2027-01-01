#!/usr/bin/env python3
"""
Shared helpers for image generation backends.
"""

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()

if __name__ == "__main__":
    print(__doc__)
    print("This is an internal helper module used by image_gen.py backends.")
    raise SystemExit(0 if any(arg in {"-h", "--help", "help"} for arg in sys.argv[1:]) else 1)

import base64
import binascii
import io
import math
import os
import random
import re
import time
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from fractions import Fraction
from urllib.parse import unquote_to_bytes

import requests

try:
    from PIL import Image as PILImage, ImageOps as PILImageOps
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


MAX_RETRIES = 3
# Longest provider-requested wait honored in-process; a longer Retry-After ends
# the backend's retries and the manifest run instead of blocking for hours.
MAX_RETRY_WAIT = 300
RETRY_BASE_DELAY = 10
RETRY_BACKOFF = 2

_TRANSIENT_CLIENT_STATUSES = {408, 409, 423, 425, 429}
_HTTP_ERROR_STATUS = re.compile(r"\(([1-5][0-9]{2})\):")
_GLOBAL_PERMANENT_ERROR_TYPES = {
    "authenticationerror",
    "backendconfigurationerror",
    "defaultcredentialserror",
}
_ITEM_PERMANENT_ERROR_TYPES = {
    "badrequesterror",
    "notfounderror",
    "permissiondeniederror",
    "unprocessableentityerror",
}
_GLOBAL_PERMANENT_ERROR_MARKERS = (
    "prepayment credits are depleted",
    "prepaid credits are depleted",
    "credits are depleted",
    "insufficient credits",
    "insufficient balance",
    "insufficient_quota",
    "credit_balance_exhausted",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
    "exceeded your current quota",
    "payment required",
    "billing is not enabled",
    "billing not enabled",
    "billing must be enabled",
    "billing is disabled",
    "invalid api key",
    "api key not valid",
    "incorrect api key",
    "no api key found",
    "missing api key",
    "api key required",
    "api key is required",
    "api key not set",
    "api key is not set",
    "api key expired",
    "expired api key",
    "authentication failed",
    "authentication required",
    "unauthorized",
)
_ITEM_PERMANENT_ERROR_MARKERS = (
    "permission denied",
    "forbidden",
    "invalid_argument",
    "invalid argument",
    "invalid request",
    "bad request",
    "failed_precondition",
    "failed precondition",
    "invalid image size",
    "invalid aspect ratio",
    "unsupported image size",
    "unsupported aspect ratio",
    "unsupported model",
    "model not found",
    "model does not exist",
    "content policy",
    "request moderated",
    "content moderated",
    "prompt was rejected",
    "blocked by safety",
)


class _RetryableBackendError(RuntimeError):
    """A backend failure whose enclosing operation should be repeated."""


class BackendConfigurationError(ValueError):
    """A permanent backend credential or configuration failure that stops retries."""


def resolve_output_path(prompt: str, output_dir: str = None,
                        filename: str = None, ext: str = ".png") -> str:
    """Compute the final output file path based on parameters.

    A real image extension on `filename` wins over the backend's `ext`, so the
    bytes are written once in the caller's format; dots inside a stem ("v2.5")
    stay part of the name.
    """
    if filename:
        stem, suffix = os.path.splitext(filename)
        if suffix.lower() in EXT_TO_PIL_FORMAT:
            file_name, ext = stem, suffix
        else:
            file_name = filename
    else:
        safe = "".join(c for c in prompt if c.isalnum() or c in (" ", "_")).rstrip()
        safe = safe.replace(" ", "_").lower()[:30]
        file_name = safe or "generated_image"

    full_name = f"{file_name}{ext}"
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        return os.path.join(output_dir, full_name)
    return full_name


CONTENT_TYPE_TO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
}

EXT_TO_PIL_FORMAT = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
    ".gif": "GIF",
    ".bmp": "BMP",
    ".tiff": "TIFF",
    ".tif": "TIFF",
}


def detect_image_extension(image_bytes: bytes, content_type: str = None) -> str | None:
    """Best-effort detection of the real image format."""
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if image_bytes.startswith(b"GIF87a") or image_bytes.startswith(b"GIF89a"):
        return ".gif"
    if image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP":
        return ".webp"
    if image_bytes.startswith(b"BM"):
        return ".bmp"
    if image_bytes.startswith((b"II*\x00", b"MM\x00*")):
        return ".tiff"
    if content_type:
        clean_type = content_type.split(";", 1)[0].strip().lower()
        if clean_type in CONTENT_TYPE_TO_EXT:
            return CONTENT_TYPE_TO_EXT[clean_type]
    return None


# Parameters have disjoint separators and cannot run into another URI.
# The final marker is a bare token, never part of a parameter value.
DATA_URI_HEADER = re.compile(
    r"""data:(?P<mime>image/[\w.+-]+)(?:[ \t]*;[ \t]*[\w.+*-]+=[^;,\s:#()<>"']*)*[ \t]*;[ \t]*base64[ \t]*,""",
    re.IGNORECASE | re.ASCII,
)
_DATA_URI_TOKEN_RE = re.compile(r"""[ \t]*[^\s#()<>"'`\[\],;.]*""")
_DATA_URI_WRAP_RE = re.compile(r"[ \t]*\r?\n[ \t]*(?=[a-zA-Z0-9+/_=%-])")
_PROSE_LINE_RE = re.compile(r"[a-zA-Z]+:|[A-Z]?[a-z]+[ \t]+\w")


def decode_data_uri(value: str) -> tuple[bytes, str | None]:
    """
    Decode a base64 image data URI into raw bytes plus its declared content type.

    The declared type is returned so callers can hand it to `save_image_bytes` instead of
    assuming the payload matches the output extension.
    """
    value = value.strip()
    header = DATA_URI_HEADER.match(value)
    if not header:
        raise ValueError("Expected a base64 image data URI (data:image/...;base64,...).")

    # A wrap may split a %XX escape, and an escape may itself encode whitespace.
    encoded = "".join(value[header.end():].partition("#")[0].split())
    payload = b"".join(unquote_to_bytes(encoded).split())
    payload += b"=" * (-len(payload) % 4)
    if not payload or payload.endswith(b"==="):
        raise ValueError("Empty or incorrectly padded base64 image data URI.")
    try:
        data = base64.b64decode(payload, altchars=b"-_", validate=True)
    except binascii.Error as exc:
        raise ValueError(f"Invalid base64 image data URI: {exc}") from exc
    return data, header.group("mime").lower()


def find_data_uri(content) -> str | None:
    """
    Return the first base64 image data URI inside a chat completion `content` value.

    OpenAI-compatible gateways differ here: some return a dedicated image field, others
    inline the image in the message text (often as `![image](data:image/png;base64,...)`)
    or in a content-part list.
    """
    if isinstance(content, str):
        header = DATA_URI_HEADER.search(content)
        if not header:
            return None
        start = header.start()
        enclosed = start > 0 and content[start - 1] in "('<\"`"
        end = _DATA_URI_TOKEN_RE.match(content, header.end()).end()
        # Leave interior padding in delimited links for the strict decoder.
        # In plain text, padding or a sentence on the next line ends the URI.
        while wrap := _DATA_URI_WRAP_RE.match(content, end):
            padded = content[end - 1] == "=" or content[end - 3:end].lower() == "%3d"
            if not enclosed and (padded or _PROSE_LINE_RE.match(content, wrap.end())):
                break
            end = _DATA_URI_TOKEN_RE.match(content, wrap.end()).end()
        return content[start:end]

    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict):
                nested = part.get("image_url")
                if isinstance(nested, dict):
                    nested = nested.get("url")
                found = find_data_uri(nested if nested else part.get("text"))
            else:
                found = find_data_uri(part)
            if found:
                return found

    return None


def _normalize_extension(ext: str) -> str:
    """Normalize equivalent image extensions to a canonical form."""
    ext = ext.lower()
    if ext == ".jpeg":
        return ".jpg"
    if ext == ".tif":
        return ".tiff"
    return ext


def save_image_bytes(image_bytes: bytes, path: str, content_type: str = None) -> str:
    """
    Save image bytes to disk while keeping the file extension and the real bytes aligned.

    Decode before opening the output, preserving the original bytes for matching formats.
    """
    target_ext = _normalize_extension(os.path.splitext(path)[1])
    if not target_ext:
        raise ValueError(f"Output path must include an image extension: {path}")

    # A declared MIME type alone cannot justify copying the bytes unchanged.
    actual_ext = detect_image_extension(image_bytes)
    if actual_ext == target_ext:
        validate_image_bytes(image_bytes)
        with open(path, "wb") as f:
            f.write(image_bytes)
        print(f"  File saved to: {path}")
        report_resolution(path)
        return path

    target_format = EXT_TO_PIL_FORMAT.get(target_ext)
    if not target_format:
        raise ValueError(f"Unsupported output image extension: {target_ext}")

    with _load_image_bytes(image_bytes) as source:
        image = PILImageOps.exif_transpose(source)
        try:
            if target_format == "JPEG":
                has_alpha = (
                    image.mode in ("RGBA", "LA")
                    or "transparency" in getattr(image, "info", {})
                )
                if has_alpha:
                    rgba = image.convert("RGBA")
                    alpha = rgba.getchannel("A")
                    rgb = rgba.convert("RGB")
                    converted = PILImage.new("RGB", image.size, (255, 255, 255))
                    converted.paste(rgb, mask=alpha)
                    rgb.close()
                    alpha.close()
                    rgba.close()
                    if image is not source:
                        image.close()
                    image = converted
                elif image.mode != "RGB":
                    converted = image.convert("RGB")
                    if image is not source:
                        image.close()
                    image = converted
            elif target_format == "WEBP" and (
                "A" in image.getbands()
                or "transparency" in getattr(image, "info", {})
            ) and image.mode != "RGBA":
                converted = image.convert("RGBA")
                if image is not source:
                    image.close()
                image = converted
            save_options = {"quality": 90, "optimize": True} if target_format == "JPEG" else {}
            image.save(path, format=target_format, **save_options)
        finally:
            if image is not source:
                image.close()

    actual_ext = actual_ext or detect_image_extension(image_bytes, content_type)
    if actual_ext and actual_ext != target_ext:
        print(f"  Converted:    {actual_ext} -> {target_ext}")
    print(f"  File saved to: {path}")
    report_resolution(path)
    return path


_HEIF_BRANDS = {
    b"heic", b"heix", b"hevc", b"hevx",
    b"heim", b"heis", b"hevm", b"hevs",
    b"mif1", b"msf1",
}


def _has_heif_signature(header: bytes) -> bool:
    """Return True when bytes start with an ISO BMFF ftyp box naming a HEIC/HEIF brand."""
    if len(header) < 12 or header[4:8] != b"ftyp":
        return False
    box_size = int.from_bytes(header[:4], "big")
    if box_size == 1:
        if len(header) < 20:
            return False
        box_size = int.from_bytes(header[8:16], "big")
        brand_offset = 16
    else:
        brand_offset = 8
    limit = len(header) if box_size == 0 else min(len(header), box_size)
    if limit < brand_offset + 4:
        return False
    if header[brand_offset:brand_offset + 4] in _HEIF_BRANDS:
        return True
    for pos in range(brand_offset + 8, limit - 3, 4):
        if header[pos:pos + 4] in _HEIF_BRANDS:
            return True
    return False


def validate_reference_image(path: str, *, field_name: str = "reference_image") -> str:
    """Require an existing non-empty file that looks like a readable image."""
    image_path = Path(path)
    if not image_path.is_file():
        raise FileNotFoundError(f"{field_name} file not found: {path}")
    try:
        with open(image_path, "rb") as f:
            header = f.read(64)
    except OSError as exc:
        raise ValueError(f"{field_name} could not be read: {path}: {exc}") from exc
    if not header:
        raise ValueError(f"{field_name} must be an image file (file is empty): {path}")
    if _has_heif_signature(header):
        return str(image_path)
    if HAS_PIL:
        try:
            with PILImage.open(image_path):
                return str(image_path)
        except (OSError, ValueError, SyntaxError) as exc:
            raise ValueError(
                f"{field_name} must be an image file, got {path}"
            ) from exc
    if detect_image_extension(header) is not None:
        return str(image_path)
    raise ValueError(f"{field_name} must be an image file, got {path}")


def _load_image_bytes(image_bytes: bytes):
    """Check container integrity and decode pixels once, also for transcoding."""
    if not HAS_PIL:
        raise RuntimeError("Install Pillow to verify generated images: pip install Pillow")
    try:
        with PILImage.open(io.BytesIO(image_bytes)) as image:
            # Pillow stops verifying PNG chunks at the IEND tag, before its CRC.
            if image.format == "PNG" and not image_bytes.endswith(b"\x00\x00\x00\x00IEND\xae\x42\x60\x82"):
                raise ValueError("Incomplete PNG end chunk")
            image.verify()
        # verify() consumes the stream without decoding the pixels.
        image = PILImage.open(io.BytesIO(image_bytes))
        image.load()
        return image
    except (EOFError, OSError, ValueError, SyntaxError, PILImage.DecompressionBombError):
        raise ValueError("The generated image is empty, damaged or unreadable.") from None


def validate_image_bytes(image_bytes: bytes) -> None:
    """Require a readable generated image without writing it."""
    _load_image_bytes(image_bytes).close()


def validate_image_file(path: str) -> str:
    """Require an existing regular file that Pillow can read as an image."""
    image_path = Path(path)
    if not image_path.exists():
        raise RuntimeError(f"Image output path does not exist: {path}")
    if not image_path.is_file():
        raise RuntimeError(f"Image output path is not a file: {path}")
    if not HAS_PIL:
        raise RuntimeError(
            "Pillow is required to verify generated images. "
            "Install it with: pip install Pillow"
        )

    try:
        with PILImage.open(image_path) as image:
            image.verify()
    except (OSError, ValueError, SyntaxError) as exc:
        raise RuntimeError(f"Image output is not readable: {path}: {exc}") from exc
    return str(image_path)


def report_resolution(path: str) -> None:
    """Try to report image resolution using PIL."""
    if HAS_PIL:
        try:
            with PILImage.open(path) as img:
                print(f"  Resolution:   {img.size[0]}x{img.size[1]}")
        except Exception:
            pass


TIER_PIXELS = {
    "512px": 512 * 512,
    "1K": 1024 * 1024,
    "2K": 2048 * 2048,
    "4K": 4096 * 4096,
}


def parse_aspect_ratio(value) -> Fraction:
    """Parse any positive `W:H` (integers or decimals, e.g. `7:2`, `1.85:1`) exactly."""
    text = str(value).strip()
    parts = text.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid aspect ratio '{value}'. Expected W:H, e.g. 16:9 or 1.85:1.")
    try:
        width, height = (Fraction(Decimal(part.strip())) for part in parts)
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ValueError(
            f"Invalid aspect ratio '{value}'. Expected W:H with positive numbers."
        ) from exc
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid aspect ratio '{value}'. Both sides must be positive.")
    return width / height


def _log_ratio(ratio: Fraction) -> float:
    """Natural log of a ratio that stays finite for any exact W:H, however extreme."""
    return math.log(ratio.numerator) - math.log(ratio.denominator)


def bounded_ratio(value) -> float:
    """Return a W:H (string or Fraction) as a float clamped to 1e-6..1e6 for size math."""
    ratio = parse_aspect_ratio(value) if isinstance(value, str) else Fraction(value)
    return float(min(max(ratio, Fraction(1, 10**6)), Fraction(10**6)))


def match_aspect_ratio(value, choices) -> str | None:
    """Return the choice numerically equal to `value` (`32:18` matches `16:9`), else None."""
    target = parse_aspect_ratio(value)
    for choice in choices:
        if parse_aspect_ratio(choice) == target:
            return choice
    return None


def nearest_aspect_ratio(value, choices) -> str:
    """Return the choice whose ratio is closest to `value` on a log scale."""
    exact = match_aspect_ratio(value, choices)
    if exact is not None:
        return exact
    target = _log_ratio(parse_aspect_ratio(value))
    return min(choices, key=lambda choice: abs(_log_ratio(parse_aspect_ratio(choice)) - target))


def fit_size(
    ratio,
    *,
    pixels: int,
    step: int = 1,
    min_edge: int = 1,
    max_edge: int | None = None,
    min_pixels: int | None = None,
    max_pixels: int | None = None,
    max_ratio: float | None = None,
) -> tuple[int, int]:
    """
    Compute a legal `(width, height)` for any ratio under a model's size rules.

    The ratio is clamped to what `max_ratio` and the edge limits allow (orientation
    kept), the pixel budget is clamped into `[min_pixels, max_pixels]`, and both
    edges are rounded to `step`. Raises ValueError only when the rules themselves
    admit no size.
    """
    r = bounded_ratio(ratio)
    limit = max_ratio or math.inf
    lo_edge = math.ceil(min_edge / step) * step
    hi_edge = math.floor(max_edge / step) * step if max_edge else None
    if hi_edge:
        limit = min(limit, hi_edge / lo_edge)
    r = min(max(r, 1 / limit), limit)

    budget = pixels
    if min_pixels:
        budget = max(budget, min_pixels)
    if max_pixels:
        budget = min(budget, max_pixels)
    width, height = math.sqrt(budget * r), math.sqrt(budget / r)
    short, long_ = min(width, height), max(width, height)
    if short < lo_edge:
        long_, short = long_ * lo_edge / short, lo_edge
    if hi_edge and long_ > hi_edge:
        short, long_ = short * hi_edge / long_, hi_edge

    def snap(edge: float) -> int:
        snapped = max(lo_edge, round(edge / step) * step)
        return min(snapped, hi_edge) if hi_edge else snapped

    short, long_ = snap(short), snap(long_)
    while max_pixels and short * long_ > max_pixels and short > lo_edge:
        long_ -= step
        short = snap(long_ / r if r >= 1 else long_ * r)
    while min_pixels and short * long_ < min_pixels and (not hi_edge or long_ < hi_edge):
        long_ += step
        short = snap(long_ / r if r >= 1 else long_ * r)
    # Rounding can push a clamped ratio just past the limit; pull it back inside.
    while long_ / short > limit:
        widened = short + step
        if (not max_pixels or widened * long_ <= max_pixels) and (not hi_edge or widened <= hi_edge):
            short = widened
        else:
            long_ -= step

    width, height = (long_, short) if r >= 1 else (short, long_)
    area = width * height
    if (max_pixels and area > max_pixels) or (min_pixels and area < min_pixels) or long_ / short > limit:
        raise ValueError(
            f"No legal size for ratio {ratio} under the model's limits "
            f"(got {width}x{height}, pixels {min_pixels}-{max_pixels})."
        )
    return width, height


def note_aspect_ratio(requested, actual) -> None:
    """Print the adaptation when the output ratio differs from the requested one by >1%."""
    drift = _log_ratio(parse_aspect_ratio(actual)) - _log_ratio(parse_aspect_ratio(requested))
    if abs(drift) > math.log(1.01):
        print(f"  Ratio:        requested {requested} -> output {actual} "
              "(nearest the model allows; crop downstream)")


def normalize_image_size(image_size: str) -> str:
    """Normalize image size input to standard format."""
    s = image_size.strip()
    upper = s.upper()
    if upper in ("1K", "2K", "4K"):
        return upper
    if upper in ("512PX", "512"):
        return "512px"
    return s


def _error_status_code(exc: Exception) -> int | None:
    """Extract an HTTP-like status code from common SDK exception shapes."""
    candidates = (
        getattr(exc, "status_code", None),
        getattr(exc, "code", None),
        getattr(getattr(exc, "response", None), "status_code", None),
    )
    for value in candidates:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)

    match = _HTTP_ERROR_STATUS.search(_error_text_for_classification(exc))
    return int(match.group(1)) if match else None


def safe_print(text: str) -> None:
    """Print text without raising UnicodeEncodeError on narrow stdout encodings."""
    try:
        print(text)
    except UnicodeEncodeError:
        print(text.encode("ascii", errors="replace").decode("ascii"))


def _error_text_for_classification(exc: Exception) -> str:
    """Return lowercased exception text without injected diagnostic tags."""
    seen: set[int] = set()
    cur: Exception | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        raw = getattr(cur, "_classification_text", None)
        if isinstance(raw, str):
            return raw.lower()
        cur = cur.__cause__
    return str(exc).lower()


def is_global_permanent_error(exc: Exception) -> bool:
    """Return whether every unchanged request would fail for this backend."""
    if isinstance(exc, _RetryableBackendError):
        return False

    status_code = _error_status_code(exc)
    if status_code in {401, 402}:
        return True

    error_name = type(exc).__name__.lower()
    if error_name in _GLOBAL_PERMANENT_ERROR_TYPES:
        return True

    err_str = _error_text_for_classification(exc)
    return any(marker in err_str for marker in _GLOBAL_PERMANENT_ERROR_MARKERS)


def is_permanent_error(exc: Exception) -> bool:
    """Return whether retrying the unchanged backend request cannot succeed."""
    if isinstance(exc, _RetryableBackendError):
        return False
    if is_global_permanent_error(exc):
        return True
    if isinstance(exc, (FileNotFoundError, NotImplementedError, PermissionError)):
        return True

    status_code = _error_status_code(exc)
    if (
        status_code is not None
        and 400 <= status_code < 500
        and status_code not in _TRANSIENT_CLIENT_STATUSES
    ):
        return True

    error_name = type(exc).__name__.lower()
    if error_name in _ITEM_PERMANENT_ERROR_TYPES:
        return True

    err_str = _error_text_for_classification(exc)
    return any(marker in err_str for marker in _ITEM_PERMANENT_ERROR_MARKERS)


def is_rate_limit_error(exc: Exception) -> bool:
    """Check whether the exception appears to be rate limiting."""
    if is_permanent_error(exc):
        return False

    err_str = _error_text_for_classification(exc)
    status_code = getattr(exc, "status_code", None)
    error_code = getattr(exc, "code", None)
    response = getattr(exc, "response", None)
    error_name = type(exc).__name__.lower()
    if (
        status_code == 429
        or error_code == 429
        or getattr(response, "status_code", None) == 429
        or error_name in {"ratelimiterror", "toomanyrequestserror"}
    ):
        return True
    return (
        "429" in err_str
        or "rate limit" in err_str
        or "rate-limit" in err_str
        or "rate_limit" in err_str
        or "too many requests" in err_str
        or "quota" in err_str
        or "resource_exhausted" in err_str
        or "resource exhausted" in err_str
        or "throttl" in err_str
    )


def retry_after_seconds(exc: Exception | None) -> int | None:
    """Return the server-requested wait on `exc` or any error it was raised from."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        retry_after = getattr(exc, "retry_after", None)
        if retry_after is not None:
            return retry_after
        exc = exc.__cause__ or exc.__context__
    return None


_rate_limits_deferred = False


def defer_rate_limits(enabled: bool) -> None:
    """Make every backend hand rate limits straight back to its caller.

    The manifest runner owns rate-limit recovery (halve concurrency, honour
    Retry-After, bounded requeue); a backend retrying the same 429 underneath
    it only multiplies requests and delays that reaction.
    """
    global _rate_limits_deferred
    _rate_limits_deferred = enabled


def retry_delay(attempt: int, rate_limited: bool, exc: Exception = None) -> int:
    """Return the retry delay for a given attempt.

    A server-provided Retry-After (kept on `exc` by `http_error`) wins; otherwise
    rate limits back off exponentially with jitter. A Retry-After beyond
    MAX_RETRY_WAIT re-raises `exc`: retrying early only burns requests, so the
    caller (the manifest runner) decides to stop instead. Under
    `defer_rate_limits(True)` every rate limit re-raises `exc` the same way.
    """
    if rate_limited and _rate_limits_deferred and exc is not None:
        raise exc
    retry_after = retry_after_seconds(exc)
    if retry_after is not None:
        if retry_after > MAX_RETRY_WAIT:
            raise exc
        return retry_after
    if rate_limited:
        delay = RETRY_BASE_DELAY * (RETRY_BACKOFF ** attempt)
        return delay + random.randint(0, delay // 4)
    return 5


def download_image(url: str, path: str, headers: dict = None, timeout: int = 180,
                   *, public_only: bool = False) -> str:
    """Download an image, optionally restricting direct URLs to public hosts."""
    if public_only:
        from public_http import get
    else:
        get = requests.get
    try:
        response = get(url, headers=headers or {}, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise _RetryableBackendError(f"Image download failed: {exc}") from exc
    if public_only:
        media_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
        if media_type and not media_type.startswith("image/") and media_type != "application/octet-stream":
            raise ValueError(f"Expected a direct image URL, received Content-Type {media_type!r}")
    return save_image_bytes(
        response.content,
        path,
        content_type=response.headers.get("Content-Type"),
    )


def require_api_key(*candidates: str, message: str) -> str:
    """Return the first non-empty env var from candidates or raise."""
    for name in candidates:
        value = os.environ.get(name)
        if value:
            return value
    raise ValueError(message)


def _parse_retry_after(headers) -> int | None:
    """Read Retry-After (seconds or HTTP date) or retry-after-ms as whole seconds."""
    if not headers:
        return None
    millis = headers.get("retry-after-ms")
    if isinstance(millis, str) and millis:
        try:
            return max(0, math.ceil(float(millis) / 1000))
        except (ValueError, OverflowError):
            pass
    value = headers.get("retry-after")
    if not isinstance(value, str) or not value:
        return None
    try:
        return max(0, math.ceil(float(value)))
    except (ValueError, OverflowError):
        pass
    try:
        retry_at = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0, math.ceil(retry_at.timestamp() - time.time()))


def http_error(response: requests.Response, label: str) -> RuntimeError:
    """Convert an HTTP response into a readable RuntimeError."""
    body = response.text.strip()
    if len(body) > 500:
        body = body[:500] + "..."
    error = RuntimeError(f"{label} failed ({response.status_code}): {body}")
    error.retry_after = _parse_retry_after(getattr(response, "headers", None))
    error._classification_text = str(error)
    return error


def poll_json(
    url: str,
    headers: dict[str, str],
    *,
    interval_seconds: float = 2.0,
    timeout_seconds: int = 300,
    status_label: str = "status",
    ready_values: list[str] | None = None,
    failed_values: list[str] | None = None,
) -> dict:
    """Poll a JSON endpoint until it reports a ready or failed status."""
    ready = {value.lower() for value in (ready_values or ["ready", "success", "succeeded"])}
    failed = {value.lower() for value in (failed_values or ["error", "failed", "fail"])}

    start = time.time()
    while True:
        response = requests.get(url, headers=headers, timeout=180)
        response.raise_for_status()
        payload = response.json()
        raw_status = str(payload.get(status_label, "")).strip()
        status = raw_status.lower()

        if raw_status:
            print(f"  Status:       {raw_status}")

        if status in ready:
            return payload

        if status in failed:
            raise RuntimeError(f"Remote generation failed: {payload}")

        if time.time() - start > timeout_seconds:
            raise RuntimeError(
                f"Timed out after {timeout_seconds}s while polling {url}"
            )

        time.sleep(interval_seconds)
