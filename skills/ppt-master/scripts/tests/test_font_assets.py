#!/usr/bin/env python3
"""
PPT Master - Font Cache Regression Tests

Exercise pinned downloads, offline access and preview mounts with synthetic TTF
data, mocked HTTPS responses and isolated cache directories.

Usage:
    python3 -m unittest tests.test_font_assets

Examples:
    python3 -m unittest tests.test_font_assets.FontCacheTests

Dependencies:
    fontTools
"""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request
from xml.etree import ElementTree as ET

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

import font_assets
from font_resolver import load_font_catalog, resolve_font_face


def _ttf(fs_type: int = 0) -> bytes:
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "A"])
    builder.setupCharacterMap({65: "A"})
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((250, 600))
    pen.lineTo((500, 0))
    pen.closePath()
    builder.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "A": pen.glyph()})
    builder.setupHorizontalMetrics({name: (500, 0) for name in (".notdef", "A")})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "Sample", "styleName": "Regular"})
    builder.setupOS2(fsType=fs_type)
    builder.setupPost()
    buffer = io.BytesIO()
    builder.save(buffer)
    return buffer.getvalue()


def _pin(data: bytes) -> dict:
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class FontCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "cache & fonts"
        self.ttf = _ttf()
        self.entry = load_font_catalog()["noto-serif-sc"]
        self.path = self.cache / self.entry["filename"]
        pin = patch.dict(self.entry, _pin(self.ttf))
        pin.start()
        self.addCleanup(pin.stop)
        env = patch.dict(os.environ, PPT_MASTER_FONT_CACHE_DIR=str(self.cache), PPT_MASTER_FONT_OFFLINE="0")
        env.start()
        self.addCleanup(env.stop)
        opener = patch("font_assets.build_opener")
        self.opener = opener.start()
        self.addCleanup(opener.stop)
        self.request = self.opener.return_value.open
        self.request.return_value = io.BytesIO(self.ttf)

    def test_defaults_and_offline_misses_never_create_directories(self) -> None:
        home = str(self.cache.parent)
        (self.cache.parent / ".git").mkdir()
        with patch.dict(os.environ, HOME=home, USERPROFILE=home, PPT_MASTER_FONT_CACHE_DIR=""):
            self.assertEqual(font_assets.font_cache_dir(), self.cache.parent / ".cache/ppt-master/fonts")
        self.assertEqual(font_assets.font_cache_dir(), self.cache)
        self.assertIsNone(font_assets.get_cached_font_path("Noto Serif SC Medium", allow_download=False))
        with patch.dict(os.environ, PPT_MASTER_FONT_OFFLINE="1"):
            self.assertIsNone(font_assets.get_cached_font_path("noto-serif-sc"))
        for name in ("Arial", "STKaiti", "DengXian", "PingFang SC", "Unknown"):
            self.assertIsNone(font_assets.get_cached_font_path(name))
        self.opener.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_download_is_atomic_and_verified_hits_work_offline(self) -> None:
        with patch("font_assets.os.replace", wraps=os.replace) as replace:
            self.assertEqual(font_assets.get_cached_font_path("思源宋体 Medium"), self.path)
        src, dst = replace.call_args.args
        self.assertEqual(Path(src).parent, self.cache)
        self.assertEqual(dst, self.path)
        self.assertEqual(self.request.call_args.args[0], self.entry["url"])
        self.assertEqual(self.path.read_bytes(), self.ttf)
        with patch.dict(os.environ, PPT_MASTER_FONT_OFFLINE="1"):
            self.assertEqual(font_assets.get_cached_font_path("noto-serif-sc"), self.path)
        self.assertEqual(font_assets.read_verified_font(self.path), self.ttf)
        self.assertEqual(font_assets.get_cached_font_path("Noto Serif SC", 700, False), self.path)
        self.request.assert_called_once()

    def test_rejects_unverified_downloads_and_preserves_previous_file(self) -> None:
        self.cache.mkdir()
        self.path.write_bytes(b"previous")
        for data in (self.ttf[:-1], self.ttf + b"!", self.ttf[:-1] + bytes([self.ttf[-1] ^ 1])):
            self.request.return_value = io.BytesIO(data)
            with redirect_stderr(io.StringIO()) as err:
                self.assertIsNone(font_assets.get_cached_font_path("noto-serif-sc"))
            self.assertIn("noto-serif-sc", err.getvalue())
            self.assertEqual(list(self.cache.iterdir()), [self.path])
            self.assertEqual(self.path.read_bytes(), b"previous")
        self.request.side_effect = TimeoutError("timed out")
        with redirect_stderr(io.StringIO()) as err:
            self.assertIsNone(font_assets.get_cached_font_path("noto-serif-sc"))
        self.assertIn("timed out", err.getvalue())
        self.assertIsNone(font_assets.get_cached_font_path("noto-serif-sc", allow_download=False))

    def test_sfnt_and_embedding_permissions_checked_independently_of_hash(self) -> None:
        self.cache.mkdir()
        for data in (
            _ttf(2), _ttf(4), _ttf(0x100), b"OTTO" + self.ttf[4:],
            self.ttf.replace(b"glyf", b"CFF "), self.ttf.replace(b"OS/2", b"gone"), self.ttf[:19],
        ):
            with self.subTest(sha=_pin(data)["sha256"]):
                self.path.write_bytes(data)
                self.assertFalse(font_assets.verify_font_file(self.path, _pin(data)))
                self.request.return_value = io.BytesIO(data)
                with patch.dict(self.entry, _pin(data)), redirect_stderr(io.StringIO()):
                    self.assertIsNone(font_assets.get_cached_font_path("noto-serif-sc"))
        self.path.write_bytes(self.ttf)
        self.assertTrue(font_assets.verify_font_file(self.path, self.entry))

    def test_source_redirect_and_cache_boundaries(self) -> None:
        for override in (
            {"url": "http://example.org/font.ttf"}, {"url": "file:///tmp/font.ttf"},
            {"url": "https:///missing-host.ttf"}, {"filename": "../outside.ttf"},
            {"filename": r"..\outside.ttf"}, {"license": "unverified"},
        ):
            with patch.dict(self.entry, override), redirect_stderr(io.StringIO()):
                self.assertIsNone(font_assets.get_cached_font_path("noto-serif-sc"))
        redirect = font_assets._FontRedirect()
        request = Request("https://github.com/org/repo")
        for target in ("http://github.com/font.ttf", "https://example.org/font.ttf"):
            with self.assertRaises(ValueError):
                redirect.redirect_request(request, None, 302, "", {}, target)
        repo = self.cache.parent / "repo"
        (repo / ".git").mkdir(parents=True)
        (repo / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        worktree = self.cache.parent / "linked"
        worktree.mkdir()
        (worktree / ".git").write_text("gitdir: ../repo/.git/worktrees/linked\n", encoding="utf-8")
        with redirect_stderr(io.StringIO()):
            self.assertIsNone(font_assets.get_cached_font_path("noto-serif-sc", cache_dir=repo / "fonts"))
            self.assertIsNone(font_assets.get_cached_font_path("inter", cache_dir=worktree))
        self.assertFalse((repo / "fonts").exists())
        self.opener.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_cache_never_serves_symlinks(self) -> None:
        self.cache.mkdir()
        outside = self.cache.parent / "other.ttf"
        outside.write_bytes(self.ttf)
        try:
            self.path.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self.assertFalse(font_assets.verify_font_file(self.path))
        self.assertIsNone(font_assets.get_cached_font_path("noto-serif-sc", allow_download=False))

    def test_batch_resolves_static_weight_and_deduplicates_named_variants(self) -> None:
        faces = [
            resolve_font_face("Noto Serif SC Medium"), "思源宋体", ("Noto Serif SC", 700),
            "Arial", ("IBM Plex Mono", 700),
        ]
        self.assertEqual(
            font_assets.ensure_fonts_for_faces(faces, allow_download=False),
            {"noto-serif-sc": None, "ibm-plex-mono-bold": None},
        )
        self.assertEqual(font_assets.ensure_fonts_for_faces(faces[:3]), {"noto-serif-sc": self.path})
        self.request.assert_called_once()
        rows = {row["id"]: row["status"] for row in font_assets.list_font_cache_status()}
        self.assertEqual(rows["noto-serif-sc"], "verified")
        self.assertEqual(rows["ibm-plex-mono"], "missing")
        self.assertNotIn("arial", rows)

    def test_cli_list_sync_and_verify_explicit_cache(self) -> None:
        override = self.cache.parent / "separate"
        arg = ["--cache-dir", str(override)]
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(font_assets.main(["list", *arg]), 0)
            self.assertFalse(override.exists())
            self.assertEqual(font_assets.main(["sync", "--font", "noto-serif-sc", "思源宋体", *arg]), 0)
            self.assertEqual(font_assets.main(["verify", *arg]), 0)
            (override / self.entry["filename"]).write_bytes(b"corrupt")
            self.assertEqual(font_assets.main(["verify", *arg]), 1)
            with patch.dict(os.environ, PPT_MASTER_FONT_OFFLINE="1"):
                self.assertEqual(font_assets.main(["sync", "--all", *arg]), 1)
        self.assertIn("invalid", out.getvalue())
        self.request.assert_called_once()
        self.assertFalse(self.cache.exists())

    def test_cli_fails_before_any_partial_download(self) -> None:
        for args in (
            ["sync", "--font", "inter", "unknown"], ["sync", "--all", "--font", "inter"],
            ["sync", "--font"], ["verify", "--unknown"],
        ):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
                font_assets.main(args)
            self.assertEqual(stop.exception.code, 2)
        for command in ("sync", "list", "verify"):
            with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as stop:
                font_assets.main([command, "--help"])
            self.assertEqual(stop.exception.code, 0)
        self.opener.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_fontconfig_overlay_escapes_paths_and_cleans_up_on_failure(self) -> None:
        previous = os.environ.get("FONTCONFIG_FILE")
        with font_assets.fontconfig_env() as env:
            self.assertEqual(env, dict(os.environ))
        self.cache.mkdir()
        self.path.write_bytes(self.ttf)
        with self.assertRaisesRegex(RuntimeError, "preview failure"):
            with font_assets.fontconfig_env() as env:
                overlay = Path(env["FONTCONFIG_FILE"])
                self.assertEqual(os.environ.get("FONTCONFIG_FILE"), previous)
                root = ET.parse(overlay).getroot()
                self.assertEqual(root.findtext("dir"), str(self.cache))
                self.assertEqual(root.findtext("include"), previous or "/etc/fonts/fonts.conf")
                self.assertEqual(root.findtext("match/test/string"), "Noto Serif SC Medium")
                self.assertEqual(root.findtext("match/edit[@name='family']/string"), "Noto Serif SC")
                self.assertEqual(root.findtext("match/edit[@name='weight']/const"), "medium")
                raise RuntimeError("preview failure")
        self.assertFalse(overlay.exists())
        self.opener.assert_not_called()
