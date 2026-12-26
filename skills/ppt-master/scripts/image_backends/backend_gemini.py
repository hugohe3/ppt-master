#!/usr/bin/env python3
"""
Gemini Image Generation Backend

Generates or edits images via the Google GenAI SDK (Gemini Developer API or
Google Cloud Vertex AI).
Used by image_gen.py as a backend module.

Configuration keys (Gemini Developer API — default):
  GEMINI_API_KEY       (required in Developer API mode)
  GEMINI_BASE_URL      (optional) Custom API endpoint for proxy services
  GEMINI_API_VERSION   (optional) API version override (default: v1beta;
                       fallback: GOOGLE_GENAI_API_VERSION)
  GEMINI_MODEL         (optional) Override default model (default: gemini-nano-banana-3)
  GEMINI_BACKGROUND    (optional) auto / opaque / transparent (Nano Banana 3+;
                       requires google-genai>=3.8.0)

Configuration keys (Vertex AI mode):
  GEMINI_USE_VERTEXAI  (optional) true/false to enable Vertex AI
                       (fallback: GOOGLE_GENAI_USE_VERTEXAI; also enabled
                       automatically when any GEMINI_VERTEX_* key is set)
  GEMINI_VERTEX_PROJECT  (optional) GCP project ID (fallback: GOOGLE_CLOUD_PROJECT
                         or Application Default Credentials)
  GEMINI_VERTEX_LOCATION (optional) Vertex AI region/location, e.g. global,
                         us-central1, europe-west4, asia-northeast1, us, eu
                         (fallback: GOOGLE_CLOUD_LOCATION; default: global)
  GEMINI_VERTEX_ENDPOINT (optional) Explicit regional or custom Vertex AI
                         endpoint URL (fallback: GEMINI_BASE_URL)
  GEMINI_VERTEX_API_KEY  (optional) Vertex AI API key / Express Mode key
                         (fallback: VERTEX_API_KEY, or GEMINI_API_KEY /
                         GOOGLE_API_KEY when project & ADC are unset)
  GEMINI_VERTEX_MODEL    (optional) Vertex AI model override (fallback:
                         GEMINI_MODEL, then gemini-nano-banana-3)
  GEMINI_API_VERSION     (optional) Vertex AI API version (default: v1beta1,
                         e.g. v1 or v1beta1; fallback: GOOGLE_GENAI_API_VERSION)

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
from dataclasses import dataclass
from urllib.parse import urlsplit
from google import genai
from google.genai import types
from image_backends import backend_common
from image_backends.backend_common import (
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
DEFAULT_API_VERSION = "v1beta"
DEFAULT_VERTEX_API_VERSION = "v1beta1"
DEFAULT_VERTEX_LOCATION = "global"
DEFAULT_DEVELOPER_ENDPOINT = "https://generativelanguage.googleapis.com"
VERTEX_GLOBAL_ENDPOINT = "https://aiplatform.googleapis.com"
_VERTEX_MULTI_REGIONAL_LOCATIONS = {"us", "eu"}

_TRUTHY_VALUES = {"1", "true", "yes", "on"}
_FALSY_VALUES = {"0", "false", "no", "off"}
_LOCATION_RE = re.compile(r"^[a-z][a-z0-9-]*$")
_API_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_PROJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.:_-]*$")
_VERTEX_REGIONAL_HOST_RE = re.compile(r"^([a-z][a-z0-9-]*)-aiplatform\.googleapis\.com$")
_VERTEX_MULTI_REGIONAL_HOST_RE = re.compile(r"^aiplatform\.([a-z][a-z0-9-]*)\.rep\.googleapis\.com$")
_VERTEX_TRIGGER_ENV_KEYS = (
    "GEMINI_VERTEX_PROJECT",
    "GEMINI_VERTEX_LOCATION",
    "GEMINI_VERTEX_ENDPOINT",
    "GEMINI_VERTEX_API_KEY",
    "GEMINI_VERTEX_MODEL",
    "VERTEX_API_KEY",
)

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


@dataclass(frozen=True)
class _GeminiClientConfig:
    vertexai: bool
    api_key: str | None
    project: str | None
    location: str | None
    endpoint: str | None
    api_version: str
    effective_endpoint: str


def _model_id(model: str) -> str:
    """Return the final model path component for official capability checks."""
    return (model or "").strip().lower().rsplit("/", 1)[-1]


def _parse_bool_env(name: str, raw: str) -> bool:
    """Parse a strict boolean environment flag."""
    normalized = raw.strip().lower()
    if normalized in _TRUTHY_VALUES:
        return True
    if normalized in _FALSY_VALUES:
        return False
    raise ValueError(
        f"Invalid boolean value '{raw}' for {name}. "
        "Use true/false (or 1/0, yes/no, on/off)."
    )


def _normalize_location(raw: str) -> str:
    """Validate and normalize a Vertex AI location/region identifier."""
    value = raw.strip().lower()
    if not value or not _LOCATION_RE.fullmatch(value):
        raise ValueError(
            f"Invalid Vertex AI location '{raw}'. "
            "Use a region or location name such as 'global', 'us-central1', "
            "'europe-west4', 'asia-northeast1', 'us', or 'eu' "
            "(use GEMINI_VERTEX_ENDPOINT for full URLs)."
        )
    return value


def _normalize_project(raw: str) -> str:
    """Validate and normalize a Google Cloud project identifier."""
    value = raw.strip()
    if not value or ".." in value or not _PROJECT_RE.fullmatch(value):
        raise ValueError(
            f"Invalid Vertex AI project '{raw}'. "
            "Provide a valid Google Cloud project ID or number."
        )
    return value


def _normalize_api_version(raw: str, *, vertexai: bool) -> str:
    """Validate and normalize a Gemini / Vertex AI API version token."""
    value = raw.strip()
    if value.lower() == "beta":
        return DEFAULT_VERTEX_API_VERSION if vertexai else DEFAULT_API_VERSION
    if not value or value in {".", ".."} or ".." in value or not _API_VERSION_RE.fullmatch(value):
        raise ValueError(
            f"Invalid Gemini API version '{raw}'. "
            "Use a version token such as 'v1', 'v1beta1', 'v1beta', or 'v1alpha'."
        )
    return value


def _normalize_endpoint_url(raw: str, *, field_name: str) -> str:
    """Validate an explicit HTTP(S) base/endpoint URL and strip trailing slashes."""
    value = raw.strip()
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(
            f"Invalid {field_name} '{raw}'. "
            "Provide a full http:// or https:// URL "
            "(for example: https://us-central1-aiplatform.googleapis.com)."
        )
    return value.rstrip("/")


def _vertex_regional_endpoint(location: str) -> str:
    """Build the official Vertex AI endpoint URL for a validated location."""
    if location == "global":
        return VERTEX_GLOBAL_ENDPOINT
    if location in _VERTEX_MULTI_REGIONAL_LOCATIONS:
        return f"https://aiplatform.{location}.rep.googleapis.com"
    return f"https://{location}-aiplatform.googleapis.com"


def _infer_vertex_location_from_endpoint(endpoint: str | None) -> str | None:
    """Infer a Vertex AI location when an official regional/global host is given."""
    if not endpoint:
        return None
    host = (urlsplit(endpoint).hostname or "").lower()
    if host == "aiplatform.googleapis.com":
        return "global"
    regional_match = _VERTEX_REGIONAL_HOST_RE.fullmatch(host)
    if regional_match:
        return regional_match.group(1)
    multi_match = _VERTEX_MULTI_REGIONAL_HOST_RE.fullmatch(host)
    if multi_match:
        return multi_match.group(1)
    return None


def _resolve_use_vertexai(
    vertexai: bool | None,
    *,
    project: str | None,
    location: str | None,
) -> bool:
    """Determine whether Vertex AI mode is active."""
    if vertexai is not None:
        return bool(vertexai)
    for env_name in ("GEMINI_USE_VERTEXAI", "GOOGLE_GENAI_USE_VERTEXAI"):
        raw = os.environ.get(env_name, "").strip()
        if raw:
            return _parse_bool_env(env_name, raw)
    if (project and project.strip()) or (location and location.strip()):
        return True
    return any(os.environ.get(key, "").strip() for key in _VERTEX_TRIGGER_ENV_KEYS)


def _resolve_model(model: str | None, *, vertexai: bool) -> str:
    """Resolve model name from argument, Vertex-specific env, shared env, or default."""
    if model is not None:
        resolved = model.strip()
        if not resolved:
            raise ValueError("Model name must be a non-empty string.")
        return resolved
    if vertexai:
        vertex_model = os.environ.get("GEMINI_VERTEX_MODEL", "").strip()
        if vertex_model:
            return vertex_model
    env_model = os.environ.get("GEMINI_MODEL", "").strip()
    if env_model:
        return env_model
    return DEFAULT_MODEL


def _resolve_client_config(
    *,
    vertexai: bool | None = None,
    project: str | None = None,
    location: str | None = None,
    endpoint: str | None = None,
    api_version: str | None = None,
) -> _GeminiClientConfig:
    """Resolve and validate Gemini Developer API or Vertex AI client configuration."""
    use_vertexai = _resolve_use_vertexai(
        vertexai,
        project=project,
        location=location,
    )

    raw_api_version = (
        api_version
        if api_version is not None
        else (
            os.environ.get("GEMINI_API_VERSION", "").strip()
            or os.environ.get("GOOGLE_GENAI_API_VERSION", "").strip()
        )
    )
    if raw_api_version:
        resolved_api_version = _normalize_api_version(
            raw_api_version,
            vertexai=use_vertexai,
        )
    else:
        resolved_api_version = (
            DEFAULT_VERTEX_API_VERSION if use_vertexai else DEFAULT_API_VERSION
        )

    if not use_vertexai:
        if (project and project.strip()) or (location and location.strip()):
            raise ValueError(
                "Vertex AI project/location cannot be used when Vertex AI is disabled."
            )
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise ValueError(
                "No API key found. Set GEMINI_API_KEY in the current environment "
                "or a .env file, or enable Vertex AI with GEMINI_USE_VERTEXAI=true."
            )
        raw_endpoint = (
            endpoint
            if endpoint is not None
            else os.environ.get("GEMINI_BASE_URL", "").strip()
        )
        resolved_endpoint = (
            _normalize_endpoint_url(raw_endpoint, field_name="GEMINI_BASE_URL")
            if raw_endpoint
            else None
        )
        return _GeminiClientConfig(
            vertexai=False,
            api_key=api_key,
            project=None,
            location=None,
            endpoint=resolved_endpoint,
            api_version=resolved_api_version,
            effective_endpoint=resolved_endpoint or DEFAULT_DEVELOPER_ENDPOINT,
        )

    # Vertex AI mode
    explicit_vertex_key = (
        os.environ.get("GEMINI_VERTEX_API_KEY", "").strip()
        or os.environ.get("VERTEX_API_KEY", "").strip()
        or None
    )

    if project is not None and project.strip():
        resolved_project = _normalize_project(project)
    elif os.environ.get("GEMINI_VERTEX_PROJECT", "").strip():
        resolved_project = _normalize_project(os.environ["GEMINI_VERTEX_PROJECT"])
    elif not explicit_vertex_key and os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip():
        resolved_project = _normalize_project(os.environ["GOOGLE_CLOUD_PROJECT"])
    else:
        resolved_project = None

    if endpoint is not None and endpoint.strip():
        resolved_endpoint = _normalize_endpoint_url(endpoint, field_name="endpoint")
    elif os.environ.get("GEMINI_VERTEX_ENDPOINT", "").strip():
        resolved_endpoint = _normalize_endpoint_url(
            os.environ["GEMINI_VERTEX_ENDPOINT"],
            field_name="GEMINI_VERTEX_ENDPOINT",
        )
    elif os.environ.get("GEMINI_BASE_URL", "").strip():
        resolved_endpoint = _normalize_endpoint_url(
            os.environ["GEMINI_BASE_URL"],
            field_name="GEMINI_BASE_URL",
        )
    else:
        resolved_endpoint = None

    inferred_location = _infer_vertex_location_from_endpoint(resolved_endpoint)
    if location is not None and location.strip():
        resolved_location = _normalize_location(location)
    elif os.environ.get("GEMINI_VERTEX_LOCATION", "").strip():
        resolved_location = _normalize_location(os.environ["GEMINI_VERTEX_LOCATION"])
    elif os.environ.get("GOOGLE_CLOUD_LOCATION", "").strip():
        resolved_location = _normalize_location(os.environ["GOOGLE_CLOUD_LOCATION"])
    else:
        resolved_location = inferred_location

    has_adc_file = bool(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip())
    if explicit_vertex_key:
        resolved_api_key = explicit_vertex_key
    elif not resolved_project and not has_adc_file:
        resolved_api_key = (
            os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip()
            or None
        )
    else:
        resolved_api_key = None

    # In standard Vertex AI (ADC or project-scoped), default location to global
    # unless a custom non-Google endpoint is used without a project.
    if resolved_project is not None or (
        resolved_api_key is None
        and (resolved_endpoint is None or inferred_location is not None)
    ):
        if resolved_location is None:
            resolved_location = DEFAULT_VERTEX_LOCATION

    effective_endpoint = (
        resolved_endpoint
        or (
            _vertex_regional_endpoint(resolved_location)
            if resolved_location is not None
            else VERTEX_GLOBAL_ENDPOINT
        )
    )

    return _GeminiClientConfig(
        vertexai=True,
        api_key=resolved_api_key,
        project=resolved_project,
        location=resolved_location,
        endpoint=resolved_endpoint,
        api_version=resolved_api_version,
        effective_endpoint=effective_endpoint,
    )


def _build_client(client_config: _GeminiClientConfig):
    """Instantiate a google-genai Client for Developer API or Vertex AI."""
    http_options: dict[str, str] = {"api_version": client_config.api_version}

    if not client_config.vertexai:
        if client_config.endpoint:
            http_options["base_url"] = client_config.endpoint
        return genai.Client(
            vertexai=False,
            api_key=client_config.api_key,
            http_options=http_options,
        )

    client_kwargs: dict[str, object] = {"vertexai": True}
    if client_config.api_key:
        client_kwargs["api_key"] = client_config.api_key

    # In Vertex AI Express Mode (api_key without project), passing location to
    # google-genai causes it to prepend 'projects/None/locations/{location}/'.
    # Route regional Express Mode calls through http_options['base_url'] instead.
    if client_config.api_key and not client_config.project:
        if client_config.endpoint:
            http_options["base_url"] = client_config.endpoint
        elif client_config.location:
            http_options["base_url"] = _vertex_regional_endpoint(client_config.location)
    else:
        if client_config.project:
            client_kwargs["project"] = client_config.project
        if client_config.location:
            client_kwargs["location"] = client_config.location
        if client_config.endpoint:
            http_options["base_url"] = client_config.endpoint

    client_kwargs["http_options"] = http_options
    try:
        return genai.Client(**client_kwargs)
    except Exception as exc:
        err_name = type(exc).__name__.lower()
        err_msg = str(exc).lower()
        if (
            "credential" in err_name
            or "credential" in err_msg
            or "project or api key" in err_msg
        ):
            raise ValueError(
                f"Authentication failed for Vertex AI: {exc}. "
                "Configure Application Default Credentials "
                "(GOOGLE_APPLICATION_CREDENTIALS or 'gcloud auth application-default login') "
                "with GEMINI_VERTEX_PROJECT / GOOGLE_CLOUD_PROJECT, or set "
                "GEMINI_VERTEX_API_KEY / GEMINI_API_KEY for Vertex AI Express Mode."
            ) from exc
        raise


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

def _generate_image(client_config: _GeminiClientConfig, prompt: str,
                    aspect_ratio: str = "1:1", image_size: str = "1K",
                    output_dir: str = None, filename: str = None,
                    model: str = DEFAULT_MODEL,
                    reference_image: str = None,
                    background: str = None) -> str:
    """
    Image generation or editing via Gemini Developer API or Vertex AI (streaming).

    Returns:
        Path of the saved image file

    Raises:
        RuntimeError: When generation fails
    """
    client = _build_client(client_config)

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

    if client_config.vertexai:
        print("[Gemini - Vertex AI Mode]")
        if client_config.project:
            print(f"  Project:      {client_config.project}")
        if client_config.location:
            print(f"  Location:     {client_config.location}")
        print(f"  Endpoint:     {client_config.effective_endpoint}")
        print(f"  API Version:  {client_config.api_version}")
    else:
        mode_label = "Proxy Mode" if client_config.endpoint else "Official Mode"
        print(f"[Gemini - {mode_label}]")
        if client_config.endpoint:
            print(f"  Base URL:     {client_config.endpoint}")
        print(f"  API Version:  {client_config.api_version}")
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
             background: str = None,
             *,
             vertexai: bool | None = None,
             project: str | None = None,
             location: str | None = None,
             endpoint: str | None = None,
             api_version: str | None = None) -> str:
    """
    Gemini image generation or image-to-image editing with automatic retry.

    Supports both the Gemini Developer API and Google Cloud Vertex AI.
    Reads configuration from the current process environment or a `.env` file:
      GEMINI_API_KEY
      GEMINI_BASE_URL
      GEMINI_API_VERSION / GOOGLE_GENAI_API_VERSION
      GEMINI_MODEL / GEMINI_VERTEX_MODEL (optional override)
      GEMINI_BACKGROUND (optional override: auto / opaque / transparent)
      GEMINI_USE_VERTEXAI / GOOGLE_GENAI_USE_VERTEXAI
      GEMINI_VERTEX_PROJECT / GOOGLE_CLOUD_PROJECT
      GEMINI_VERTEX_LOCATION / GOOGLE_CLOUD_LOCATION
      GEMINI_VERTEX_ENDPOINT
      GEMINI_VERTEX_API_KEY / VERTEX_API_KEY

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
        vertexai: Optional override to force Vertex AI mode on or off.
        project: Optional GCP project ID override for Vertex AI.
        location: Optional Vertex AI region/location override (e.g. "us-central1",
            "europe-west4", "global", "us", "eu").
        endpoint: Optional regional or custom endpoint URL override.
        api_version: Optional API version override (e.g. "v1", "v1beta1", "v1beta").

    Returns:
        Path of the saved image file
    """
    client_config = _resolve_client_config(
        vertexai=vertexai,
        project=project,
        location=location,
        endpoint=endpoint,
        api_version=api_version,
    )
    resolved_model = _resolve_model(model, vertexai=client_config.vertexai)

    image_size = normalize_image_size(image_size)
    resolved_background = _resolve_background(background, resolved_model)

    requested_ratio = aspect_ratio
    ratios = (
        GEMINI_2_5_VALID_ASPECT_RATIOS
        if _model_id(resolved_model) in GEMINI_2_5_FLASH_IMAGE_MODELS
        else VALID_ASPECT_RATIOS
    )
    aspect_ratio = nearest_aspect_ratio(aspect_ratio, ratios)
    note_aspect_ratio(requested_ratio, aspect_ratio)

    if image_size not in VALID_IMAGE_SIZES:
        raise ValueError(f"Invalid image size '{image_size}'. Valid: {VALID_IMAGE_SIZES}")

    _validate_model_options(
        resolved_model,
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
            return _generate_image(client_config, prompt,
                                   aspect_ratio, image_size, output_dir,
                                   filename, resolved_model, reference_image,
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
