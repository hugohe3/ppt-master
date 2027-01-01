#!/usr/bin/env python3
"""
PPT Master - Font Cache and User Installation Regression Tests

Exercise pinned downloads, offline access, preview mounts and user installations
with synthetic TTFs, mocked network and OS hooks, and isolated directories.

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
import json
import os
import stat
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch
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


def _archive(data: bytes, member: str, *, symlink: bool = False) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("other.ttf", b"unrelated")
        info = zipfile.ZipInfo(member)
        if symlink:
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
        bundle.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


class _FontTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "cache & fonts"
        self.ttf = _ttf()
        self.entry = load_font_catalog()["noto-serif-sc"]
        self.path = self.cache / self.entry["filename"]
        self.addCleanup(resolve_font_face.cache_clear)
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


class FontCacheTests(_FontTestCase):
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
            _ttf(2), _ttf(4), _ttf(0x100), _ttf(0x200), _ttf(0x108), _ttf(0x8000), b"OTTO" + self.ttf[4:],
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

    def _fetch_archive(self, data, archive, **overrides):
        entry = load_font_catalog()["smiley-sans"]
        pins = dict(_pin(data), archive_bytes=len(archive), archive_sha256=hashlib.sha256(archive).hexdigest())
        self.request.return_value = io.BytesIO(archive)
        with patch.dict(entry, {**pins, **overrides}):
            return font_assets.get_cached_font_path("得意黑")

    def test_release_zip_installs_only_the_verified_editable_ttf(self) -> None:
        entry = load_font_catalog()["smiley-sans"]
        data = _ttf(8)
        archive = _archive(data, entry["archive_member"])
        with patch("font_assets.os.replace", wraps=os.replace) as replace:
            result = self._fetch_archive(data, archive)
        self.assertEqual(result, self.cache / entry["filename"])
        self.assertEqual(list(self.cache.iterdir()), [result])
        self.assertEqual(result.read_bytes(), data)
        self.assertTrue(font_assets.verify_font_file(result, _pin(data)))
        self.assertEqual(self.request.call_args.args[0], entry["url"])
        self.assertEqual(replace.call_count, 1)
        self.assertEqual(Path(replace.call_args.args[0]).parent, self.cache)

    def test_release_and_extracted_font_pins_fail_independently_and_atomically(self) -> None:
        self.cache.mkdir()
        entry = load_font_catalog()["smiley-sans"]
        target = self.cache / entry["filename"]
        target.write_bytes(b"previous")
        member = entry["archive_member"]
        data = _ttf(8)
        archive = _archive(data, member)
        for changes in (
            {"archive_bytes": len(archive) - 1}, {"archive_bytes": len(archive) + 1},
            {"archive_sha256": "0" * 64}, {"archive_member": "missing.ttf"},
            {"bytes": len(data) - 1}, {"sha256": "0" * 64},
        ):
            with self.subTest(changes=changes), redirect_stderr(io.StringIO()):
                self.assertIsNone(self._fetch_archive(data, archive, **changes))
        for invalid in (_ttf(2), _ttf(0x108), data.replace(b"glyf", b"CFF ")):
            with redirect_stderr(io.StringIO()):
                self.assertIsNone(self._fetch_archive(invalid, _archive(invalid, member)))
        with redirect_stderr(io.StringIO()):
            self.assertIsNone(self._fetch_archive(data, b"not a zip"))
        self.assertEqual(list(self.cache.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b"previous")

    def test_archive_requires_an_exact_safe_regular_member(self) -> None:
        for member in ("../out.ttf", "a/../out.ttf", "/out.ttf", "C:/out.ttf", r"a\out.ttf", "link.ttf"):
            with self.subTest(member=member), redirect_stderr(io.StringIO()):
                archive = _archive(self.ttf, member, symlink=member == "link.ttf")
                self.assertIsNone(self._fetch_archive(self.ttf, archive, archive_member=member))
        with redirect_stderr(io.StringIO()):
            self.assertIsNone(self._fetch_archive(self.ttf, _archive(self.ttf, "nested/SmileySans-Oblique.ttf")))
        self.assertEqual(list(self.cache.iterdir()), [])
        self.assertFalse((self.cache.parent / "out.ttf").exists())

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

    def test_resolved_italic_and_weighted_source_id_share_the_same_cache_file(self) -> None:
        entry = load_font_catalog()["inter-italic"]
        path = self.cache / entry["filename"]
        with patch.dict(entry, _pin(self.ttf)):
            self.assertEqual(font_assets.get_cached_font_path("inter-italic", 700), path)
            faces = [resolve_font_face("Inter", weight, italic=True) for weight in (400, 700)]
            self.assertEqual(font_assets.ensure_fonts_for_faces(faces, allow_download=False), {"inter-italic": path})
        self.request.assert_called_once_with(entry["url"], timeout=30)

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

    def test_sync_expands_families_but_keeps_explicit_variant_ids_specific(self) -> None:
        names = ["IBM Plex Mono", "Swei Gothic CJK SC", "狮尾圆体", "Source Serif 4", "Playfair Display", "Inter"]
        with patch("font_assets.get_cached_font_path", return_value=self.path) as fetch, redirect_stdout(io.StringIO()):
            self.assertEqual(font_assets.main(["sync", "--font", *names]), 0)
            self.assertCountEqual([call.args[0] for call in fetch.call_args_list], [
                "ibm-plex-mono", "ibm-plex-mono-bold", "swei-gothic-cjk-sc", "swei-gothic-cjk-sc-bold",
                "source-serif-4", "source-serif-4-italic", "playfair-display", "playfair-display-italic",
                "inter", "inter-italic",
            ])
            fetch.reset_mock()
            self.assertEqual(font_assets.main(["sync", "--font", "inter-italic", "ibm-plex-mono-bold"]), 0)
            self.assertEqual([call.args[0] for call in fetch.call_args_list], ["inter-italic", "ibm-plex-mono-bold"])

    def test_cli_fails_before_any_partial_download(self) -> None:
        for args in (
            ["sync", "--font", "inter", "unknown"], ["sync", "--all", "--font", "inter"],
            ["sync", "--font"], ["verify", "--unknown"],
            ["install", "--font", "inter", "unknown"], ["uninstall", "--font", "Arial"],
            ["uninstall", "--no-download"], ["sync", "--dest-dir", str(self.cache.parent / "fonts")],
        ):
            with (
                patch.object(font_assets, "user_font_dir", return_value=self.cache.parent / "fonts"),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as stop,
            ):
                font_assets.main(args)
            self.assertEqual(stop.exception.code, 2)
        for command in ("sync", "list", "verify", "install", "uninstall"):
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


class FontInstallTests(_FontTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.dest = self.cache.parent.resolve() / "ppt-master"
        self.target = self.dest / self.entry["filename"]
        self.manifest = self.cache / ".installed-manifest.json"
        self.font = ("--font", self.entry["id"])

    def _seed(self, *ids: str) -> None:
        self.cache.mkdir(exist_ok=True)
        for key in ids:
            entry = load_font_catalog()[key]
            pin = patch.dict(entry, _pin(self.ttf))
            pin.start()
            self.addCleanup(pin.stop)
            (self.cache / entry["filename"]).write_bytes(self.ttf)

    def _cli(self, *args: str, code: int = 0, platform: str = "darwin") -> list[str]:
        with (
            patch.object(sys, "platform", platform),
            patch.object(font_assets, "user_font_dir", return_value=self.dest),
            patch.dict(os.environ, PPT_MASTER_FONT_CACHE_DIR=str(self.dest.parent / "other cache")),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
        ):
            result = font_assets.main([*args, "--cache-dir", str(self.cache)])
        self.assertEqual(result, code, err.getvalue())
        return out.getvalue().splitlines()

    def test_user_font_directory_defaults_and_overrides(self) -> None:
        home = self.cache.parent
        cases = (
            ("darwin", {}, "Library/Fonts/ppt-master"),
            ("linux", {}, ".local/share/fonts/ppt-master"),
            ("linux", {"XDG_DATA_HOME": str(home / "data")}, "data/fonts/ppt-master"),
            ("win32", {}, "AppData/Local/Microsoft/Windows/Fonts"),
            ("win32", {"LOCALAPPDATA": str(home / "alt")}, "alt/Microsoft/Windows/Fonts"),
        )
        for platform, env, suffix in cases:
            with (
                self.subTest(platform=platform, env=env),
                patch.object(sys, "platform", platform),
                patch.object(Path, "home", return_value=home),
                patch.dict(os.environ, env, clear=True),
            ):
                self.assertEqual(font_assets.user_font_dir(), home / suffix)
                self.assertFalse((home / suffix).exists())

    def test_sync_install_is_atomic_and_reinstall_does_not_recopy(self) -> None:
        with patch("font_assets.os.replace", wraps=os.replace) as replace:
            self.assertEqual(self._cli("sync", "--install", *self.font), [f"noto-serif-sc\tinstalled\t{self.target}"])
            sources = [Path(c.args[0]) for c in replace.call_args_list if Path(c.args[1]) == self.target]
            self.assertEqual([src.parent for src in sources], [self.dest])
            self.assertEqual(self.target.read_bytes(), self.ttf)
            replace.reset_mock()
            rows = self._cli("install", "--no-download", *self.font)
            self.assertEqual(rows, [f"noto-serif-sc\tup-to-date\t{self.target}"])
            self.assertNotIn(self.target, [Path(c.args[1]) for c in replace.call_args_list])
        self.request.assert_called_once()
        self.path.unlink()
        self.assertEqual(self._cli("uninstall", *self.font), [f"noto-serif-sc\tremoved\t{self.target}"])
        self.assertFalse(self.dest.exists())
        self.request.assert_called_once()

    def test_install_defaults_to_every_curated_source(self) -> None:
        entries = [e for e in load_font_catalog().values() if e["availability"] == "curated-ofl"]
        self._seed(*(e["id"] for e in entries))
        rows = self._cli("install", "--no-download")
        self.assertCountEqual(rows, [f"{e['id']}\tinstalled\t{self.dest / e['filename']}" for e in entries])
        self.assertCountEqual(self._cli("uninstall"), [row.replace("\tinstalled\t", "\tremoved\t") for row in rows])
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.path.read_bytes(), self.ttf)
        self.opener.assert_not_called()

    def test_family_expansion_and_variant_only_removal(self) -> None:
        ids = ["inter", "inter-italic", "swei-gothic-cjk-sc", "swei-gothic-cjk-sc-bold"]
        self._seed(*ids)
        rows = self._cli("install", "--font", "inter", "Swei Gothic CJK SC", "--font", "Inter")
        self.assertCountEqual([row.split("\t")[0] for row in rows], ids)
        self._cli("uninstall", "--font", "inter-italic", "Swei Gothic CJK SC")
        self.assertEqual(list(self.dest.iterdir()), [self.dest / load_font_catalog()["inter"]["filename"]])
        self.opener.assert_not_called()

    def test_no_download_reports_missing_and_invalid_sources(self) -> None:
        self.assertEqual(self._cli("uninstall", *self.font), [f"noto-serif-sc\tskipped\t{self.target}"])
        missing = self._cli("install", "--no-download", *self.font, code=1)
        self.assertEqual(missing, [f"noto-serif-sc\tunavailable\t{self.target}"])
        self.assertFalse(self.cache.exists())
        self.assertFalse(self.dest.exists())
        self.cache.mkdir()
        for data in (self.ttf[:-1], self.ttf[:-1] + bytes([self.ttf[-1] ^ 1])):
            self.path.write_bytes(data)
            rows = self._cli("install", "--no-download", *self.font, code=1)
            self.assertEqual(rows, missing)
        self.assertFalse(self.target.exists())
        self.opener.assert_not_called()

    def test_offline_partial_family_and_distinct_cache_and_destination(self) -> None:
        self._seed("inter")
        self._cli("install", "--font", "inter", "--dest-dir", str(self.cache), code=1)
        self.assertFalse(self.manifest.exists())
        rows = self._cli("sync", "--install", "--font", "inter", "--no-download", code=1)
        self.assertEqual([row.split("\t")[:2] for row in rows], [
            ["inter", "installed"], ["inter-italic", "unavailable"],
        ])
        self.assertEqual(len(list(self.dest.glob("*.ttf"))), 1)
        self.opener.assert_not_called()

    def test_revalidate_actual_bytes_after_cache_lookup(self) -> None:
        self.cache.mkdir()
        for data in (_ttf(2), self.ttf.replace(b"glyf", b"CFF "), self.ttf):
            self.path.write_bytes(data)
            pin = _pin(data) if data != self.ttf else {"sha256": "0" * 64}
            with patch.dict(self.entry, pin), patch("font_assets.get_cached_font_path", return_value=self.path):
                self._cli("install", *self.font, code=1)
            self.assertFalse(self.target.exists())

    def test_failed_atomic_copy_leaves_no_partial_font(self) -> None:
        self._seed(self.entry["id"])
        self.dest.mkdir()
        with patch("font_assets.os.replace", side_effect=OSError("cannot replace file")):
            self._cli("install", *self.font, code=1)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.path.read_bytes(), self.ttf)

    def test_failed_manifest_write_rolls_back_only_the_new_copy(self) -> None:
        self._seed("inter", "inter-italic")
        self._cli("install", "--font", "inter-italic")
        previous = self.manifest.read_bytes()
        with patch("font_assets.write_atomic_json", side_effect=OSError("disk full")):
            self._cli("install", "--font", "inter", code=1)
        self.assertEqual(self.manifest.read_bytes(), previous)
        italic = self.dest / load_font_catalog()["inter-italic"]["filename"]
        self.assertEqual(list(self.dest.iterdir()), [italic])
        self.assertEqual(italic.read_bytes(), self.ttf)

    def test_uninstall_requires_a_writable_manifest_before_deleting_the_font(self) -> None:
        self._seed(self.entry["id"])
        self._cli("install", *self.font)
        previous = self.manifest.read_bytes()
        with patch("font_assets.write_atomic_json", side_effect=OSError("disk full")):
            self._cli("uninstall", *self.font, code=1)
        self.assertEqual(self.manifest.read_bytes(), previous)
        self.assertEqual(self.target.read_bytes(), self.ttf)
        self.assertEqual(self._cli("uninstall", *self.font), [f"noto-serif-sc\tremoved\t{self.target}"])

    def test_retry_uninstall_after_a_locked_font_can_be_deleted(self) -> None:
        self._seed(self.entry["id"])
        self._cli("install", *self.font)
        unlink = Path.unlink

        def block_font(path, missing_ok=False):
            if path == self.target:
                raise PermissionError("font in use")
            unlink(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", block_font):
            self._cli("uninstall", *self.font, code=1)
        self.assertEqual(self.target.read_bytes(), self.ttf)
        self.assertEqual(self._cli("uninstall", *self.font), [f"noto-serif-sc\tremoved\t{self.target}"])
        self.assertFalse(self.target.exists())

    def test_uninstall_preserves_a_file_replaced_during_verification(self) -> None:
        self._seed(self.entry["id"])
        self._cli("install", *self.font)
        validate = font_assets._validated_bytes

        def replace_after_read(path, entry):
            data = validate(path, entry)
            replacement = self.dest / "replacement.ttf"
            replacement.write_bytes(b"new user font")
            replacement.replace(path)
            return data

        with patch("font_assets._validated_bytes", side_effect=replace_after_read):
            self.assertEqual(self._cli("uninstall", *self.font), [f"noto-serif-sc\tskipped\t{self.target}"])
        self.assertEqual(self.target.read_bytes(), b"new user font")

    def _assert_invalid_manifest_blocks_changes(self) -> None:
        previous = self.manifest.read_bytes()
        self._cli("install", "--font", "inter-italic", code=1)
        self._cli("uninstall", *self.font, code=1)
        self.assertEqual(list(self.dest.iterdir()), [self.target])
        self.assertEqual(self.target.read_bytes(), self.ttf)
        self.assertEqual(self.manifest.read_bytes(), previous)

    def test_malformed_manifest_blocks_install_and_uninstall(self) -> None:
        self._seed(self.entry["id"], "inter-italic")
        self._cli("install", *self.font)
        for data in ("{", "[]", '{"directory": null}'):
            with self.subTest(data=data):
                self.manifest.write_text(data, encoding="utf-8")
                self._assert_invalid_manifest_blocks_changes()

    def test_linked_manifest_blocks_install_and_uninstall(self) -> None:
        self._seed(self.entry["id"], "inter-italic")
        self._cli("install", *self.font)
        outside = self.manifest.rename(self.dest.parent / "external.json")
        try:
            self.manifest.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self._assert_invalid_manifest_blocks_changes()
        self.assertTrue(self.manifest.is_symlink())

    def test_linked_destination_directory_cannot_redirect_installation(self) -> None:
        self._seed(self.entry["id"])
        outside = self.dest.parent / "other"
        outside.mkdir()
        try:
            self.dest.symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self._cli("install", *self.font, code=1)
        self.assertEqual(list(outside.iterdir()), [])

    def test_install_and_uninstall_never_follow_font_symlinks(self) -> None:
        self._seed(self.entry["id"])
        self.dest.mkdir()
        try:
            self.target.symlink_to(self.path)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self._cli("install", *self.font, code=1)
        self.assertTrue(self.target.is_symlink())
        self.target.unlink()
        self._cli("install", *self.font)
        self.target.unlink()
        self.target.symlink_to(self.path)
        self._cli("uninstall", *self.font)
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(self.path.read_bytes(), self.ttf)

    def test_preexisting_fonts_are_neither_overwritten_nor_adopted(self) -> None:
        self._seed(self.entry["id"])
        self.dest.mkdir()
        self.target.write_bytes(b"user font")
        self._cli("install", *self.font, code=1)
        self.assertEqual(self.target.read_bytes(), b"user font")
        self.target.write_bytes(self.ttf)
        self.assertEqual(self._cli("install", *self.font), [f"noto-serif-sc\tup-to-date\t{self.target}"])
        self.assertEqual(self._cli("uninstall", *self.font), [f"noto-serif-sc\tskipped\t{self.target}"])
        self.assertEqual(self.target.read_bytes(), self.ttf)

    def test_uninstall_skips_modified_files_and_unrelated_fonts(self) -> None:
        self._seed("inter", "inter-italic")
        self._cli("install", "--font", "inter")
        changed = self.dest / load_font_catalog()["inter"]["filename"]
        modified = self.ttf[:-1] + bytes([self.ttf[-1] ^ 1])
        changed.write_bytes(modified)
        unrelated = self.dest / "unrelated.ttf"
        unrelated.write_bytes(self.ttf)
        rows = self._cli("uninstall", "--font", "inter")
        self.assertIn(f"inter\tskipped\t{changed}", rows)
        self.assertCountEqual(self.dest.iterdir(), [changed, unrelated])
        self.assertEqual(changed.read_bytes(), modified)
        self.assertEqual(unrelated.read_bytes(), self.ttf)

    def test_uninstall_relinquishes_missing_and_modified_fonts(self) -> None:
        self._seed("inter", "inter-italic")
        self._cli("install", "--font", "inter")
        missing, changed = [self.dest / load_font_catalog()[key]["filename"] for key in ("inter", "inter-italic")]
        missing.unlink()
        changed.write_bytes(b"local replacement")
        self._cli("uninstall", "--font", "inter")
        self.assertFalse(missing.exists())
        self.assertEqual(changed.read_bytes(), b"local replacement")
        # The user later installs identical catalog bytes independently.
        missing.write_bytes(self.ttf)
        changed.write_bytes(self.ttf)
        self._cli("uninstall", "--font", "inter")
        self.assertEqual(missing.read_bytes(), self.ttf)
        self.assertEqual(changed.read_bytes(), self.ttf)

    def test_manifest_scopes_installations_by_destination_and_cannot_redirect_deletion(self) -> None:
        self._seed(self.entry["id"])
        repo = self.cache.parent / "repo"
        (repo / ".git").mkdir(parents=True)
        (repo / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        other = repo / self.entry["filename"]
        self._cli("install", *self.font)
        self._cli("install", *self.font, "--dest-dir", str(repo))
        self._cli("uninstall", *self.font)
        self.assertFalse(self.target.exists())
        self.assertEqual(other.read_bytes(), self.ttf)
        self.dest.mkdir(exist_ok=True)
        self.target.write_bytes(self.ttf)
        manifest = json.loads(self.manifest.read_text(encoding="utf-8"))
        manifest[str(repo.resolve())][self.entry["id"]]["path"] = str(self.target)
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self._cli("uninstall", *self.font, "--dest-dir", str(repo))
        self.assertEqual(self.target.read_bytes(), self.ttf)
        self.assertEqual(other.read_bytes(), self.ttf)

    def test_linux_refresh_once_per_change_and_failure_is_nonfatal(self) -> None:
        self._seed("inter", "inter-italic")
        with patch("shutil.which", return_value="fc-cache"), patch("subprocess.run") as run:
            self._cli("install", "--font", "inter", platform="linux")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["fc-cache", "-f", str(self.dest)])
            run.reset_mock()
            run.side_effect = OSError("missing")
            self._cli("uninstall", "--font", "inter", platform="linux")
            run.assert_called_once()
            self.assertFalse(self.dest.exists())
        with patch("shutil.which", return_value=None), patch("subprocess.run") as run:
            self._cli("install", "--font", "inter", platform="linux")
            run.assert_not_called()

    def test_windows_per_user_registration_and_font_change(self) -> None:
        self._seed(self.entry["id"])
        registry = MagicMock()
        key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
        with patch.dict(sys.modules, winreg=registry), patch("ctypes.windll", create=True) as dll:
            broadcast = dll.user32.SendMessageTimeoutW
            broadcast.side_effect = OSError("broadcast unavailable")
            registry.QueryValueEx.side_effect = FileNotFoundError
            self._cli("install", *self.font, platform="win32")
            self.assertEqual(registry.CreateKeyEx.call_args.args[:2], (registry.HKEY_CURRENT_USER, key))
            registry.SetValueEx.assert_called_once()
            _, name, _, value_type, value = registry.SetValueEx.call_args.args
            self.assertTrue(name)
            self.assertEqual((value_type, value), (registry.REG_SZ, str(self.target)))
            registry.QueryValueEx.side_effect = None
            registry.QueryValueEx.return_value = (value, value_type)
            self._cli("uninstall", *self.font, platform="win32")
            self.assertEqual(registry.OpenKey.call_args.args[:2], (registry.HKEY_CURRENT_USER, key))
            registry.DeleteValue.assert_called_once()
            self.assertEqual(registry.DeleteValue.call_args.args[1], name)
            self.assertFalse(self.target.exists())
            self.assertEqual([c.args[:2] for c in broadcast.call_args_list], [(0xFFFF, 0x001D)] * 2)

    def test_windows_uninstall_preserves_a_reassigned_registry_value(self) -> None:
        self._seed(self.entry["id"])
        registry = MagicMock()
        with patch.dict(sys.modules, winreg=registry), patch("ctypes.windll", create=True):
            registry.QueryValueEx.side_effect = FileNotFoundError
            self._cli("install", *self.font, platform="win32")
            registry.QueryValueEx.side_effect = None
            registry.QueryValueEx.return_value = (str(self.dest / "other.ttf"), registry.REG_SZ)
            self._cli("uninstall", *self.font, platform="win32")
            registry.DeleteValue.assert_not_called()

    def test_windows_repairs_missing_registration_and_removes_stale_value(self) -> None:
        self._seed(self.entry["id"])
        registry = MagicMock()
        with patch.dict(sys.modules, winreg=registry), patch("ctypes.windll", create=True):
            registry.QueryValueEx.side_effect = FileNotFoundError
            self._cli("install", *self.font, platform="win32")
            rows = self._cli("install", *self.font, platform="win32")
            self.assertEqual(rows, [f"noto-serif-sc\tup-to-date\t{self.target}"])
            self.assertEqual(registry.SetValueEx.call_count, 2)
            self.target.unlink()
            registry.QueryValueEx.side_effect = None
            registry.QueryValueEx.return_value = (str(self.target), registry.REG_SZ)
            self._cli("uninstall", *self.font, platform="win32")
            registry.DeleteValue.assert_called_once()
