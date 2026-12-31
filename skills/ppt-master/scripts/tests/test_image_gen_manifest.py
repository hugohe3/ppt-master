#!/usr/bin/env python3
"""Regression tests for manifest-driven image generation output names."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import image_gen  # noqa: E402
from image_backends import backend_common  # noqa: E402


class ManifestStatusTests(unittest.TestCase):
    def test_missing_status_offers_an_example_without_modifying_the_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "image_prompts.json"
            original = json.dumps({"items": [{"filename": "lake.jpg", "prompt": "Lake", "aspect_ratio": "3:2"}]})
            path.write_text(original, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r'''missing required field 'status'.*"status": "Pending"'''):
                image_gen.load_manifest(str(path))
            self.assertEqual(path.read_text(encoding="utf-8"), original)


class ManifestOutputNameTests(unittest.TestCase):
    def test_dotted_filenames_do_not_overwrite_each_other(self) -> None:
        from PIL import Image

        def generate(**kwargs: object) -> str:
            path = backend_common.resolve_output_path(
                str(kwargs["prompt"]), str(kwargs["output_dir"]), str(kwargs["filename"])
            )
            Image.new("RGB", (8, 8), str(kwargs["prompt"])).save(path, format="PNG")
            return path

        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "image_prompts.json"
            items = [
                {"filename": name, "prompt": color, "aspect_ratio": "1:1", "status": "Pending",
                 "page_role": "local", "text_policy": "none"}
                for name, color in (("hero.png", "red"), ("hero.v2.png", "blue"))
            ]
            manifest_path.write_text(json.dumps({"items": items}), encoding="utf-8")
            manifest = image_gen.load_manifest(str(manifest_path))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                image_gen._run_manifest(
                    manifest, str(manifest_path), SimpleNamespace(generate=generate),
                    initial_concurrency=1, image_size="1K", output_dir=tmp, model=None,
                )
            with Image.open(Path(tmp) / "hero.png") as first, \
                    Image.open(Path(tmp) / "hero.v2.png") as second:
                self.assertEqual(first.getpixel((0, 0)), (255, 0, 0))
                self.assertEqual(second.getpixel((0, 0)), (0, 0, 255))


class ManifestInterruptTests(unittest.TestCase):
    def test_in_flight_success_is_persisted_when_the_main_thread_is_interrupted(self) -> None:
        from PIL import Image

        def generate(**kwargs: object) -> str:
            time.sleep(0.2)
            path = backend_common.resolve_output_path(
                str(kwargs["prompt"]), str(kwargs["output_dir"]), str(kwargs["filename"])
            )
            Image.new("RGB", (8, 8), "red").save(path, format="PNG")
            return path

        def interrupted(*args: object, **kwargs: object):
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "image_prompts.json"
            items = [
                {"filename": name, "prompt": "red", "aspect_ratio": "1:1", "status": "Pending",
                 "page_role": "local", "text_policy": "none"}
                for name in ("a.png", "b.png")
            ]
            manifest_path.write_text(json.dumps({"items": items}), encoding="utf-8")
            manifest = image_gen.load_manifest(str(manifest_path))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                    mock.patch("concurrent.futures.as_completed", interrupted), \
                    self.assertRaises(KeyboardInterrupt):
                image_gen._run_manifest(
                    manifest, str(manifest_path), SimpleNamespace(generate=generate),
                    initial_concurrency=2, image_size="1K", output_dir=tmp, model=None,
                )
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual([item["status"] for item in saved["items"]], ["Generated", "Generated"])



class ManifestRetryAfterTests(unittest.TestCase):
    def test_rate_limited_batch_waits_for_server_retry_after(self) -> None:
        from unittest import mock

        import requests
        from PIL import Image

        calls: dict[str, int] = {}

        def generate(**kwargs: object) -> str:
            name = str(kwargs["filename"])
            calls[name] = calls.get(name, 0) + 1
            if name == "a.png" and calls[name] == 1:
                headers = requests.structures.CaseInsensitiveDict({"Retry-After": "37"})
                cause = backend_common.http_error(
                    SimpleNamespace(status_code=429, text="rate limit", headers=headers),
                    "OpenAI image generation",
                )
                raise RuntimeError(f"Failed after 4 attempts. Last error: {cause}") from cause
            path = Path(str(kwargs["output_dir"])) / name
            Image.new("RGB", (8, 8)).save(path, format="PNG")
            return str(path)

        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "image_prompts.json"
            items = [
                {"filename": name, "prompt": "p", "aspect_ratio": "1:1", "status": "Pending",
                 "page_role": "local", "text_policy": "none"}
                for name in ("a.png", "b.png")
            ]
            manifest_path.write_text(json.dumps({"items": items}), encoding="utf-8")
            manifest = image_gen.load_manifest(str(manifest_path))
            with mock.patch.object(image_gen.time, "sleep") as sleep, \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                image_gen._run_manifest(
                    manifest, str(manifest_path), SimpleNamespace(generate=generate),
                    initial_concurrency=2, image_size="1K", output_dir=tmp, model=None,
                )
            self.assertIn(mock.call(37), sleep.call_args_list)
            self.assertEqual([item["status"] for item in manifest["items"]], ["Generated", "Generated"])

    def test_retry_after_beyond_the_cap_stops_the_run_instead_of_sleeping(self) -> None:
        from unittest import mock

        import requests
        from PIL import Image

        def generate(**kwargs: object) -> str:
            name = str(kwargs["filename"])
            if name == "a.png":
                headers = requests.structures.CaseInsensitiveDict({"Retry-After": str(10**20)})
                cause = backend_common.http_error(
                    SimpleNamespace(status_code=429, text="rate limit", headers=headers),
                    "OpenAI image generation",
                )
                raise RuntimeError(f"Failed after 4 attempts. Last error: {cause}") from cause
            path = Path(str(kwargs["output_dir"])) / name
            Image.new("RGB", (8, 8)).save(path, format="PNG")
            return str(path)

        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "image_prompts.json"
            items = [
                {"filename": name, "prompt": "p", "aspect_ratio": "1:1", "status": "Pending",
                 "page_role": "local", "text_policy": "none"}
                for name in ("a.png", "b.png", "c.png")
            ]
            manifest_path.write_text(json.dumps({"items": items}), encoding="utf-8")
            manifest = image_gen.load_manifest(str(manifest_path))
            with mock.patch.object(image_gen.time, "sleep") as sleep, \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                result = image_gen._run_manifest(
                    manifest, str(manifest_path), SimpleNamespace(generate=generate),
                    initial_concurrency=2, image_size="1K", output_dir=tmp, model=None,
                )
            sleep.assert_not_called()
            self.assertEqual(result, (1, 0, 0))
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))
            statuses = {item["filename"]: item["status"] for item in saved["items"]}
            self.assertEqual(statuses, {"a.png": "Pending", "b.png": "Generated", "c.png": "Pending"})

            argv = ["image_gen.py", "--manifest", str(manifest_path), "--backend", "openai"]
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(image_gen, "_load_image_env_file"), \
                    mock.patch.object(image_gen, "_validate_runtime_config"), \
                    mock.patch.object(image_gen, "_resolve_backend",
                                      return_value=(SimpleNamespace(generate=generate), "openai")), \
                    mock.patch.object(image_gen.time, "sleep"), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    image_gen.main()
            self.assertEqual(stopped.exception.code, 1)


class ManifestRateLimitOwnershipTests(unittest.TestCase):
    def _always_rate_limited(self, calls: list[str]):
        def request(api_key: str, prompt: str, *args: object) -> str:
            calls.append(prompt)
            raise backend_common.http_error(
                SimpleNamespace(status_code=429, text="rate limit", headers={}),
                "OpenAI image generation",
            )
        return request

    def test_manifest_backends_hand_rate_limits_to_the_runner(self) -> None:
        from image_backends import backend_openai

        calls: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "image_prompts.json"
            items = [
                {"filename": name, "prompt": name, "aspect_ratio": "1:1", "status": "Pending",
                 "page_role": "local", "text_policy": "none"}
                for name in ("a.png", "b.png", "c.png")
            ]
            manifest_path.write_text(json.dumps({"items": items}), encoding="utf-8")
            manifest = image_gen.load_manifest(str(manifest_path))
            with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "test"}), \
                    mock.patch.object(backend_openai, "_generate_image", self._always_rate_limited(calls)), \
                    mock.patch("time.sleep") as sleep, \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                image_gen._run_manifest(
                    manifest, str(manifest_path), backend_openai,
                    initial_concurrency=3, image_size="1K", output_dir=tmp, model=None,
                )
            # One request per item, then one serial request that stops the run.
            self.assertEqual(len(calls), 4)
            self.assertEqual(sleep.call_args_list, [mock.call(10)])
            self.assertEqual(
                sorted(item["status"] for item in manifest["items"]),
                ["Failed", "Pending", "Pending"],
            )

    def test_single_image_mode_keeps_backend_rate_limit_retries(self) -> None:
        from image_backends import backend_openai

        calls: list[str] = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict("os.environ", {"OPENAI_API_KEY": "test"}), \
                mock.patch.object(backend_openai, "_generate_image", self._always_rate_limited(calls)), \
                mock.patch.object(backend_openai.time, "sleep"), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError):
                backend_openai.generate("p", output_dir=tmp, filename="x")
        self.assertEqual(len(calls), backend_common.MAX_RETRIES + 1)


def _two_frame_gif_bytes() -> bytes:
    from PIL import Image

    first = Image.new("P", (8, 8), 0)
    second = Image.new("P", (8, 8), 0)
    palette = [0, 0, 0, 255, 0, 0, 0, 255, 0] + [0] * (768 - 9)
    for frame in (first, second):
        frame.putpalette(palette)
    first.putpixel((1, 1), 1)
    second.putpixel((6, 6), 2)
    buf = io.BytesIO()
    first.save(
        buf, format="GIF", save_all=True, append_images=[second],
        duration=180, loop=0, transparency=0, disposal=2,
    )
    first.close()
    second.close()
    return buf.getvalue()


def _png_bytes(rgba: tuple[int, int, int, int] = (200, 100, 40, 255)) -> bytes:
    from PIL import Image

    im = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    im.putpixel((4, 4), rgba)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    im.close()
    return buf.getvalue()


class ManifestPerItemOptionsTests(unittest.TestCase):
    def _write_manifest(self, root: Path, items: list[dict]) -> Path:
        path = root / "image_prompts.json"
        path.write_text(json.dumps({"items": items}), encoding="utf-8")
        return path

    def test_manifest_rejects_single_image_options_before_loading_config_or_rows(self) -> None:
        for options, field in (
            (["lake"], "prompt"),
            (["--filename", "a.png"], "filename"),
            (["-f", "a.png"], "filename"),
            (["--aspect_ratio", "1:1"], "aspect_ratio"),
            (["--aspect-ratio=4:3"], "aspect_ratio"),
            (["--ref", "source.png"], "reference-image"),
            (["--prompt", "lake"], "--prompt"),
        ):
            argv = ["image_gen.py", "--manifest", "image_prompts.json", *options]
            with (
                self.subTest(options=options),
                mock.patch.object(sys, "argv", argv),
                mock.patch.object(image_gen, "load_manifest") as load,
                mock.patch.object(image_gen, "_resolve_backend") as resolve,
                contextlib.redirect_stderr(io.StringIO()) as error,
                self.assertRaises(SystemExit) as exc,
            ):
                image_gen.main()
            self.assertEqual(exc.exception.code, 2)
            self.assertIn(field, error.getvalue().splitlines()[-1])
            load.assert_not_called()
            resolve.assert_not_called()

    def test_size_and_ratio_aliases_keep_single_and_batch_semantics(self) -> None:
        backend = SimpleNamespace(generate=mock.Mock())
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(image_gen, "_load_image_env_file"),
            mock.patch.object(image_gen, "_validate_runtime_config"),
            mock.patch.object(image_gen, "_resolve_backend", return_value=(backend, "openai")),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            for ratio, size in (("--aspect-ratio", "--image-size"), ("--aspect_ratio", "--image_size")):
                argv = ["image_gen.py", "lake", ratio, "4:3", size, "2K"]
                with self.subTest(ratio=ratio), mock.patch.object(sys, "argv", argv):
                    image_gen.main()
                    self.assertEqual(backend.generate.call_args.kwargs["aspect_ratio"], "4:3")
                    self.assertEqual(backend.generate.call_args.kwargs["image_size"], "2K")
            path = self._write_manifest(Path(tmp), [{
                "filename": "lake.png", "prompt": "lake", "aspect_ratio": "1:1",
                "status": "Generated", "page_role": "local", "text_policy": "none",
            }])
            argv = ["image_gen.py", "--manifest", str(path), "--image-size", "2K", "--model", "example"]
            with (
                mock.patch.object(sys, "argv", argv),
                mock.patch.object(image_gen, "_run_manifest", return_value=(0, 0, 1)) as run,
                self.assertRaises(SystemExit) as exc,
            ):
                image_gen.main()
            self.assertEqual(exc.exception.code, 0)
            self.assertEqual(run.call_args.kwargs["image_size"], "2K")
            self.assertEqual(run.call_args.kwargs["model"], "example")

    def test_slice_grid_accepts_multiplication_sign_and_checks_cell_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            row = {
                "filename": "sheet.png", "prompt": "icons", "aspect_ratio": "3:2",
                "status": "Pending", "page_role": "local", "text_policy": "none",
                "slice_names": "a,b,c,d,e,f",
            }
            for grid in ("2x3", "2X3", "2×3", "2 × 3"):
                with self.subTest(grid=grid):
                    path = self._write_manifest(Path(tmp), [dict(row, slice_grid=grid)])
                    self.assertEqual(image_gen.load_manifest(str(path))["items"][0]["slice_grid"], grid)
            path = self._write_manifest(Path(tmp), [dict(row, slice_grid="2×4")])
            with self.assertRaisesRegex(ValueError, r"requires 8 \(2 rows x 4 columns\)"):
                image_gen.load_manifest(str(path))
            path = self._write_manifest(Path(tmp), [dict(row, slice_grid="six")])
            with self.assertRaisesRegex(ValueError, r"ROWSxCOLS \(2x3 = 2 rows x 3 columns\)"):
                image_gen.load_manifest(str(path))

    def test_load_manifest_rejects_invalid_background_gif_and_reference_fields(self) -> None:
        base = {
            "filename": "item.png", "prompt": "p", "aspect_ratio": "1:1",
            "status": "Pending", "page_role": "local", "text_policy": "none",
        }
        invalid_cases: list[tuple[str, list[dict], str]] = [
            ("bad_bg", [{**base, "background": "clear"}], "background"),
            ("transparent_jpg", [{**base, "filename": "a.jpg", "background": "transparent"}], "transparent"),
            ("gif_frames_low", [{**base, "filename": "a.gif", "gif_frames": 1}], "gif_frames"),
            ("gif_frames_bool", [{**base, "filename": "a.gif", "gif_frames": True}], "gif_frames"),
            ("gif_non_gif_ext", [{**base, "filename": "a.png", "gif_frames": 9}], ".gif"),
            ("gif_ms_without_frames", [{**base, "gif_frame_ms": 200}], "requires 'gif_frames'"),
            ("gif_ms_zero", [{**base, "filename": "a.gif", "gif_frames": 9, "gif_frame_ms": 0}], "gif_frame_ms"),
            ("gif_with_slice", [{**base, "filename": "a.gif", "gif_frames": 9, "slice_grid": "1x2", "slice_names": "x,y"}], "slice_grid"),
            ("ref_path_sep", [{**base, "reference_image": "../a.jpg"}], "bare filename"),
            ("ref_self", [{**base, "reference_image": "item.png"}], "own filename"),
            ("ref_cycle", [
                {**base, "filename": "a.png", "reference_image": "b.png"},
                {**base, "filename": "b.png", "reference_image": "a.png"},
            ], "cyclic reference_image"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for label, items, pattern in invalid_cases:
                with self.subTest(case=label):
                    manifest_path = self._write_manifest(root, items)
                    with self.assertRaisesRegex(ValueError, pattern):
                        image_gen.load_manifest(str(manifest_path))

    def test_mixed_manifest_runs_waves_and_forwards_openai_options(self) -> None:
        import base64
        from PIL import Image
        from image_backends import backend_openai

        gif_b64 = base64.b64encode(_two_frame_gif_bytes()).decode("ascii")
        png_b64 = base64.b64encode(_png_bytes()).decode("ascii")
        recorded_requests: list[tuple[str, dict]] = []

        def fake_post(url: str, *, headers=None, json=None, data=None, files=None, timeout=None):
            payload = dict(json) if json is not None else dict(data)
            recorded_requests.append((url, payload))
            is_gif = payload.get("output_format") == "gif"
            b64 = gif_b64 if is_gif else png_b64
            return SimpleNamespace(ok=True, json=lambda b64=b64: {"data": [{"b64_json": b64}]})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items = [
                # Dependent edit GIF listed BEFORE its producer to prove wave ordering.
                {
                    "filename": "scene_loop.gif", "prompt": "animate steam",
                    "aspect_ratio": "16:9", "status": "Pending",
                    "page_role": "hero_page", "text_policy": "none",
                    "reference_image": "scene_base.jpg",
                    "gif_frames": 9, "gif_frame_ms": 180,
                },
                {
                    "filename": "scene_base.jpg", "prompt": "static vent",
                    "aspect_ratio": "16:9", "status": "Pending",
                    "page_role": "hero_page", "text_policy": "none",
                    "background": "opaque",
                },
                {
                    "filename": "cutout_part.png", "prompt": "isolated gear",
                    "aspect_ratio": "1:1", "status": "Pending",
                    "page_role": "local", "text_policy": "none",
                    "background": "transparent",
                },
                {
                    "filename": "spark_alpha.gif", "prompt": "rising sparks",
                    "aspect_ratio": "1:1", "status": "Pending",
                    "page_role": "local", "text_policy": "none",
                    "background": "transparent", "gif_frames": 8,
                },
            ]
            manifest_path = self._write_manifest(root, items)
            manifest = image_gen.load_manifest(str(manifest_path))

            md = image_gen.render_manifest_md(manifest)
            self.assertIn("| Background | transparent |", md)
            self.assertIn("| Reference image | scene_base.jpg |", md)
            self.assertIn("| GIF frames | 9 |", md)
            self.assertIn("| GIF frame ms | 180 |", md)

            # Even with OPENAI_BACKGROUND=transparent in env, opaque item overrides it.
            with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "test", "OPENAI_BACKGROUND": "transparent"}, clear=True), \
                    mock.patch.object(backend_openai.requests, "post", side_effect=fake_post), \
                    mock.patch.object(image_gen.time, "sleep"), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                ok, failed, skipped = image_gen._run_manifest(
                    manifest, str(manifest_path), backend_openai,
                    initial_concurrency=3, image_size="1K", output_dir=str(root), model=None,
                )

            self.assertEqual((ok, failed, skipped), (4, 0, 0))
            # scene_loop.gif must run after scene_base.jpg (4th call, hitting /images/edits).
            self.assertEqual(len(recorded_requests), 4)
            self.assertTrue(recorded_requests[-1][0].endswith("/images/edits"))
            self.assertEqual(recorded_requests[-1][1]["frame_count"], 9)
            self.assertEqual(recorded_requests[-1][1]["frame_duration_ms"], 180)
            by_prompt = {payload["prompt"]: (url, payload) for url, payload in recorded_requests}
            self.assertEqual(by_prompt["static vent"][1]["background"], "opaque")
            self.assertEqual(by_prompt["isolated gear"][1]["background"], "transparent")
            self.assertEqual(by_prompt["rising sparks"][1]["background"], "transparent")
            self.assertEqual(by_prompt["rising sparks"][1]["output_format"], "gif")
            self.assertEqual(by_prompt["rising sparks"][1]["frame_count"], 8)

            # Both GIF files survive verbatim as multi-frame animations.
            for gif_name in ("scene_loop.gif", "spark_alpha.gif"):
                with Image.open(root / gif_name) as im:
                    self.assertTrue(getattr(im, "is_animated", False))
                    self.assertEqual(getattr(im, "n_frames", 1), 2)

    def test_failed_reference_producer_cascades_without_calling_backend(self) -> None:
        calls: list[str] = []

        def generate(**kwargs: object) -> str:
            calls.append(str(kwargs["filename"]))
            raise ValueError("simulated bad prompt")

        backend = SimpleNamespace(
            generate=generate,
            SUPPORTS_REFERENCE_IMAGE=True,
            SUPPORTS_GIF=True,
            SUPPORTS_BACKGROUND=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items = [
                {
                    "filename": "base.jpg", "prompt": "p", "aspect_ratio": "1:1",
                    "status": "Pending", "page_role": "local", "text_policy": "none",
                },
                {
                    "filename": "hop1.png", "prompt": "edit1", "aspect_ratio": "1:1",
                    "status": "Pending", "page_role": "local", "text_policy": "none",
                    "reference_image": "base.jpg",
                },
                {
                    "filename": "hop2.gif", "prompt": "edit2", "aspect_ratio": "1:1",
                    "status": "Pending", "page_role": "local", "text_policy": "none",
                    "reference_image": "hop1.png", "gif_frames": 8,
                },
            ]
            manifest_path = self._write_manifest(root, items)
            manifest = image_gen.load_manifest(str(manifest_path))
            with mock.patch.object(image_gen.time, "sleep"), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                ok, failed, skipped = image_gen._run_manifest(
                    manifest, str(manifest_path), backend,
                    initial_concurrency=3, image_size="1K", output_dir=str(root), model=None,
                )
            self.assertEqual(calls, ["base.jpg"])
            self.assertEqual((ok, failed, skipped), (0, 3, 0))
            self.assertIn("source item failed", manifest["items"][1]["last_error"])
            self.assertIn("source item failed", manifest["items"][2]["last_error"])

    def test_unsupported_backend_fails_only_items_using_unsupported_options(self) -> None:
        from PIL import Image

        def generate(**kwargs: object) -> str:
            path = Path(str(kwargs["output_dir"])) / str(kwargs["filename"])
            Image.new("RGB", (8, 8), "blue").save(path, format="JPEG")
            return str(path)

        plain_backend = SimpleNamespace(generate=generate)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items = [
                {
                    "filename": "plain.jpg", "prompt": "p", "aspect_ratio": "1:1",
                    "status": "Pending", "page_role": "local", "text_policy": "none",
                },
                {
                    "filename": "cutout.png", "prompt": "p", "aspect_ratio": "1:1",
                    "status": "Pending", "page_role": "local", "text_policy": "none",
                    "background": "transparent",
                },
                {
                    "filename": "loop.gif", "prompt": "p", "aspect_ratio": "1:1",
                    "status": "Pending", "page_role": "local", "text_policy": "none",
                    "gif_frames": 8,
                },
            ]
            manifest_path = self._write_manifest(root, items)
            manifest = image_gen.load_manifest(str(manifest_path))
            with mock.patch.object(image_gen.time, "sleep"), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                ok, failed, skipped = image_gen._run_manifest(
                    manifest, str(manifest_path), plain_backend,
                    initial_concurrency=3, image_size="1K", output_dir=str(root), model=None,
                )
            self.assertEqual((ok, failed, skipped), (1, 2, 0))
            self.assertEqual(manifest["items"][0]["status"], "Generated")
            self.assertEqual(manifest["items"][1]["status"], "Failed")
            self.assertIn("background", manifest["items"][1]["last_error"])
            self.assertEqual(manifest["items"][2]["status"], "Failed")
            self.assertIn("gif_frames", manifest["items"][2]["last_error"])

    def test_single_image_cli_background_flag_validation_and_forwarding(self) -> None:
        backend = SimpleNamespace(generate=mock.Mock(), SUPPORTS_BACKGROUND=True)
        out = io.StringIO()
        with mock.patch.dict("os.environ", {}, clear=True), \
                mock.patch.object(image_gen, "_load_image_env_file"), \
                mock.patch.object(image_gen, "_resolve_backend", return_value=(backend, "openai")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            with mock.patch.object(sys, "argv", ["image_gen.py", "gear", "--background", "transparent", "-f", "gear.png"]):
                image_gen.main()
            self.assertEqual(backend.generate.call_args.kwargs["background"], "transparent")

            backend.generate.reset_mock()
            for filename in ("gear.jpg", "gear.bmp"):
                with self.subTest(filename=filename):
                    argv = ["image_gen.py", "gear", "--background", "transparent", "-f", filename]
                    with mock.patch.object(sys, "argv", argv):
                        with self.assertRaises(SystemExit) as bad_ext:
                            image_gen.main()
                    self.assertEqual(bad_ext.exception.code, 2)
                    backend.generate.assert_not_called()

            with mock.patch.object(sys, "argv", ["image_gen.py", "--manifest", "m.json", "--background", "transparent"]):
                with self.assertRaises(SystemExit) as conflict:
                    image_gen.main()
            self.assertEqual(conflict.exception.code, 2)

    def test_manifest_rejects_non_image_reference_before_calling_backend(self) -> None:
        from PIL import Image

        calls: list[str] = []

        def generate(**kwargs: object) -> str:
            filename = str(kwargs["filename"])
            calls.append(filename)
            path = Path(str(kwargs["output_dir"])) / filename
            Image.new("RGB", (8, 8), "teal").save(path, format="PNG")
            return str(path)

        backend = SimpleNamespace(generate=generate, SUPPORTS_REFERENCE_IMAGE=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items = [
                {
                    "filename": "bad_edit.png", "prompt": "edit", "aspect_ratio": "1:1",
                    "status": "Pending", "page_role": "local", "text_policy": "none",
                    "reference_image": "notes.json",
                },
                {
                    "filename": "downstream.png", "prompt": "edit2", "aspect_ratio": "1:1",
                    "status": "Pending", "page_role": "local", "text_policy": "none",
                    "reference_image": "bad_edit.png",
                },
                {
                    "filename": "plain.png", "prompt": "plain", "aspect_ratio": "1:1",
                    "status": "Pending", "page_role": "local", "text_policy": "none",
                },
            ]
            (root / "notes.json").write_text("{}", encoding="utf-8")
            manifest_path = self._write_manifest(root, items)
            manifest = image_gen.load_manifest(str(manifest_path))
            with mock.patch.object(image_gen.time, "sleep"), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                ok, failed, skipped = image_gen._run_manifest(
                    manifest, str(manifest_path), backend,
                    initial_concurrency=3, image_size="1K", output_dir=str(root), model=None,
                )
            self.assertEqual(calls, ["plain.png"])
            self.assertEqual((ok, failed, skipped), (1, 2, 0))
            self.assertEqual(manifest["items"][0]["status"], "Failed")
            self.assertIn("must be an image file", manifest["items"][0]["last_error"])
            self.assertEqual(manifest["items"][1]["status"], "Failed")
            self.assertIn("source item failed", manifest["items"][1]["last_error"])
            self.assertEqual(manifest["items"][2]["status"], "Generated")

    def test_single_image_cli_reference_image_rejects_non_image_file(self) -> None:
        from PIL import Image

        backend = SimpleNamespace(generate=mock.Mock(), SUPPORTS_REFERENCE_IMAGE=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            json_ref = root / "image_prompts.json"
            json_ref.write_text('{"items": []}\n', encoding="utf-8")
            empty_ref = root / "empty.png"
            empty_ref.write_bytes(b"")
            good_ref = root / "good.png"
            Image.new("RGB", (8, 8), "coral").save(good_ref, format="PNG")

            out = io.StringIO()
            with mock.patch.dict("os.environ", {}, clear=True), \
                    mock.patch.object(image_gen, "_load_image_env_file"), \
                    mock.patch.object(image_gen, "_resolve_backend", return_value=(backend, "openai")), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                for bad_ref in (json_ref, empty_ref):
                    with self.subTest(ref=bad_ref.name):
                        argv = ["image_gen.py", "recolor", "--reference-image", str(bad_ref)]
                        with mock.patch.object(sys, "argv", argv):
                            with self.assertRaises(SystemExit) as cm:
                                image_gen.main()
                        self.assertEqual(cm.exception.code, 2)
                        backend.generate.assert_not_called()

                with mock.patch.object(sys, "argv", ["image_gen.py", "recolor", "--reference-image", str(good_ref)]):
                    image_gen.main()
                self.assertEqual(backend.generate.call_args.kwargs["reference_image"], str(good_ref))


class ManifestBomTests(unittest.TestCase):
    def test_load_manifest_and_render_md_accept_utf8_bom_and_write_plain_utf8(self) -> None:
        item = {
            "filename": "item.png", "prompt": "a cat", "aspect_ratio": "1:1",
            "status": "Pending", "page_role": "local", "text_policy": "none",
        }
        payload = json.dumps({"items": [item]}, indent=2)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain_dir = root / "plain"
            bom_dir = root / "bom"
            plain_dir.mkdir()
            bom_dir.mkdir()
            plain = plain_dir / "image_prompts.json"
            with_bom = bom_dir / "image_prompts.json"
            plain.write_text(payload, encoding="utf-8")
            with_bom.write_text(payload, encoding="utf-8-sig")

            self.assertEqual(
                image_gen.load_manifest(str(with_bom)),
                image_gen.load_manifest(str(plain)),
            )

            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                with mock.patch.object(sys, "argv", ["image_gen.py", "--render-md", str(plain)]):
                    image_gen.main()
                with mock.patch.object(sys, "argv", ["image_gen.py", "--render-md", str(with_bom)]):
                    image_gen.main()

            plain_md = (plain_dir / "image_prompts.md").read_bytes()
            bom_md = (bom_dir / "image_prompts.md").read_bytes()
            self.assertEqual(bom_md, plain_md)
            self.assertFalse(bom_md.startswith(b"\xef\xbb\xbf"))
