#!/usr/bin/env python3
"""
Unified Image Generation Tool

Dispatches to the appropriate backend based on explicit provider configuration.

Backend selection (`IMAGE_BACKEND` in `.env` or the current process environment):
  IMAGE_BACKEND=gemini      -> Gemini backend (google-genai SDK)
  IMAGE_BACKEND=openai      -> OpenAI-compatible backend (raw HTTP via requests)
  IMAGE_BACKEND=minimax     -> MiniMax image backend
  IMAGE_BACKEND=stability   -> Stability AI backend
  IMAGE_BACKEND=bfl         -> Black Forest Labs FLUX backend
  IMAGE_BACKEND=ideogram    -> Ideogram backend
  IMAGE_BACKEND=qwen        -> Alibaba Cloud Model Studio / DashScope
  IMAGE_BACKEND=zhipu       -> Zhipu GLM-Image backend
  IMAGE_BACKEND=volcengine  -> Volcengine Seedream backend
  IMAGE_BACKEND=tencent     -> Tencent Cloud TokenHub backend
  IMAGE_BACKEND=modelscope  -> ModelScope backend
  IMAGE_BACKEND=siliconflow -> SiliconFlow backend
  IMAGE_BACKEND=fal         -> fal.ai backend
  IMAGE_BACKEND=replicate   -> Replicate backend
  IMAGE_BACKEND=openrouter  -> OpenRouter backend

Configuration source (process env wins, `.env` is the fallback layer):
  1. Current process environment variables
  2. The first `.env` found among:
     - Current working directory
     - Skill directory (e.g. `~/.agents/skills/ppt-master/.env`)
     - Repo root (when running from a clone)
     - `~/.ppt-master/.env` (user-level config)

Supported keys:
  IMAGE_BACKEND    (required) backend name

  Provider-specific keys are used for credentials and overrides, for example:
    GEMINI_API_KEY / GEMINI_MODEL / GEMINI_BASE_URL
    OPENAI_API_KEY / OPENAI_MODEL / OPENAI_BASE_URL
    QWEN_API_KEY / QWEN_MODEL / QWEN_BASE_URL
    ZHIPU_API_KEY / ZHIPU_MODEL / ZHIPU_BASE_URL

Usage:
  python3 image_gen.py "prompt" --aspect_ratio 16:9 --image_size 1K -o images/
  python3 image_gen.py "edit instruction" --reference-image src.png -o images/
  python3 image_gen.py --manifest project/images/image_prompts.json -o project/images/
  python3 image_gen.py --list-backends
"""

import argparse
import concurrent.futures
import json
import os
import re
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

from console_encoding import configure_utf8_stdio
from config import load_prefixed_env_file, resolve_env_path
from project_management.image_policy import AI_IMAGE_PATHS, design_image_sources
from project_management.spec_blocks import project_information

configure_utf8_stdio()

ENV_PATH = resolve_env_path()
IMAGE_ENV_PREFIXES = (
    "IMAGE_",
    "GEMINI_",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "OPENAI_",
    "MINIMAX_",
    "STABILITY_",
    "BFL_",
    "IDEOGRAM_",
    "QWEN_",
    "DASHSCOPE_",
    "ZHIPU_",
    "BIGMODEL_",
    "VOLCENGINE_",
    "LAS_",
    "ARK_",
    "TENCENT_",
    "TOKENHUB_",
    "MODELSCOPE_",
    "SILICONFLOW_",
    "FAL_",
    "REPLICATE_",
    "OPENROUTER_",
)
DEPRECATED_IMAGE_KEYS = {
    "IMAGE_API_KEY",
    "IMAGE_MODEL",
    "IMAGE_BASE_URL",
}

ALL_IMAGE_SIZES = ["512px", "1K", "2K", "4K"]

BACKEND_REGISTRY = {
    "gemini": {
        "module": "backend_gemini",
        "tier": "core",
        "label": "Google Gemini",
        "default_model": "gemini-nano-banana-3",
        "default_image_size": "1K",
        "key_hint": "GEMINI_API_KEY or GEMINI_USE_VERTEXAI=true (ADC / GEMINI_VERTEX_API_KEY)",
        "aliases": ["google"],
    },
    "openai": {
        "module": "backend_openai",
        "tier": "core",
        "label": "OpenAI / OpenAI-compatible",
        "default_model": "gpt-image-2.6-sunburst",
        "default_image_size": "1K",
        "key_hint": "OPENAI_API_KEY",
        "aliases": ["openai-compatible", "openai_compatible"],
    },
    "minimax": {
        "module": "backend_minimax",
        "tier": "experimental",
        "label": "MiniMax Image",
        "default_model": "image-01",
        "default_image_size": "1K",
        "key_hint": "MINIMAX_API_KEY",
        "aliases": ["minimaxi"],
    },
    "qwen": {
        "module": "backend_qwen",
        "tier": "core",
        "label": "Alibaba Cloud Model Studio / DashScope",
        "default_model": "qwen-image-3.0",
        "default_image_size": "1K",
        "key_hint": "QWEN_API_KEY / DASHSCOPE_API_KEY",
        "aliases": ["alibaba", "dashscope", "bailian"],
    },
    "zhipu": {
        "module": "backend_zhipu",
        "tier": "core",
        "label": "Zhipu GLM-Image",
        "default_model": "glm-image",
        "default_image_size": "1K",
        "key_hint": "ZHIPU_API_KEY / BIGMODEL_API_KEY",
        "aliases": ["bigmodel", "glm", "glm-image"],
    },
    "volcengine": {
        "module": "backend_volcengine",
        "tier": "core",
        "label": "Volcengine Seedream",
        "default_model": "doubao-seedream-5-0-pro-260628",
        "default_image_size": "2K",
        "key_hint": "ARK_API_KEY / VOLCENGINE_API_KEY / LAS_API_KEY",
        "aliases": ["ark", "doubao", "seedream"],
    },
    "tencent": {
        "module": "backend_tencent",
        "tier": "extended",
        "label": "Tencent Cloud TokenHub",
        "default_model": "hy-image-v3",
        "default_image_size": "1K",
        "key_hint": "TENCENT_API_KEY / TOKENHUB_API_KEY",
        "aliases": ["tokenhub", "hunyuan", "tencentmaas"],
    },
    "modelscope": {
        "module": "backend_modelscope",
        "tier": "experimental",
        "label": "ModelScope",
        "default_model": None,
        "model_hint": "MODELSCOPE_MODEL",
        "default_image_size": "1K",
        "key_hint": "MODELSCOPE_API_KEY",
        "aliases": ["modelscope", "model-scope"]
    },
    "stability": {
        "module": "backend_stability",
        "tier": "extended",
        "label": "Stability AI",
        "default_model": "stable-image-core",
        "default_image_size": "1K",
        "key_hint": "STABILITY_API_KEY",
        "aliases": ["stabilityai", "stability-ai"],
    },
    "bfl": {
        "module": "backend_bfl",
        "tier": "extended",
        "label": "Black Forest Labs FLUX",
        "default_model": "flux-pro-1.1-ultra",
        "default_image_size": "1K",
        "key_hint": "BFL_API_KEY",
        "aliases": ["flux", "black-forest-labs", "black_forest_labs"],
    },
    "ideogram": {
        "module": "backend_ideogram",
        "tier": "extended",
        "label": "Ideogram",
        "default_model": "ideogram-v3",
        "default_image_size": "1K",
        "key_hint": "IDEOGRAM_API_KEY",
    },
    "siliconflow": {
        "module": "backend_siliconflow",
        "tier": "experimental",
        "label": "SiliconFlow",
        "default_model": "Qwen/Qwen-Image",
        "default_image_size": "1K",
        "key_hint": "SILICONFLOW_API_KEY",
        "aliases": ["silicon"],
    },
    "fal": {
        "module": "backend_fal",
        "tier": "experimental",
        "label": "fal.ai",
        "default_model": "google/nano-banana-2.1",
        "default_image_size": "1K",
        "key_hint": "FAL_KEY / FAL_API_KEY",
        "aliases": ["fal-ai"],
    },
    "replicate": {
        "module": "backend_replicate",
        "tier": "experimental",
        "label": "Replicate",
        "default_model": "black-forest-labs/flux-1.1-pro",
        "default_image_size": "1K",
        "key_hint": "REPLICATE_API_TOKEN / REPLICATE_API_KEY",
    },
    "openrouter": {
        "module": "backend_openrouter",
        "tier": "experimental",
        "label": "OpenRouter",
        "default_model": "google/gemini-nano-banana-2.1",
        "default_image_size": "1K",
        "key_hint": "OPENROUTER_API_KEY",
    },
}

TIER_ORDER = {"core": 0, "extended": 1, "experimental": 2}
SUPPORTED_BACKENDS = tuple(sorted(BACKEND_REGISTRY))


def _load_image_env_file() -> Path | None:
    """
    Load image generation config from the resolved `.env` as a fallback layer.

    Existing process environment variables win over `.env`.
    """
    replacements = {
        "IMAGE_API_KEY": "GEMINI_API_KEY / OPENAI_API_KEY / QWEN_API_KEY / ZHIPU_API_KEY / ...",
        "IMAGE_MODEL": "GEMINI_MODEL / OPENAI_MODEL / QWEN_MODEL / ZHIPU_MODEL / ...",
        "IMAGE_BASE_URL": "GEMINI_BASE_URL / OPENAI_BASE_URL / QWEN_BASE_URL / ZHIPU_BASE_URL / ...",
    }
    deprecated_messages = {
        key: (
            "Global image config keys have been removed.\n"
            f"Use IMAGE_BACKEND plus provider-specific keys instead, such as {replacement}."
        )
        for key, replacement in replacements.items()
    }
    return load_prefixed_env_file(
        IMAGE_ENV_PREFIXES,
        deprecated_keys=deprecated_messages,
    )


def _validate_runtime_config() -> None:
    """Reject deprecated global image variables from any configuration source."""
    for key in DEPRECATED_IMAGE_KEYS:
        if key not in os.environ:
            continue
        replacement = {
            "IMAGE_API_KEY": "GEMINI_API_KEY / OPENAI_API_KEY / QWEN_API_KEY / ZHIPU_API_KEY / ...",
            "IMAGE_MODEL": "GEMINI_MODEL / OPENAI_MODEL / QWEN_MODEL / ZHIPU_MODEL / ...",
            "IMAGE_BASE_URL": "GEMINI_BASE_URL / OPENAI_BASE_URL / QWEN_BASE_URL / ZHIPU_BASE_URL / ...",
        }[key]
        raise ValueError(
            f"Unsupported image config key: {key}\n"
            "Global image config keys have been removed.\n"
            f"Use IMAGE_BACKEND plus provider-specific keys instead, such as {replacement}."
        )


def _build_backend_aliases() -> dict[str, str]:
    """Build a lookup from aliases to canonical backend names."""
    aliases = {}
    for canonical_name, config in BACKEND_REGISTRY.items():
        aliases[canonical_name] = canonical_name
        for alias in config.get("aliases", []):
            aliases[alias] = canonical_name
    return aliases


BACKEND_ALIASES = _build_backend_aliases()


_BACKEND_PIP_HINTS = {
    "gemini": "google-genai",
    "openai": "openai",
}


def _load_backend(canonical_name: str) -> tuple[object, str]:
    """Import and return the configured backend module."""
    module_name = f"image_backends.{BACKEND_REGISTRY[canonical_name]['module']}"
    try:
        module = __import__(module_name, fromlist=["*"])
    except ImportError as exc:
        pip_name = _BACKEND_PIP_HINTS.get(canonical_name, exc.name or "<dependency>")
        print(
            f"Error: backend '{canonical_name}' needs a package that is not installed.\n"
            f"Missing: {exc.name}\n"
            f"Run: pip install {pip_name}",
            file=sys.stderr,
        )
        sys.exit(1)
    return module, canonical_name


def _print_backend_resolution() -> None:
    """Print the effective Path A backend without exposing credentials."""
    backend_from_process = "IMAGE_BACKEND" in os.environ
    try:
        env_path = _load_image_env_file()
    except ValueError as exc:
        print("Resolved backend: invalid configuration")
        print(f"Configuration source: {ENV_PATH}")
        print(f"Configuration error: {exc}")
        return

    try:
        _validate_runtime_config()
    except ValueError as exc:
        print("Resolved backend: invalid configuration")
        print("Configuration source: process environment")
        print(f"Configuration error: {exc}")
        return

    backend_name = os.environ.get("IMAGE_BACKEND", "").strip().lower()
    if not backend_name:
        if backend_from_process:
            source = "process environment (empty)"
        elif env_path is not None:
            source = f"none (checked {env_path})"
        else:
            source = "none (no .env found)"
        print("Resolved backend: not configured (Path A unavailable)")
        print(f"Configuration source: {source}")
        return

    canonical = BACKEND_ALIASES.get(backend_name)
    resolved = canonical or f"invalid ({backend_name})"
    source = "process environment" if backend_from_process else str(env_path or ENV_PATH)
    print(f"Resolved backend: {resolved}")
    print(f"Configuration source: {source}")


def _print_backend_list(override: str | None = None) -> None:
    """Print resolved Path A status first, then supported backends grouped by tier."""
    if override:
        print(f"Resolved backend: {override}")
        print("Configuration source: --backend")
    else:
        _print_backend_resolution()
    print("\nSupported image backends:\n")
    tiers = ("core", "extended", "experimental")
    for tier in tiers:
        print(f"{tier.upper()}:")
        for name, info in sorted(
            BACKEND_REGISTRY.items(),
            key=lambda item: (TIER_ORDER[item[1]["tier"]], item[0]),
        ):
            if info["tier"] != tier:
                continue
            if info["default_model"]:
                model_label = f"default={info['default_model']}"
            else:
                model_label = f"model=required via {info['model_hint']}"
            aliases = [alias for alias in info.get("aliases", []) if alias != name]
            print(
                f"  {name:<12} {info['label']} | "
                f"{model_label} | "
                f"size={info['default_image_size']} | keys={info['key_hint']}"
                + (f" | aliases={', '.join(aliases)}" if aliases else "")
            )
        print()
    print("Recommendation: prefer CORE backends for everyday PPT generation.")


def _backend_arg(value: str) -> str:
    """Resolve CLI names and aliases with the same lookup as IMAGE_BACKEND."""
    canonical = BACKEND_ALIASES.get(value.strip().lower())
    if not canonical:
        raise argparse.ArgumentTypeError(
            f"Unknown backend '{value}'. Run --list-backends for supported names and aliases."
        )
    return canonical


def _aspect_ratio_arg(value: str) -> str:
    """argparse type: any positive W:H, kept as written for the backend to fit."""
    from image_backends.backend_common import parse_aspect_ratio

    try:
        parse_aspect_ratio(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return value


def _positive_int_arg(value: str) -> int:
    """Parse a positive integer for argparse."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Expected a positive integer.") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("Expected a positive integer.")
    return parsed


def _resolve_backend() -> tuple[object, str]:
    """
    Determine which backend to use from explicit configuration.

    Returns:
        A backend module with a generate() function.
    """
    backend_name = os.environ.get("IMAGE_BACKEND", "").strip().lower()
    if backend_name:
        canonical = BACKEND_ALIASES.get(backend_name)
        if not canonical:
            supported = ", ".join(SUPPORTED_BACKENDS)
            print(f"Error: Unknown IMAGE_BACKEND='{backend_name}'. Supported: {supported}")
            sys.exit(1)
        return _load_backend(canonical)

    supported = ", ".join(SUPPORTED_BACKENDS)
    print(
        "Error: No image backend configured for Path A (image_gen.py).\n"
        "\n"
        "If your host (Codex / Antigravity / Claude Code / etc.) has a native image\n"
        "generation tool, do NOT run this script — switch to Path B: invoke the host's\n"
        "image tool directly with the prompts from images/image_prompts.json and save\n"
        "the outputs to images/<filename>. See references/image-generator.md §7 Path B.\n"
        "\n"
        "To use Path A instead, set IMAGE_BACKEND in one of these places:\n"
        f"  1. Current process environment\n"
        f"  2. {ENV_PATH}\n"
        "\n"
        f"Supported backends: {supported}\n"
        "\n"
        "Example:\n"
        "  IMAGE_BACKEND=openai\n"
        "  OPENAI_API_KEY=sk-xxx\n"
    )
    sys.exit(1)


def _project_design_spec_for_manifest(manifest_path: str) -> Path | None:
    """Return a project Design Spec for an images/ manifest, when present."""
    path = Path(manifest_path).resolve()
    if path.parent.name != "images":
        return None
    design_spec = path.parent.parent / "design_spec.md"
    return design_spec if design_spec.is_file() else None


def _confirmed_image_acquisition_path_for_manifest(
    manifest_path: str,
) -> str | None:
    """Return the Design Spec's AI Image Acquisition Path, if present."""
    design_spec = _project_design_spec_for_manifest(manifest_path)
    if design_spec is None:
        return None
    try:
        info = project_information(design_spec.read_text(encoding="utf-8-sig"))
        sources = design_image_sources(info)
        if "ai" not in sources and "unrestricted" not in sources:
            return None
    except (OSError, ValueError):
        return None
    # A token prefix (for example "api / manual") is not explicit consent.
    return info.get("AI Image Acquisition Path") or None


def _guard_confirmed_non_api_path(manifest_path: str) -> None:
    """Allow project Path A only when its Design Spec explicitly permits it."""
    design_spec = _project_design_spec_for_manifest(manifest_path)
    if design_spec is None:
        return
    acquisition_path = _confirmed_image_acquisition_path_for_manifest(manifest_path)
    if acquisition_path not in AI_IMAGE_PATHS:
        shown = acquisition_path or "(missing or disallowed by Image Usage)"
        valid = ", ".join(sorted(AI_IMAGE_PATHS))
        print(
            "Error: project manifest mode requires a valid "
            "AI Image Acquisition Path in design_spec.md §I.\n"
            f"Found: {shown!r}. Valid values: {valid}.\n"
            "Return to Generate Step 4 recovery and record the durable "
            "selection before running Path A."
        )
        sys.exit(1)
    if acquisition_path in {"api", "auto"}:
        return
    if acquisition_path == "host-native":
        print(
            "Error: Design Spec confirms AI Image Acquisition Path as 'host-native'.\n"
            "\n"
            "Do NOT run image_gen.py --manifest for this project. That command is Path A\n"
            "and may use the configured API/proxy backend. Use the host's native image\n"
            "generation tool with prompts from images/image_prompts.json, save outputs to\n"
            "images/<filename>, update each item status to Generated, then run:\n"
            "  python3 scripts/image_gen.py --render-md images/image_prompts.json\n"
        )
    else:
        print(
            "Error: Design Spec confirms AI Image Acquisition Path as 'manual'.\n"
            "\n"
            "Do NOT run image_gen.py --manifest for this project. Render the Markdown\n"
            "sidecar and hand images/image_prompts.md to the user for external generation:\n"
            "  python3 scripts/image_gen.py --render-md images/image_prompts.json\n"
        )
    sys.exit(1)


DEFAULT_MANIFEST_CONCURRENCY = 3
MAX_MANIFEST_RATE_LIMIT_ATTEMPTS = 3

STATUS_PENDING = "Pending"
STATUS_GENERATED = "Generated"
STATUS_FAILED = "Failed"
STATUS_NEEDS_MANUAL = "Needs-Manual"
VALID_STATUSES = {STATUS_PENDING, STATUS_GENERATED, STATUS_FAILED, STATUS_NEEDS_MANUAL}
RETRYABLE_STATUSES = {STATUS_PENDING, STATUS_FAILED}
REQUIRED_ITEM_FIELDS = ("filename", "prompt", "aspect_ratio", "status")
VALID_PAGE_ROLES = {"local", "hero_page", "full_page"}
VALID_TEXT_POLICIES = {"none", "embedded"}
VALID_BACKGROUNDS = {"auto", "opaque", "transparent"}
TRANSPARENT_OUTPUT_EXTENSIONS = {".png", ".webp", ".gif"}
MIN_GIF_FRAMES = 2
MAX_GIF_FRAMES = 16
STRUCTURAL_IMAGE_TYPES = {
    "infographic",
    "flowchart",
    "framework",
    "matrix",
    "cycle",
    "funnel",
    "pyramid",
    "comparison",
    "timeline",
    "map",
    "scene",
}
LEGACY_IMAGE_TYPES = {"background", "hero", "portrait", "typography"}
EARLY_LEGACY_IMAGE_TYPES = {"illustration", "photography"}
SHEET_TYPE_SPELLINGS = {"illustration sheet", "sheet"}
_SLICE_GRID_FORMAT = "ROWSxCOLS (2x3 = 2 rows x 3 columns)"
VALID_IMAGE_TYPES = (
    STRUCTURAL_IMAGE_TYPES
    | LEGACY_IMAGE_TYPES
    | EARLY_LEGACY_IMAGE_TYPES
)


def _reject_image_uri(value: str, field_name: str) -> None:
    """Keep inline images and signed URLs out of local path diagnostics."""
    if re.match(r"\s*(?:data:|[a-z][a-z0-9+.-]*://)", value, re.IGNORECASE):
        raise ValueError(f"{field_name} requires a local file. URLs and data URIs are unsupported.")


def _validate_bare_output_name(
    value: str,
    *,
    field_name: str,
    require_extension: bool = False,
    reject_parent_marker: bool = False,
) -> Path:
    """Require one cross-platform-safe basename, optionally with an extension."""
    _reject_image_uri(value, field_name)
    value_path = Path(value)
    if (
        not value.strip()
        or value in {".", ".."}
        or reject_parent_marker and ".." in value
        or "/" in value
        or "\\" in value
        or ":" in value
        or value_path.is_absolute()
        or value_path.name != value
    ):
        raise ValueError(
            f"{field_name} must be a bare filename without path components, "
            f"got {value!r}"
        )
    if require_extension and not value_path.suffix:
        raise ValueError(f"{field_name} must include an extension, got {value!r}")
    return value_path


def load_manifest(path: str) -> dict:
    """Load and validate an `image_prompts.json` manifest.

    Schema (top level): {"items": [ ... ]}, optionally with
    `deck_rendering`, `color_scheme`, `generated_at`.

    Each item requires: `filename`, `prompt`, `aspect_ratio`, `status`.
    Optional: `image_size`, `model`, `alt_text`, `purpose`, `type`,
    `page_role`, `text_policy`, `background`, `reference_image`,
    `gif_frames`, `gif_frame_ms`, `slice_grid`, `slice_names`, `last_error`.
    """
    from image_backends.backend_common import normalize_image_size, parse_aspect_ratio

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON in {path}: {exc.msg} "
            f"(line {exc.lineno}, col {exc.colno})"
        ) from exc

    if not isinstance(data, dict):
        raise ValueError(
            f"{path}: top level must be a JSON object, "
            f"got {type(data).__name__}"
        )

    for field in ("project", "generated_at", "deck_rendering"):
        if field not in data:
            continue
        if not isinstance(data[field], str) or not data[field].strip():
            raise ValueError(
                f"{path}: field '{field}' must be a non-empty string when present"
            )
    if "deck_style_anchor" in data:
        legacy_anchor = data["deck_style_anchor"]
        if not (
            isinstance(legacy_anchor, str)
            and legacy_anchor.strip()
            or isinstance(legacy_anchor, dict)
            and legacy_anchor
        ):
            raise ValueError(
                f"{path}: legacy field 'deck_style_anchor' must be a "
                "non-empty string or object when present"
            )

    if "color_scheme" in data:
        color_scheme = data["color_scheme"]
        if not isinstance(color_scheme, dict) or not color_scheme:
            raise ValueError(
                f"{path}: field 'color_scheme' must be a non-empty object when present"
            )
        for key, value in color_scheme.items():
            if (
                not isinstance(key, str)
                or not key.strip()
                or not isinstance(value, str)
                or not value.strip()
            ):
                raise ValueError(
                    f"{path}: color_scheme keys and values must be non-empty strings"
                )

    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError(f"{path}: 'items' must be a non-empty array")

    claimed_outputs: dict[str, str] = {}
    seen_stems: set[str] = set()
    missing_page_role = 0
    missing_text_policy = 0
    for i, item in enumerate(items):
        prefix = f"{path}: items[{i}]"
        if not isinstance(item, dict):
            raise ValueError(f"{prefix} must be an object")
        for field in REQUIRED_ITEM_FIELDS:
            if field not in item:
                hint = f'. Start new items with "status": "{STATUS_PENDING}".' if field == "status" else ""
                raise ValueError(f"{prefix} missing required field '{field}'{hint}")
            if not isinstance(item[field], str) or not item[field].strip():
                raise ValueError(
                    f"{prefix} field '{field}' must be a non-empty string"
                )
        if item["status"] not in VALID_STATUSES:
            raise ValueError(
                f"{prefix} status '{item['status']}' is invalid. "
                f"Valid: {sorted(VALID_STATUSES)}"
            )
        try:
            parse_aspect_ratio(item["aspect_ratio"])
        except ValueError as exc:
            raise ValueError(f"{prefix} {exc}") from exc
        if "image_size" in item:
            image_size = item["image_size"]
            if not isinstance(image_size, str) or not image_size.strip():
                raise ValueError(
                    f"{prefix} field 'image_size' must be a non-empty string"
                )
            normalized_size = normalize_image_size(image_size)
            if normalized_size not in ALL_IMAGE_SIZES:
                raise ValueError(
                    f"{prefix} image_size '{image_size}' is invalid. "
                    f"Valid: {ALL_IMAGE_SIZES}"
                )

        page_role = item.get("page_role")
        if page_role is None:
            missing_page_role += 1
        elif not isinstance(page_role, str) or page_role not in VALID_PAGE_ROLES:
            raise ValueError(
                f"{prefix} page_role '{page_role}' is invalid. "
                f"Valid: {sorted(VALID_PAGE_ROLES)}"
            )

        text_policy = item.get("text_policy")
        if text_policy is None:
            missing_text_policy += 1
        elif (
            not isinstance(text_policy, str)
            or text_policy not in VALID_TEXT_POLICIES
        ):
            raise ValueError(
                f"{prefix} text_policy '{text_policy}' is invalid. "
                f"Valid: {sorted(VALID_TEXT_POLICIES)}"
            )

        image_type = item.get("type")
        if isinstance(image_type, str) and image_type.strip().lower() in SHEET_TYPE_SPELLINGS:
            # The resource-row column reads "Illustration Sheet"; the manifest
            # item omits type. Accept the row spelling as that omission.
            item.pop("type")
            image_type = None
        if image_type is not None:
            normalized_type = (
                image_type.strip().lower()
                if isinstance(image_type, str)
                else ""
            )
            if normalized_type not in VALID_IMAGE_TYPES:
                raise ValueError(
                    f"{prefix} type '{image_type}' is invalid. "
                    f"Valid current/legacy values: {sorted(VALID_IMAGE_TYPES)}"
                )

        for field in ("model", "alt_text", "purpose"):
            if field in item and (
                not isinstance(item[field], str) or not item[field].strip()
            ):
                raise ValueError(
                    f"{prefix} field '{field}' must be a non-empty string when present"
                )
        if "last_error" in item and not isinstance(item["last_error"], str):
            raise ValueError(f"{prefix} field 'last_error' must be a string")

        normalized_background: str | None = None
        if "background" in item:
            background = item["background"]
            if not isinstance(background, str) or not background.strip():
                raise ValueError(
                    f"{prefix} field 'background' must be a non-empty string when present"
                )
            normalized_background = background.strip().lower()
            if normalized_background not in VALID_BACKGROUNDS:
                raise ValueError(
                    f"{prefix} background '{background}' is invalid. "
                    f"Valid: {sorted(VALID_BACKGROUNDS)}"
                )

        has_gif_frames = "gif_frames" in item
        if "gif_frame_ms" in item:
            if not has_gif_frames:
                raise ValueError(
                    f"{prefix} field 'gif_frame_ms' requires 'gif_frames'"
                )
            gif_frame_ms = item["gif_frame_ms"]
            if type(gif_frame_ms) is not int or gif_frame_ms <= 0:
                raise ValueError(
                    f"{prefix} field 'gif_frame_ms' must be a positive integer"
                )
        if has_gif_frames:
            gif_frames = item["gif_frames"]
            if type(gif_frames) is not int or not (
                MIN_GIF_FRAMES <= gif_frames <= MAX_GIF_FRAMES
            ):
                raise ValueError(
                    f"{prefix} field 'gif_frames' must be an integer from "
                    f"{MIN_GIF_FRAMES} to {MAX_GIF_FRAMES}"
                )

        reference_image: str | None = None
        if "reference_image" in item:
            ref_val = item["reference_image"]
            if not isinstance(ref_val, str) or not ref_val.strip():
                raise ValueError(
                    f"{prefix} field 'reference_image' must be a non-empty string when present"
                )
            _validate_bare_output_name(
                ref_val,
                field_name=f"{prefix} field 'reference_image'",
                require_extension=True,
                reject_parent_marker=True,
            )
            reference_image = ref_val

        has_slice_grid = "slice_grid" in item
        has_slice_names = "slice_names" in item
        slice_outputs: list[str] = []
        if has_slice_grid != has_slice_names:
            raise ValueError(
                f"{prefix} fields 'slice_grid' and 'slice_names' must appear together"
            )
        if has_gif_frames and has_slice_grid:
            raise ValueError(
                f"{prefix} cannot combine 'gif_frames' with 'slice_grid'/'slice_names'"
            )
        if has_slice_grid:
            slice_grid = item["slice_grid"]
            grid_match = (
                re.fullmatch(r"([1-9]\d*)\s*[xX×]\s*([1-9]\d*)", slice_grid.strip())
                if isinstance(slice_grid, str)
                else None
            )
            if grid_match is None:
                raise ValueError(
                    f"{prefix} field 'slice_grid' must use positive {_SLICE_GRID_FORMAT}"
                )
            slice_names = item["slice_names"]
            if not isinstance(slice_names, str) or not slice_names.strip():
                raise ValueError(
                    f"{prefix} field 'slice_names' must be a non-empty string"
                )
            names = [name.strip() for name in slice_names.split(",")]
            if any(not name for name in names):
                raise ValueError(
                    f"{prefix} field 'slice_names' contains an empty name"
                )
            rows, cols = map(int, grid_match.groups())
            if len(names) != rows * cols:
                raise ValueError(
                    f"{prefix} field 'slice_names' has {len(names)} names but "
                    f"slice_grid {rows}x{cols} requires {rows * cols} ({rows} rows x {cols} columns)"
                )
            normalized_outputs: set[str] = set()
            for name in names:
                name_path = _validate_bare_output_name(
                    name,
                    field_name=f"{prefix} slice output name",
                    reject_parent_marker=True,
                )
                if name_path.suffix and name_path.suffix.lower() != ".png":
                    raise ValueError(
                        f"{prefix} slice output name {name!r} must omit its "
                        "extension or use .png"
                    )
                output_name = (
                    name if name_path.suffix else f"{name}.png"
                ).casefold()
                if output_name in normalized_outputs:
                    raise ValueError(
                        f"{prefix} field 'slice_names' repeats output "
                        f"{output_name!r}"
                    )
                normalized_outputs.add(output_name)
                slice_outputs.append(output_name)

        fname = item["filename"]
        filename_path = _validate_bare_output_name(
            fname,
            field_name=f"{prefix} field 'filename'",
            require_extension=True,
        )
        suffix_lower = filename_path.suffix.lower()
        if (
            normalized_background == "transparent"
            and suffix_lower not in TRANSPARENT_OUTPUT_EXTENSIONS
        ):
            raise ValueError(
                f"{prefix} background='transparent' requires a .png, .webp, "
                f"or .gif filename, got {fname!r}"
            )
        if has_gif_frames and suffix_lower != ".gif":
            raise ValueError(
                f"{prefix} field 'gif_frames' requires a .gif filename, got {fname!r}"
            )
        if reference_image is not None and reference_image.casefold() == fname.casefold():
            raise ValueError(
                f"{prefix} field 'reference_image' cannot reference its own filename {fname!r}"
            )
        normalized_filename = fname.casefold()
        if normalized_filename in claimed_outputs:
            raise ValueError(
                f"{prefix} output filename {fname!r} conflicts with "
                f"{claimed_outputs[normalized_filename]} (case-insensitive)"
            )
        claimed_outputs[normalized_filename] = f"manifest output {fname!r}"

        stem = filename_path.stem.casefold()
        if stem in seen_stems:
            raise ValueError(
                f"{prefix} duplicate filename stem '{filename_path.stem}' "
                "would reuse backend output"
            )
        seen_stems.add(stem)

        for output_name in slice_outputs:
            if output_name in claimed_outputs:
                raise ValueError(
                    f"{prefix} slice output {output_name!r} conflicts with "
                    f"{claimed_outputs[output_name]} (case-insensitive)"
                )
            claimed_outputs[output_name] = (
                f"slice output {output_name!r} from items[{i}]"
            )

    producer_by_name = {
        item["filename"].casefold(): i for i, item in enumerate(items)
    }
    visit_state: dict[int, int] = {}
    for i in range(len(items)):
        if visit_state.get(i, 0) != 0:
            continue
        trail: list[int] = []
        node: int | None = i
        while node is not None:
            state = visit_state.get(node, 0)
            if state == 2:
                break
            if state == 1:
                cycle_start = trail.index(node)
                cycle_names = " -> ".join(
                    items[idx]["filename"] for idx in trail[cycle_start:] + [node]
                )
                raise ValueError(
                    f"{path}: cyclic reference_image dependency: {cycle_names}"
                )
            visit_state[node] = 1
            trail.append(node)
            ref = items[node].get("reference_image")
            node = producer_by_name.get(ref.casefold()) if ref else None
        for idx in trail:
            visit_state[idx] = 2

    legacy_parts = []
    if missing_page_role:
        legacy_parts.append(
            f"{missing_page_role} item(s) missing page_role (resolved as local)"
        )
    if missing_text_policy:
        legacy_parts.append(
            f"{missing_text_policy} item(s) missing text_policy (resolved as none)"
        )
    if legacy_parts:
        print(
            f"Warning: {path}: legacy manifest compatibility: "
            + "; ".join(legacy_parts),
            file=sys.stderr,
        )

    return data


def save_manifest(path: str, data: dict) -> None:
    """Atomically write manifest back to disk (tmp file + rename)."""
    target = Path(path)
    try:
        mode = stat.S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, tmp_path = tempfile.mkstemp(
        prefix=target.stem + ".",
        suffix=".tmp",
        dir=str(target.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        # mkstemp creates 0600; keep the manifest's own permissions.
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, target)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _materialize_manifest_image(saved_path: str, target_path: Path) -> str:
    """Validate backend output and place it at the manifest's exact target path."""
    from image_backends.backend_common import (
        save_image_bytes,
        validate_image_file,
    )

    source_path = Path(saved_path)
    validate_image_file(str(source_path))

    if source_path.resolve() != target_path.resolve():
        try:
            image_bytes = source_path.read_bytes()
        except OSError as exc:
            raise RuntimeError(
                f"Could not read image output {source_path}: {exc}"
            ) from exc
        save_image_bytes(image_bytes, str(target_path))

    validate_image_file(str(target_path))
    return str(target_path)


def _completion_note(saved_path: str, aspect_ratio: str) -> str:
    """Name the delivered pixels so a backend's nearest-size fallback stays attributable."""
    try:
        from PIL import Image
        with Image.open(saved_path) as image:
            width, height = image.size
            n_frames = getattr(image, "n_frames", 1) if getattr(image, "is_animated", False) else 1
    except (ImportError, OSError):
        return ""
    if n_frames > 1:
        return f"  {width}x{height} ({n_frames} frames, requested {aspect_ratio})"
    return f"  {width}x{height} (requested {aspect_ratio})"


def _record_generated_provenance(
    output_path: object,
    *,
    backend_name: str,
    model: str | None = None,
    aspect_ratio: str | None = None,
    background: str | None = None,
    reference_image: str | None = None,
) -> None:
    """Record a project-local AI image in ``images/image_sources.json``."""
    if not isinstance(output_path, (str, os.PathLike)):
        return
    from svg_quality.image_references import record_project_image_sources

    resolved = Path(output_path)
    if not resolved.is_file():
        return
    clean_backend = (backend_name or "ai").strip() or "ai"
    entry: dict[str, object] = {
        "filename": resolved.name,
        "provider": f"ai:{clean_backend}",
        "generated_by": "image_gen.py",
        "backend": clean_backend,
        "attribution_required": False,
    }
    if model:
        entry["model"] = str(model)
    if aspect_ratio:
        entry["aspect_ratio"] = str(aspect_ratio)
    if background:
        entry["background"] = str(background)
    if reference_image:
        entry["reference_image"] = Path(str(reference_image)).name
    record_project_image_sources(resolved.parent, [entry])


def _run_manifest(manifest: dict, manifest_path: str, backend_module, *,
                  initial_concurrency: int,
                  image_size: str,
                  output_dir: str,
                  model: str | None,
                  backend_name: str | None = None) -> tuple[int, int, int]:
    """Run Pending/Failed items through the backend with adaptive concurrency.

    Strategy:
      - Verify every `Generated` item's target before treating it as done;
        missing or unreadable output returns to `Failed` for this run.
      - Start at `initial_concurrency` workers per batch.
      - On any rate-limit error in a batch, halve concurrency (min 1) and
        requeue the rate-limited items within a fixed attempt budget.
      - A rate limit at concurrency 1 or after the budget is exhausted is
        recorded as `status: Failed` + `last_error`; the current run then stops
        without switching providers.
      - Per-item failures are recorded as `status: Failed` + `last_error`
        and not retried within this run. `Failed` remains retryable and
        non-terminal; the Step 5 gate must resolve it by rerunning this
        manifest or marking the item `Needs-Manual`.
      - Global auth or billing errors stop new batches; untouched rows remain
        retryable. Permanent model or request errors fail only their own row.
      - Status is written back to the manifest file after each completion;
        a Ctrl-C in the middle still preserves done items.
      - `Needs-Manual` items are skipped (user processes them externally).

    Returns (ok_count, failed_count, skipped_count).
    """
    manifest_output_dir = Path(manifest_path).resolve().parent
    if Path(output_dir).resolve() != manifest_output_dir:
        raise ValueError(
            "Manifest outputs must stay beside image_prompts.json: "
            f"expected {manifest_output_dir}, got {Path(output_dir).resolve()}"
        )
    output_dir = str(manifest_output_dir)

    from image_backends.backend_common import (
        MAX_RETRY_WAIT,
        defer_rate_limits,
        is_global_permanent_error,
        is_permanent_error,
        is_rate_limit_error,
        retry_after_seconds,
        safe_print,
        validate_image_file,
        validate_reference_image,
    )

    items = manifest["items"]
    repaired_generated = False
    for item in items:
        if item["status"] != STATUS_GENERATED:
            continue
        target_path = Path(output_dir) / item["filename"]
        try:
            validate_image_file(str(target_path))
        except RuntimeError as exc:
            item["status"] = STATUS_FAILED
            item["last_error"] = (
                f"Generated file validation failed: {exc}"
            )[:500]
            repaired_generated = True
            print(
                f"  [RETRY] {item['filename']} was marked Generated but its "
                f"target is invalid: {exc}"
            )
    if repaired_generated:
        save_manifest(manifest_path, manifest)

    pending_idx = [
        i for i, it in enumerate(items) if it["status"] in RETRYABLE_STATUSES
    ]
    total = len(pending_idx)
    skipped = len(items) - total

    if total == 0:
        print(
            f"[Manifest] Nothing to do — all {len(items)} items already in "
            "a terminal state (Generated / Needs-Manual)."
        )
        return 0, 0, skipped

    print(
        f"\n[Manifest] {total} item(s) to generate, "
        f"{skipped} already done. concurrency={initial_concurrency}\n"
    )

    queue: list[int] = list(pending_idx)
    producer_by_name = {
        it["filename"].casefold(): i for i, it in enumerate(items)
    }
    ok_count = 0
    fail_count = 0
    current = max(1, initial_concurrency)
    state_lock = threading.Lock()
    rate_limit_attempts: dict[int, int] = {}
    stopped_for_global_error = False
    stopped_for_rate_limit = False

    def _one(idx: int):
        item = items[idx]
        try:
            gen_kwargs: dict[str, object] = {
                "prompt": item["prompt"],
                "aspect_ratio": item["aspect_ratio"],
                "image_size": item.get("image_size", image_size),
                "output_dir": output_dir,
                "filename": item["filename"],  # the backend writes this exact extension
                "model": item.get("model", model),
            }
            if "background" in item:
                if not getattr(backend_module, "SUPPORTS_BACKGROUND", False):
                    raise ValueError(
                        "backend does not support per-item 'background' "
                        f"({item['background']!r}). Use a backend that does "
                        "(currently: gemini, openai)."
                    )
                gen_kwargs["background"] = item["background"].strip().lower()
            if "reference_image" in item:
                if not getattr(backend_module, "SUPPORTS_REFERENCE_IMAGE", False):
                    raise ValueError(
                        "backend does not support 'reference_image' edits. "
                        "Use gemini, openai, or qwen with an editing model."
                    )
                ref_name = item["reference_image"]
                dep = producer_by_name.get(ref_name.casefold())
                if dep is not None:
                    ref_name = items[dep]["filename"]
                ref_path = Path(output_dir) / ref_name
                if not ref_path.is_file():
                    raise ValueError(
                        f"reference_image file not found: {ref_path}"
                    )
                validate_reference_image(str(ref_path))
                gen_kwargs["reference_image"] = str(ref_path)
            if "gif_frames" in item:
                if not getattr(backend_module, "SUPPORTS_GIF", False):
                    raise ValueError(
                        "backend does not support GIF output ('gif_frames'). "
                        "Use --backend openai (gpt-image-2.6-*)."
                    )
                gen_kwargs["gif_frames"] = item["gif_frames"]
                if "gif_frame_ms" in item:
                    gen_kwargs["gif_frame_ms"] = item["gif_frame_ms"]
            saved_path = backend_module.generate(**gen_kwargs)
            saved_path = _materialize_manifest_image(
                saved_path,
                Path(output_dir) / item["filename"],
            )
        except Exception as exc:  # noqa: BLE001 — backend raises arbitrary types
            return idx, None, exc
        # Persist success in the worker: an interrupt in the main thread still
        # waits for in-flight requests, and their paid results must not be lost.
        effective_backend = (
            backend_name
            or getattr(backend_module, "BACKEND_NAME", None)
            or getattr(backend_module, "__name__", "").rsplit(".", 1)[-1]
            or "ai"
        )
        with state_lock:
            item["status"] = STATUS_GENERATED
            item.pop("last_error", None)
            save_manifest(manifest_path, manifest)
            _record_generated_provenance(
                Path(saved_path),
                backend_name=str(effective_backend),
                model=item.get("model", model),
                aspect_ratio=item.get("aspect_ratio"),
                background=item.get("background"),
                reference_image=item.get("reference_image"),
            )
        return idx, saved_path, None

    defer_rate_limits(True)
    try:
        while queue:
            # Cascade-fail items whose same-manifest reference_image producer is
            # no longer queued and cannot supply the source file.
            cascaded = True
            saved_cascade = False
            while cascaded and queue:
                cascaded = False
                queued_set = set(queue)
                next_queue: list[int] = []
                for idx in queue:
                    item = items[idx]
                    ref = item.get("reference_image")
                    dep = producer_by_name.get(ref.casefold()) if ref else None
                    if dep is not None and dep not in queued_set:
                        dep_status = items[dep]["status"]
                        ref_path = Path(output_dir) / items[dep]["filename"]
                        if dep_status == STATUS_FAILED:
                            item["status"] = STATUS_FAILED
                            item["last_error"] = (
                                f"Reference image '{ref}' unavailable "
                                "(source item failed)"
                            )[:500]
                            fail_count += 1
                            cascaded = True
                            saved_cascade = True
                            print(
                                f"  [FAIL] {item['filename']}: {item['last_error']}"
                            )
                            continue
                        if dep_status == STATUS_NEEDS_MANUAL and not ref_path.is_file():
                            item["status"] = STATUS_FAILED
                            item["last_error"] = (
                                f"Reference image '{ref}' not found on disk "
                                "(source item is Needs-Manual)"
                            )[:500]
                            fail_count += 1
                            cascaded = True
                            saved_cascade = True
                            print(
                                f"  [FAIL] {item['filename']}: {item['last_error']}"
                            )
                            continue
                    next_queue.append(idx)
                queue = next_queue
            if saved_cascade:
                save_manifest(manifest_path, manifest)
            if not queue:
                break

            queued_set = set(queue)
            ready: list[int] = []
            waiting: list[int] = []
            for idx in queue:
                ref = items[idx].get("reference_image")
                dep = producer_by_name.get(ref.casefold()) if ref else None
                if dep is not None and dep in queued_set:
                    waiting.append(idx)
                else:
                    ready.append(idx)
            if not ready:
                break

            batch_size = min(current, len(ready))
            batch_idx = ready[:batch_size]
            queue = ready[batch_size:] + waiting

            print(
                f"--- Batch of {batch_size} (concurrency={current}, "
                f"remaining_after={len(queue)}) ---"
            )

            rate_limited = False
            server_wait = 0
            with concurrent.futures.ThreadPoolExecutor(max_workers=batch_size) as ex:
                futures = [ex.submit(_one, i) for i in batch_idx]
                for fut in concurrent.futures.as_completed(futures):
                    idx, saved_path, exc = fut.result()
                    item = items[idx]
                    with state_lock:
                        if exc is None:
                            ok_count += 1
                            note = _completion_note(saved_path, item["aspect_ratio"])
                            print(f"  [OK]   {item['filename']}{note}")
                        elif isinstance(exc, ValueError) or is_permanent_error(exc):
                            global_error = is_global_permanent_error(exc)
                            item["status"] = STATUS_FAILED
                            error_scope = "Global" if global_error else "Permanent"
                            repair_target = (
                                "backend access" if global_error else "model or request"
                            )
                            item["last_error"] = (
                                f"{error_scope} backend error: {exc}"
                            )[:500]
                            fail_count += 1
                            if global_error:
                                stopped_for_global_error = True
                            safe_print(
                                f"  [FAIL] {item['filename']}: {exc} "
                                f"(status=Failed; repair {repair_target} before retry)"
                            )
                        elif is_rate_limit_error(exc):
                            rate_limited = True
                            server_wait = max(server_wait, retry_after_seconds(exc) or 0)
                            attempts = rate_limit_attempts.get(idx, 0) + 1
                            rate_limit_attempts[idx] = attempts
                            if (
                                current == 1
                                or attempts >= MAX_MANIFEST_RATE_LIMIT_ATTEMPTS
                            ):
                                boundary = (
                                    "serial concurrency reached"
                                    if current == 1
                                    else "rate-limit attempt budget exhausted"
                                )
                                item["status"] = STATUS_FAILED
                                item["last_error"] = (
                                    f"Rate limit persisted ({boundary}; "
                                    f"attempt {attempts}): {exc}"
                                )[:500]
                                fail_count += 1
                                stopped_for_rate_limit = True
                                safe_print(
                                    f"  [FAIL] {item['filename']}: {exc} "
                                    f"({boundary}; status=Failed)"
                                )
                            else:
                                queue.append(idx)
                                print(
                                    f"  [RATE] {item['filename']} — requeued "
                                    f"(attempt {attempts}/"
                                    f"{MAX_MANIFEST_RATE_LIMIT_ATTEMPTS})"
                                )
                        else:
                            item["status"] = STATUS_FAILED
                            item["last_error"] = str(exc)[:500]
                            fail_count += 1
                            safe_print(
                                f"  [FAIL] {item['filename']}: {exc} "
                                "(status=Failed; retry or mark Needs-Manual before Executor)"
                            )
                        save_manifest(manifest_path, manifest)

            if stopped_for_global_error:
                print(
                    "\n  Backend authentication or billing requires repair. "
                    "Stopping new batches; untouched items remain retryable.\n"
                )
                break
            if rate_limited and server_wait > MAX_RETRY_WAIT:
                stopped_for_rate_limit = True
                print(
                    f"\n  Provider asked to wait {server_wait}s (over {MAX_RETRY_WAIT}s). "
                    "Stopping now; rerun the manifest later, unfinished items remain retryable.\n"
                )
                break
            if stopped_for_rate_limit:
                print(
                    "\n  Persistent rate limit reached the run boundary. "
                    "Stopping without switching providers; untouched items remain retryable.\n"
                )
                break
            if rate_limited and current > 1 and queue:
                new_current = max(1, current // 2)
                # Wait at least as long as the provider asked (Retry-After), never under 10s.
                pause = max(10, server_wait)
                print(
                    f"\n  ⚠ Rate-limit hit — concurrency {current} → {new_current}, "
                    f"pausing {pause}s before next batch\n"
                )
                current = new_current
                time.sleep(pause)
            elif queue:
                time.sleep(2)
    finally:
        defer_rate_limits(False)

    stopped_early = stopped_for_global_error or stopped_for_rate_limit
    run_state = "Stopped" if stopped_early else "Done"
    remaining_note = ""
    if stopped_early:
        remaining = sum(
            1 for item in items if item["status"] in RETRYABLE_STATUSES
        )
        remaining_note = f"; {remaining} item(s) remain retryable"
    print(
        f"\n[Manifest] {run_state}: {ok_count} ok / {fail_count} failed "
        f"({skipped} pre-skipped{remaining_note}). "
        f"Manifest written to {manifest_path}"
    )
    if fail_count:
        print(
            "[Manifest] Failed is retryable and non-terminal. "
            "Repair permanent backend errors before rerunning; retry transient "
            "failures or follow the owning manual recovery before entering "
            "Executor."
        )
    return ok_count, fail_count, skipped


def _resolve_concurrency(cli_value: int | None) -> int:
    """CLI value wins over IMAGE_CONCURRENCY env; default 3."""
    if cli_value is not None:
        return max(1, cli_value)
    env_val = os.environ.get("IMAGE_CONCURRENCY", "").strip()
    if env_val.isdigit():
        return max(1, int(env_val))
    return DEFAULT_MANIFEST_CONCURRENCY


def render_manifest_md(manifest: dict) -> str:
    """Render a manifest into the paste-ready Markdown view.

    The output is a read-only snapshot of the JSON manifest, intended as a
    fallback so a user can copy `Prompt` blocks into ChatGPT / Midjourney
    when `--manifest` cannot run (no key, no backend, network down).
    """
    lines: list[str] = []
    lines.append("# Image Generation Prompts")
    lines.append("")
    lines.append("> Auto-generated from `image_prompts.json` by `image_gen.py --render-md`.")
    lines.append("> Do not hand-edit — re-run the command to refresh.")
    lines.append("")

    project = manifest.get("project")
    generated_at = manifest.get("generated_at")
    color_scheme = manifest.get("color_scheme") or {}
    deck_rendering = manifest.get("deck_rendering")
    if not deck_rendering:
        legacy_anchor = manifest.get("deck_style_anchor")
        if isinstance(legacy_anchor, dict):
            deck_rendering = (
                legacy_anchor.get("visual_style")
                or json.dumps(legacy_anchor, ensure_ascii=False, sort_keys=True)
            )
        else:
            deck_rendering = legacy_anchor

    if project:
        lines.append(f"> Project: {project}")
    if generated_at:
        lines.append(f"> Generated: {generated_at}")
    if color_scheme:
        cs = " | ".join(
            f"{k.capitalize()} {v}" for k, v in color_scheme.items()
        )
        lines.append(f"> Color scheme: {cs}")
    if deck_rendering:
        lines.append(f"> Deck Rendering: {deck_rendering}")
    lines.append("")
    lines.append("---")
    lines.append("")

    for i, item in enumerate(manifest["items"], start=1):
        lines.append(f"### Image {i}: {item['filename']}")
        lines.append("")
        lines.append("| Attribute | Value |")
        lines.append("|---|---|")
        for label, key in (
            ("Purpose", "purpose"),
            ("Type", "type"),
            ("Page role", "page_role"),
            ("Text policy", "text_policy"),
            ("Aspect ratio", "aspect_ratio"),
            ("Image size", "image_size"),
            ("Model", "model"),
            ("Background", "background"),
            ("Reference image", "reference_image"),
            ("GIF frames", "gif_frames"),
            ("GIF frame ms", "gif_frame_ms"),
            ("Slice grid (ROWSxCOLS)", "slice_grid"),
            ("Slice names", "slice_names"),
            ("Status", "status"),
        ):
            value = item.get(key)
            if not value and key == "page_role":
                value = "local (legacy default)"
            elif not value and key == "text_policy":
                value = "none (legacy default)"
            if value is not None and value != "":
                lines.append(f"| {label} | {value} |")
        if item.get("last_error"):
            lines.append(f"| Last error | {item['last_error']} |")
        lines.append("")
        lines.append("**Prompt**:")
        lines.append("")
        lines.append(item["prompt"])
        lines.append("")
        if item.get("alt_text"):
            lines.append("**Alt Text**:")
            lines.append(f"> {item['alt_text']}")
            lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_manifest_md_to_file(manifest_path: str, manifest: dict | None = None) -> str:
    """Render the manifest's Markdown sidecar next to the JSON file.

    Returns the written path. If `manifest` is omitted, it is loaded from
    `manifest_path` first.
    """
    if manifest is None:
        manifest = load_manifest(manifest_path)
    md_path = str(Path(manifest_path).with_suffix(".md"))
    Path(md_path).write_text(render_manifest_md(manifest), encoding="utf-8")
    return md_path


def main() -> None:
    """Run the CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Generate images using AI image model providers."
    )
    parser.add_argument(
        "prompt", nargs="?", default=None,
        help=(
            "The text prompt for image generation. With --reference-image, "
            "this is the edit instruction (required in that mode)."
        )
    )
    parser.add_argument(
        "--aspect_ratio", "--aspect-ratio", default=None, type=_aspect_ratio_arg,
        help=(
            "Requested aspect ratio, any positive W:H (e.g. 16:9, 4:1, 1.85:1). "
            "Each backend outputs the nearest size its model allows. Default: 1:1."
        )
    )
    parser.add_argument(
        "--image_size", "--image-size", default=None,
        help=(
            f"Image size. Choices: {ALL_IMAGE_SIZES}. Default depends on the "
            "backend and is shown by --list-backends. (case-insensitive)"
        ),
    )
    parser.add_argument(
        "--output", "-o", default=None,
        help="Output directory. Default: current directory."
    )
    parser.add_argument(
        "--filename", "-f", default=None,
        help="Output filename (without extension). Overrides auto-naming."
    )
    parser.add_argument(
        "--model", "-m", default=None,
        help="Model name. Default depends on backend."
    )
    parser.add_argument(
        "--backend", "-b", default=None, type=_backend_arg,
        help="Override IMAGE_BACKEND by name or alias (case-insensitive, see --list-backends)."
    )
    parser.add_argument(
        "--list-backends", action="store_true",
        help="List available backends grouped by support tier and exit."
    )
    parser.add_argument(
        "--manifest", default=None, metavar="IMAGE_PROMPTS_JSON",
        help=(
            f"Path to image_prompts.json. Each item needs {', '.join(REQUIRED_ITEM_FIELDS)}. "
            f'Start new items with "status": "{STATUS_PENDING}". Include page_role and text_policy. '
            f"For sheets, pair slice_grid in {_SLICE_GRID_FORMAT} with row-major slice_names. "
            "Runs Pending/Failed items in parallel and records each result."
        ),
    )
    parser.add_argument(
        "--concurrency", type=int, default=None,
        help=(
            "Max concurrent requests in --manifest mode. Defaults to "
            f"IMAGE_CONCURRENCY env or {DEFAULT_MANIFEST_CONCURRENCY}. "
            "Auto-halves on rate-limit; 1 is the serial fallback."
        ),
    )
    parser.add_argument(
        "--render-md", dest="render_md", default=None, metavar="IMAGE_PROMPTS_JSON",
        help=(
            "Render <json>'s read-only Markdown sidecar (image_prompts.md) "
            "next to the manifest, then exit. No backend / network needed."
        ),
    )
    parser.add_argument(
        "--reference-image", "--ref", dest="reference_image", default=None, metavar="PATH",
        help=(
            "Source image for image-to-image editing (single-image mode only). "
            "When set, the prompt is used as the edit instruction. Requires an "
            "editing model on gemini, openai, or qwen. Not "
            "valid with --manifest / --render-md / --list-backends."
        ),
    )
    parser.add_argument(
        "--gif-frames", type=int, choices=range(2, 17), default=None, metavar="N",
        help=(
            "Generate an animated GIF with 2-16 frames (OpenAI GPT Image 2.6+ only). "
            "Single-image mode, including --reference-image edits."
        ),
    )
    parser.add_argument(
        "--gif-frame-ms", type=_positive_int_arg, default=None, metavar="MS",
        help="GIF frame duration in milliseconds (positive integer; requires --gif-frames; default: 200).",
    )
    parser.add_argument(
        "--background", choices=("auto", "opaque", "transparent"), default=None,
        help=(
            "Per-request background setting in single-image mode (supported backends: "
            "gemini, openai; overrides GEMINI_BACKGROUND / OPENAI_BACKGROUND). "
            "For --manifest, set 'background' per item in JSON."
        ),
    )

    args = parser.parse_args()

    if args.manifest:
        for option, value, field in (
            ("positional prompt", args.prompt, "prompt"),
            ("--filename", args.filename, "filename"),
            ("--aspect_ratio / --aspect-ratio", args.aspect_ratio, "aspect_ratio"),
        ):
            if value is not None:
                parser.error(
                    f"{option} is single-image mode only and cannot be combined with --manifest. "
                    f"Set '{field}' per item in image_prompts.json."
                )

    if args.filename is not None:
        try:
            _validate_bare_output_name(
                args.filename,
                field_name="--filename",
            )
        except ValueError as exc:
            parser.error(str(exc))

    if args.background is not None:
        conflicting = [
            name for name, val in (
                ("--manifest", args.manifest),
                ("--render-md", args.render_md),
                ("--list-backends", args.list_backends),
            ) if val
        ]
        if conflicting:
            parser.error(
                "--background is single-image mode only and cannot be "
                f"combined with {', '.join(conflicting)}. Set 'background' per item in image_prompts.json."
            )

    if args.gif_frames is not None or args.gif_frame_ms is not None:
        conflicting = [
            name for name, val in (
                ("--manifest", args.manifest),
                ("--render-md", args.render_md),
                ("--list-backends", args.list_backends),
            ) if val
        ]
        if conflicting:
            parser.error(
                "--gif-frames / --gif-frame-ms are single-image mode only and cannot be "
                f"combined with {', '.join(conflicting)}."
            )
        if args.gif_frames is None:
            parser.error("--gif-frame-ms requires --gif-frames.")

    if args.reference_image is not None:
        # Reference editing is a single-image-only enhancement; keep it out of
        # the manifest / sidecar / list surfaces entirely.
        conflicting = [
            name for name, val in (
                ("--manifest", args.manifest),
                ("--render-md", args.render_md),
                ("--list-backends", args.list_backends),
            ) if val
        ]
        if conflicting:
            parser.error(
                "--reference-image is single-image mode only and cannot be "
                f"combined with {', '.join(conflicting)}."
            )
        if not args.prompt or not args.prompt.strip():
            parser.error(
                "--reference-image requires a prompt to use as the edit instruction."
            )
        from image_backends.backend_common import validate_reference_image

        try:
            _reject_image_uri(args.reference_image, "--reference-image")
            validate_reference_image(
                args.reference_image,
                field_name="--reference-image",
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.list_backends:
        _print_backend_list(args.backend)
        return

    if args.render_md:
        if not os.path.isfile(args.render_md):
            print(f"Error: manifest file not found: {args.render_md}")
            sys.exit(1)
        try:
            manifest = load_manifest(args.render_md)
        except ValueError as e:
            print(f"Error: {e}")
            sys.exit(1)
        md_path = render_manifest_md_to_file(args.render_md, manifest)
        print(f"Rendered Markdown sidecar: {md_path}")
        return

    manifest = None
    manifest_output_dir = None
    if args.manifest:
        if not os.path.isfile(args.manifest):
            print(f"Error: manifest file not found: {args.manifest}")
            sys.exit(1)
        _guard_confirmed_non_api_path(args.manifest)
        try:
            manifest = load_manifest(args.manifest)
        except ValueError as e:
            print(f"Error: {e}")
            sys.exit(1)
        manifest_output_dir = Path(args.manifest).resolve().parent
        if args.output and Path(args.output).resolve() != manifest_output_dir:
            print(
                "Error: --output cannot redirect manifest items outside the "
                f"manifest directory ({manifest_output_dir})"
            )
            sys.exit(1)

    try:
        _load_image_env_file()
        _validate_runtime_config()
    except ValueError as e:
        print(f"Error: {e}")
        sys.exit(1)

    # CLI --backend overrides the value loaded from .env
    if args.backend:
        os.environ["IMAGE_BACKEND"] = args.backend

    backend, backend_name = _resolve_backend()
    image_size = (
        args.image_size
        or BACKEND_REGISTRY[backend_name]["default_image_size"]
    )
    print(f"Using backend: {backend_name}\n")

    if args.manifest:
        concurrency = _resolve_concurrency(args.concurrency)
        try:
            _, failed, _ = _run_manifest(
                manifest, args.manifest, backend,
                initial_concurrency=concurrency,
                image_size=image_size,
                output_dir=str(manifest_output_dir),
                model=args.model,
                backend_name=backend_name,
            )
        except KeyboardInterrupt:
            print("\n\nInterrupted by user. Partial progress preserved in manifest.")
            sys.exit(130)
        md_path = render_manifest_md_to_file(args.manifest, manifest)
        print(f"Rendered Markdown sidecar: {md_path}")
        # A run stopped early (billing, rate limit) leaves retryable items without
        # failing any; it must still exit non-zero.
        unfinished = any(item["status"] in RETRYABLE_STATUSES for item in manifest["items"])
        sys.exit(1 if failed or unfinished else 0)

    # Single-image mode. Backfill the historical default prompt only here, so
    # plain generation is byte-for-byte unchanged while edit mode still requires
    # an explicit instruction (enforced above).
    prompt = args.prompt if args.prompt is not None else "a beautiful landscape"

    gen_kwargs = {
        "prompt": prompt,
        "aspect_ratio": args.aspect_ratio or "1:1",
        "image_size": image_size,
        "output_dir": args.output,
        "filename": args.filename,
        "model": args.model,
    }
    if args.reference_image is not None:
        if not getattr(backend, "SUPPORTS_REFERENCE_IMAGE", False):
            print(
                f"Error: backend '{backend_name}' does not support image editing "
                "(--reference-image). Use gemini, openai, or qwen with an editing model."
            )
            sys.exit(1)
        gen_kwargs["reference_image"] = args.reference_image

    if args.gif_frames is not None:
        if not getattr(backend, "SUPPORTS_GIF", False):
            print(
                f"Error: backend '{backend_name}' does not support GIF output "
                "(--gif-frames). Use --backend openai (gpt-image-2.6-*)."
            )
            sys.exit(1)
        gen_kwargs["gif_frames"] = args.gif_frames
        if args.gif_frame_ms is not None:
            gen_kwargs["gif_frame_ms"] = args.gif_frame_ms

    if args.background is not None:
        if not getattr(backend, "SUPPORTS_BACKGROUND", False):
            print(
                f"Error: backend '{backend_name}' does not support --background. "
                "Use a backend that does (currently: gemini, openai)."
            )
            sys.exit(1)
        if args.background == "transparent" and args.filename is not None:
            ext = Path(args.filename).suffix.lower()
            supports_gif = bool(getattr(backend, "SUPPORTS_GIF", False))
            if ext in {".jpg", ".jpeg", ".bmp"} or (ext == ".gif" and not supports_gif):
                allowed = ".png, .webp, or .gif (with --gif-frames)" if supports_gif else ".png or .webp"
                parser.error(
                    f"--background transparent requires a {allowed} filename "
                    f"for backend '{backend_name}', got {args.filename!r}."
                )
        gen_kwargs["background"] = args.background

    try:
        saved_path = backend.generate(**gen_kwargs)
        if isinstance(saved_path, (str, os.PathLike)):
            _record_generated_provenance(
                saved_path,
                backend_name=backend_name,
                model=args.model,
                aspect_ratio=str(gen_kwargs["aspect_ratio"]),
                background=str(gen_kwargs["background"]) if gen_kwargs.get("background") else None,
                reference_image=str(gen_kwargs["reference_image"]) if gen_kwargs.get("reference_image") else None,
            )
    except KeyboardInterrupt:
        print("\n\nInterrupted by user.")
        sys.exit(130)
    except Exception as e:  # noqa: BLE001 — keep CLI errors concise without SDK tracebacks
        from image_backends.backend_common import safe_print

        safe_print(f"Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
