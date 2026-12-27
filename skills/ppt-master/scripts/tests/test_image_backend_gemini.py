#!/usr/bin/env python3
"""Regression tests for the Gemini image backend (Nano Banana 3 default and background control)."""

import io
import os
import sys
import tempfile
import unittest
from collections import namedtuple
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import image_gen  # noqa: E402
from image_backends import backend_common, backend_gemini  # noqa: E402
from google.genai import types as genai_types  # noqa: E402


def _png_bytes(mode: str = "RGBA", color: tuple = (10, 20, 30, 0)) -> bytes:
    buf = io.BytesIO()
    Image.new(mode, (8, 8), color).save(buf, format="PNG")
    return buf.getvalue()


def _jpeg_bytes(color: tuple = (10, 20, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, format="JPEG")
    return buf.getvalue()


def _sdk_image_part(data: bytes, mime_type: str = "image/png", *, thought: bool = False) -> genai_types.Part:
    return genai_types.Part(
        inline_data=genai_types.Blob(data=data, mime_type=mime_type),
        thought=thought,
    )


def _sdk_text_part(text: str, *, thought: bool = False) -> genai_types.Part:
    return genai_types.Part(text=text, thought=thought)


def _sdk_chunk(
    candidates: list[genai_types.Candidate] | None = None,
    *,
    block_reason: genai_types.BlockedReason | None = None,
) -> genai_types.GenerateContentResponse:
    pf = genai_types.GenerateContentResponsePromptFeedback(block_reason=block_reason) if block_reason else None
    return genai_types.GenerateContentResponse(candidates=candidates, prompt_feedback=pf)


def _sdk_candidate(
    parts: list[genai_types.Part] | None = None,
    *,
    finish_reason: genai_types.FinishReason | None = None,
) -> genai_types.Candidate:
    content = genai_types.Content(parts=parts) if parts is not None else None
    return genai_types.Candidate(content=content, finish_reason=finish_reason)


def _image_config_with_background():
    """Pydantic subclass matching SDK 3.8.0's ImageConfig.background field shape."""
    from typing import Optional
    from pydantic import Field

    class _ImageConfig38(genai_types.ImageConfig):
        background: Optional[str] = Field(default=None)

    return _ImageConfig38


class GeminiBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stdout = self.stack.enter_context(redirect_stdout(io.StringIO()))
        self.stderr = self.stack.enter_context(redirect_stderr(io.StringIO()))
        self.stack.enter_context(patch.object(backend_gemini.time, "sleep"))
        self.tmpdir = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))

    def _env(self, **values: str) -> None:
        self.stack.enter_context(patch.dict(os.environ, values, clear=True))

    def _mock_client(self, side_effect_or_chunks) -> tuple[Mock, Mock]:
        if callable(side_effect_or_chunks):
            stream = Mock(side_effect=side_effect_or_chunks)
        else:
            stream = Mock(return_value=iter(side_effect_or_chunks))
        client_inst = SimpleNamespace(models=SimpleNamespace(generate_content_stream=stream))
        client_cls = self.stack.enter_context(
            patch.object(backend_gemini.genai, "Client", return_value=client_inst)
        )
        return client_cls, stream

    def test_default_model_and_capabilities(self) -> None:
        self.assertEqual(backend_gemini.DEFAULT_MODEL, "gemini-nano-banana-3")
        self.assertEqual(image_gen.BACKEND_REGISTRY["gemini"]["default_model"], "gemini-nano-banana-3")
        self.assertTrue(backend_gemini.SUPPORTS_REFERENCE_IMAGE)
        self.assertTrue(backend_gemini.SUPPORTS_BACKGROUND)

    def test_plain_generation_pins_v1beta_uses_minimal_thinking_and_rejects_512px(self) -> None:
        self._env(
            GEMINI_API_KEY="gem-key",
            GEMINI_BASE_URL="https://proxy.example/gemini",
            GEMINI_VERTEX_PROJECT="demo-project",
            GOOGLE_GENAI_USE_VERTEXAI="true",
        )
        real_client_cls = backend_gemini.genai.Client
        client_cls, stream = self._mock_client([
            _sdk_chunk([_sdk_candidate([_sdk_image_part(_png_bytes("RGB", (20, 30, 40)))])])
        ])

        saved = backend_gemini.generate(
            "A studio glass sphere",
            aspect_ratio="16:9",
            image_size="1K",
            output_dir=str(self.tmpdir),
            filename="sphere.png",
        )
        self.assertTrue(Path(saved).is_file())
        self.assertFalse(client_cls.call_args.kwargs["vertexai"])
        self.assertEqual(
            client_cls.call_args.kwargs["http_options"],
            {"api_version": "v1beta", "base_url": "https://proxy.example/gemini"},
        )
        kwargs = stream.call_args.kwargs
        self.assertEqual(kwargs["model"], "gemini-nano-banana-3")
        self.assertEqual(kwargs["config"].thinking_config.thinking_level, "MINIMAL")
        self.assertEqual(kwargs["config"].image_config.aspect_ratio, "16:9")
        self.assertEqual(kwargs["config"].image_config.image_size, "1K")

        with real_client_cls(**client_cls.call_args.kwargs) as real_client:
            self.assertFalse(real_client.vertexai)
            req = real_client._api_client._build_request("post", "models/gemini-nano-banana-3:streamGenerateContent", {})
            self.assertEqual(
                req.url,
                "https://proxy.example/gemini/v1beta/models/gemini-nano-banana-3:streamGenerateContent",
            )

        with self.assertRaisesRegex(ValueError, "Invalid image size '512px'"):
            backend_gemini.generate("Draft", image_size="512px", output_dir=str(self.tmpdir))

    def test_streaming_skips_thought_parts_and_rejects_multi_image_or_multi_candidate_immediately(self) -> None:
        self._env(GEMINI_API_KEY="gem-key")
        final_png = _png_bytes("RGBA", (1, 2, 3, 128))
        thought_png = _png_bytes("RGB", (255, 0, 0))
        self._mock_client([
            _sdk_chunk(
                [
                    _sdk_candidate([
                        _sdk_text_part("internal reasoning", thought=True),
                        _sdk_image_part(final_png, "image/png", thought=False),
                        _sdk_image_part(thought_png, "image/png", thought=True),
                    ])
                ],
                block_reason=genai_types.BlockedReason.BLOCKED_REASON_UNSPECIFIED,
            )
        ])

        saved = backend_gemini.generate(
            "Keep final image",
            output_dir=str(self.tmpdir),
            filename="out.png",
        )
        with Image.open(saved) as im:
            self.assertEqual(im.mode, "RGBA")
            self.assertEqual(im.getpixel((0, 0)), (1, 2, 3, 128))
        self.assertNotIn("internal reasoning", self.stdout.getvalue())

        # Two non-thought images followed by mid-stream disconnect must fail immediately without retry.
        def two_then_disconnect(**_):
            yield _sdk_chunk([_sdk_candidate([_sdk_image_part(_png_bytes("RGB", (1, 1, 1)))])])
            yield _sdk_chunk([_sdk_candidate([_sdk_image_part(_png_bytes("RGB", (2, 2, 2)))])])
            raise ConnectionError("stream dropped after second image")

        _, stream_drop = self._mock_client(two_then_disconnect)
        with self.assertRaisesRegex(ValueError, "returned 2 images"):
            backend_gemini.generate("Split layers", output_dir=str(self.tmpdir), filename="multi1.png")
        self.assertEqual(stream_drop.call_count, 1)
        self.assertFalse((self.tmpdir / "multi1.png").exists())

        # Two candidates in a single real SDK chunk must both be inspected and rejected.
        _, stream_two_cand = self._mock_client([
            _sdk_chunk([
                _sdk_candidate([_sdk_image_part(_png_bytes("RGB", (1, 1, 1)))]),
                _sdk_candidate([_sdk_image_part(_png_bytes("RGB", (2, 2, 2)))]),
            ])
        ])
        with self.assertRaisesRegex(ValueError, "returned 2 images"):
            backend_gemini.generate("Two candidates", output_dir=str(self.tmpdir), filename="multi2.png")
        self.assertEqual(stream_two_cand.call_count, 1)
        self.assertFalse((self.tmpdir / "multi2.png").exists())

    def test_stream_rejection_fails_immediately_while_no_image_stays_retryable(self) -> None:
        self._env(GEMINI_API_KEY="gem-key")

        # Image followed by IMAGE_SAFETY then stream drop must fail immediately with zero retries.
        def safety_then_disconnect(**_):
            yield _sdk_chunk([_sdk_candidate([_sdk_image_part(_png_bytes("RGB", (9, 9, 9)))])])
            yield _sdk_chunk([_sdk_candidate(None, finish_reason=genai_types.FinishReason.IMAGE_SAFETY)])
            raise ConnectionError("network drop after refusal")

        _, stream_safety = self._mock_client(safety_then_disconnect)
        with self.assertRaisesRegex(ValueError, "IMAGE_SAFETY"):
            backend_gemini.generate("Unsafe prompt", output_dir=str(self.tmpdir), filename="blocked.png")
        self.assertEqual(stream_safety.call_count, 1)
        self.assertFalse((self.tmpdir / "blocked.png").exists())

        # Standalone prompt block fails once without retry.
        _, stream_blocked = self._mock_client([
            _sdk_chunk(None, block_reason=genai_types.BlockedReason.SAFETY)
        ])
        with self.assertRaisesRegex(ValueError, "prompt blocked"):
            backend_gemini.generate("Blocked prompt", output_dir=str(self.tmpdir), filename="blocked2.png")
        self.assertEqual(stream_blocked.call_count, 1)

        # Transient NO_IMAGE on attempt 1 still retries and succeeds on attempt 2.
        attempts = [
            [_sdk_chunk([_sdk_candidate(None, finish_reason=genai_types.FinishReason.NO_IMAGE)])],
            [_sdk_chunk([_sdk_candidate([_sdk_image_part(_png_bytes("RGB", (7, 8, 9)))])])],
        ]
        _, stream_retry = self._mock_client(lambda **_: iter(attempts.pop(0)))
        saved = backend_gemini.generate("Retryable empty", output_dir=str(self.tmpdir), filename="ok_retry.png")
        self.assertEqual(stream_retry.call_count, 2)
        self.assertTrue(Path(saved).is_file())

    def test_background_transparent_and_opaque_contracts(self) -> None:
        self._env(GEMINI_API_KEY="gem-key", GEMINI_BASE_URL="https://proxy.example/gemini")
        rgba_bytes = _png_bytes("RGBA", (10, 20, 30, 0))

        # On SDK >=3.8.0 exercise the real SDK ImageConfig + request serializer directly.
        if backend_gemini._sdk_supports_background():
            real_client = backend_gemini.genai.Client(
                api_key="gem-key",
                http_options={"api_version": "v1beta", "base_url": "https://proxy.example/gemini"},
            )
            captured_req: dict[str, object] = {}

            def fake_request_streamed(method, path, request_dict, http_options=None):
                captured_req["path"] = path
                captured_req["body"] = request_dict
                return iter([
                    SimpleNamespace(
                        body=genai_types.GenerateContentResponse(
                            candidates=[_sdk_candidate([_sdk_image_part(rgba_bytes, "image/png")])]
                        ).model_dump_json(by_alias=True, exclude_none=True),
                        headers={},
                    )
                ])

            with patch.object(real_client._api_client, "request_streamed", side_effect=fake_request_streamed), \
                    patch.object(backend_gemini.genai, "Client", return_value=real_client):
                saved = backend_gemini.generate(
                    "An isolated icon",
                    aspect_ratio="1:1",
                    image_size="2K",
                    output_dir=str(self.tmpdir),
                    filename="badge.v2.5",
                    background="transparent",
                )
            self.assertEqual(
                captured_req["body"]["generationConfig"]["imageConfig"]["background"],
                "TRANSPARENT",
            )
            self.assertTrue(saved.endswith("badge.v2.5.png"))
        else:
            # On SDK <3.8.0 verify real SDK probe accurately returns False, then test config wiring.
            self.assertFalse(backend_gemini._sdk_supports_background())
            img_cfg_38 = _image_config_with_background()
            self.stack.enter_context(patch.object(backend_gemini.types, "ImageConfig", img_cfg_38))
            client_cls, stream = self._mock_client([
                _sdk_chunk([_sdk_candidate([_sdk_image_part(rgba_bytes, "image/png")])])
            ])
            saved = backend_gemini.generate(
                "An isolated icon",
                aspect_ratio="1:1",
                image_size="2K",
                output_dir=str(self.tmpdir),
                filename="badge.v2.5",
                background="transparent",
            )
            self.assertTrue(saved.endswith("badge.v2.5.png"))
            self.assertEqual(
                client_cls.call_args.kwargs["http_options"],
                {"api_version": "v1beta", "base_url": "https://proxy.example/gemini"},
            )
            self.assertEqual(stream.call_args.kwargs["config"].image_config.background, "TRANSPARENT")

        with Image.open(saved) as im:
            self.assertEqual(im.mode, "RGBA")
            self.assertEqual(im.getpixel((0, 0))[3], 0)

    def test_background_verification_rejects_mismatched_alpha_and_missing_pillow_before_request(self) -> None:
        self._env(GEMINI_API_KEY="gem-key")
        if not backend_gemini._sdk_supports_background():
            self.stack.enter_context(patch.object(backend_gemini.types, "ImageConfig", _image_config_with_background()))

        # transparent rejects opaque RGB PNG, all-255 RGBA PNG, and JPEG without retrying or saving.
        for label, bad_bytes, mime in (
            ("rgb", _png_bytes("RGB", (20, 30, 40)), "image/png"),
            ("rgba255", _png_bytes("RGBA", (20, 30, 40, 255)), "image/png"),
            ("jpeg", _jpeg_bytes((20, 30, 40)), "image/jpeg"),
        ):
            _, stream = self._mock_client([_sdk_chunk([_sdk_candidate([_sdk_image_part(bad_bytes, mime)])])])
            out_name = f"opaque_{label}.png"
            with self.assertRaisesRegex(RuntimeError, "opaque image without transparent pixels"):
                backend_gemini.generate(
                    "Cutout",
                    output_dir=str(self.tmpdir),
                    filename=out_name,
                    background="transparent",
                )
            self.assertEqual(stream.call_count, 1)
            self.assertFalse((self.tmpdir / out_name).exists())

        # explicit opaque rejects transparent RGBA PNG without retrying or saving.
        _, stream_op = self._mock_client([
            _sdk_chunk([_sdk_candidate([_sdk_image_part(_png_bytes("RGBA", (1, 2, 3, 0)), "image/png")])])
        ])
        with self.assertRaisesRegex(RuntimeError, "returned a transparent image"):
            backend_gemini.generate(
                "Opaque scene",
                output_dir=str(self.tmpdir),
                filename="opaque_bad.png",
                background="opaque",
            )
        self.assertEqual(stream_op.call_count, 1)
        self.assertFalse((self.tmpdir / "opaque_bad.png").exists())

        # Missing Pillow fails before making any API request when verification or .webp transcoding is required.
        _, stream_nopil = self._mock_client([])
        with patch.object(backend_common, "HAS_PIL", False):
            with self.assertRaisesRegex(RuntimeError, "requires Pillow"):
                backend_gemini.generate("Cutout", output_dir=str(self.tmpdir), filename="x.png", background="transparent")
            with self.assertRaisesRegex(RuntimeError, "requires Pillow"):
                backend_gemini.generate("WebP", output_dir=str(self.tmpdir), filename="x.webp")
        self.assertEqual(stream_nopil.call_count, 0)

        # Pillow installed without WebP encoder fails before any API request (0 retries).
        from PIL import features as pil_features

        _, stream_nowebp = self._mock_client([])
        with patch.object(pil_features, "check", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "WebP support"):
                backend_gemini.generate("WebP", output_dir=str(self.tmpdir), filename="x.webp")
        self.assertEqual(stream_nowebp.call_count, 0)

        # RGB PNG carrying tRNS transparency saved to .webp preserves real alpha pixels.
        if pil_features.check("webp"):
            trns_buf = io.BytesIO()
            trns_img = Image.new("RGB", (8, 8), (10, 20, 30))
            trns_img.putpixel((0, 0), (255, 0, 255))
            trns_img.save(trns_buf, format="PNG", transparency=(255, 0, 255))
            self._mock_client([
                _sdk_chunk([_sdk_candidate([_sdk_image_part(trns_buf.getvalue(), "image/png")])])
            ])
            saved_webp = backend_gemini.generate(
                "Cutout WebP",
                output_dir=str(self.tmpdir),
                filename="trns_cutout.webp",
                background="transparent",
            )
            with Image.open(saved_webp) as webp_im:
                self.assertIn("A", webp_im.getbands())
                self.assertEqual(webp_im.getchannel("A").getextrema(), (0, 255))

    def test_env_background_auto_ignored_for_older_models_while_explicit_or_transparent_fails(self) -> None:
        self._env(GEMINI_API_KEY="gem-key", GEMINI_BACKGROUND="auto")
        if not backend_gemini._sdk_supports_background():
            self.stack.enter_context(patch.object(backend_gemini.types, "ImageConfig", _image_config_with_background()))
        _, stream = self._mock_client([
            _sdk_chunk([_sdk_candidate([_sdk_image_part(_png_bytes("RGB", (5, 6, 7)), "image/png")])])
        ])

        saved = backend_gemini.generate(
            "Plain scene on 2.1",
            model="models/gemini-nano-banana-2.1",
            output_dir=str(self.tmpdir),
            filename="legacy.png",
        )
        self.assertTrue(Path(saved).is_file())
        self.assertIsNone(stream.call_args.kwargs["config"].image_config.background)

        with self.assertRaisesRegex(ValueError, "does not support background"):
            backend_gemini.generate(
                "Explicit auto on 2.1",
                model="gemini-nano-banana-2.1",
                output_dir=str(self.tmpdir),
                filename="legacy2.png",
                background="auto",
            )

        with self.assertRaisesRegex(ValueError, "does not support background"):
            backend_gemini.generate(
                "Alias",
                model="gemini-nano-banana-3-preview",
                output_dir=str(self.tmpdir),
                filename="alias.png",
                background="transparent",
            )

        os.environ["GEMINI_BACKGROUND"] = "transparent"
        with self.assertRaisesRegex(ValueError, r"\.png or \.webp"):
            backend_gemini.generate("Cutout", output_dir=str(self.tmpdir), filename="bad.jpg")

        _, stream_opaque = self._mock_client([
            _sdk_chunk([_sdk_candidate([_sdk_image_part(_png_bytes("RGB", (5, 6, 7)), "image/png")])])
        ])
        backend_gemini.generate("Opaque override", output_dir=str(self.tmpdir), filename="ok.jpg", background="opaque")
        self.assertEqual(stream_opaque.call_args.kwargs["config"].image_config.background, "OPAQUE")

    def test_sdk_probing_handles_missing_class_missing_field_and_python_310(self) -> None:
        self._env(GEMINI_API_KEY="gem-key")

        fake_types_10 = SimpleNamespace()
        with patch.object(backend_gemini, "types", fake_types_10):
            self.assertFalse(backend_gemini._sdk_supports_background())
            with self.assertRaisesRegex(RuntimeError, r"google-genai>=3\.8\.0"):
                backend_gemini.generate(
                    "Cutout",
                    output_dir=str(self.tmpdir),
                    filename="cutout.png",
                    background="transparent",
                )

        fake_types_2x = SimpleNamespace(ImageConfig=SimpleNamespace(model_fields={"aspect_ratio": object()}))
        ver_info = namedtuple("VersionInfo", "major minor micro")(3, 10, 12)
        with patch.object(backend_gemini, "types", fake_types_2x):
            self.assertFalse(backend_gemini._sdk_supports_background())
            with patch.object(backend_gemini.sys, "version_info", ver_info):
                with self.assertRaisesRegex(RuntimeError, r"Python 3\.11\+"):
                    backend_gemini.generate(
                        "Cutout",
                        output_dir=str(self.tmpdir),
                        filename="cutout.png",
                        background="transparent",
                    )

    def test_cli_gemini_background_extension_errors_and_sdk_exception_handling(self) -> None:
        fake_generate = Mock(return_value=str(self.tmpdir / "cutout.png"))
        with patch.dict(os.environ, {"IMAGE_BACKEND": "gemini", "GEMINI_API_KEY": "gem-key"}, clear=True), \
                patch.object(image_gen, "_load_image_env_file"), \
                patch.object(backend_gemini, "generate", fake_generate):
            with patch.object(
                sys,
                "argv",
                ["image_gen.py", "icon", "--backend", "gemini", "--background", "transparent", "-f", "cutout.png"],
            ):
                image_gen.main()
            self.assertEqual(fake_generate.call_args.kwargs["background"], "transparent")

            # Gemini transparent CLI error must NOT recommend .gif and must reject .gif too.
            for bad_name in ("bad.jpg", "anim.gif"):
                err_buf = io.StringIO()
                with redirect_stderr(err_buf):
                    with patch.object(
                        sys,
                        "argv",
                        ["image_gen.py", "icon", "--backend", "gemini", "--background", "transparent", "-f", bad_name],
                    ):
                        with self.assertRaises(SystemExit) as cm:
                            image_gen.main()
                self.assertEqual(cm.exception.code, 2)
                self.assertIn("requires a .png or .webp filename for backend 'gemini'", err_buf.getvalue())
                if bad_name == "bad.jpg":
                    self.assertNotIn(".gif", err_buf.getvalue())

        class FakeClientError(Exception):
            pass

        err_out = io.StringIO()
        with patch.dict(os.environ, {"IMAGE_BACKEND": "gemini", "GEMINI_API_KEY": "gem-key"}, clear=True), \
                patch.object(image_gen, "_load_image_env_file"), \
                patch.object(backend_gemini, "generate", side_effect=FakeClientError("400 INVALID_ARGUMENT")), \
                redirect_stdout(err_out):
            with patch.object(sys, "argv", ["image_gen.py", "icon", "--backend", "gemini"]):
                with self.assertRaises(SystemExit) as cm:
                    image_gen.main()
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("Error: 400 INVALID_ARGUMENT", err_out.getvalue())

    def test_reference_image_validation_rejects_fake_and_empty_images_while_allowing_heic(self) -> None:
        self._env(GEMINI_API_KEY="gem-key")
        fake_png = self.tmpdir / "fake.png"
        fake_png.write_text("not an image", encoding="utf-8")
        empty_png = self.tmpdir / "empty.png"
        empty_png.write_bytes(b"")
        json_ref = self.tmpdir / "image_prompts.json"
        json_ref.write_text('{"items": []}\n', encoding="utf-8")
        heic_ref = self.tmpdir / "photo.heic"
        heic_ref.write_bytes(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic")

        _, stream = self._mock_client([_sdk_chunk([_sdk_candidate([_sdk_image_part(_png_bytes())])])])
        for bad_ref in (fake_png, empty_png, json_ref):
            with self.subTest(ref=bad_ref.name):
                with self.assertRaisesRegex(ValueError, "must be an image file"):
                    backend_gemini.generate(
                        "edit",
                        output_dir=str(self.tmpdir),
                        reference_image=str(bad_ref),
                        max_retries=2,
                    )
        stream.assert_not_called()

        saved = backend_gemini.generate(
            "edit",
            output_dir=str(self.tmpdir),
            filename="heic_edit.png",
            reference_image=str(heic_ref),
            max_retries=0,
        )
        self.assertTrue(Path(saved).is_file())
        self.assertEqual(stream.call_count, 1)

    def test_vertex_ai_uses_project_location_and_adc_from_dotenv(self) -> None:
        self._env(GEMINI_API_KEY="developer-key")
        env_file = self.tmpdir / ".env"
        credentials_path = (self.tmpdir / "credentials.json").as_posix()
        env_file.write_text(
            "GEMINI_USE_VERTEXAI=true\n"
            "GEMINI_VERTEX_PROJECT=demo-project\n"
            "GEMINI_VERTEX_LOCATION=europe-west4\n"
            "GEMINI_API_VERSION=v1\n"
            f"GOOGLE_APPLICATION_CREDENTIALS={credentials_path}\n",
            encoding="utf-8",
        )
        with patch("config.resolve_env_path", return_value=env_file):
            image_gen._load_image_env_file()

        image = _sdk_image_part(_png_bytes("RGB", (11, 22, 33)))
        client_cls, stream = self._mock_client([_sdk_chunk([_sdk_candidate([image])])])
        saved = backend_gemini.generate(
            "A studio glass sphere",
            output_dir=str(self.tmpdir),
            filename="vertex.png",
            model="gemini-2.5-flash-image",
        )

        self.assertTrue(Path(saved).is_file())
        self.assertEqual(os.environ["GOOGLE_APPLICATION_CREDENTIALS"], credentials_path)
        client_cls.assert_called_once_with(
            vertexai=True,
            project="demo-project",
            location="europe-west4",
            http_options={"api_version": "v1"},
        )
        self.assertEqual(stream.call_args.kwargs["model"], "gemini-2.5-flash-image")

    def test_vertex_ai_real_sdk_urls_and_env_isolation(self) -> None:
        from google.genai import Client as RealClient

        # 1. ADC with uppercase multi-region EU and leftover Developer API key.
        self._env(
            GEMINI_USE_VERTEXAI="true",
            GEMINI_API_KEY="developer-key",
            GEMINI_VERTEX_PROJECT=" demo-project ",
            GEMINI_VERTEX_LOCATION=" EU ",
            GEMINI_API_VERSION=" v1 ",
        )
        opts = backend_gemini._client_options()
        self.assertEqual(opts["project"], "demo-project")
        self.assertEqual(opts["location"], "eu")
        with patch("google.auth.default", return_value=(object(), "adc-project")):
            with RealClient(**opts) as client:
                self.assertTrue(client.vertexai)
                self.assertIsNone(client._api_client.api_key)
                req = client._api_client._build_request(
                    "post", "models/gemini-nano-banana-3:streamGenerateContent", {},
                )
                self.assertIn(
                    req.url,
                    {
                        "https://aiplatform.eu.rep.googleapis.com/v1/projects/demo-project/"
                        "locations/eu/models/gemini-nano-banana-3:streamGenerateContent",
                        "https://eu-aiplatform.googleapis.com/v1/projects/demo-project/"
                        "locations/eu/models/gemini-nano-banana-3:streamGenerateContent",
                    },
                )

        # 2. ADC project auto-discovery (no explicit project) with global default.
        self._env(GEMINI_USE_VERTEXAI="1")
        opts = backend_gemini._client_options()
        with patch("google.auth.default", return_value=(object(), "discovered-proj")):
            with RealClient(**opts) as client:
                self.assertEqual(client._api_client.project, "discovered-proj")
                req = client._api_client._build_request(
                    "post", "models/gemini-nano-banana-3:streamGenerateContent", {},
                )
                self.assertEqual(
                    req.url,
                    "https://aiplatform.googleapis.com/v1beta1/projects/discovered-proj/"
                    "locations/global/models/gemini-nano-banana-3:streamGenerateContent",
                )

        # 3. Express Mode wins over leftover Cloud project/location and Developer key.
        self._env(
            GEMINI_USE_VERTEXAI="true",
            GEMINI_VERTEX_API_KEY=" express-key ",
            GOOGLE_CLOUD_PROJECT="stale-project",
            GOOGLE_CLOUD_LOCATION="us-central1",
            GEMINI_API_KEY="developer-key",
        )
        opts = backend_gemini._client_options()
        with RealClient(**opts) as client:
            self.assertTrue(client.vertexai)
            self.assertEqual(client._api_client.api_key, "express-key")
            self.assertIsNone(client._api_client.project)
            req = client._api_client._build_request(
                "post", "publishers/google/models/gemini-nano-banana-3:streamGenerateContent", {},
            )
            self.assertEqual(
                req.url,
                "https://aiplatform.googleapis.com/v1beta1/"
                "publishers/google/models/gemini-nano-banana-3:streamGenerateContent",
            )

    def test_vertex_ai_validation_errors_and_log_redaction(self) -> None:
        from image_backends.backend_common import is_global_permanent_error

        invalid_cases = [
            ({"GEMINI_USE_VERTEXAI": "ture", "GEMINI_API_KEY": "k"}, "Invalid GEMINI_USE_VERTEXAI"),
            ({"GEMINI_USE_VERTEXAI": "yes", "GEMINI_API_KEY": "k"}, "Invalid GEMINI_USE_VERTEXAI"),
            ({"GEMINI_USE_VERTEXAI": "true", "GEMINI_VERTEX_PROJECT": "   "}, "GEMINI_VERTEX_PROJECT"),
            ({"GEMINI_USE_VERTEXAI": "true", "GOOGLE_CLOUD_PROJECT": "   "}, "GOOGLE_CLOUD_PROJECT"),
            ({"GEMINI_USE_VERTEXAI": "true", "GEMINI_VERTEX_LOCATION": "us central"}, "Invalid Vertex AI location"),
            ({"GEMINI_USE_VERTEXAI": "true", "GEMINI_API_VERSION": "v1/extra"}, "Invalid GEMINI_API_VERSION"),
            (
                {"GEMINI_USE_VERTEXAI": "true", "GEMINI_VERTEX_ENDPOINT": "https://vertex.example"},
                "GEMINI_VERTEX_PROJECT or GOOGLE_CLOUD_PROJECT is required",
            ),
            (
                {
                    "GEMINI_USE_VERTEXAI": "true",
                    "GEMINI_VERTEX_PROJECT": "p",
                    "GEMINI_VERTEX_ENDPOINT": "https://user:secret@vertex.example",
                },
                "must not include user credentials",
            ),
            (
                {
                    "GEMINI_USE_VERTEXAI": "true",
                    "GEMINI_VERTEX_PROJECT": "p",
                    "GEMINI_VERTEX_ENDPOINT": "https://vertex.example?sig=demo",
                },
                "without query or fragment",
            ),
            (
                {
                    "GEMINI_USE_VERTEXAI": "true",
                    "GEMINI_VERTEX_PROJECT": "p",
                    "GEMINI_VERTEX_ENDPOINT": "https://vertex.example/v1beta1/",
                },
                "before the API version path",
            ),
        ]
        for env_vars, pattern in invalid_cases:
            with self.subTest(env=env_vars):
                self._env(**env_vars)
                with self.assertRaisesRegex(ValueError, pattern) as cm:
                    backend_gemini._client_options()
                self.assertTrue(is_global_permanent_error(cm.exception))

        # Developer proxy logs redact userinfo and query parameters.
        self.assertEqual(
            backend_gemini._safe_base_url_for_log("https://user:secret@proxy.example:8443/gemini?key=abc#frag"),
            "https://proxy.example:8443/gemini",
        )

    def test_vertex_ai_adc_permanent_failures_do_not_retry_and_are_global(self) -> None:
        from google.auth.exceptions import DefaultCredentialsError
        from image_backends.backend_common import is_global_permanent_error

        self._env(GEMINI_USE_VERTEXAI="true")
        with patch.object(
            backend_gemini.genai,
            "Client",
            side_effect=DefaultCredentialsError("File missing.json was not found."),
        ) as client_cls:
            with self.assertRaises(DefaultCredentialsError) as cm:
                backend_gemini.generate("Prompt", output_dir=str(self.tmpdir), max_retries=3)
            self.assertEqual(client_cls.call_count, 1)
            self.assertTrue(is_global_permanent_error(cm.exception))

        with patch("google.auth.default", return_value=(object(), None)):
            with self.assertRaisesRegex(ValueError, "Vertex AI configuration error") as cm:
                backend_gemini.generate("Prompt", output_dir=str(self.tmpdir), max_retries=3)
            self.assertTrue(is_global_permanent_error(cm.exception))

    def test_vertex_ai_full_model_resource_path_keeps_minimal_thinking_and_background(self) -> None:
        self._env(
            GEMINI_USE_VERTEXAI="true",
            GEMINI_VERTEX_PROJECT="demo-project",
            GEMINI_VERTEX_LOCATION="us-west1",
        )
        full_model = "projects/demo-project/locations/us-west1/publishers/google/models/gemini-nano-banana-3"
        image = _sdk_image_part(_png_bytes("RGBA", (10, 20, 30, 0)))
        _, stream = self._mock_client([_sdk_chunk([_sdk_candidate([image])])])
        saved = backend_gemini.generate(
            "An isolated glass prism",
            output_dir=str(self.tmpdir),
            filename="prism.png",
            model=full_model,
            background="transparent" if backend_gemini._sdk_supports_background() else None,
        )
        self.assertTrue(Path(saved).is_file())
        kwargs = stream.call_args.kwargs
        self.assertEqual(kwargs["model"], full_model)
        self.assertEqual(kwargs["config"].thinking_config.thinking_level, "MINIMAL")
        if backend_gemini._sdk_supports_background():
            self.assertEqual(kwargs["config"].image_config.background, "TRANSPARENT")

    def test_vertex_ai_express_uses_api_key_and_vertex_endpoint(self) -> None:
        self._env(
            GEMINI_USE_VERTEXAI="true",
            GEMINI_VERTEX_API_KEY="express-key",
            GEMINI_VERTEX_ENDPOINT="https://vertex.example",
        )
        image = _sdk_image_part(_png_bytes("RGB", (11, 22, 33)))
        client_cls, _ = self._mock_client([_sdk_chunk([_sdk_candidate([image])])])
        backend_gemini.generate(
            "A studio glass sphere", output_dir=str(self.tmpdir), filename="express.png",
        )

        client_cls.assert_called_once_with(
            vertexai=True,
            api_key="express-key",
            http_options={"api_version": "v1beta1", "base_url": "https://vertex.example"},
        )
