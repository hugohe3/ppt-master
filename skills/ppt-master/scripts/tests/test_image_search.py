#!/usr/bin/env python3
"""Regression tests for image search, promotion and direct URL ingestion."""

from __future__ import annotations

import io
import json
import secrets
import socket
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import requests

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import image_search  # noqa: E402
from image_sources import provider_openverse, provider_pixabay, provider_wikimedia  # noqa: E402


class PixabayErrorTests(unittest.TestCase):
    def test_request_errors_redact_the_api_key_in_stderr_and_summary(self) -> None:
        api_key = secrets.token_urlsafe(24)
        url = f"{provider_pixabay.API_URL}?key={api_key}&q=forest"
        response = requests.Response()
        response.status_code = 429
        response.reason = "Too Many Requests"
        response.url = url

        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "forest.jpg"
            for outcome, diagnostic in (
                (response, "429 Client Error: Too Many Requests"),
                (requests.ConnectionError(f"Connection reset for '{url}'"), "Connection reset"),
            ):
                with (
                    self.subTest(diagnostic=diagnostic),
                    patch.object(provider_pixabay, "_require_api_key", return_value=api_key),
                    patch.object(provider_pixabay.requests, "get", side_effect=[outcome]),
                    redirect_stderr(io.StringIO()) as stderr,
                ):
                    result = image_search.search_and_download(
                        ["pixabay"],
                        image_search.ImageSearchRequest(query="forest"),
                        output_path=output_path,
                        strict_no_attribution=False,
                        provider_is_explicit=True,
                    )
                    self.assertEqual(result.failure_kind, image_search.SEARCH_FAILURE_RETRYABLE)
                    for message in (stderr.getvalue(), result.error):
                        self.assertIn("pixabay", message)
                        self.assertIn(diagnostic, message)
                        self.assertIn("key=REDACTED", message)
                        self.assertNotIn(api_key, message)


class WikimediaErrorTests(unittest.TestCase):
    @staticmethod
    def _response(code: str = "", status: int = 200) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response.url = provider_wikimedia.API_URL
        response.headers["Retry-After"] = "23"
        payload = {"error": {"code": code, "info": "Details"}} if code else {"query": {"pages": {}}}
        response.raw = io.BytesIO(json.dumps(payload).encode())
        return response

    def test_service_failure_stops_simplifications_and_explicit_variants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for code, status, reason in (
                ("cirrussearch-too-busy-error", 200, "temporarily busy"),
                ("maxlag", 200, "temporarily busy"),
                ("ratelimited", 200, "rate limited"),
                ("", 429, "rate limited"),
                ("badvalue", 200, "API error"),
            ):
                with (
                    self.subTest(code=code, status=status),
                    patch.object(requests, "get", return_value=self._response(code, status)) as get,
                    redirect_stderr(io.StringIO()) as stderr,
                ):
                    result = image_search.main([
                        "Mogao cave mural", "--query-variant", "Dunhuang", "--provider", "wikimedia",
                        "--filename", "mural.jpg", "-o", tmp,
                    ])
                    self.assertEqual(result, 1)
                    get.assert_called_once()
                    message = stderr.getvalue()
                    self.assertIn(code or "HTTP 429", message)
                    self.assertIn(reason, message)
                    self.assertNotIn("no candidate matched", message)
                    self.assertNotIn("Try a shorter query", message)
                    if code == "badvalue":
                        self.assertIn("Details", message)
                        self.assertNotIn("temporarily busy", message)
                    else:
                        self.assertIn("Retry-After: 23", message)

    def test_batch_keeps_busy_retryable_and_empty_results_manual(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "image_queries.json"
            rows = [{"filename": f"{query}.jpg", "query": query, "status": "Pending"} for query in ("A", "B")]
            path.write_text(json.dumps({"items": rows}), encoding="utf-8")
            with (
                patch.object(requests, "get", side_effect=[self._response(), self._response("maxlag")]),
                redirect_stderr(io.StringIO()),
                redirect_stdout(io.StringIO()) as stdout,
            ):
                result = image_search.main(["--batch", str(path), "--provider", "wikimedia", "--concurrency", "1"])
            self.assertEqual(result, 1)
            empty, busy = json.loads(path.read_text(encoding="utf-8"))["items"]
            self.assertEqual(empty["status"], "Needs-Manual")
            self.assertEqual(busy["status"], "Failed")
            for message in (busy["last_error"], stdout.getvalue()):
                self.assertIn("maxlag", message)
                self.assertIn("Retry-After: 23", message)

    def test_other_providers_still_run_when_wikimedia_is_busy(self) -> None:
        candidate = image_search.AssetCandidate(provider="openverse", title="Mural", license_tier="no-attribution")
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(requests, "get", return_value=self._response("ratelimited")),
            patch.object(provider_openverse, "search", return_value=[candidate]),
            patch.object(image_search, "_stage_validated_image", return_value=(Path(tmp) / "mural.jpg", (1600, 900))),
            redirect_stderr(io.StringIO()) as stderr,
        ):
            result = image_search.search_and_download(
                ["wikimedia", "openverse"], image_search.ImageSearchRequest(query="Mural"),
                output_path=Path(tmp) / "mural.jpg", strict_no_attribution=False,
            )
            self.assertIs(result.candidate, candidate)
            self.assertIn("ratelimited", stderr.getvalue())
            self.assertNotIn("no candidate matched", stderr.getvalue())


class DirectUrlTests(unittest.TestCase):
    IMAGE_URL = "https://images.example/257.jpg"
    SOURCE_PAGE = "https://museum.example/caves/257#painting"
    CC0_URL = "https://creativecommons.org/publicdomain/zero/1.0/"
    BY_URL = "https://creativecommons.org/licenses/by/4.0/"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "images"
        self.directory.mkdir()
        self.output = self.directory / "mural.jpg"
        self.sources = self.directory / "image_sources.json"
        self.queries = self.directory / "image_queries.json"
        self.errors = io.StringIO()
        addresses = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 0))]
        dns = patch.object(socket, "getaddrinfo", return_value=addresses)
        self.resolve = dns.start()
        self.addCleanup(dns.stop)
        transport = patch.object(requests.adapters.HTTPAdapter, "send", side_effect=self._respond)
        self.send = transport.start()
        self.addCleanup(transport.stop)
        self.headers = {"Content-Type": "image/jpeg"}
        self.body = self._photo((450, 353))

    @staticmethod
    def _photo(size: tuple[int, int], orientation: int = 1) -> bytes:
        from PIL import Image

        data = io.BytesIO()
        image = Image.new("RGB", size, "navy")
        exif = image.getexif()
        exif[274] = orientation
        image.save(data, "JPEG", exif=exif)
        return data.getvalue()

    def _respond(self, request, **kwargs) -> requests.Response:
        response = requests.Response()
        response.url = request.url
        response.request = request
        response.status_code = 302 if "Location" in self.headers else 200
        response.headers.update(self.headers)
        response.raw = io.BytesIO(self.body)
        return response

    def _fetch(self, *flags: str, url: str = IMAGE_URL) -> int:
        with redirect_stdout(io.StringIO()), redirect_stderr(self.errors):
            return image_search.main([
                "--from-url", url, "--filename", self.output.name, "-o", str(self.directory), *flags,
            ])

    def _item(self) -> dict:
        item, = json.loads(self.sources.read_text(encoding="utf-8"))["items"]
        return item

    def _write_queries(self, *rows: dict) -> None:
        self.queries.write_text(json.dumps({"items": rows}), encoding="utf-8")

    def _rows(self) -> list[dict]:
        return json.loads(self.queries.read_text(encoding="utf-8"))["items"]

    def _batch(self, *flags: str) -> int:
        with redirect_stdout(io.StringIO()), redirect_stderr(self.errors):
            return image_search.main(["--batch", str(self.queries), "--provider", "wikimedia", *flags])

    def test_batch_rejects_single_query_options_before_provider_search(self) -> None:
        row = {"filename": self.output.name, "query": "Mural", "status": "Pending"}
        self._write_queries(row)
        with patch.object(image_search, "run_search_manifest") as run, self.assertRaises(SystemExit) as exc:
            self._batch(
                "--require-terms", "Mogao", "--query-variant", "Dunhuang", "--orientation", "any",
                "--filename", "lake.jpg", "--purpose", "hero", "--slide", "02",
            )
        self.assertEqual(exc.exception.code, 2)
        message = self.errors.getvalue().splitlines()[-1]
        for field in ("required_terms", "query_variants", "orientation", "filename", "purpose", "slide"):
            self.assertIn(f"'{field}'", message)
        self.assertIn("--require-terms", message)
        self.assertIn("--query-variant", message)
        run.assert_not_called()
        self.assertEqual(self._rows(), [row])
        self.send.assert_not_called()

    def test_batch_dimensions_are_defaults_and_rows_can_override_them(self) -> None:
        self._write_queries({"filename": self.output.name, "query": "Mural", "status": "Pending", "min_height": 500})
        with patch.object(image_search, "_try_provider", return_value=([], None)) as provider:
            self._batch("--min-width", "850", "--min-height", "650")
        request = provider.call_args.args[1]
        self.assertEqual((request.min_width, request.min_height), (850, 500))
        self.send.assert_not_called()

    def test_direct_batch_rejects_search_only_options_before_download(self) -> None:
        row = {"filename": self.output.name, "query": "Mural", "status": "Pending"}
        self._write_queries(row)
        for options, hint in (
            (("--query-variant", "Dunhuang"), "query_variants"),
            (("--provider", "wikimedia"), "provider"),
            (("--candidate-page", "1"), "candidate_page"),
            (("--max-candidates", "8"), "provider searches"),
            (("--save-candidates",), "provider searches"),
            (("--concurrency", "1"), "provider searches"),
        ):
            with self.subTest(options=options), self.assertRaises(SystemExit) as exc:
                self._fetch("--batch", str(self.queries), *options)
            self.assertEqual(exc.exception.code, 2)
            message = self.errors.getvalue().splitlines()[-1]
            self.assertIn(options[0], message)
            self.assertIn(hint, message)
        self.assertEqual(self._rows(), [row])
        self.send.assert_not_called()

    def test_missing_status_suggests_pending_without_resetting_existing_rows(self) -> None:
        self._write_queries(
            {"filename": "lake.jpg", "query": "lake", "status": "Sourced"},
            {"filename": self.output.name, "query": "Mural"},
        )
        before = self.queries.read_bytes()
        self.assertEqual(self._batch(), 1)
        self.assertIn("items[1] missing required field 'status'", self.errors.getvalue())
        self.assertIn('Start new items with "status": "Pending"', self.errors.getvalue())
        self.assertEqual(self.queries.read_bytes(), before)
        self.send.assert_not_called()

    def test_explicit_referer_is_separate_from_manual_provenance_and_preserves_slide(self) -> None:
        prior = {"filename": self.output.name, "slide": "05", "required_terms": ["Mogao"]}
        self.sources.write_text(json.dumps({"items": [prior]}), encoding="utf-8")
        referer = "https://museum.example/viewer/"
        credit = "Dunhuang Academy, Mogao Cave 257"
        code = self._fetch(
            "--referer", referer, "--source-page", self.SOURCE_PAGE, "--attribution", credit,
            "--min-width", "400", "--min-height", "300",
        )
        self.assertEqual(code, 0, self.errors.getvalue())
        self.send.assert_called_once()
        request, = self.send.call_args.args
        self.assertEqual(request.url, self.IMAGE_URL)
        self.assertEqual(request.headers["Referer"], referer)
        self.assertEqual(request.headers["User-Agent"], image_search.USER_AGENT)
        item = self._item()
        self.assertEqual(item["source_page_url"], self.SOURCE_PAGE)
        self.assertEqual(item["download_url"], self.IMAGE_URL)
        self.assertEqual(item["attribution_text"], credit)
        self.assertNotIn(referer, self.sources.read_text(encoding="utf-8"))
        self.assertEqual((item["width"], item["height"]), (450, 353))
        self.assertEqual((item["slide"], item["required_terms"]), ("05", ["Mogao"]))
        self.assertEqual((item["status"], item["license_tier"]), ("manual", "manual"))
        self.assertFalse(item["attribution_required"])

    def test_source_page_alone_does_not_send_a_referer(self) -> None:
        self.assertEqual(self._fetch("--archival", "--source-page", self.SOURCE_PAGE), 0)
        self.assertNotIn("Referer", self.send.call_args.args[0].headers)
        self.assertEqual(self._item()["source_page_url"], self.SOURCE_PAGE)

    def test_terms_url_and_author_alone_keep_unverified_manual_status(self) -> None:
        self.assertEqual(self._fetch("--archival", "--license-url", self.CC0_URL, "--author", "Atlas"), 0)
        item = self._item()
        self.assertEqual(item["license_name"], "unverified — direct URL")
        self.assertEqual(item["license_tier"], "manual")
        self.assertFalse(item["attribution_required"])

    def test_orientation_defaults_and_per_axis_overrides(self) -> None:
        parser = image_search.build_parser()
        for orientation, width, height in (
            ("landscape", 1200, 800), ("any", 1200, 800), ("portrait", 800, 1200), ("square", 900, 900),
        ):
            for flags, expected in (
                ([], (width, height)), (["--min-width", "720"], (720, height)),
                (["--min-height", "680"], (width, 680)),
                (["--min-width", "1200", "--min-height", "800"], (1200, 800)),
            ):
                with self.subTest(orientation=orientation, flags=flags):
                    args = parser.parse_args(["--orientation", orientation, *flags])
                    self.assertEqual((args.min_width, args.min_height), expected)

    def test_portrait_batch_uses_row_orientation_and_replays_direct_download(self) -> None:
        self._write_queries({"filename": self.output.name, "query": "Mural", "orientation": "portrait",
                             "status": "Pending"})
        with patch.object(image_search, "_try_provider", return_value=([], None)) as provider:
            self._batch("--min-height", "1300")
        request = provider.call_args.args[1]
        self.assertEqual((request.min_width, request.min_height), (800, 1300))
        self.body = self._photo((900, 1400))
        self.assertEqual(self._fetch("--batch", str(self.queries)), 0)
        self.assertEqual((self._item()["min_width"], self._item()["min_height"]), (800, 1200))
        self.assertEqual(self._batch(), 0)

    def test_default_size_and_manual_provenance_are_unchanged(self) -> None:
        parser = image_search.build_parser()
        defaults = parser.parse_args([])
        self.assertEqual((defaults.min_width, defaults.min_height), (1200, 800))
        custom = parser.parse_args(["--from-url", self.IMAGE_URL, "--min-width", "1200", "--archival"])
        self.assertEqual((custom.min_width, custom.min_height), (1200, 240))
        self.assertEqual(self._fetch(), 1)
        self.assertIn("1200x800", self.errors.getvalue())
        self.assertFalse(self.output.exists())
        self.assertFalse(self.sources.exists())
        self.body = self._photo((1200, 800))
        self.assertEqual(self._fetch(), 0)
        self.assertEqual(self._item()["source_page_url"], self.IMAGE_URL)
        self.assertEqual(self._item()["license_name"], "unverified — direct URL")
        self.assertEqual(self._item()["attribution_text"], "")
        self.assertNotIn("Referer", self.send.call_args.args[0].headers)

    def test_strict_requires_explicit_no_attribution_terms_before_transport(self) -> None:
        for flags in ((), ("--license-url", self.CC0_URL), ("--license", "CC BY", "--attribution", "Atlas")):
            with self.subTest(flags=flags):
                self.assertEqual(self._fetch("--archival", "--strict-no-attribution", *flags), 1)
                self.assertIn("--strict-no-attribution", self.errors.getvalue())
        self.send.assert_not_called()
        self.assertFalse(self.sources.exists())
        self.assertFalse(self.output.exists())

    def test_prohibited_unknown_and_conflicting_licenses_never_replace_prior_files(self) -> None:
        self.output.write_bytes(b"prior")
        self.sources.write_bytes(b'{"items":[]}')
        for name, url in (
            ("CC BY-NC 4.0", ""), ("CC BY-ND", ""), ("CC BY-NC-SA", ""), ("All Rights Reserved", ""),
            ("", ""), ("unknown", ""), ("unknown", self.CC0_URL), ("CC BY", self.CC0_URL),
            ("CC0", self.BY_URL), ("CC0", self.BY_URL.replace("by/", "by-nc/")),
        ):
            with self.subTest(name=name, url=url):
                flags = ["--license-url", url] if url else []
                self.assertEqual(self._fetch("--archival", "--license", name, "--attribution", "Atlas", *flags), 1)
                self.assertIn("--license", self.errors.getvalue())
        self.send.assert_not_called()
        self.assertEqual(self.output.read_bytes(), b"prior")
        self.assertEqual(self.sources.read_bytes(), b'{"items":[]}')

    def test_strict_accepts_explicit_free_license_and_records_credit_metadata(self) -> None:
        code = self._fetch(
            "--archival", "--strict-no-attribution", "--license", "cc0", "--license-url", self.CC0_URL,
            "--source-page", self.SOURCE_PAGE, "--author", "Atlas",
        )
        self.assertEqual(code, 0, self.errors.getvalue())
        item = self._item()
        self.assertEqual(item["license_tier"], "no-attribution")
        self.assertFalse(item["attribution_required"])
        self.assertEqual(item["provider"], "direct-url")
        self.assertEqual(item["author"], "Atlas")
        self.assertEqual(item["license_name"], "CC0")
        self.assertEqual(item["license_url"], self.CC0_URL)
        self.assertEqual(item["source_page_url"], self.SOURCE_PAGE)
        self.assertIn("CC0", item["attribution_text"])
        self.assertNotIn("Referer", self.send.call_args.args[0].headers)

    def test_cc_by_requires_a_named_credit_or_author_and_source(self) -> None:
        for flags in ((), ("--source-page", self.SOURCE_PAGE), ("--author", "Atlas"),
                      ("--attribution", "   "), ("--attribution", "CC BY 4.0")):
            with self.subTest(flags=flags):
                self.assertEqual(self._fetch("--archival", "--license", "CC BY 4.0", *flags), 1)
                self.assertIn("--author", self.errors.getvalue())
        self.send.assert_not_called()
        self.assertFalse(self.sources.exists())

        credit = "Photo by Atlas, CC BY 4.0"
        self.assertEqual(self._fetch("--archival", "--license", "CC BY 4.0", "--attribution", credit), 0)
        self.assertEqual(self._item()["author"], "Atlas")
        self.assertEqual(self._item()["attribution_text"], credit)
        self.assertTrue(self._item()["attribution_required"])

    def test_cc_by_generated_credit_includes_source_and_license_urls(self) -> None:
        flags = ("--archival", "--license", "CC BY 4.0", "--license-url", self.BY_URL, "--author", "Atlas")
        self.assertEqual(self._fetch(*flags, "--source-page", self.SOURCE_PAGE), 0)
        credit = self._item()["attribution_text"]
        for part in ("Atlas", "CC BY 4.0", self.SOURCE_PAGE, self.BY_URL):
            self.assertIn(part, credit)
        self.assertEqual(self._fetch(*flags, "--attribution", "Museum collection"), 0)
        self.assertEqual(self._item()["attribution_text"], "Atlas — Museum collection — CC BY 4.0")

    def test_svg_checker_binds_direct_credit_to_author_and_license(self) -> None:
        from svg_quality.checker import SVGQualityChecker

        page = self.directory.parent / "svg_output" / "01.svg"
        page.parent.mkdir()

        def errors(credit: str) -> list[str]:
            text = f'<text x="50" y="400" font-size="18">{credit}</text>' if credit else ""
            page.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
                'data-pptx-page-role="content"><g id="photo" data-pptx-bounds="0 0 500 420">'
                '<image href="../images/mural.jpg" x="0" y="0" width="450" height="353" '
                f'preserveAspectRatio="xMidYMid meet"/>{text}</g></svg>',
                encoding="utf-8",
            )
            return SVGQualityChecker().check_file(str(page))["errors"]

        self.assertEqual(self._fetch("--archival", "--license", "Public Domain"), 0)
        self.assertFalse(errors(""))
        code = self._fetch(
            "--archival", "--license", "cc-by-sa 4.0", "--source-page", self.SOURCE_PAGE, "--author", "Atlas",
        )
        self.assertEqual(code, 0, self.errors.getvalue())
        item = self._item()
        self.assertEqual(item["license_tier"], "attribution-required")
        self.assertTrue(item["attribution_required"])
        for part in ("Atlas", "CC BY-SA 4.0", self.SOURCE_PAGE):
            self.assertIn(part, item["attribution_text"])
        for provider in ("direct-url", "manual"):
            with self.subTest(provider=provider):
                item["provider"] = provider
                self.sources.write_text(json.dumps({"items": [item]}), encoding="utf-8")
                for bad in ("", "Atlas CC BY", "Other CC BY-SA"):
                    self.assertTrue(any("inline attribution" in e for e in errors(bad)), bad)
                self.assertFalse(errors("Atlas via Museum, CC BY-SA 4.0"))

    def test_archival_respects_each_explicit_minimum_and_automated_floor_stays_active(self) -> None:
        for size, flags, expected in (
            ((319, 300), (), 1),
            ((400, 239), (), 1),
            ((320, 240), ("--min-width", "321"), 1),
            ((320, 240), (), 0),
            ((320, 180), ("--min-height", "180"), 0),
        ):
            with self.subTest(size=size, flags=flags):
                self.body = self._photo(size)
                self.assertEqual(self._fetch("--archival", *flags), expected, self.errors.getvalue())
        with redirect_stderr(io.StringIO()):
            self.assertFalse(image_search._validate_downloaded_quality(self.output))

    def test_batch_strict_cannot_be_weakened_by_row_or_provider(self) -> None:
        credit = image_search.AssetCandidate(
            provider="wikimedia", title="Mural", author="Atlas", license_tier="attribution-required",
            license_name="CC BY", download_url=self.IMAGE_URL,
        )
        for strict, flags in ((False, ("--strict-no-attribution",)), (True, ())):
            self._write_queries({
                "filename": self.output.name, "query": "Mural", "status": "Pending", "strict_no_attribution": strict,
            })
            with (
                self.subTest(strict=strict),
                patch.object(image_search, "_try_provider", return_value=([credit], None)) as provider,
            ):
                self.assertEqual(self._batch(*flags), 1)
                provider.assert_called_once()
                self.assertEqual(provider.call_args.args[2], "no-attribution-only")
                self.assertEqual(self._rows()[0]["status"], "Needs-Manual")
        self.send.assert_not_called()
        self.assertFalse(self.sources.exists())

    def test_direct_batch_reconciles_one_row_and_skips_it_during_provider_search(self) -> None:
        other = {"filename": "other.jpg", "query": "lake", "status": "Pending"}
        target = {
            "filename": self.output.name, "query": "Mogao", "query_variants": ["Dunhuang"],
            "required_terms": ["Mogao"], "slide": "02", "purpose": "detail", "provider": "wikimedia",
            "status": "Needs-Selection", "review_sheet": "old.jpg", "last_error": "old error",
            "candidate_count": 3, "next_candidate_page": 2, "strict_no_attribution": True,
        }
        self._write_queries(other, target)
        flags = ("--archival", "--batch", str(self.queries))
        self.assertEqual(self._fetch(*flags), 1)
        self.send.assert_not_called()
        self.assertEqual(self._rows(), [other, target])
        self.assertEqual(self._fetch(*flags, "--license", "CC0", "--require-terms", "Cave 257"), 0)
        untouched, updated = self._rows()
        self.assertEqual(untouched, other)
        self.assertEqual(updated["status"], "Sourced")
        self.assertEqual(updated["provider"], "wikimedia")
        self.assertEqual(updated["license_tier"], "no-attribution")
        for field in ("last_error", "candidate_count", "next_candidate_page", "review_sheet"):
            self.assertNotIn(field, updated)
        source = self._item()
        self.assertEqual(source["required_terms"], ["Mogao", "Cave 257"])
        self.assertEqual(source["search_query"], "Mogao")
        self.assertEqual(source["query_variants"], ["Dunhuang"])
        self.assertEqual((source["slide"], source["purpose"]), ("02", "detail"))
        self.assertTrue(source["archival"])
        self.assertEqual((source["min_width"], source["min_height"]), (320, 240))
        with patch.object(image_search, "_try_provider", return_value=([], None)) as provider:
            self.assertEqual(self._batch("--save-candidates"), 1)
            provider.assert_called_once()
            self.assertEqual(provider.call_args.args[1].filename, other["filename"])
        self.assertEqual(self._rows()[1], updated)
        self.send.assert_called_once()

    def test_direct_batch_requires_a_unique_exact_row_before_download(self) -> None:
        target = {"filename": self.output.name, "query": "Mogao", "status": "Pending"}
        upper = dict(target, filename="MURAL.jpg")
        for rows in ([dict(target, filename="absent.jpg")], [upper], [target, target], [target, upper]):
            with self.subTest(rows=rows):
                self._write_queries(*rows)
                self.assertEqual(self._fetch("--archival", "--batch", str(self.queries)), 1)
                self.assertEqual(self._rows(), rows)
        self.assertEqual(self._fetch("--archival", "--batch", str(self.queries), "--manifest", str(self.queries)), 1)
        self.assertIn("separate files", self.errors.getvalue())
        self.send.assert_not_called()
        self.assertFalse(self.sources.exists())

    def test_direct_batch_size_failure_does_not_advance_query(self) -> None:
        target = {"filename": self.output.name, "query": "Mogao", "status": "Pending", "min_width": 451}
        self._write_queries(target)
        self.assertEqual(self._fetch("--batch", str(self.queries), "--archival", "--min-width", "400"), 1)
        self.assertEqual(self._rows(), [target])
        self.assertFalse(self.output.exists())
        self.assertFalse(self.sources.exists())

    def test_direct_batch_reports_query_write_failure_after_saving_provenance(self) -> None:
        self._write_queries({"filename": self.output.name, "query": "Mogao", "status": "Pending"})
        prior = self.queries.read_bytes()
        replace = image_search.os.replace

        def fail_query_write(source, destination) -> None:
            if destination == self.queries:
                raise OSError("simulated write failure")
            replace(source, destination)

        with patch.object(image_search.os, "replace", side_effect=fail_query_write):
            self.assertEqual(self._fetch("--archival", "--batch", str(self.queries), "--license", "CC0"), 1)
        self.assertIn("image was saved", self.errors.getvalue())
        self.assertEqual(self.queries.read_bytes(), prior)
        self.assertEqual(self._item()["license_tier"], "no-attribution")
        self.assertTrue(self.output.is_file())

    def test_direct_recheck_preserves_explicit_archival_axis_but_rejects_drift(self) -> None:
        self._write_queries({"filename": self.output.name, "query": "Mogao", "status": "Pending"})
        self.body = self._photo((320, 180))
        self.assertEqual(self._fetch("--batch", str(self.queries), "--archival", "--min-height", "180"), 0)
        with patch.object(image_search, "_try_provider", return_value=([], None)) as provider:
            self.assertEqual(self._batch(), 0)
            provider.assert_not_called()
            self.output.write_bytes(self._photo((320, 179)))
            self.assertEqual(self._batch(), 1)
            provider.assert_called_once()
        self.assertEqual(self._rows()[0]["status"], "Needs-Manual")

    def test_row_minima_exempt_only_direct_originals_from_automated_pixel_floor(self) -> None:
        self._write_queries({
            "filename": self.output.name, "query": "Mogao", "status": "Pending", "min_width": 320, "min_height": 240,
        })
        self.assertEqual(self._fetch("--batch", str(self.queries)), 0)
        with patch.object(image_search, "_try_provider", return_value=([], None)) as provider:
            self.assertEqual(self._batch(), 0)
            # Older direct records have no stored dimensions contract.
            legacy = {"filename": self.output.name, "provider": "manual", "license_tier": "manual"}
            self.sources.write_text(json.dumps({"items": [legacy]}), encoding="utf-8")
            self.assertEqual(self._batch(), 0)
            provider.assert_not_called()
            legacy.update(provider="wikimedia", license_tier="no-attribution", archival=True)
            self.sources.write_text(json.dumps({"items": [legacy]}), encoding="utf-8")
            self.assertEqual(self._batch(), 1)
            provider.assert_called_once()

    def test_strict_rerun_rejects_sourced_manual_image(self) -> None:
        self._write_queries({"filename": self.output.name, "query": "Mogao", "status": "Pending"})
        self.assertEqual(self._fetch("--batch", str(self.queries), "--archival"), 0)
        with patch.object(image_search, "_try_provider", return_value=([], None)) as provider:
            self.assertEqual(self._batch("--strict-no-attribution"), 1)
            self.assertEqual(provider.call_args.args[2], "no-attribution-only")
        self.assertEqual(self._rows()[0]["status"], "Needs-Manual")

    def test_explicit_minimum_uses_exif_oriented_size(self) -> None:
        self.body = self._photo((400, 600), orientation=6)
        self.assertEqual(self._fetch("--min-width", "400", "--min-height", "300"), 0)
        item = self._item()
        self.assertEqual((item["width"], item["height"]), (600, 400))

    def test_unsafe_urls_fail_before_transport(self) -> None:
        for option in ("--referer", "--source-page", "--license-url", "--from-url"):
            for url in ("file:///image", "http://127.0.0.1/", "https://museum.example/\r\nInjected: value"):
                with self.subTest(option=option, url=url):
                    code = self._fetch(url=url) if option == "--from-url" else self._fetch(option, url)
                    self.assertEqual(code, 1)
        self.resolve.return_value.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 0)))
        self.assertEqual(self._fetch("--referer", self.SOURCE_PAGE), 1)
        self.send.assert_not_called()
        self.assertFalse(self.sources.exists())

    def test_private_redirect_and_non_image_responses_leave_prior_files_intact(self) -> None:
        self.output.write_bytes(b"prior")
        self.sources.write_bytes(b'{"items":[]}')
        self.headers["Location"] = "http://[::1]/"
        self.assertEqual(self._fetch("--archival"), 1)
        self.send.assert_called_once()
        self.assertIn("non-public", self.errors.getvalue())
        self.headers = {"Content-Type": "text/html; charset=UTF-8"}
        self.assertEqual(self._fetch("--archival"), 1)
        self.assertIn("text/html", self.errors.getvalue())
        self.headers = {"Content-Type": "image/jpeg"}
        self.body = b"not an image"
        self.assertEqual(self._fetch("--archival"), 1)
        self.assertEqual(self.output.read_bytes(), b"prior")
        self.assertEqual(self.sources.read_bytes(), b'{"items":[]}')

    def test_direct_url_options_are_rejected_in_search_mode(self) -> None:
        for flags in (("--archival",), ("--attribution", "Museum"), ("--author", "Atlas"),
                      ("--license", "CC0"), ("--license-url", self.CC0_URL),
                      ("--source-page", self.SOURCE_PAGE), ("--referer", self.SOURCE_PAGE)):
            with self.subTest(flags=flags), redirect_stderr(self.errors), self.assertRaises(SystemExit) as error:
                image_search.main(["mural", "--filename", self.output.name, *flags])
            self.assertEqual(error.exception.code, 2)
        self.send.assert_not_called()


class ImageSearchPromotionTests(unittest.TestCase):
    def test_quality_failure_reports_actual_required_and_metadata_dimensions(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "images"
            candidate_dir = output_dir / "candidates" / "hero"
            candidate_dir.mkdir(parents=True)
            candidates_path = candidate_dir / "candidates.json"
            candidates_path.write_text(
                json.dumps({
                    "candidate_storage": "thumbnail-only",
                    "target_filename": "hero.jpg",
                    "request": {
                        "min_width": 1200,
                        "min_height": 800,
                    },
                    "candidates": [{
                        "filename": "candidate_01.jpg",
                        "provider": "pixabay",
                        "width": 4836,
                        "height": 2915,
                        "download_url": "https://example.invalid/original.jpg",
                    }],
                }),
                encoding="utf-8",
            )

            def fake_download(_url: str, destination: str, **_kwargs) -> None:
                Path(destination).write_bytes(b"fake downloaded image")

            stderr = io.StringIO()
            with (
                patch.object(
                    image_search,
                    "download_image",
                    side_effect=fake_download,
                ),
                patch.object(
                    image_search,
                    "_validate_downloaded_quality",
                    return_value=False,
                ),
                patch.object(
                    image_search,
                    "_measure_actual_image",
                    return_value=(1280, 772),
                ),
                redirect_stderr(stderr),
            ):
                result = image_search.promote_candidate(
                    output_dir,
                    "hero.jpg",
                    "candidate_01.jpg",
                )

            self.assertEqual(result, 1)
            message = stderr.getvalue()
            self.assertIn("candidate promotion failed", message)
            self.assertIn("measured 1280x772", message)
            self.assertIn("required minimum 1200x800", message)
            self.assertIn("metadata claimed 4836x2915", message)
            self.assertFalse((output_dir / "hero.jpg").exists())
            self.assertNotIn(
                "selected",
                json.loads(candidates_path.read_text(encoding="utf-8")),
            )


if __name__ == "__main__":
    unittest.main()


class BatchPromotionTests(unittest.TestCase):
    def setUp(self) -> None:
        from PIL import Image

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name)
        self.sources = self.output / "image_sources.json"
        buffer = io.BytesIO()
        Image.new("RGB", (960, 640), "navy").save(buffer, "JPEG")
        self.original = buffer.getvalue()

        def download(_url: str, destination: str, **_kwargs) -> None:
            Path(destination).write_bytes(self.original)

        mock_download = patch.object(image_search, "download_image", side_effect=download)
        self.download = mock_download.start()
        self.addCleanup(mock_download.stop)

    def _selection(self, stem: str, *, credit: bool = False, legacy: bool = False) -> dict:
        pool = self.output / "candidates" / stem
        pool.mkdir(parents=True)
        target = f"{stem}.jpg"
        candidate = "candidate_03.jpg"
        if legacy:
            (pool / candidate).write_bytes(self.original)
        metadata = {
            "target_filename": target,
            "candidate_storage": "original" if legacy else "thumbnail-only",
            "request": {"query": stem, "purpose": "old", "slide": "01", "min_width": 800},
            "candidates": [{
                "filename": candidate, "provider": "wikimedia", "title": stem,
                "author": "A. Photographer",
                "source_page_url": f"https://example.invalid/{stem}",
                "download_url": f"https://example.invalid/{target}",
                "license_tier": "attribution-required" if credit else "no-attribution",
                "license_name": "CC BY 4.0" if credit else "CC0",
                "license_url": f"https://example.invalid/licenses/{stem}",
            }],
        }
        (pool / "candidates.json").write_text(json.dumps(metadata), encoding="utf-8")
        return {"filename": target, "candidate": candidate, "purpose": "hero", "slide": "04_scene"}

    def _run(self, payload: list | dict, *extra: str, from_file: bool = False) -> tuple[int, list]:
        contents = json.dumps(payload)
        source = "-"
        if from_file:
            path = self.output / "selections.json"
            path.write_text(contents, encoding="utf-8")
            source = str(path)
        with (
            patch.object(sys, "stdin", io.StringIO(contents)),
            redirect_stdout(io.StringIO()) as stdout,
            redirect_stderr(io.StringIO()),
        ):
            code = image_search.main(["--promote-batch", source, "-o", str(self.output), *extra])
        return code, json.loads(stdout.getvalue())["items"]

    def test_promotions_default_to_the_search_manifest_directory(self) -> None:
        first, second = self._selection("lake"), self._selection("river")
        queries = self.output / "image_queries.json"
        queries.write_text(json.dumps({"items": [
            {"filename": row["filename"], "status": "Needs-Selection", "query": "water"}
            for row in (first, second)
        ]}), encoding="utf-8")
        with (
            redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()),
            patch.object(sys, "stdin", io.StringIO(json.dumps([second]))),
        ):
            self.assertEqual(image_search.main([
                "--batch", str(queries), "--promote", first["candidate"], "--filename", first["filename"],
            ]), 0)
            self.assertEqual(image_search.main(["--batch", str(queries), "--promote-batch", "-"]), 0)
        self.assertTrue((self.output / first["filename"]).is_file())
        self.assertTrue((self.output / second["filename"]).is_file())
        self.assertEqual(self.download.call_count, 2)

    def test_promote_rejects_search_overrides_but_honors_explicit_output(self) -> None:
        args = ["--batch", "images/queries.json", "--promote", "a.jpg", "--filename", "hero.jpg"]
        with patch.object(image_search, "promote_candidate", return_value=0) as promote:
            for flag, field in (("--min-width", "min_width"), ("--min-height", "min_height")):
                with redirect_stderr(io.StringIO()) as stderr, self.assertRaises(SystemExit):
                    image_search.main([*args, flag, "600"])
                self.assertIn(field, stderr.getvalue().splitlines()[-1])
            promote.assert_not_called()
            self.assertEqual(image_search.main([*args, "-o", str(self.output)]), 0)
            self.assertEqual(promote.call_args.args[0], self.output)

    def test_promote_file_downloads_only_selected_original_and_reconciles_queries(self) -> None:
        river = self._selection("river", credit=True)
        lake = self._selection("lake", legacy=True)
        lake.update(strict_no_attribution=True, slide=5)
        queries = self.output / "image_queries.json"
        queries.write_text(json.dumps({"items": [
            {"filename": row["filename"], "status": "Needs-Selection", "query": "water"}
            for row in (river, lake)
        ]}), encoding="utf-8")
        code, rows = self._run({"items": [river, lake]}, "--batch", str(queries), from_file=True)
        self.assertEqual(code, 0, rows)
        self.assertEqual([row["status"] for row in rows], ["ok", "ok"])
        self.download.assert_called_once()
        self.assertEqual(self.download.call_args.args[0], "https://example.invalid/river.jpg")
        sources = json.loads(self.sources.read_text(encoding="utf-8"))["items"]
        self.assertEqual([row["slide"] for row in sources], ["04_scene", "5"])
        self.assertEqual([row["attribution_required"] for row in sources], [True, False])
        self.assertEqual([row["license_name"] for row in sources], ["CC BY 4.0", "CC0"])
        for row, stem in zip(sources, ("river", "lake")):
            self.assertEqual(row["filename"], f"{stem}.jpg")
            self.assertEqual(row["purpose"], "hero")
            self.assertEqual(row["search_query"], stem)
            self.assertEqual(row["provider"], "wikimedia")
            self.assertEqual(row["source_page_url"], f"https://example.invalid/{stem}")
            self.assertEqual(row["download_url"], f"https://example.invalid/{stem}.jpg")
            self.assertEqual(row["license_url"], f"https://example.invalid/licenses/{stem}")
            self.assertEqual(row["author"], "A. Photographer")
            self.assertIn(row["author"], row["attribution_text"])
            self.assertIn(row["license_name"], row["attribution_text"])
            self.assertEqual((row["width"], row["height"]), (960, 640))
            self.assertEqual(row["status"], "promoted")
            self.assertTrue((self.output / row["filename"]).is_file())
            meta = self.output / "candidates" / stem / "candidates.json"
            self.assertEqual(json.loads(meta.read_text(encoding="utf-8"))["selected"], "candidate_03.jpg")
        statuses = json.loads(queries.read_text(encoding="utf-8"))["items"]
        self.assertEqual([row["status"] for row in statuses], ["Sourced", "Sourced"])

    def test_stdin_isolates_invalid_rows_and_rejects_strict_credit_before_download(self) -> None:
        first = self._selection("river")
        credit = self._selection("city", credit=True)
        last = self._selection("lake")
        code, rows = self._run([
            first, None, dict(last, filename="../lake.jpg"), dict(credit, strict_no_attribution=True),
            dict(last, slide=False), dict(last, strict_no_attribution="false"), first, last,
        ])
        self.assertEqual(code, 1)
        self.assertEqual([row["status"] for row in rows], ["ok"] + ["error"] * 6 + ["ok"])
        self.assertIn("no-attribution", rows[3]["error"])
        self.assertIn("duplicate", rows[6]["error"])
        self.assertEqual(self.download.call_count, 2)
        sources = json.loads(self.sources.read_text(encoding="utf-8"))["items"]
        self.assertEqual([row["filename"] for row in sources], ["river.jpg", "lake.jpg"])
        self.assertFalse((self.output / "city.jpg").exists())

    def test_cli_strict_flag_also_applies_to_single_and_cannot_be_weakened_by_row(self) -> None:
        credit = self._selection("city", credit=True)
        with redirect_stderr(io.StringIO()):
            code = image_search.main([
                "--promote", credit["candidate"], "--filename", credit["filename"],
                "-o", str(self.output), "--strict-no-attribution",
            ])
        self.assertEqual(code, 1)
        code, rows = self._run([dict(credit, strict_no_attribution=False)], "--strict-no-attribution")
        self.assertEqual(code, 1)
        self.assertIn("no-attribution", rows[0]["error"])
        self.download.assert_not_called()
        self.assertFalse(self.sources.exists())

    def test_query_row_can_tighten_promotion_of_a_saved_pool(self) -> None:
        credit = self._selection("city", credit=True)
        queries = self.output / "image_queries.json"
        queries.write_text(json.dumps({"items": [{
            "filename": credit["filename"], "status": "Needs-Selection", "query": "city",
            "strict_no_attribution": True,
        }]}), encoding="utf-8")
        code, rows = self._run([dict(credit, strict_no_attribution=False)], "--batch", str(queries))
        self.assertEqual(code, 1)
        self.assertIn("no-attribution", rows[0]["error"])
        self.download.assert_not_called()
        self.assertFalse(self.sources.exists())

    def test_promote_preserves_credit_for_legacy_pool_without_tier(self) -> None:
        items = [self._selection(stem, credit=True) for stem in ("missing", "legacy")]
        for stem in ("missing", "legacy"):
            path = self.output / "candidates" / stem / "candidates.json"
            pool = json.loads(path.read_text(encoding="utf-8"))
            entry, = pool["candidates"]
            del entry["license_tier"]
            if stem == "missing":
                del entry["license_name"], entry["license_url"]
            path.write_text(json.dumps(pool), encoding="utf-8")
        code, rows = self._run(items)
        self.assertEqual(code, 1)
        self.assertEqual([row["status"] for row in rows], ["error", "ok"])
        self.assertFalse((self.output / "missing.jpg").exists())
        source, = json.loads(self.sources.read_text(encoding="utf-8"))["items"]
        self.assertEqual(source["filename"], "legacy.jpg")
        self.assertTrue(source["attribution_required"])

    def test_reject_shared_query_and_provenance_path(self) -> None:
        self.sources.write_bytes(b'{"items":[]}')
        code, rows = self._run([self._selection("river")], "--batch", str(self.sources))
        self.assertEqual(code, 1)
        self.assertIn("separate files", rows[0]["error"])
        self.download.assert_not_called()
        self.assertEqual(self.sources.read_bytes(), b'{"items":[]}')

    def test_atomic_manifest_failure_restores_image_and_keeps_prior_and_later_successes(self) -> None:
        selections = [self._selection(stem) for stem in ("river", "city", "lake")]
        city = self.output / "city.jpg"
        city.write_bytes(b"prior image")
        custom = self.output / "custom.json"
        prior = {"filename": "city.jpg", "author": "Original"}
        custom.write_text(json.dumps({"items": [prior]}), encoding="utf-8")
        replace = image_search.os.replace

        def fail_city_provenance(source, destination) -> None:
            if destination == custom:
                records = json.loads(Path(source).read_text(encoding="utf-8"))["items"]
                if records[-1]["filename"] == "city.jpg":
                    raise OSError("simulated write failure")
            replace(source, destination)

        with patch.object(image_search.os, "replace", side_effect=fail_city_provenance):
            code, rows = self._run(selections, "--manifest", str(custom))
        self.assertEqual(code, 1)
        self.assertEqual([row["status"] for row in rows], ["ok", "error", "ok"])
        self.assertIn("simulated write failure", rows[1]["error"])
        self.assertEqual(city.read_bytes(), b"prior image")
        meta = self.output / "candidates" / "city" / "candidates.json"
        self.assertNotIn("selected", json.loads(meta.read_text(encoding="utf-8")))
        sources = json.loads(custom.read_text(encoding="utf-8"))["items"]
        self.assertEqual(sources[0], prior)
        self.assertEqual([row["filename"] for row in sources[1:]], ["river.jpg", "lake.jpg"])
        self.assertFalse(self.sources.exists())


class CandidatePoolContinuationTests(unittest.TestCase):
    def test_later_pages_keep_earlier_saved_thumbnails(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            cand_dir = Path(temp_dir) / "candidates" / "hero"
            review_dir = cand_dir / "review"
            review_dir.mkdir(parents=True)
            (review_dir / "candidate_02.jpg").write_bytes(b"x")
            meta_path = cand_dir / "candidates.json"
            meta_path.write_text(json.dumps({
                "target_filename": "hero.jpg",
                "candidate_page": 1,
                "request": {"query": "bronze mask"},
                "candidates": [
                    {"rank": 1, "filename": "candidate_01.jpg", "review": "review/candidate_01.jpg"},
                    {"rank": 2, "filename": "candidate_02.jpg", "review": "review/candidate_02.jpg"},
                ],
            }), encoding="utf-8")
            request = image_search.ImageSearchRequest(
                query="bronze mask",
                purpose="",
                orientation="",
                filename="hero.jpg",
                slide="",
                min_width=1,
                min_height=1,
            )
            retained, pages = image_search._retained_pool_candidates(
                meta_path,
                review_dir,
                request,
                current_ranks={9, 10},
            )
            self.assertEqual([entry["rank"] for entry in retained], [2])
            self.assertEqual(pages, [1])

            changed = image_search.ImageSearchRequest(
                query="jade cong",
                purpose="",
                orientation="",
                filename="hero.jpg",
                slide="",
                min_width=1,
                min_height=1,
            )
            self.assertEqual(
                image_search._retained_pool_candidates(
                    meta_path, review_dir, changed, current_ranks=set()
                ),
                ([], []),
            )

    def test_batch_mode_rejects_a_positional_query(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "image_queries.json"
            manifest.write_text('{"items": []}', encoding="utf-8")
            with redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit):
                    image_search.main(["--batch", str(manifest), "bronze mask"])
            self.assertIn("positional query", stderr.getvalue())

    def test_page_continuation_requires_a_saved_pool(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit):
                    image_search.main([
                        "bronze mask",
                        "--filename", "hero.jpg",
                        "-o", temp_dir,
                        "--save-candidates",
                        "--candidate-page", "2",
                    ])
            self.assertIn("none was saved", stderr.getvalue())

    def test_multi_frame_camera_jpeg_keeps_its_primary_frame(self) -> None:
        try:
            from PIL import Image
        except ImportError:  # pragma: no cover - Pillow is a runtime dependency
            self.skipTest("Pillow unavailable")
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "camera.jpg"
            first = Image.new("RGB", (64, 48), (200, 20, 20))
            second = Image.new("RGB", (64, 48), (20, 20, 200))
            first.save(path, format="MPO", save_all=True, append_images=[second])
            self.assertTrue(image_search._normalize_multi_frame_jpeg(path))
            with Image.open(path) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(getattr(image, "n_frames", 1), 1)
                self.assertGreater(image.getpixel((3, 3))[0], 150)
            self.assertFalse(image_search._normalize_multi_frame_jpeg(path))

    def test_original_above_pillow_warning_size_is_halved_quietly(self) -> None:
        import warnings

        from PIL import Image

        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "takin.jpg"

            def materialize(path: Path) -> None:
                Image.new("RGB", (200, 150), (120, 90, 60)).save(path, "JPEG")

            with patch.object(Image, "MAX_IMAGE_PIXELS", 20_000), \
                    warnings.catch_warnings(record=True) as caught, \
                    redirect_stderr(io.StringIO()) as stderr:
                warnings.simplefilter("always")
                staged, size = image_search._stage_and_validate_image(
                    target, materialize, min_width=0, min_height=0,
                    enforce_thumbnail_floor=False,
                )

            self.assertEqual(size, (100, 75))
            self.assertIn("downscaled a 200x150 original to 100x75", stderr.getvalue())
            self.assertFalse(
                [w for w in caught if issubclass(w.category, Image.DecompressionBombWarning)]
            )
            staged.unlink()

    def test_multi_frame_camera_jpeg_bakes_exif_orientation(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "camera.jpg"
            first = Image.new("RGB", (64, 48), "red")
            exif = first.getexif()
            exif[274] = 6
            first.save(path, format="MPO", save_all=True, exif=exif,
                       append_images=[Image.new("RGB", (64, 48), "blue")])
            self.assertTrue(image_search._normalize_multi_frame_jpeg(path))
            with Image.open(path) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, (48, 64))
                self.assertNotIn(274, image.getexif())


class InfrastructurePenaltyTests(unittest.TestCase):
    def _score(self, query: str, title: str) -> float:
        from image_sources.provider_common import (
            LICENSE_TIER_NO_ATTRIBUTION,
            AssetCandidate,
            ImageSearchRequest,
            score_candidate,
        )

        candidate = AssetCandidate(
            provider="test",
            title=title,
            license_tier=LICENSE_TIER_NO_ATTRIBUTION,
            width=1600,
            height=900,
        )
        return score_candidate(candidate, ImageSearchRequest(query=query))

    def test_words_containing_transit_terms_are_not_penalized(self) -> None:
        baseline = self._score("team", "team office")
        for title in ("team business", "team trail", "team 网站"):
            with self.subTest(title=title):
                self.assertEqual(self._score("team", title), baseline)

    def test_transit_photo_is_penalized_unless_requested(self) -> None:
        self.assertLess(
            self._score("team", "team bus station"),
            self._score("team", "team office"),
        )
        self.assertGreater(self._score("bus station", "team bus station"), 0)


class RequiredTermsGateTests(unittest.TestCase):
    def test_brand_keywords_survive_simplification_and_score_relevance(self) -> None:
        from image_sources.provider_common import AssetCandidate, build_query_progression, compute_relevance

        self.assertIn("Apple iPhone", build_query_progression("Apple iPhone 16 Pro"))
        factory = AssetCandidate(provider="wikimedia", title="Factory")
        self.assertEqual(compute_relevance(factory, "Tesla"), 0.0)
        self.assertEqual(compute_relevance(factory, "Tesla factory"), 0.5)

    def test_latin_terms_match_whole_words_and_cjk_ignores_spacing(self) -> None:
        from image_sources.provider_common import AssetCandidate, missing_required_terms

        def missing(title: str, terms: tuple[str, ...]) -> list[str]:
            return missing_required_terms(AssetCandidate(provider="test", title=title), terms)

        self.assertEqual(missing("Tirana, Albania", ("Iran",)), ["Iran"])
        self.assertEqual(missing("Tehran, Iran", ("Iran",)), [])
        self.assertEqual(missing("LiberationMonument at night", ("Liberation Monument",)), [])
        self.assertEqual(missing("重庆 解放 碑", ("解放碑",)), [])

    def test_review_scorer_rejects_zero_match_single_group_noise(self) -> None:
        from image_sources.provider_common import (
            AssetCandidate,
            ImageSearchRequest,
            LICENSE_TIER_NO_ATTRIBUTION,
            score_review_candidate,
        )

        req = ImageSearchRequest(
            query="Long March 5B liftoff Wenchang",
            filename="launch_cz5b.jpg",
            required_terms=("Long March 5B|长征五号B|CZ-5B",),
        )
        noise = AssetCandidate(
            provider="pexels",
            title="Bright and vibrant view of New York City skyscrapers",
            license_tier=LICENSE_TIER_NO_ATTRIBUTION,
            width=1920,
            height=1280,
            discovery_query="长征五号B 发射",
        )
        self.assertEqual(score_review_candidate(noise, req), float("-inf"))

        exact = AssetCandidate(
            provider="wikimedia",
            title="Long March 5B Y3 liftoff Wenchang",
            author="CMSA",
            license_tier=LICENSE_TIER_NO_ATTRIBUTION,
            width=1920,
            height=1280,
            discovery_query="Long March 5B liftoff Wenchang",
        )
        self.assertGreater(score_review_candidate(exact, req), 20000.0)

    def test_review_scorer_allows_multi_group_near_match_only_when_relevant(self) -> None:
        from image_sources.provider_common import (
            AssetCandidate,
            ImageSearchRequest,
            LICENSE_TIER_NO_ATTRIBUTION,
            score_review_candidate,
        )

        req = ImageSearchRequest(
            query="Chongqing Jiefangbei skyline",
            filename="jfb.jpg",
            required_terms=("Chongqing|重庆", "Jiefangbei|解放碑"),
        )
        near = AssetCandidate(
            provider="pexels",
            title="Chongqing skyline plaza at night",
            license_tier=LICENSE_TIER_NO_ATTRIBUTION,
            width=1920,
            height=1280,
            discovery_query="Chongqing skyline",
        )
        self.assertGreater(score_review_candidate(near, req), float("-inf"))

        unrelated = AssetCandidate(
            provider="pexels",
            title="Cargo ship sailing on open sea",
            license_tier=LICENSE_TIER_NO_ATTRIBUTION,
            width=1920,
            height=1280,
            discovery_query="重庆 解放碑",
        )
        self.assertEqual(score_review_candidate(unrelated, req), float("-inf"))

        cjk_req = ImageSearchRequest(
            query="重庆 解放碑",
            filename="jfb_zh.jpg",
            required_terms=("Chongqing|重庆", "Jiefangbei|解放碑"),
        )
        cjk_no_chunk = AssetCandidate(
            provider="pexels",
            title="Chongqing random bowl of noodles",
            license_tier=LICENSE_TIER_NO_ATTRIBUTION,
            width=1920,
            height=1280,
            discovery_query="解放碑 夜景",
        )
        self.assertEqual(score_review_candidate(cjk_no_chunk, cjk_req), float("-inf"))


class SearchPublicOnlyTests(unittest.TestCase):
    def test_search_preview_autodownload_and_promotion_block_private_urls(self) -> None:
        from image_sources.provider_common import (
            AssetCandidate,
            ImageSearchRequest,
            LICENSE_TIER_NO_ATTRIBUTION,
        )

        private_candidate = AssetCandidate(
            provider="openverse",
            title="Private skyline test",
            license_tier=LICENSE_TIER_NO_ATTRIBUTION,
            width=1920,
            height=1280,
            preview_url="http://127.0.0.1/thumb.jpg",
            download_url="http://127.0.0.1/full.jpg",
            source_page_url="https://openverse.org/image/1",
        )
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(requests.adapters.HTTPAdapter, "send") as send,
            patch.object(image_search, "_try_provider", return_value=([private_candidate], None)),
            redirect_stderr(io.StringIO()) as err,
        ):
            output_dir = Path(tmp) / "images"
            output_dir.mkdir()
            target = output_dir / "skyline.jpg"
            req = ImageSearchRequest(query="Private skyline test", filename="skyline.jpg")

            # 1. Thumbnail preview download rejects private preview_url before transport.
            preview_res = image_search.search_and_download(
                ["openverse"],
                req,
                output_path=target,
                strict_no_attribution=False,
                save_candidates=True,
            )
            self.assertIsNone(preview_res.staged_path)
            self.assertFalse((output_dir / "candidates" / "skyline" / "review" / "candidate_01.jpg").exists())

            # 2. Auto-selected full download rejects private download_url before transport.
            auto_res = image_search.search_and_download(
                ["openverse"],
                req,
                output_path=target,
                strict_no_attribution=False,
                save_candidates=False,
            )
            self.assertIsNone(auto_res.staged_path)
            self.assertFalse(target.exists())

            # 3. Candidate promotion rejects private download_url before transport.
            cand_dir = output_dir / "candidates" / "skyline"
            cand_dir.mkdir(parents=True, exist_ok=True)
            (cand_dir / "candidates.json").write_text(
                json.dumps({
                    "candidate_storage": "thumbnail-only",
                    "target_filename": "skyline.jpg",
                    "request": {"min_width": 800, "min_height": 600},
                    "candidates": [{
                        "filename": "candidate_01.jpg",
                        "provider": "openverse",
                        "width": 1920,
                        "height": 1280,
                        "download_url": "http://127.0.0.1/full.jpg",
                        "license_tier": LICENSE_TIER_NO_ATTRIBUTION,
                    }],
                }),
                encoding="utf-8",
            )
            code = image_search.promote_candidate(output_dir, "skyline.jpg", "candidate_01.jpg")
            self.assertEqual(code, 1)
            self.assertFalse(target.exists())
            send.assert_not_called()
            self.assertIn("non-public", err.getvalue())
