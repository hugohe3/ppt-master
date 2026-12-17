#!/usr/bin/env python3
"""
PPT Master - Alibaba Cloud Model Studio / DashScope image generation and editing.

Usage:
    python3 scripts/image_gen.py "prompt" --backend qwen [--model MODEL] [--ref PATH]

Set QWEN_API_KEY or DASHSCOPE_API_KEY. See scripts/docs/image.md for the
image-only endpoint selection and per-model options. Requires requests and Pillow.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()

if __name__ == "__main__":
    print(__doc__)
    print("Use via: python3 skills/ppt-master/scripts/image_gen.py \"prompt\" --backend qwen")
    raise SystemExit(0 if any(arg in {"-h", "--help", "help"} for arg in sys.argv[1:]) else 1)

import base64
import io
import math
import os
import re
import time
from dataclasses import dataclass, replace
from urllib.parse import urlsplit

import requests
from PIL import Image

from image_backends.backend_common import (  # noqa: E402
    DATA_URI_HEADER,
    MAX_RETRIES,
    TIER_PIXELS,
    _parse_retry_after,
    decode_data_uri,
    download_image,
    fit_size,
    is_permanent_error,
    is_rate_limit_error,
    match_aspect_ratio,
    normalize_image_size,
    note_aspect_ratio,
    require_api_key,
    resolve_output_path,
    retry_delay,
    save_image_bytes,
    validate_image_bytes,
)


_GENERATION_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
_SHARED_HOSTS = {
    "cn-beijing": "dashscope.aliyuncs.com",
    "ap-southeast-1": "dashscope-intl.aliyuncs.com",
    "us-east-1": "dashscope-us.aliyuncs.com",
    "cn-hongkong": "cn-hongkong.dashscope.aliyuncs.com",
}
_REGION_ALIASES = {
    "cn-beijing": ("cn", "beijing"),
    "ap-southeast-1": ("sg", "intl", "singapore"),
    "us-east-1": ("us", "virginia"),
    "cn-hongkong": ("hk", "hongkong"),
    "eu-central-1": ("de", "frankfurt"),
    "ap-northeast-1": ("jp", "tokyo"),
}
DEFAULT_ENDPOINT = "https://" + _SHARED_HOSTS["ap-southeast-1"] + _GENERATION_PATH
DEFAULT_MODEL = "qwen-image-3.0"
SUPPORTS_REFERENCE_IMAGE = True


@dataclass(frozen=True)
class _ModelProfile:
    min_pixels: int = 512**2
    max_pixels: int = 2048**2
    max_ratio: float = 8
    edit_max_pixels: int = 2048**2
    prompt_extend_default: bool | None = True  # None omits the parameter.
    supports_watermark: bool = True
    reference_mb: int = 10  # Zero means text-to-image only.
    reference_min_edge: int = 1
    reference_max_edge: int = 8000
    reference_max_ratio: int = 10
    reference_formats: tuple[str, ...] = ("JPEG", "PNG", "BMP", "TIFF", "WEBP", "GIF")
    reference_alpha: bool = True


_WAN = _ModelProfile(
    min_pixels=768**2, prompt_extend_default=None, reference_mb=20,
    reference_min_edge=240, reference_max_ratio=8,
    reference_formats=("JPEG", "PNG", "BMP", "WEBP"), reference_alpha=False,
)
MODEL_PROFILES = {
    DEFAULT_MODEL: _ModelProfile(),
    "qwen-image-3.0-pro": _ModelProfile(),
    "qwen-image-2.1-pro": _ModelProfile(),
    "qwen-image-2.1-turbo": _ModelProfile(),
    "qwen-image-2.0-pro": _ModelProfile(max_ratio=7 / 3, reference_min_edge=384, reference_max_edge=3072),
    "wan2.7-image-pro": replace(_WAN, max_pixels=4096**2),
    "wan2.7-image": _WAN,
    "z-image-turbo": _ModelProfile(
        max_ratio=4, prompt_extend_default=False, supports_watermark=False, reference_mb=0,
    ),
}
SUPPORTED_MODELS = set(MODEL_PROFILES)

ASPECT_RATIO_SIZE_MAP = {
    "512px": {
        "1:1": "1024*1024",
        "2:3": "768*1152",
        "3:2": "1152*768",
        "3:4": "864*1152",
        "4:3": "1152*864",
        "4:5": "896*1120",
        "5:4": "1120*896",
        "9:16": "720*1280",
        "16:9": "1280*720",
        "21:9": "1344*576",
    },
    "1K": {
        "1:1": "1536*1536",
        "2:3": "1024*1536",
        "3:2": "1536*1024",
        "3:4": "1152*1536",
        "4:3": "1536*1152",
        "4:5": "1216*1536",
        "5:4": "1536*1216",
        "9:16": "896*1600",
        "16:9": "1600*896",
        "21:9": "1792*768",
    },
    "2K": {
        "1:1": "2048*2048",
        "2:3": "1664*2496",
        "3:2": "2496*1664",
        "3:4": "1728*2368",
        "4:3": "2368*1728",
        "4:5": "1792*2240",
        "5:4": "2240*1792",
        "9:16": "1536*2688",
        "16:9": "2688*1536",
        "21:9": "2688*1152",
    },
}


def _validate_model(model: str) -> str:
    """Reject legacy and unknown models before sending credentials or images."""
    resolved = model.strip()
    if resolved not in SUPPORTED_MODELS:
        legacy = resolved == "qwen-image" or resolved.startswith(
            ("qwen-image-max", "qwen-image-plus", "qwen-image-edit",
             "wan2.6-", "wan2.5-", "wan2.2-", "wan2.1-", "wanx2.1-")
        )
        reason = "Retired or legacy" if legacy else "Unsupported"
        raise ValueError(
            f"{reason} DashScope image model. Set QWEN_MODEL={DEFAULT_MODEL} or update "
            f"--model or the manifest model. Supported models: {', '.join(MODEL_PROFILES)}."
        )
    return resolved


def _resolve_url(base_url: str | None = None) -> str:
    """Pick one endpoint. Never try a key in another region."""
    if base_url is None:
        base_url = os.environ.get("QWEN_BASE_URL")
    if base_url:
        try:
            parts = urlsplit(base_url.strip())
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ValueError
        except ValueError:
            raise ValueError("Set QWEN_BASE_URL to an HTTP(S) base URL or generation endpoint.") from None
        path = parts.path.rstrip("/")
        if not path.endswith("/generation"):
            path = path.removesuffix("/api/v1") + _GENERATION_PATH
        return parts._replace(path=path).geturl()

    region = os.environ.get("QWEN_REGION", "").lower()
    workspace = os.environ.get("QWEN_WORKSPACE_ID", "")
    if workspace and not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", workspace):
        raise ValueError("Invalid QWEN_WORKSPACE_ID. Use a single DNS label without spaces or a URL.")
    if not region:
        if workspace:
            print("  [WARN] Set QWEN_REGION to use QWEN_WORKSPACE_ID. Using the shared Singapore endpoint.")
        return DEFAULT_ENDPOINT
    for region_id, aliases in _REGION_ALIASES.items():
        if region == region_id or region in aliases:
            break
    else:
        raise ValueError("Set QWEN_REGION to cn, sg, us, hk, de, jp or a supported region ID.")
    if workspace:
        host = f"{workspace}.{region_id}.maas.aliyuncs.com"
    elif region_id in _SHARED_HOSTS:
        host = _SHARED_HOSTS[region_id]
    else:
        raise ValueError(f"{region_id} requires QWEN_WORKSPACE_ID or an explicit QWEN_BASE_URL.")
    return f"https://{host}{_GENERATION_PATH}"


def _endpoint_label(url: str) -> str:
    """Describe the actual destination without credentials, path or query string."""
    host = urlsplit(url).hostname
    for region in _REGION_ALIASES:
        if host == _SHARED_HOSTS.get(region) or host.endswith(f".{region}.maas.aliyuncs.com"):
            return f"{region} ({host})"
    return f"custom QWEN_BASE_URL ({host})"


def _resolve_size(aspect_ratio: str, image_size: str, model: str = DEFAULT_MODEL,
                  *, editing: bool = False) -> str:
    """Fit the requested tier, retaining the original 2.0 Pro presets and fallback."""
    normalized = normalize_image_size(image_size)
    if normalized not in TIER_PIXELS:
        raise ValueError(f"Unsupported image size for {model}. Choose from {', '.join(TIER_PIXELS)}.")
    profile = MODEL_PROFILES[model]
    budget = TIER_PIXELS[normalized]
    legacy = model == "qwen-image-2.0-pro"
    if legacy and normalized in ASPECT_RATIO_SIZE_MAP:
        sizes = ASPECT_RATIO_SIZE_MAP[normalized]
        listed = match_aspect_ratio(aspect_ratio, sizes)
        if listed:
            return sizes[listed]
        budget = math.prod(map(int, sizes["1:1"].split("*")))
    ceiling = profile.edit_max_pixels if editing else profile.max_pixels
    if model == "qwen-image-3.0-pro" and normalized == "1K":
        ceiling = 2_250_000  # Keep rounded dimensions in the 1K billing tier.
    width, height = fit_size(
        aspect_ratio,
        pixels=budget,
        step=32 if legacy else 16,
        max_edge=2688 if legacy else None,
        min_pixels=profile.min_pixels,
        max_pixels=ceiling,
        max_ratio=profile.max_ratio,
    )
    return f"{width}*{height}"


def _read_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name, str(default)).strip().lower()
    if value in {"true", "1", "yes", "on"}:
        return True
    if value in {"false", "0", "no", "off"}:
        return False
    raise ValueError(f"Set {name} to true or false.")


def _build_parameters(profile: _ModelProfile, size: str) -> dict:
    params = {"size": size}
    if profile.supports_watermark:
        params["watermark"] = _read_bool("QWEN_WATERMARK", False)
    if profile.prompt_extend_default is not None:
        params["prompt_extend"] = _read_bool("QWEN_PROMPT_EXTEND", profile.prompt_extend_default)
    seed = os.environ.get("QWEN_SEED", "").strip()
    if seed:
        if not re.fullmatch(r"[0-9]{1,10}", seed) or int(seed) > 2_147_483_647:
            raise ValueError("Set QWEN_SEED to an integer between 0 and 2147483647.")
        params["seed"] = int(seed)
    return params


def _encode_reference_image(path: str, model: str) -> str:
    """Validate and encode the same bounded byte buffer, ignoring the filename suffix."""
    profile = MODEL_PROFILES[model]
    if not profile.reference_mb:
        raise ValueError(f"{model} does not support reference images. Use {DEFAULT_MODEL} for edits.")
    limit = profile.reference_mb * 1024**2
    try:
        if not Path(path).is_file():
            raise FileNotFoundError
        with open(path, "rb") as source:
            raw = source.read(limit + 1)
    except FileNotFoundError:
        raise FileNotFoundError("reference_image file not found. Specify a readable local image.") from None
    except OSError:
        raise ValueError("Cannot read reference_image. Check the file path and permissions.") from None
    if len(raw) > limit:
        raise ValueError(f"{model} reference_image must not exceed {profile.reference_mb} MB.")
    try:
        with Image.open(io.BytesIO(raw), formats=profile.reference_formats) as image:
            short, long = sorted(image.size)
            if short < profile.reference_min_edge or long > profile.reference_max_edge:
                raise ValueError(
                    f"{model} reference_image dimensions must each be "
                    f"{profile.reference_min_edge}–{profile.reference_max_edge} px."
                )
            if long > short * profile.reference_max_ratio:
                raise ValueError(
                    f"{model} reference_image aspect ratio must not exceed {profile.reference_max_ratio}:1."
                )
            if not profile.reference_alpha and ("A" in image.getbands() or "transparency" in image.info):
                raise ValueError(f"{model} rejects alpha channels. Flatten the reference image to RGB.")
            mime = Image.MIME[image.format]
            image.load()  # Catch truncated pixel data before sending it to a paid endpoint.
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError(
            f"Invalid reference_image for {model}. Supply a readable {', '.join(profile.reference_formats)} image."
        ) from None
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


# Map provider codes to the shared runner's HTTP semantics, even on HTTP 200.
# In particular, an allocation failure cannot be fixed by backing off a 429.
_ERROR_STATUS = {
    "InvalidApiKey": 401,
    "Arrearage": 402,
    "AccessDenied": 403,
    "ModelNotFound": 404,
    "InvalidParameter": 400,
    "DataInspectionFailed": 400,
    "Throttling.AllocationQuota": 403,
    "Throttling.RateQuota": 429,
    "InternalError": 500,
    "ServiceUnavailable": 503,
}


def _response_error(response: requests.Response, code: str, endpoint: str) -> RuntimeError:
    """Keep only recognized codes and safe diagnostics. Provider messages can echo input."""
    http_status = response.status_code
    status = _ERROR_STATUS.get(code, http_status)
    detail = code if code in _ERROR_STATUS else "DashScope request failed"
    if http_status == 401 or status == 401:
        status = 401
        detail += (
            f". Check the API key and workspace for {endpoint}. For a Beijing key set "
            "QWEN_REGION=cn and check any QWEN_BASE_URL override."
        )
    elif status == 402:
        detail += ". Check account billing and balance."
    elif status in (403, 404):
        detail += f". Check model access and quota for {endpoint}."
    error = RuntimeError(f"DashScope image generation failed ({http_status}): {detail}")
    error.status_code = status
    error.retry_after = _parse_retry_after(getattr(response, "headers", None))
    # Hostnames and workspace IDs must not trigger the runner's text heuristics.
    error._classification_text = code if code in _ERROR_STATUS else ""
    return error


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _generate_image(url: str, api_key: str, payload: dict, max_retries: int) -> dict:
    """Retry only the POST, handing generation rate limits to the manifest runner."""
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    for attempt in range(max_retries + 1):
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=300, allow_redirects=False)
        except (requests.RequestException, OSError, ValueError) as exc:
            error = RuntimeError(f"DashScope generation request failed ({type(exc).__name__}).")
        else:
            try:
                data = _as_dict(response.json())
            except ValueError:
                data = {}
            output = _as_dict(data.get("output"))
            code = data.get("code") or output.get("code") or _as_dict(data.get("error")).get("code")
            if response.status_code == 200 and not code:
                return output
            error = _response_error(response, str(code), _endpoint_label(url))
            if error.status_code < 400 or is_permanent_error(error):
                raise error
        if attempt == max_retries:
            raise error
        delay = retry_delay(attempt, rate_limited=is_rate_limit_error(error), exc=error)
        print(f"  [WARN] {error} Retrying generation in {delay}s...")
        time.sleep(delay)


def _extract_image(output: dict) -> str:
    """Find the first usable image, skipping text and malformed content parts."""
    choices = output.get("choices")
    for choice in choices if isinstance(choices, list) else []:
        content = _as_dict(_as_dict(choice).get("message")).get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            image = _as_dict(part).get("image")
            if not isinstance(image, str):
                continue
            image = image.strip()
            if DATA_URI_HEADER.match(image):
                return image
            try:
                url = urlsplit(image)
                if url.scheme in ("https", "http") and url.hostname:
                    return image
            except ValueError:
                continue
    raise RuntimeError("DashScope response missing image URL or image data URI.")


def _save_result(image: str, path: str, max_retries: int) -> str:
    """Never expose signed URLs or propagate download throttling as a generation retry."""
    if DATA_URI_HEADER.match(image):
        try:
            raw, mime = decode_data_uri(image)
            validate_image_bytes(raw)
        except ValueError:
            raise RuntimeError("Invalid DashScope image data URI.") from None
        return save_image_bytes(raw, path, content_type=mime)

    for attempt in range(max_retries + 1):
        try:
            return download_image(image, path, verify_image=True)
        except (OSError, RuntimeError, ValueError) as exc:
            reason = type(exc.__cause__ or exc).__name__
            if attempt == max_retries:
                raise RuntimeError(
                    f"DashScope image download failed ({reason}). The image was generated. "
                    "Rerunning generation may incur another charge."
                ) from None
            delay = retry_delay(attempt, rate_limited=False)
            print(f"  [WARN] Download failed ({reason}). Retrying download in {delay}s...")
            time.sleep(delay)


def generate(prompt: str,
             aspect_ratio: str = "1:1", image_size: str = "1K",
             output_dir: str | None = None, filename: str | None = None,
             model: str | None = None, max_retries: int = MAX_RETRIES,
             reference_image: str | None = None) -> str:
    """Generate or edit one image using the synchronous Model Studio API."""
    if max_retries < 0:
        raise ValueError("max_retries must be non-negative.")
    model = _validate_model(model or os.environ.get("QWEN_MODEL") or DEFAULT_MODEL)
    size = _resolve_size(aspect_ratio, image_size, model, editing=reference_image is not None)
    url = _resolve_url()
    parameters = _build_parameters(MODEL_PROFILES[model], size)
    content = []
    if reference_image is not None:
        content.append({"image": _encode_reference_image(reference_image, model)})
    content.append({"text": prompt})
    payload = {
        "model": model,
        "input": {"messages": [{"role": "user", "content": content}]},
        "parameters": parameters,
    }
    api_key = require_api_key(
        "QWEN_API_KEY",
        "DASHSCOPE_API_KEY",
        message="No API key found. Set QWEN_API_KEY or DASHSCOPE_API_KEY in the current environment or a .env file.",
    )
    path = resolve_output_path(prompt, output_dir, filename, ".png")
    print("[Alibaba Cloud Model Studio / DashScope]")
    print(f"  Model:        {model}")
    print(f"  Region:       {_endpoint_label(url)}")
    print(f"  Resolution:   {size}")
    note_aspect_ratio(aspect_ratio, size.replace("*", ":"))
    output = _generate_image(url, api_key, payload, max_retries)
    return _save_result(_extract_image(output), path, max_retries)
