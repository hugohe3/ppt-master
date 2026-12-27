#!/usr/bin/env python3
"""Exercise Model Studio image generation through the backend, CLI and manifest runner."""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import image_gen  # noqa: E402
from image_backends import backend_common, backend_qwen  # noqa: E402


ENDPOINT_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
SIGNED_URL = "https://images.invalid/result.png?Signature=private-signature"
API_KEY = "sk-private-test-key"
QWEN = "qwen-image-3.0"
LEGACY = "qwen-image-2.0-pro"
WAN = "wan2.7-image-pro"
Z_IMAGE = "z-image-turbo"
MODELS = {QWEN, "qwen-image-3.0-pro", "qwen-image-2.1-pro", "qwen-image-2.1-turbo",
          LEGACY, WAN, "wan2.7-image", Z_IMAGE}


def _response(body: dict | bytes, status: int = 200) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return response


def _success(image: str = SIGNED_URL) -> requests.Response:
    return _response({"output": {"choices": [
        {"message": {"content": [{"text": "description"}]}},
        {"message": {"content": [{"text": "result"}, {"image": image}]}},
    ]}})


class QwenBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.ref = self.root / "source.png"
        Image.new("RGB", (400, 400), "navy").save(self.ref)
        self.png = self.ref.read_bytes()
        self.uri = "data:image/png;base64," + base64.b64encode(self.png).decode()
        stack.enter_context(patch.dict(os.environ, {"QWEN_API_KEY": API_KEY}, clear=True))
        stack.enter_context(patch("config.resolve_env_path", return_value=self.root / ".env"))
        self.log = stack.enter_context(redirect_stdout(io.StringIO()))
        stack.enter_context(redirect_stderr(self.log))
        stack.enter_context(patch.object(requests.Session, "request", side_effect=AssertionError("Unexpected HTTP")))
        self.post = stack.enter_context(patch.object(requests, "post", return_value=_success()))
        self.get = stack.enter_context(patch.object(requests, "get", return_value=_response(self.png)))
        self.sleep = stack.enter_context(patch("time.sleep"))

    def _generate(self, **kwargs) -> dict:
        backend_qwen.generate("A harbor", output_dir=str(self.root), **kwargs)
        return self.post.call_args.kwargs["json"]

    def _cli(self, *args: str) -> None:
        with patch.object(sys, "argv", ["image_gen.py", *args]):
            image_gen.main()

    def _assert_redacted(self, message: str = "") -> None:
        for secret in (API_KEY, "private-signature", self.uri.split(",")[1][:24]):
            self.assertNotIn(secret, self.log.getvalue() + message)

    def test_default_model_region_and_response_with_leading_text(self) -> None:
        info = image_gen.BACKEND_REGISTRY["qwen"]
        self.assertEqual(info["label"], "Alibaba Cloud Model Studio / DashScope")
        self.assertEqual(info["default_model"], QWEN)
        self.assertEqual(backend_qwen.DEFAULT_MODEL, QWEN)
        self.assertTrue(backend_qwen.SUPPORTS_REFERENCE_IMAGE)
        self.assertFalse(getattr(backend_qwen, "SUPPORTS_BACKGROUND", False))
        payload = self._generate(filename="cover.png")
        self.assertEqual(payload["model"], QWEN)
        self.assertEqual(payload["input"]["messages"], [{"role": "user", "content": [{"text": "A harbor"}]}])
        self.assertEqual(self.post.call_args.args[0], "https://dashscope-intl.aliyuncs.com" + ENDPOINT_PATH)
        self.assertIs(self.post.call_args.kwargs["allow_redirects"], False)
        for token in (QWEN, "ap-southeast-1", "dashscope-intl.aliyuncs.com"):
            self.assertIn(token, self.log.getvalue())
        self.assertEqual(self.get.call_args.args[0], SIGNED_URL)
        self.assertNotIn(API_KEY, str(self.get.call_args))
        self.assertEqual((self.root / "cover.png").read_bytes(), self.png)
        self._assert_redacted()

    def test_backend_aliases_are_case_insensitive_on_cli_and_in_env(self) -> None:
        self.assertEqual(image_gen.BACKEND_REGISTRY["qwen"]["aliases"], ["alibaba", "dashscope", "bailian"])
        for name, config in image_gen.BACKEND_REGISTRY.items():
            for alias in (name, *config.get("aliases", [])):
                backend = Mock(), name
                with self.subTest(alias=alias), patch.object(image_gen, "_load_backend", return_value=backend) as load:
                    os.environ["IMAGE_BACKEND"] = alias.upper()
                    image_gen._resolve_backend()
                    load.assert_called_once_with(name)
                    load.reset_mock()
                    os.environ["IMAGE_BACKEND"] = "invalid"
                    self._cli("paint", "--backend", alias.upper())
                    load.assert_called_once_with(name)

    def test_cli_lists_the_default_rejects_unknown_and_advertises_ref(self) -> None:
        os.environ["IMAGE_BACKEND"] = "BaiLian"
        self._cli("--list-backends")
        self.assertTrue(self.log.getvalue().lstrip().startswith("Resolved backend: qwen"))
        self.assertIn("default=" + QWEN, self.log.getvalue())
        self.assertIn("bailian", self.log.getvalue())
        self.assertIn("Resolved backend: qwen", self.log.getvalue())
        self._cli("--list-backends", "--backend", "TokenHub")
        self.assertIn("Resolved backend: tencent", self.log.getvalue())
        self.assertIn("Configuration source: --backend", self.log.getvalue())
        with self.assertRaises(SystemExit) as invalid:
            self._cli("--backend", "unknown-backend")
        self.assertEqual(invalid.exception.code, 2)
        self.assertIn("unknown-backend", self.log.getvalue())
        with self.assertRaises(SystemExit) as help_exit:
            self._cli("--help")
        self.assertEqual(help_exit.exception.code, 0)
        self.assertRegex(self.log.getvalue(), r"--ref\b")
        self.post.assert_not_called()

    def test_dotenv_and_cli_reference_use_actual_image_mime(self) -> None:
        (self.root / ".env").write_text(
            "IMAGE_BACKEND=DashScope\nQWEN_REGION=cn\nQWEN_WORKSPACE_ID=ws-test\n"
            "QWEN_MODEL=qwen-image-2.1-turbo\nQWEN_PROMPT_EXTEND=false\nQWEN_SEED=23\n",
            encoding="utf-8",
        )
        disguised = self.root / "source.jpg"
        disguised.write_bytes(self.png)
        self._cli("paint", "--ref", str(disguised), "-o", str(self.root))
        self.assertEqual(self.post.call_args.args[0], "https://ws-test.cn-beijing.maas.aliyuncs.com" + ENDPOINT_PATH)
        payload = self.post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "qwen-image-2.1-turbo")
        self.assertEqual(payload["parameters"]["seed"], 23)
        self.assertIs(payload["parameters"]["prompt_extend"], False)
        self.assertEqual(payload["input"]["messages"][0]["content"], [{"image": self.uri}, {"text": "paint"}])
        self._assert_redacted()

    def test_key_priority_and_missing_key(self) -> None:
        os.environ["DASHSCOPE_API_KEY"] = "fallback"
        self._generate()
        self.assertEqual(self.post.call_args.kwargs["headers"]["Authorization"], "Bearer " + API_KEY)
        del os.environ["QWEN_API_KEY"]
        self._generate()
        self.assertEqual(self.post.call_args.kwargs["headers"]["Authorization"], "Bearer fallback")
        del os.environ["DASHSCOPE_API_KEY"]
        with self.assertRaisesRegex(ValueError, "QWEN_API_KEY.*DASHSCOPE_API_KEY"):
            self._generate()
        self.assertEqual(self.post.call_count, 2)

    def test_region_aliases_shared_and_dedicated_hosts(self) -> None:
        for region, aliases, host in (
            ("cn-beijing", ("cn", "beijing"), "dashscope.aliyuncs.com"),
            ("ap-southeast-1", ("sg", "intl", "singapore"), "dashscope-intl.aliyuncs.com"),
            ("us-east-1", ("us", "virginia"), "dashscope-us.aliyuncs.com"),
            ("cn-hongkong", ("hk", "hongkong"), "cn-hongkong.dashscope.aliyuncs.com"),
            ("eu-central-1", ("de", "frankfurt"), None),
            ("ap-northeast-1", ("jp", "tokyo"), None),
        ):
            for alias in (region, *aliases):
                with self.subTest(alias=alias), patch.dict(os.environ, QWEN_REGION=alias):
                    if host:
                        self._generate()
                        self.assertEqual(self.post.call_args.args[0], f"https://{host}" + ENDPOINT_PATH)
                    else:
                        with self.assertRaisesRegex(ValueError, "QWEN_WORKSPACE_ID"):
                            self._generate()
                    os.environ["QWEN_WORKSPACE_ID"] = "ws-1"
                    self._generate()
                    expected = f"https://ws-1.{region}.maas.aliyuncs.com" + ENDPOINT_PATH
                    self.assertEqual(self.post.call_args.args[0], expected)

    def test_explicit_url_has_priority_and_keeps_existing_path_forms(self) -> None:
        os.environ.update(QWEN_REGION="invalid", QWEN_WORKSPACE_ID="bad/id")
        for suffix in ("/", "/api/v1/", ENDPOINT_PATH + "/"):
            with self.subTest(suffix=suffix):
                query = "?Signature=private-signature"
                os.environ["QWEN_BASE_URL"] = "https://proxy.invalid" + suffix + query
                self._generate()
                self.assertEqual(self.post.call_args.args[0], "https://proxy.invalid" + ENDPOINT_PATH + query)
                self._assert_redacted()

    def test_bad_region_or_workspace_fails_locally(self) -> None:
        for value in (" ", "unknown", "cn/path", "sg.invalid"):
            with self.subTest(region=value), patch.dict(os.environ, QWEN_REGION=value, QWEN_WORKSPACE_ID="ws-1"):
                with self.assertRaisesRegex(ValueError, "QWEN_REGION"):
                    self._generate()
        for value in (" ", " ws", "ws x", "ws/", "https://ws", "a.b", "-ws", "ws@", "a" * 64):
            with self.subTest(workspace=value), patch.dict(os.environ, QWEN_REGION="cn", QWEN_WORKSPACE_ID=value):
                with self.assertRaisesRegex(ValueError, "QWEN_WORKSPACE_ID"):
                    self._generate()
        self.post.assert_not_called()

    def test_workspace_alone_preserves_default_shared_endpoint_with_warning(self) -> None:
        os.environ["QWEN_WORKSPACE_ID"] = "ws-demo"
        self._generate()
        self.assertEqual(self.post.call_args.args[0], "https://dashscope-intl.aliyuncs.com" + ENDPOINT_PATH)
        self.assertIn("QWEN_REGION", self.log.getvalue())

    def test_generation_does_not_follow_redirects_with_the_key(self) -> None:
        moved = _response({}, 307)
        moved.headers["Location"] = SIGNED_URL
        self.post.return_value = moved
        with self.assertRaises(RuntimeError) as raised:
            self._generate()
        self.post.assert_called_once()
        self.assertIs(self.post.call_args.kwargs["allow_redirects"], False)
        self.get.assert_not_called()
        self._assert_redacted(str(raised.exception))

    def test_auth_failure_names_active_endpoint_and_never_probes_other_regions(self) -> None:
        self.post.return_value = _response({"code": "InvalidApiKey", "message": API_KEY}, 401)
        with self.assertRaises(RuntimeError) as raised:
            self._generate()
        for token in ("401", "ap-southeast-1", "dashscope-intl.aliyuncs.com", "QWEN_REGION=cn"):
            self.assertIn(token, str(raised.exception))
        self.post.assert_called_once()
        self._assert_redacted(str(raised.exception))

    def test_whitelist_and_model_specific_defaults(self) -> None:
        self.assertEqual(set(backend_qwen.MODEL_PROFILES), MODELS)
        for model in MODELS:
            with self.subTest(model=model):
                payload = self._generate(model=model)
                self.assertEqual(payload["model"], model)
                params = payload["parameters"]
                if model == Z_IMAGE:
                    self.assertNotIn("watermark", params)
                else:
                    self.assertIs(params["watermark"], False)
                if model.startswith("wan"):
                    self.assertNotIn("prompt_extend", params)
                else:
                    self.assertIs(params["prompt_extend"], model != Z_IMAGE)
                self.assertNotIn("seed", params)
                self.assertNotIn("negative_prompt", json.dumps(payload))

    def test_retired_and_unknown_models_suggest_a_supported_replacement(self) -> None:
        for model in ("qwen-image", "qwen-image-max", "qwen-image-plus", "qwen-image-edit-plus",
                      "wan2.6-image", "wan2.5-t2i-preview", "wan2.2-t2i-plus", "wanx2.1-t2i-plus", "unknown"):
            with self.subTest(model=model):
                with self.assertRaisesRegex(ValueError, r"qwen-image-3\.0|wan2\.7-image") as raised:
                    self._generate(model=model)
                if model != "unknown":
                    self.assertRegex(str(raised.exception), "(?i)retired|legacy|deprecated")
        self.post.assert_not_called()

    def test_optional_parameters_are_filtered_by_model(self) -> None:
        os.environ.update(QWEN_WATERMARK="true", QWEN_PROMPT_EXTEND="false", QWEN_SEED="0")
        params = self._generate()["parameters"]
        self.assertIs(params["watermark"], True)
        self.assertIs(params["prompt_extend"], False)
        self.assertEqual(params["seed"], 0)
        os.environ.update(QWEN_PROMPT_EXTEND="true", QWEN_SEED="2147483647")
        params = self._generate(model=Z_IMAGE)["parameters"]
        self.assertIs(params["prompt_extend"], True)
        self.assertEqual(params["seed"], 2147483647)
        self.assertNotIn("watermark", params)
        params = self._generate(model=WAN)["parameters"]
        self.assertIs(params["watermark"], True)
        self.assertNotIn("prompt_extend", params)

    def test_invalid_options_or_dimensions_fail_before_post(self) -> None:
        for key, value in (("QWEN_SEED", "-1"), ("QWEN_SEED", "2147483648"), ("QWEN_SEED", "1.5"),
                           ("QWEN_WATERMARK", "maybe"), ("QWEN_PROMPT_EXTEND", "maybe")):
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                with self.assertRaisesRegex(ValueError, key):
                    self._generate()
        for options in ({"aspect_ratio": "0:1"}, {"image_size": "3K"}):
            with self.assertRaises(ValueError):
                self._generate(**options)
        self.post.assert_not_called()
        self.sleep.assert_not_called()

    def test_legacy_size_presets_and_explicit_model_precedence(self) -> None:
        os.environ["QWEN_MODEL"] = LEGACY
        for tier, ratio, size in (
            ("512px", "1:1", "1024*1024"), ("1K", "1:1", "1536*1536"), ("1K", "32:18", "1600*896"),
            ("2K", "16:9", "2688*1536"), ("4K", "1:4", "1152*2688"),
        ):
            with self.subTest(tier=tier, ratio=ratio):
                params = self._generate(image_size=tier, aspect_ratio=ratio)["parameters"]
                self.assertEqual(params["size"], size)
        self.assertEqual(self._generate(model=QWEN, aspect_ratio="16:9")["parameters"]["size"], "1360*768")

    def test_model_pixel_limits_and_extreme_ratios(self) -> None:
        for model in MODELS - {LEGACY}:
            for tier, ratio in (("512px", "1:1"), ("1K", "1:100"), ("2K", "100:1"), ("4K", "1:1")):
                with self.subTest(model=model, tier=tier, ratio=ratio):
                    size = self._generate(model=model, aspect_ratio=ratio, image_size=tier)["parameters"]["size"]
                    width, height = map(int, size.split("*"))
                    minimum = 768**2 if model.startswith("wan") else 512**2
                    maximum = 4096**2 if model == WAN else 2048**2
                    self.assertTrue(minimum <= width * height <= maximum)
                    if ratio == "1:1":
                        self.assertEqual(width * height, minimum if tier == "512px" else maximum)
                    else:
                        self.assertEqual(width > height, ratio == "100:1")
                        self.assertLessEqual(max(width, height) / min(width, height), 4 if model == Z_IMAGE else 8)
        params = self._generate(model=WAN, image_size="4K", reference_image=str(self.ref))["parameters"]
        self.assertEqual(params["size"], "2048*2048")

    def test_one_k_pro_stays_within_billing_threshold(self) -> None:
        # The normal 1K budget never reaches the threshold. Force a larger one to exercise the cap.
        for ratio in ("1:1", "16:9", "1:8", "8:1", "1.85:1", "1000:1"):
            with self.subTest(ratio=ratio), patch.dict(backend_common.TIER_PIXELS, {"1K": 1536**2}):
                params = self._generate(model="qwen-image-3.0-pro", image_size="1k", aspect_ratio=ratio)["parameters"]
                width, height = map(int, params["size"].split("*"))
                self.assertLessEqual(width * height, 2_250_000)

    def test_invalid_reference_files_and_unsupported_formats(self) -> None:
        with self.assertRaises((FileNotFoundError, ValueError)):
            self._generate(reference_image=str(self.root / "missing.png"))
        with patch("builtins.open", side_effect=PermissionError), patch("io.open", side_effect=PermissionError):
            with self.assertRaises((PermissionError, ValueError)):
                self._generate(reference_image=str(self.ref))
        for data in (b"invalid", self.png[:64], b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"):
            self.ref.write_bytes(data)
            with self.assertRaises(ValueError):
                self._generate(reference_image=str(self.ref))
        Image.new("RGB", (400, 400)).save(self.ref, format="PPM")
        with self.assertRaises(ValueError):
            self._generate(reference_image=str(self.ref))
        self.post.assert_not_called()

    def test_reference_urls_and_inline_data_never_reach_path_diagnostics(self) -> None:
        for ref in (SIGNED_URL, self.uri * 4):
            with self.subTest(kind=ref[:5]):
                with self.assertRaises((FileNotFoundError, ValueError)) as error:
                    self._generate(reference_image=ref)
                with self.assertRaises(SystemExit) as cli:
                    self._cli("paint", "--backend", "bailian", "--ref", ref)
                self.assertEqual(cli.exception.code, 2)
                self._manifest([{"filename": "bad.png", "reference_image": ref}], exit_code=1)
                self._assert_redacted(str(error.exception))
        self.post.assert_not_called()

    def test_reference_size_and_aspect_limits(self) -> None:
        for model, size in (
            (QWEN, (8001, 801)), ("qwen-image-2.1-pro", (11, 1)), (LEGACY, (383, 400)),
            (WAN, (240, 239)), ("wan2.7-image", (240, 1921)),
        ):
            with self.subTest(model=model, size=size):
                Image.new("L", size).save(self.ref)
                with self.assertRaises(ValueError):
                    self._generate(model=model, reference_image=str(self.ref))
        for model, limit in ((QWEN, 10), (WAN, 20)):
            with self.subTest(model=model):
                self.ref.write_bytes(self.png)
                with self.ref.open("ab") as stream:
                    stream.truncate(limit * 1024**2 + 1)
                with self.assertRaisesRegex(ValueError, str(limit)):
                    self._generate(model=model, reference_image=str(self.ref))
        self.post.assert_not_called()

    def test_z_rejects_edits_and_wan_rejects_alpha_even_if_opaque(self) -> None:
        with self.assertRaisesRegex(ValueError, "z-image-turbo"):
            self._generate(model=Z_IMAGE, reference_image=str(self.ref))
        for mode in ("RGBA", "LA", "P"):
            with self.subTest(mode=mode):
                image = Image.new(mode, (400, 400), "white")
                image.save(self.ref, **({"transparency": 0} if mode == "P" else {}))
                with self.assertRaisesRegex(ValueError, "(?i)alpha|transparen"):
                    self._generate(model=WAN, reference_image=str(self.ref))
        self.post.assert_not_called()
        self._generate(model="qwen-image-2.1-turbo", reference_image=str(self.ref))

    def test_data_uri_is_decoded_and_saved_in_requested_format(self) -> None:
        self.post.return_value = _success(self.uri)
        self._generate(filename="photo.jpg")
        with Image.open(self.root / "photo.jpg") as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (400, 400))
        self.get.assert_not_called()
        self._assert_redacted()

    def test_malformed_or_empty_success_does_not_echo_the_response(self) -> None:
        for response in (
            _response({"output": {"choices": []}, "message": SIGNED_URL + self.uri}),
            _response((API_KEY + SIGNED_URL).encode()),
            _success(self.uri[:80].replace(";base64", "")),
            _success("data:image/png;base64,iVBORw0KGgo="),
        ):
            self.post.reset_mock()
            self.post.return_value = response
            with self.assertRaises(RuntimeError) as raised:
                self._generate()
            self.post.assert_called_once()
            self._assert_redacted(str(raised.exception))
        self.get.assert_not_called()

    def test_permanent_errors_from_http_and_business_responses(self) -> None:
        for code, status, global_error in (
            ("InvalidApiKey", 401, True), ("Arrearage", 403, True),
            ("AccessDenied", 403, False), ("ModelNotFound", 404, False),
            ("InvalidParameter", 400, False), ("DataInspectionFailed", 400, False),
            ("Throttling.AllocationQuota", 429, False),
        ):
            error = {"code": code, "message": f"{API_KEY} {SIGNED_URL} {self.uri}"}
            for http_status in (status, 200):
                with self.subTest(code=code, status=http_status):
                    self.post.reset_mock()
                    self.post.return_value = _response(error, http_status)
                    with self.assertRaises(RuntimeError) as raised:
                        self._generate()
                    exc = raised.exception
                    self.assertIn(code, str(exc))
                    self.assertTrue(backend_common.is_permanent_error(exc))
                    self.assertEqual(backend_common.is_global_permanent_error(exc), global_error)
                    self.assertFalse(backend_common.is_rate_limit_error(exc))
                    self.post.assert_called_once()
                    self._assert_redacted(str(exc))
        self.sleep.assert_not_called()
        self.get.assert_not_called()

    def test_post_retries_rate_limits_and_server_errors(self) -> None:
        limited = _response({"code": "Throttling.RateQuota"})
        limited.headers["Retry-After"] = "37"
        self.post.side_effect = [
            limited, _response({}, 429), _response(b"unavailable", 503),
            _response({"output": {"code": "InternalError"}}), _success(),
        ]
        self._generate(max_retries=4)
        self.assertEqual(self.post.call_count, 5)
        delays = [call.args[0] for call in self.sleep.call_args_list]
        self.assertEqual(delays[0], 37)
        self.assertGreaterEqual(delays[1], 20)
        self.assertEqual(delays[2:], [5, 5])
        self.get.assert_called_once()

    def test_post_connection_error_is_redacted(self) -> None:
        self.post.side_effect = requests.ConnectionError(f"{API_KEY} {SIGNED_URL} {self.uri}")
        with self.assertRaises(RuntimeError) as raised:
            self._generate(max_retries=1)
        self._assert_redacted(str(raised.exception))

    def test_download_retries_only_get(self) -> None:
        self.get.side_effect = [requests.Timeout(SIGNED_URL), _response(self.png)]
        self._generate(max_retries=1)
        self.post.assert_called_once()
        self.assertEqual([call.args[0] for call in self.get.call_args_list], [SIGNED_URL, SIGNED_URL])
        self._assert_redacted()

    def test_invalid_download_never_overwrites_existing_file_or_reposts(self) -> None:
        empty = _response(b"")
        empty.headers["Content-Type"] = "image/png"
        self.get.side_effect = [empty, _response(self.png[:64])]
        with self.assertRaisesRegex(RuntimeError, "download") as error:
            self._generate(filename=self.ref.name, max_retries=1)
        self.assertEqual(self.ref.read_bytes(), self.png)
        self.assertEqual(self.get.call_count, 2)
        self.post.assert_called_once()
        self._assert_redacted(str(error.exception))

    def _manifest(self, rows: list[dict], *, concurrency: int = 1, exit_code: int = 0) -> list[dict]:
        path = self.root / "image_prompts.json"
        base = {"prompt": "paint", "status": "Pending", "aspect_ratio": "1:1", "page_role": "local",
                "text_policy": "none"}
        path.write_text(json.dumps({"items": [base | row for row in rows]}), encoding="utf-8")
        with self.assertRaises(SystemExit) as result:
            self._cli("--backend", "BaiLian", "--manifest", str(path), "--concurrency", str(concurrency))
        self.assertEqual(result.exception.code, exit_code)
        return json.loads(path.read_text(encoding="utf-8"))["items"]

    def test_manifest_orders_mixed_models_and_cascades_failed_references_only(self) -> None:
        rows = self._manifest([
            {"filename": "edit.png", "model": WAN, "reference_image": "base.png"},
            {"filename": "base.png", "model": "qwen-image-2.1-pro"},
            {"filename": "bad.png", "model": Z_IMAGE, "reference_image": "base.png"},
            {"filename": "child.png", "reference_image": "bad.png"},
            {"filename": "independent.png", "model": Z_IMAGE},
        ], exit_code=1)
        self.assertEqual([row["status"] for row in rows], ["Generated", "Generated", "Failed", "Failed", "Generated"])
        payloads = [call.kwargs["json"] for call in self.post.call_args_list]
        models = [p["model"] for p in payloads]
        self.assertCountEqual(models, ["qwen-image-2.1-pro", Z_IMAGE, WAN])
        self.assertLess(models.index("qwen-image-2.1-pro"), models.index(WAN))
        self.assertEqual(payloads[models.index(WAN)]["input"]["messages"][0]["content"][0], {"image": self.uri})

    def test_manifest_halts_on_billing_error(self) -> None:
        self.post.return_value = _response({"code": "Arrearage", "message": API_KEY})
        rows = self._manifest([{"filename": "a.png"}, {"filename": "b.png"}], exit_code=1)
        self.assertEqual([row["status"] for row in rows], ["Failed", "Pending"])
        self.post.assert_called_once()
        self._assert_redacted(rows[0]["last_error"])

    def test_manifest_owns_backoff_for_a_throttled_post(self) -> None:
        limited = _response({"code": "Throttling.RateQuota"})
        limited.headers["Retry-After"] = "37"
        self.post.side_effect = [limited, _success()]
        rows = self._manifest([{"filename": "a.png"}], concurrency=2)
        self.assertEqual(rows[0]["status"], "Generated")
        self.sleep.assert_called_once_with(37)
        self.assertEqual(self.post.call_count, 2)

    def test_download_429_does_not_requeue_paid_manifest_item(self) -> None:
        blocked = _response(b"slow down", 429)
        blocked.url = SIGNED_URL
        self.get.return_value = blocked
        rows = self._manifest([{"filename": "a.png"}], concurrency=2, exit_code=1)
        self.assertEqual(rows[0]["status"], "Failed")
        self.post.assert_called_once()
        self.assertGreater(self.get.call_count, 1)
        self._assert_redacted(rows[0]["last_error"])
