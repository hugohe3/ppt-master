#!/usr/bin/env python3
"""
Gemini Image Generation Backend

Generates or edits images via the Google GenAI SDK (Gemini Developer API or Vertex AI).
Used by image_gen.py as a backend module.

Configuration keys (Gemini Developer API — default):
  GEMINI_API_KEY       (required in Developer API mode)
  GEMINI_BASE_URL      (optional) Custom API endpoint for proxy services
  GEMINI_API_VERSION   (optional) API version override (default: v1beta)
  GEMINI_MODEL         (optional) Override default model (default: gemini-nano-banana-3)
  GEMINI_BACKGROUND    (optional) auto / opaque / transparent (Nano Banana 3+;
                       requires google-genai>=3.8.0)

Configuration keys (Vertex AI mode):
  GEMINI_USE_VERTEXAI  (optional) true/1 to enable Vertex AI mode
  GEMINI_VERTEX_PROJECT  (optional) GCP project ID (fallback: GOOGLE_CLOUD_PROJECT
                         in the process environment or Application Default Credentials)
  GEMINI_VERTEX_LOCATION (optional) Vertex AI region/location, e.g. global,
                         us-central1, europe-west4, asia-northeast1, us, eu
                         (fallback: GOOGLE_CLOUD_LOCATION in the process
                         environment; default: global)
  GEMINI_VERTEX_ENDPOINT (optional) Explicit regional or custom Vertex AI
                         endpoint URL (base URL before the API version path)
  GEMINI_VERTEX_API_KEY  (optional) Vertex AI API key for Express Mode
                         (used instead of project/location/ADC)
  GEMINI_API_VERSION   (optional) Vertex AI API version (default: v1beta1)
  GEMINI_MODEL         (optional) Override default model (default: gemini-nano-banana-3)
  GOOGLE_APPLICATION_CREDENTIALS (optional) ADC service account JSON key file path

See scripts/docs/image.md for usage notes.

Dependencies:
  pip install "google-genai>=3.8.0" Pillow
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
    print("Use via: python3 skills/ppt-master/scripts/image_gen.py \"prompt\" --backend gemini")
    raise SystemExit(0 if any(arg in {"-h", "--help", "help"} for arg in sys.argv[1:]) else 1)

import io
import os
import re
import time
import threading
from urllib.parse import urlsplit, urlunsplit
from google import genai
from google.genai import types
from image_backends import backend_common
from image_backends.backend_common import (
    BackendConfigurationError,
    EXT_TO_PIL_FORMAT,
    MAX_RETRIES,
    is_permanent_error,
    is_rate_limit_error,
    nearest_aspect_ratio,
    normalize_image_size,
    note_aspect_ratio,
    resolve_output_path,
    retry_delay,
    save_image_bytes,
    validate_reference_image,
)


# ╔══════════════════════════════���═══════════════════════════════════╗
# ║  Constants                                                      ║
# ╚═══════════��═════════════════════════════��════════════════════════╝

VALID_ASPECT_RATIOS = [
    "1:1", "1:4", "1:8",
    "2:3", "3:2", "3:4", "4:1", "4:3",
    "4:5", "5:4", "8:1", "9:16", "16:9", "21:9"
]

VALID_IMAGE_SIZES = ["512px", "1K", "2K", "4K"]

DEFAULT_MODEL = "gemini-nano-banana-3"

NO_512PX_MODELS = {
    "gemini-nano-banana-3",
    "gemini-nano-banana-2.1",
}

GEMINI_2_5_FLASH_IMAGE_MODELS = {
    "gemini-2.5-flash-image",
}
GEMINI_2_5_VALID_ASPECT_RATIOS = [
    "1:1", "2:3", "3:2", "3:4", "4:3",
    "4:5", "5:4", "9:16", "16:9", "21:9",
]
GEMINI_2_5_VALID_IMAGE_SIZES = ["1K"]

MINIMAL_THINKING_MODELS = {
    "gemini-nano-banana-3",
    "gemini-nano-banana-2.1",
    "gemini-3.1-flash-image",
}

GEMINI_BACKGROUNDS = {"auto", "opaque", "transparent"}
BACKGROUND_MODELS = {
    "gemini-nano-banana-3",
}
TRANSPARENT_OUTPUT_EXTENSIONS = {".png", ".webp"}
_PERMANENT_REJECTION_FINISH_REASONS = {
    "SAFETY",
    "IMAGE_SAFETY",
    "PROHIBITED_CONTENT",
    "IMAGE_PROHIBITED_CONTENT",
    "BLOCKLIST",
    "SPII",
    "RECITATION",
    "IMAGE_RECITATION",
    "MODEL_ARMOR",
    "JAILBREAK",
}
_IGNORED_BLOCK_REASONS = {
    "",
    "NONE",
    "BLOCKED_REASON_UNSPECIFIED",
    "BLOCK_REASON_UNSPECIFIED",
}

REFERENCE_IMAGE_MIME_TYPES = {
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

# Signals to image_gen.py that this backend accepts a reference_image as
# multimodal input to the same generate_content request used for generation,
# and per-request background settings on Nano Banana 3+ models.
SUPPORTS_REFERENCE_IMAGE = True
SUPPORTS_BACKGROUND = True


def _model_id(model: str) -> str:
    """Return the final model path component for official capability checks."""
    return (model or "").strip().lower().rsplit("/", 1)[-1]


def _request_image_size(image_size: str) -> str:
    """Map the public 512px preset to Gemini's API value."""
    return "512" if image_size == "512px" else image_size


def _supports_background(model: str) -> bool:
    """Return True for Gemini models confirmed to support ImageConfig.background."""
    return _model_id(model) in BACKGROUND_MODELS


def _normalize_background(background: str) -> str:
    """Validate and normalize a background choice."""
    if not isinstance(background, str) or not background.strip():
        raise ValueError(
            "Invalid Gemini background value. "
            f"Valid: {sorted(GEMINI_BACKGROUNDS)}"
        )
    normalized = background.strip().lower()
    if normalized not in GEMINI_BACKGROUNDS:
        raise ValueError(
            f"Invalid Gemini background '{background}'. "
            f"Valid: {sorted(GEMINI_BACKGROUNDS)}"
        )
    return normalized


def _resolve_background(background: str | None, model: str) -> str | None:
    """Resolve effective background from per-request argument or GEMINI_BACKGROUND env.

    An explicit per-request argument always applies (and is validated against the
    model). An inherited GEMINI_BACKGROUND=auto is ignored on older models so
    mixed-model manifests do not fail on a default env setting.
    """
    if background is not None:
        return _normalize_background(background)
    env_val = os.environ.get("GEMINI_BACKGROUND", "").strip()
    if not env_val:
        return None
    normalized = _normalize_background(env_val)
    if normalized == "auto" and not _supports_background(model):
        return None
    return normalized


def _sdk_supports_background() -> bool:
    """Check whether the installed google-genai SDK exposes ImageConfig.background."""
    image_config_cls = getattr(types, "ImageConfig", None)
    if image_config_cls is None:
        return False
    fields = getattr(image_config_cls, "model_fields", None)
    if isinstance(fields, dict):
        return "background" in fields
    return hasattr(types, "Background")


def _require_sdk_background_support(background: str) -> None:
    """Raise an actionable error when the runtime lacks ImageConfig.background."""
    if _sdk_supports_background():
        return
    if sys.version_info < (3, 11):
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
        raise RuntimeError(
            f"Gemini background={background!r} requires google-genai>=3.8.0, "
            f"which needs Python 3.11+ (current Python: {py_ver}). "
            "Upgrade Python to 3.11+ and run: pip install -U 'google-genai>=3.8.0'"
        )
    installed = getattr(genai, "__version__", "unknown")
    raise RuntimeError(
        f"Gemini background={background!r} requires google-genai>=3.8.0 "
        f"(installed: {installed}). Run: pip install -U 'google-genai>=3.8.0'"
    )


def _explicit_image_extension(filename: str | None) -> str:
    """Return the image extension only when filename ends with a known image format."""
    if not filename:
        return ""
    suffix = os.path.splitext(filename)[1].lower()
    return suffix if suffix in EXT_TO_PIL_FORMAT else ""


def _enum_name(value) -> str:
    """Normalize an SDK enum or string to its bare uppercase token."""
    if value is None:
        return ""
    raw = getattr(value, "value", None) or getattr(value, "name", None) or str(value)
    text = str(raw).strip()
    if "." in text:
        text = text.rsplit(".", 1)[-1]
    return text.upper()


def _extract_rejection_reason(chunk) -> str | None:
    """Return a permanent rejection reason if a chunk reports prompt block or policy refusal."""
    prompt_feedback = getattr(chunk, "prompt_feedback", None)
    block_reason = _enum_name(getattr(prompt_feedback, "block_reason", None))
    if block_reason not in _IGNORED_BLOCK_REASONS:
        msg = getattr(prompt_feedback, "block_reason_message", None)
        return f"prompt blocked ({block_reason}{': ' + msg if msg else ''})"

    for candidate in getattr(chunk, "candidates", None) or ():
        finish_reason = _enum_name(getattr(candidate, "finish_reason", None))
        if finish_reason in _PERMANENT_REJECTION_FINISH_REASONS:
            msg = getattr(candidate, "finish_message", None)
            return f"finish_reason={finish_reason}{': ' + msg if msg else ''}"
    return None


def _iter_chunk_parts(chunk):
    """Yield parts across all candidates (falling back to chunk.parts when candidates is empty)."""
    candidates = getattr(chunk, "candidates", None) or ()
    if candidates:
        for candidate in candidates:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", None) or ():
                yield part
        return
    for part in getattr(chunk, "parts", None) or ():
        yield part


class _NoRetryGeminiError(RuntimeError):
    """Non-retryable response-contract failure from the Gemini image backend."""


def _require_pil(reason: str) -> None:
    """Require Pillow up front when alpha verification or format transcoding is needed."""
    if backend_common.HAS_PIL and getattr(backend_common, "PILImage", None) is not None:
        return
    raise RuntimeError(
        f"{reason} requires Pillow. Run: pip install Pillow"
    )


def _require_webp_support() -> None:
    """Require Pillow built with WebP encoding support before issuing a .webp request."""
    _require_pil("Saving Gemini output as .webp")
    from PIL import features as pil_features

    if not pil_features.check("webp"):
        raise RuntimeError(
            "Saving Gemini output as .webp requires Pillow with WebP support "
            "(PIL.features.check('webp') is False)."
        )


def _verify_background_bytes(image_bytes: bytes, background: str) -> None:
    """Verify returned image bytes satisfy an explicit 'transparent' or 'opaque' contract."""
    if background not in {"transparent", "opaque"}:
        return
    _require_pil(f"Gemini background={background!r} verification")
    pil_image = backend_common.PILImage
    try:
        with pil_image.open(io.BytesIO(image_bytes)) as img:
            if "A" in img.getbands():
                min_alpha = img.getchannel("A").getextrema()[0]
            elif "transparency" in getattr(img, "info", {}):
                min_alpha = img.convert("RGBA").getchannel("A").getextrema()[0]
            else:
                min_alpha = 255
    except Exception as exc:
        raise _NoRetryGeminiError(
            f"Requested background={background!r}, but failed to inspect returned image alpha."
        ) from exc
    if background == "transparent" and min_alpha >= 255:
        raise _NoRetryGeminiError(
            "Requested background='transparent', but the server returned an opaque image "
            "without transparent pixels."
        )
    if background == "opaque" and min_alpha < 255:
        raise _NoRetryGeminiError(
            "Requested background='opaque', but the server returned a transparent image."
        )


def _validate_model_options(
    model: str,
    aspect_ratio: str,
    image_size: str,
    *,
    background: str | None = None,
    filename: str | None = None,
) -> None:
    """Enforce limits only for Gemini models with a known narrower contract."""
    model_id = _model_id(model)
    if model_id in NO_512PX_MODELS and image_size == "512px":
        raise ValueError(
            f"Invalid image size '{image_size}' for {model}. Valid: 1K, 2K, 4K."
        )
    ext = _explicit_image_extension(filename)
    if background is not None:
        if not _supports_background(model):
            raise ValueError(
                f"{model} does not support background={background!r}. "
                f"Supported Gemini models: {sorted(BACKGROUND_MODELS)}."
            )
        if background == "transparent":
            if ext and ext not in TRANSPARENT_OUTPUT_EXTENSIONS:
                raise ValueError(
                    f"background='transparent' requires a .png or .webp output filename on Gemini "
                    f"(got '{filename}')."
                )
        if background in {"transparent", "opaque"}:
            _require_pil(f"Gemini background={background!r} verification")
        _require_sdk_background_support(background)
    if ext == ".webp":
        _require_webp_support()
    if model_id not in GEMINI_2_5_FLASH_IMAGE_MODELS:
        return
    if aspect_ratio not in GEMINI_2_5_VALID_ASPECT_RATIOS:
        raise ValueError(
            f"Invalid aspect ratio '{aspect_ratio}' for {model}. "
            f"Valid: {GEMINI_2_5_VALID_ASPECT_RATIOS}"
        )
    if image_size not in GEMINI_2_5_VALID_IMAGE_SIZES:
        raise ValueError(
            f"Invalid image size '{image_size}' for {model}. "
            f"Valid: {GEMINI_2_5_VALID_IMAGE_SIZES}"
        )


def _reference_image_mime_type(reference_image: str) -> str:
    """Validate one local reference image and return its Gemini MIME type."""
    validate_reference_image(reference_image, field_name="Reference image")
    image_path = Path(reference_image)

    mime_type = REFERENCE_IMAGE_MIME_TYPES.get(image_path.suffix.lower())
    if mime_type is None:
        extensions = ", ".join(sorted(REFERENCE_IMAGE_MIME_TYPES))
        raise ValueError(
            f"Unsupported Gemini reference image format '{image_path.suffix or '<none>'}'. "
            f"Supported extensions: {extensions}"
        )
    return mime_type


def _reference_image_part(reference_image: str) -> types.Part:
    """Load one supported local image as a Gemini inline-data part."""
    image_path = Path(reference_image)
    mime_type = _reference_image_mime_type(reference_image)

    return types.Part.from_bytes(
        data=image_path.read_bytes(),
        mime_type=mime_type,
    )


# ╔══════���═══════════════════════════════════════════════��═══════════╗
# ║  Image Generation and Editing                                   ║
# ╚══════════════════════════════════════════════════════════════════╝

_API_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_LOCATION_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_TRAILING_VERSION_PATH_RE = re.compile(r"/v\d+(?:(?:alpha|beta)\d*)?$", re.IGNORECASE)


def _env_value(name: str) -> str | None:
    """Return a stripped non-empty environment value, or None if unset/blank."""
    return os.environ.get(name, "").strip() or None


def _reject_whitespace_env(name: str) -> None:
    """Reject environment variables set to non-empty whitespace."""
    raw = os.environ.get(name)
    if raw is not None and raw != "" and not raw.strip():
        raise BackendConfigurationError(
            f"{name} cannot be whitespace-only; unset it or provide a valid value."
        )


def _parse_use_vertexai() -> bool:
    """Parse GEMINI_USE_VERTEXAI strictly so typos do not silently route to Developer API."""
    raw = os.environ.get("GEMINI_USE_VERTEXAI")
    if raw is None or not raw.strip():
        return False
    normalized = raw.strip().lower()
    if normalized in {"true", "1"}:
        return True
    if normalized in {"false", "0"}:
        return False
    raise BackendConfigurationError(
        f"Invalid GEMINI_USE_VERTEXAI value {raw!r}. Use true/1 or false/0."
    )


def _validate_api_version(raw: str) -> str:
    if not _API_VERSION_RE.fullmatch(raw):
        raise BackendConfigurationError(
            f"Invalid GEMINI_API_VERSION value {raw!r}. "
            "Expected a single version segment such as v1beta, v1beta1, or v1."
        )
    return raw


def _validate_vertex_endpoint(raw: str) -> str:
    """Validate and normalize a root Vertex AI endpoint URL."""
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise BackendConfigurationError(
            f"Invalid GEMINI_VERTEX_ENDPOINT value {raw!r}. "
            "Expected an http(s) root URL without credentials or query parameters."
        )
    if parsed.username is not None or parsed.password is not None:
        raise BackendConfigurationError(
            "GEMINI_VERTEX_ENDPOINT must not include user credentials."
        )
    if parsed.query or parsed.fragment:
        raise BackendConfigurationError(
            "GEMINI_VERTEX_ENDPOINT must be a root URL without query or fragment parameters."
        )
    trimmed_path = parsed.path.rstrip("/")
    if _TRAILING_VERSION_PATH_RE.search(trimmed_path):
        raise BackendConfigurationError(
            "GEMINI_VERTEX_ENDPOINT must be the root URL before the API version path "
            "(use GEMINI_API_VERSION to choose the version)."
        )
    return urlunsplit((parsed.scheme, parsed.netloc, trimmed_path, "", ""))


def _safe_base_url_for_log(url: str) -> str:
    """Strip credentials, query parameters, and fragments before logging a URL."""
    parsed = urlsplit(url)
    if not parsed.scheme or not parsed.hostname:
        return "<configured>"
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    netloc = f"{host}:{parsed.port}" if parsed.port is not None else host
    return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))


def _client_options() -> dict:
    """Build Google Gen AI client options from the environment."""
    use_vertexai = _parse_use_vertexai()
    # Pin the Developer API to v1beta for image features and v1beta-only proxies.
    default_version = "v1beta1" if use_vertexai else "v1beta"
    _reject_whitespace_env("GEMINI_API_VERSION")
    api_version = _validate_api_version(_env_value("GEMINI_API_VERSION") or default_version)
    http_options = {"api_version": api_version}
    options = {"vertexai": use_vertexai, "http_options": http_options}

    if use_vertexai:
        _reject_whitespace_env("GEMINI_VERTEX_ENDPOINT")
        _reject_whitespace_env("GEMINI_VERTEX_API_KEY")
        raw_endpoint = _env_value("GEMINI_VERTEX_ENDPOINT")
        base_url = _validate_vertex_endpoint(raw_endpoint) if raw_endpoint else None
        api_key = _env_value("GEMINI_VERTEX_API_KEY")
        if api_key:
            options["api_key"] = api_key
        else:
            _reject_whitespace_env("GEMINI_VERTEX_PROJECT")
            _reject_whitespace_env("GEMINI_VERTEX_LOCATION")
            project = _env_value("GEMINI_VERTEX_PROJECT")
            if project is None:
                _reject_whitespace_env("GOOGLE_CLOUD_PROJECT")
                project = _env_value("GOOGLE_CLOUD_PROJECT")
            location_raw = _env_value("GEMINI_VERTEX_LOCATION")
            if location_raw is None:
                _reject_whitespace_env("GOOGLE_CLOUD_LOCATION")
                location_raw = _env_value("GOOGLE_CLOUD_LOCATION") or "global"
            location = location_raw.lower()
            if not _LOCATION_RE.fullmatch(location):
                raise BackendConfigurationError(
                    f"Invalid Vertex AI location {location_raw!r}. "
                    "Expected a location ID such as global, us-central1, europe-west4, us, or eu."
                )
            if (base_url or _env_value("GOOGLE_VERTEX_BASE_URL")) and not project:
                raise BackendConfigurationError(
                    "GEMINI_VERTEX_PROJECT or GOOGLE_CLOUD_PROJECT is required when "
                    "using a custom Vertex AI endpoint in ADC mode."
                )
            options["project"] = project
            options["location"] = location
    else:
        base_url = _env_value("GEMINI_BASE_URL")
        api_key = _env_value("GEMINI_API_KEY")
        if not api_key:
            raise BackendConfigurationError(
                "No API key found. Set GEMINI_API_KEY in the current environment or a .env file."
            )
        options["api_key"] = api_key

    if base_url:
        http_options["base_url"] = base_url
    return options


def _generate_image(client_options: dict, prompt: str,
                    aspect_ratio: str = "1:1", image_size: str = "1K",
                    output_dir: str = None, filename: str = None,
                    model: str = DEFAULT_MODEL,
                    reference_image: str = None,
                    background: str = None) -> str:
    """
    Image generation or editing via Gemini API (streaming).

    Returns:
        Path of the saved image file

    Raises:
        RuntimeError: When generation fails
    """
    try:
        client = genai.Client(**client_options)
    except ValueError as exc:
        if client_options.get("vertexai"):
            raise BackendConfigurationError(
                f"Vertex AI configuration error: {exc}"
            ) from exc
        raise

    image_config_kwargs = {
        "aspect_ratio": aspect_ratio,
        "image_size": _request_image_size(image_size),
    }
    if background is not None:
        image_config_kwargs["background"] = background.upper()

    config_kwargs = {
        "response_modalities": ["IMAGE"],
        "image_config": types.ImageConfig(**image_config_kwargs),
    }
    if _model_id(model) in MINIMAL_THINKING_MODELS:
        config_kwargs["thinking_config"] = types.ThinkingConfig(
            thinking_level="MINIMAL",
        )
    config = types.GenerateContentConfig(**config_kwargs)

    contents = [prompt]
    if reference_image is not None:
        contents.append(_reference_image_part(reference_image))

    base_url = client_options["http_options"].get("base_url")
    api_version = client_options["http_options"].get("api_version")
    if client_options["vertexai"]:
        auth_mode = "Express" if client_options.get("api_key") else "ADC"
        mode_label = f"Vertex AI Mode - {auth_mode}"
    else:
        mode_label = "Proxy Mode" if base_url else "Official Mode"
    print(f"[Gemini - {mode_label}]")
    if base_url:
        print(f"  Base URL:     {_safe_base_url_for_log(base_url)}")
    if client_options["vertexai"] and client_options.get("location"):
        print(f"  Location:     {client_options['location']}")
    if api_version:
        print(f"  API Version:  {api_version}")
    print(f"  Model:        {model}")
    print(f"  Prompt:       {prompt[:120]}{'...' if len(prompt) > 120 else ''}")
    if reference_image is not None:
        print(f"  Reference:    {reference_image}")
    print(f"  Aspect Ratio: {aspect_ratio}")
    print(f"  Image Size:   {image_size}")
    if background is not None:
        print(f"  Background:   {background}")
    print()

    start_time = time.time()
    operation = "Editing" if reference_image is not None else "Generating"
    print(f"  [..] {operation}...", end="", flush=True)

    heartbeat_stop = threading.Event()

    def _heartbeat():
        while not heartbeat_stop.is_set():
            heartbeat_stop.wait(5)
            if not heartbeat_stop.is_set():
                elapsed = time.time() - start_time
                print(f" {elapsed:.0f}s...", end="", flush=True)

    hb_thread = threading.Thread(target=_heartbeat, daemon=True)
    hb_thread.start()

    image_parts = []
    chunk_count = 0
    total_bytes = 0

    try:
        for chunk in client.models.generate_content_stream(
            model=model,
            contents=contents,
            config=config,
        ):
            elapsed = time.time() - start_time

            reason = _extract_rejection_reason(chunk)
            if reason is not None:
                raise ValueError(
                    f"Content policy: Gemini refused the request ({reason})."
                )

            for part in _iter_chunk_parts(chunk):
                if getattr(part, "thought", False):
                    continue
                if part.text is not None:
                    print(f"\n  Model says: {part.text}", end="", flush=True)
                elif part.inline_data is not None and part.inline_data.data:
                    chunk_count += 1
                    data_size = len(part.inline_data.data)
                    total_bytes += data_size
                    size_str = f"{data_size / 1024:.0f}KB" if data_size < 1048576 else f"{data_size / 1048576:.1f}MB"
                    print(f"\n  [OK] Chunk #{chunk_count} received ({size_str}, {elapsed:.1f}s)", end="", flush=True)
                    image_parts.append(part)
                    if len(image_parts) > 1:
                        raise ValueError(
                            f"Invalid request: Gemini returned {len(image_parts)} images, "
                            "but image_gen.py supports a single image per request. "
                            "Adjust the prompt to request one image."
                        )
    finally:
        heartbeat_stop.set()
        hb_thread.join(timeout=1)

    elapsed = time.time() - start_time
    print(f"\n  [DONE] Stream complete ({elapsed:.1f}s, {chunk_count} chunk(s), {total_bytes / 1024:.0f}KB total)")

    if image_parts:
        image_part = image_parts[0]
        raw_bytes = image_part.inline_data.data
        if background in {"transparent", "opaque"}:
            _verify_background_bytes(raw_bytes, background)
        path = resolve_output_path(prompt, output_dir, filename, ".png")
        return save_image_bytes(
            raw_bytes,
            path,
            content_type=getattr(image_part.inline_data, "mime_type", None),
        )

    raise RuntimeError("No image was generated. The server may have refused the request.")


# ╔���═══════════════════════════════════���═════════════════════════════╗
# ║  Public Entry Point                                             ║
# ╚═════════════���═══════════════════════════���════════════════════════╝

def generate(prompt: str,
             aspect_ratio: str = "1:1", image_size: str = "1K",
             output_dir: str = None, filename: str = None,
             model: str = None, max_retries: int = MAX_RETRIES,
             reference_image: str = None,
             background: str = None) -> str:
    """
    Gemini image generation or image-to-image editing with automatic retry.

    Reads Gemini settings from the environment. Set GEMINI_USE_VERTEXAI=true
    for the Vertex AI settings documented in scripts/docs/image.md.

    Developer API settings:
      GEMINI_API_KEY
      GEMINI_BASE_URL
      GEMINI_MODEL (optional override)
      GEMINI_BACKGROUND (optional override: auto / opaque / transparent)

    Args:
        prompt: Prompt text (edit instruction when reference_image is set)
        aspect_ratio: Aspect ratio (e.g. "16:9", "1:1")
        image_size: Image size ("512px", "1K", "2K", "4K", case-insensitive)
        output_dir: Output directory
        filename: Output filename (without extension)
        model: Model name (default: gemini-nano-banana-3)
        max_retries: Maximum number of retries
        reference_image: Optional source image path. When set, the image and
            edit instruction are sent together as multimodal input.
        background: Optional background setting ("auto", "opaque", "transparent")
            for Nano Banana 3+ models; overrides GEMINI_BACKGROUND.

    Returns:
        Path of the saved image file
    """
    client_options = _client_options()

    if model is None:
        model = os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL

    image_size = normalize_image_size(image_size)
    resolved_background = _resolve_background(background, model)

    requested_ratio = aspect_ratio
    ratios = (
        GEMINI_2_5_VALID_ASPECT_RATIOS
        if _model_id(model) in GEMINI_2_5_FLASH_IMAGE_MODELS
        else VALID_ASPECT_RATIOS
    )
    aspect_ratio = nearest_aspect_ratio(aspect_ratio, ratios)
    note_aspect_ratio(requested_ratio, aspect_ratio)

    if image_size not in VALID_IMAGE_SIZES:
        raise ValueError(f"Invalid image size '{image_size}'. Valid: {VALID_IMAGE_SIZES}")

    _validate_model_options(
        model,
        aspect_ratio,
        image_size,
        background=resolved_background,
        filename=filename,
    )

    if reference_image is not None:
        # Validate local input before entering the retry loop. API failures can
        # be transient; an unsupported or missing source image cannot be fixed
        # by resending the same request.
        _reference_image_mime_type(reference_image)

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            return _generate_image(client_options, prompt,
                                   aspect_ratio, image_size, output_dir,
                                   filename, model, reference_image,
                                   background=resolved_background)
        except Exception as e:
            last_error = e
            if isinstance(e, _NoRetryGeminiError) or is_permanent_error(e):
                raise
            if attempt < max_retries and is_rate_limit_error(e):
                delay = retry_delay(attempt, rate_limited=True, exc=last_error)
                print(f"\n  [WARN] Rate limit hit (attempt {attempt + 1}/{max_retries + 1}). "
                      f"Waiting {delay}s before retry...")
                time.sleep(delay)
            elif attempt < max_retries:
                delay = retry_delay(attempt, rate_limited=False, exc=last_error)
                print(f"\n  [WARN] Error (attempt {attempt + 1}/{max_retries + 1}): {e}. "
                      f"Retrying in {delay}s...")
                time.sleep(delay)
            else:
                break

    raise RuntimeError(f"Failed after {max_retries + 1} attempts. Last error: {last_error}") from last_error
