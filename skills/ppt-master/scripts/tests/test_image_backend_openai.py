#!/usr/bin/env python3
"""Unit tests for OpenAI image backend response usage and request-id diagnostics."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests
from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import image_gen  # noqa: E402
from image_backends import backend_common, backend_openai  # noqa: E402


def _png_b64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (30, 80, 140)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _ok_response(
    payload: dict,
    headers: dict[str, str] | None = None,
    *,
    omit_headers: bool = False,
) -> SimpleNamespace:
    ns = SimpleNamespace(ok=True, status_code=200, json=lambda: payload)
    if not omit_headers:
        ns.headers = requests.structures.CaseInsensitiveDict(headers or {})
    return ns


def _err_response(
    status: int,
    body: str,
    headers: dict[str, str] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        ok=False,
        status_code=status,
        text=body,
        headers=requests.structures.CaseInsensitiveDict(headers or {}),
    )


class OpenAIDiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(mock.patch.stopall)
        mock.patch.dict(
            os.environ,
            {"OPENAI_API_KEY": "unused-test-placeholder"},
            clear=True,
        ).start()
        mock.patch.object(
            backend_openai.requests.sessions.Session,
            "request",
            side_effect=AssertionError("Unexpected network call"),
        ).start()
        self.sleep = mock.patch.object(backend_openai.time, "sleep").start()
        self.png_b64 = _png_b64()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = directory.name
        self.source = Path(self.tmp) / "ref.png"
        Image.new("RGB", (8, 8), (200, 120, 40)).save(self.source)

    def _run_generate(self, response: SimpleNamespace, **kwargs: object) -> tuple[str, str]:
        buf = io.StringIO()
        with mock.patch.object(backend_openai.requests, "post", return_value=response), \
                contextlib.redirect_stdout(buf):
            path = backend_openai.generate(
                "clean studio diagram",
                output_dir=self.tmp,
                filename="out.png",
                max_retries=0,
                **kwargs,
            )
        return path, buf.getvalue()

    def test_generation_prints_request_id_and_usage(self) -> None:
        resp = _ok_response(
            {
                "data": [{"b64_json": self.png_b64}],
                "usage": {
                    "input_tokens": 153,
                    "input_tokens_details": {"text_tokens": 153, "image_tokens": 0},
                    "output_tokens": 948,
                    "total_tokens": 1101,
                },
            },
            headers={"X-Request-Id": "req_gen_001"},
        )
        path, stdout = self._run_generate(resp)
        self.assertTrue(Path(path).exists())
        self.assertIn("Request ID:   req_gen_001", stdout)
        self.assertIn("Usage:        text_in=153, image_in=0, out=948", stdout)

    def test_edit_prints_request_id_and_usage(self) -> None:
        resp = _ok_response(
            {
                "data": [{"b64_json": self.png_b64}],
                "usage": {
                    "input_tokens": 1300,
                    "input_tokens_details": {"text_tokens": 380, "image_tokens": 920},
                    "output_tokens": 948,
                    "total_tokens": 2248,
                },
            },
            headers={"x-request-id": "req_edit_002"},
        )
        path, stdout = self._run_generate(resp, reference_image=str(self.source))
        self.assertTrue(Path(path).exists())
        self.assertIn("Request ID:   req_edit_002", stdout)
        self.assertIn("Usage:        text_in=380, image_in=920, out=948", stdout)

    def test_non_ascii_request_id_on_strict_ascii_stdout_does_not_retry(self) -> None:
        for reference in (None, str(self.source)):
            with self.subTest(editing=reference is not None):
                resp = _ok_response(
                    {"data": [{"b64_json": self.png_b64}]},
                    headers={"x-request-id": "req_é_café"},
                )
                raw = io.BytesIO()
                strict_stdout = io.TextIOWrapper(raw, encoding="ascii", errors="strict")
                with mock.patch.object(backend_openai.requests, "post", return_value=resp) as post, \
                        contextlib.redirect_stdout(strict_stdout):
                    path = backend_openai.generate(
                        "clean studio diagram",
                        output_dir=self.tmp,
                        filename="ascii_safe.png",
                        reference_image=reference,
                        max_retries=2,
                    )
                strict_stdout.flush()
                text = raw.getvalue().decode("ascii")
                self.assertEqual(post.call_count, 1)
                self.assertTrue(Path(path).exists())
                self.assertIn("Request ID:   req_?_caf?", text)

    def test_non_ascii_request_id_on_error_still_retries_under_strict_ascii_stdout(self) -> None:
        for reference in (None, str(self.source)):
            with self.subTest(editing=reference is not None):
                first_err = _err_response(
                    500,
                    "temporary upstream error",
                    headers={"x-request-id": "req_é_retry"},
                )
                second_ok = _ok_response(
                    {"data": [{"b64_json": self.png_b64}]},
                    headers={"x-request-id": "req_ok_2"},
                )
                raw = io.BytesIO()
                strict_stdout = io.TextIOWrapper(raw, encoding="ascii", errors="strict")
                with mock.patch.object(
                    backend_openai.requests,
                    "post",
                    side_effect=[first_err, second_ok],
                ) as post, contextlib.redirect_stdout(strict_stdout):
                    path = backend_openai.generate(
                        "clean studio diagram",
                        output_dir=self.tmp,
                        filename="retry_ascii_safe.png",
                        reference_image=reference,
                        max_retries=1,
                    )
                strict_stdout.flush()
                text = raw.getvalue().decode("ascii")
                self.assertEqual(post.call_count, 2)
                self.assertTrue(Path(path).exists())
                self.assertIn("[request_id=req_?_retry]", text)
                self.assertIn("Request ID:   req_ok_2", text)

    def test_non_ascii_request_id_on_401_exits_cleanly_in_cli_and_persists_in_manifest(self) -> None:
        unauth = _err_response(
            401,
            '{"error": {"message": "invalid api key"}}',
            headers={"x-request-id": "req_café"},
        )

        # Single-image CLI exits with code 1 without UnicodeEncodeError.
        raw_cli = io.BytesIO()
        strict_cli = io.TextIOWrapper(raw_cli, encoding="ascii", errors="strict")
        with mock.patch.dict(
            os.environ,
            {"IMAGE_BACKEND": "openai", "OPENAI_API_KEY": "unused-test-placeholder"},
            clear=True,
        ), mock.patch.object(image_gen, "_load_image_env_file"), \
                mock.patch.object(backend_openai.requests, "post", return_value=unauth) as post, \
                mock.patch.object(sys, "argv", ["image_gen.py", "clean diagram", "-o", self.tmp]), \
                contextlib.redirect_stdout(strict_cli):
            with self.assertRaises(SystemExit) as exited:
                image_gen.main()
        strict_cli.flush()
        cli_text = raw_cli.getvalue().decode("ascii")
        self.assertEqual(exited.exception.code, 1)
        self.assertEqual(post.call_count, 1)
        self.assertIn("[request_id=req_caf?]", cli_text)

        # Manifest CLI writes Failed status and preserves verbatim req_café in last_error.
        manifest_path = Path(self.tmp) / "image_prompts.json"
        manifest = {
            "items": [
                {
                    "filename": "slide1.png",
                    "prompt": "clean diagram",
                    "aspect_ratio": "16:9",
                    "status": "Pending",
                    "page_role": "local",
                    "text_policy": "none",
                }
            ]
        }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        raw_mf = io.BytesIO()
        strict_mf = io.TextIOWrapper(raw_mf, encoding="ascii", errors="strict")
        with mock.patch.dict(
            os.environ,
            {"IMAGE_BACKEND": "openai", "OPENAI_API_KEY": "unused-test-placeholder"},
            clear=True,
        ), mock.patch.object(image_gen, "_load_image_env_file"), \
                mock.patch.object(backend_openai.requests, "post", return_value=unauth) as post, \
                mock.patch.object(
                    sys,
                    "argv",
                    ["image_gen.py", "--manifest", str(manifest_path), "--concurrency", "1"],
                ), contextlib.redirect_stdout(strict_mf):
            with self.assertRaises(SystemExit) as mf_exited:
                image_gen.main()
        strict_mf.flush()
        mf_text = raw_mf.getvalue().decode("ascii")
        self.assertEqual(mf_exited.exception.code, 1)
        self.assertEqual(post.call_count, 1)
        self.assertIn("[request_id=req_caf?]", mf_text)
        saved = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["items"][0]["status"], "Failed")
        self.assertIn("[request_id=req_café]", saved["items"][0]["last_error"])

    def test_compatible_endpoints_missing_or_partial_fields_still_save(self) -> None:
        cases = (
            ("no_headers_no_usage", {"data": [{"b64_json": self.png_b64}]}, True, None),
            ("malformed_usage", {"data": [{"b64_json": self.png_b64}], "usage": "n/a"}, False, None),
            (
                "bool_usage_ignored",
                {
                    "data": [{"b64_json": self.png_b64}],
                    "usage": {"input_tokens": True, "output_tokens": False},
                },
                False,
                None,
            ),
            (
                "aggregate_input_and_output",
                {
                    "data": [{"b64_json": self.png_b64}],
                    "usage": {"input_tokens": 120, "output_tokens": 800, "total_tokens": 920},
                },
                False,
                "Usage:        in=120, out=800",
            ),
            (
                "output_and_total_without_input",
                {
                    "data": [{"b64_json": self.png_b64}],
                    "usage": {"output_tokens": 8, "total_tokens": 13},
                },
                False,
                "Usage:        out=8, total=13",
            ),
            (
                "total_only",
                {
                    "data": [{"b64_json": self.png_b64}],
                    "usage": {"total_tokens": 920},
                },
                False,
                "Usage:        total=920",
            ),
        )
        for name, payload, omit_headers, expected_usage in cases:
            for reference in (None, str(self.source)):
                with self.subTest(case=name, editing=reference is not None):
                    resp = _ok_response(payload, omit_headers=omit_headers)
                    path, stdout = self._run_generate(resp, reference_image=reference)
                    self.assertTrue(Path(path).exists())
                    self.assertNotIn("Request ID:", stdout)
                    if expected_usage is None:
                        self.assertNotIn("Usage:", stdout)
                    else:
                        self.assertIn(expected_usage, stdout)

    def test_http_errors_include_request_id_and_preserve_classification(self) -> None:
        for reference in (None, str(self.source)):
            with self.subTest(editing=reference is not None):
                bad_req = _err_response(
                    400,
                    '{"error": {"message": "bad prompt"}}',
                    headers={"x-request-id": "req_bad_400"},
                )
                with mock.patch.object(backend_openai.requests, "post", return_value=bad_req) as post, \
                        mock.patch("sys.stdout"):
                    with self.assertRaises(RuntimeError) as raised:
                        backend_openai.generate(
                            "p",
                            output_dir=self.tmp,
                            reference_image=reference,
                            max_retries=2,
                        )
                self.assertEqual(post.call_count, 1)
                self.assertIn("(400): [request_id=req_bad_400]", str(raised.exception))
                self.assertTrue(backend_common.is_permanent_error(raised.exception))

        # Empty body with request_id produces no trailing whitespace through generate().
        empty_err = _err_response(502, "", headers={"x-request-id": "req_empty_502"})
        with mock.patch.object(backend_openai.requests, "post", return_value=empty_err), \
                mock.patch("sys.stdout"):
            with self.assertRaises(RuntimeError) as raised:
                backend_openai.generate("p", output_dir=self.tmp, max_retries=0)
        self.assertTrue(
            str(raised.exception).endswith(
                "OpenAI image generation failed (502): [request_id=req_empty_502]"
            ),
            str(raised.exception),
        )

        # Rate-limit error keeps Retry-After intact alongside request_id through generate().
        limited = _err_response(
            429,
            '{"error": {"code": "rate_limit_exceeded"}}',
            headers={"x-request-id": "req_rl_1", "Retry-After": "17"},
        )
        with mock.patch.object(backend_openai.requests, "post", return_value=limited), \
                mock.patch("sys.stdout"):
            with self.assertRaises(RuntimeError) as raised:
                backend_openai.generate("p", output_dir=self.tmp, max_retries=0)
        self.assertIn("(429): [request_id=req_rl_1]", str(raised.exception))
        self.assertEqual(backend_common.retry_after_seconds(raised.exception), 17)
        self.assertTrue(backend_common.is_rate_limit_error(raised.exception))

    def test_request_id_never_alters_body_or_error_classification(self) -> None:
        # 1) A 500 error whose x-request-id contains '429', 'quota', or 'forbidden'
        #    must stay a plain retryable 500, even when wrapped.
        tricky = _err_response(
            500,
            "internal server error",
            headers={"x-request-id": "req_429_quota_forbidden_xyz"},
        )
        with mock.patch.object(backend_openai.requests, "post", return_value=tricky) as post, \
                mock.patch("sys.stdout"):
            with self.assertRaises(RuntimeError) as raised:
                backend_openai.generate("p", output_dir=self.tmp, max_retries=1)
        self.assertEqual(post.call_count, 2)
        self.assertIn("[request_id=req_429_quota_forbidden_xyz]", str(raised.exception))
        self.assertFalse(backend_common.is_global_permanent_error(raised.exception))
        self.assertFalse(backend_common.is_permanent_error(raised.exception))
        self.assertFalse(backend_common.is_rate_limit_error(raised.exception))

        # 2) A response body containing literal "[request_id=q]" must not be
        #    rewritten by stripping the tag when x-request-id is "q".
        splice_err = _err_response(
            500,
            "invalid [request_id=q]api key",
            headers={"x-request-id": "q"},
        )
        with mock.patch.object(backend_openai.requests, "post", return_value=splice_err) as post, \
                mock.patch("sys.stdout"):
            with self.assertRaises(RuntimeError) as raised:
                backend_openai.generate("p", output_dir=self.tmp, max_retries=1)
        self.assertEqual(post.call_count, 2)
        self.assertFalse(backend_common.is_global_permanent_error(raised.exception))
        self.assertFalse(backend_common.is_permanent_error(raised.exception))

        # 3) A subsequent generate() called inside an except block handling a
        #    previous request-id 500 must not inherit the old classification
        #    through implicit __context__.
        prior_500 = _err_response(500, "upstream 500", headers={"x-request-id": "req_old_500"})
        fresh_401 = _err_response(401, "invalid key")
        with mock.patch.object(
            backend_openai.requests,
            "post",
            side_effect=[prior_500, fresh_401],
        ) as post, mock.patch("sys.stdout"):
            try:
                backend_openai.generate("p1", output_dir=self.tmp, max_retries=0)
            except RuntimeError:
                with self.assertRaises(RuntimeError) as second_raised:
                    backend_openai.generate("p2", output_dir=self.tmp, max_retries=1)
        self.assertEqual(post.call_count, 2)
        self.assertTrue(backend_common.is_global_permanent_error(second_raised.exception))
        self.assertTrue(backend_common.is_permanent_error(second_raised.exception))

    def test_invalid_json_and_empty_data_include_request_id_without_misclassification(self) -> None:
        def _bad_json() -> dict:
            raise ValueError("not json")

        tricky_id = "req_(400):_insufficient_quota_429"
        bad_json_resp = SimpleNamespace(
            ok=True,
            status_code=200,
            json=_bad_json,
            headers=requests.structures.CaseInsensitiveDict({"x-request-id": tricky_id}),
        )
        empty_data_resp = _ok_response(
            {"data": []},
            headers={"x-request-id": tricky_id},
        )
        for label, resp in (("invalid_json", bad_json_resp), ("empty_data", empty_data_resp)):
            for reference in (None, str(self.source)):
                with self.subTest(case=label, editing=reference is not None):
                    with mock.patch.object(backend_openai.requests, "post", return_value=resp) as post, \
                            mock.patch("sys.stdout"):
                        with self.assertRaises(RuntimeError) as raised:
                            backend_openai.generate(
                                "p",
                                output_dir=self.tmp,
                                reference_image=reference,
                                max_retries=1,
                            )
                    self.assertEqual(post.call_count, 2)
                    self.assertIn(f"[request_id={tricky_id}]", str(raised.exception))
                    self.assertFalse(backend_common.is_global_permanent_error(raised.exception))
                    self.assertFalse(backend_common.is_permanent_error(raised.exception))
                    self.assertFalse(backend_common.is_rate_limit_error(raised.exception))

    def test_reference_image_validation_rejects_non_image_and_directory_without_retrying(self) -> None:
        json_ref = Path(self.tmp) / "image_prompts.json"
        json_ref.write_text('{"items": []}\n', encoding="utf-8")
        fake_png = Path(self.tmp) / "fake.png"
        fake_png.write_text("not png bytes", encoding="utf-8")
        empty_png = Path(self.tmp) / "empty.png"
        empty_png.write_bytes(b"")
        subdir = Path(self.tmp) / "subdir"
        subdir.mkdir()

        with mock.patch.object(backend_openai.requests, "post") as post:
            for bad_ref in (json_ref, fake_png, empty_png):
                with self.subTest(ref=bad_ref.name):
                    with self.assertRaisesRegex(ValueError, "must be an image file"):
                        backend_openai.generate(
                            "edit",
                            output_dir=self.tmp,
                            reference_image=str(bad_ref),
                            max_retries=2,
                        )
            for missing_ref in (subdir, Path(self.tmp) / "missing.png"):
                with self.subTest(ref=missing_ref.name):
                    with self.assertRaises(FileNotFoundError):
                        backend_openai.generate(
                            "edit",
                            output_dir=self.tmp,
                            reference_image=str(missing_ref),
                            max_retries=2,
                        )
        post.assert_not_called()
