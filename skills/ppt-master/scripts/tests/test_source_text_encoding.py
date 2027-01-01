#!/usr/bin/env python3
"""PPT Master - Text source encoding regressions.

Usage:
    python3 -m unittest tests.test_source_text_encoding
Examples:
    Run from skills/ppt-master/scripts.
Dependencies:
    Document and web conversion dependencies.
"""

import codecs
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
BACKEND = SCRIPTS_DIR / "source_to_md"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import doc_to_md  # noqa: E402
import web_to_md  # noqa: E402
from _conversion_profile import build_conversion_profile  # noqa: E402
from project_management.cli import ProjectManager  # noqa: E402


TEXT = "收入增长和利润说明\n正常对照\t2026"
BOM_ENCODINGS = ("utf-8-sig", "utf-16", "utf-32")


class TextSourceEncodingTests(unittest.TestCase):
    def test_bom_source_and_project_manifests_preserve_metadata_and_profile_count(self) -> None:
        for encoding in BOM_ENCODINGS:
            with self.subTest(encoding=encoding), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source = root / "report.md"
                source.write_text("![figure](report_files/plot.svg)", encoding="utf-8")
                assets = root / "report_files"
                assets.mkdir()
                (assets / "plot.svg").write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
                (assets / "image_manifest.json").write_bytes('[{"filename":"plot.svg"}]'.encode(encoding))
                profile = build_conversion_profile(
                    input_path=str(source), markdown_path=source, converter="doc_to_md.py", conversion_type="doc",
                )
                self.assertEqual(profile["outputs"]["image_count"], 1)
                project = root / "deck"
                images = project / "images"
                images.mkdir(parents=True)
                manifest = images / "image_manifest.json"
                original = {"filename": "plot.svg", "caption": "原图"}
                manifest.write_bytes(json.dumps([original], ensure_ascii=False).encode(encoding))
                with redirect_stdout(io.StringIO()):
                    ProjectManager().import_sources(str(project), [str(source)], copy=True)
                old, new = json.loads(manifest.read_text(encoding="utf-8"))
                self.assertEqual(old, original)
                self.assertEqual(new["filename"], "plot_2.svg")
                self.assertTrue((images / "plot_2.svg").is_file())

    def test_bom_url_lists_strip_comments_and_pass_clean_urls(self) -> None:
        urls = ["https://example.org/one", "https://example.org/two"]
        for encoding in BOM_ENCODINGS:
            with self.subTest(encoding=encoding), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "urls.txt"
                path.write_bytes(f"{urls[0]}\r\n # ignored\n\n {urls[1]} \n".encode(encoding))
                with patch.object(web_to_md, "process_url", return_value=(True, "", "", None)) as process, \
                        redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    self.assertEqual(web_to_md.main(["--file", str(path)]), 0)
                self.assertEqual([call.args[0] for call in process.call_args_list], urls)

    def test_bom_notebooks_retain_markdown_text(self) -> None:
        notebook = {
            "nbformat": 4, "nbformat_minor": 5, "metadata": {},
            "cells": [{"id": "intro", "cell_type": "markdown", "metadata": {}, "source": "Hello 世界"}],
        }
        for encoding in BOM_ENCODINGS:
            with self.subTest(encoding=encoding), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp) / "book.ipynb"
                source.write_bytes(json.dumps(notebook, ensure_ascii=False).encode(encoding))
                with redirect_stdout(io.StringIO()):
                    markdown = doc_to_md.convert_to_markdown(str(source))
                self.assertIn("Hello 世界", markdown)

    def _run(self, script, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / script), *map(str, args)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )

    def _project(self, root):
        result = self._run(
            "project_manager.py", "init", "target_20261106", "--dir", root,
            "--quick-generate",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return root / "target_20261106"

    def test_supported_encodings_match_direct_conversion_and_quick_import(self) -> None:
        samples = {
            "utf8": TEXT.encode("utf-8"),
            "gb18030": TEXT.encode("gb18030"),
            "utf8_bom": codecs.BOM_UTF8 + TEXT.encode("utf-8"),
            "utf16_le": codecs.BOM_UTF16_LE + TEXT.encode("utf-16-le"),
            "utf16_be": codecs.BOM_UTF16_BE + TEXT.encode("utf-16-be"),
            "utf32_le": codecs.BOM_UTF32_LE + TEXT.encode("utf-32-le"),
            "utf32_be": codecs.BOM_UTF32_BE + TEXT.encode("utf-32-be"),
        }
        for name, raw in samples.items():
            with self.subTest(encoding=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source = root / "report.txt"
                source.write_bytes(raw)
                direct = root / "direct.md"
                result = self._run("source_to_md.py", source, "-o", direct)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(direct.read_text(encoding="utf-8"), TEXT)

                project = self._project(root)
                result = self._run("project_manager.py", "import-sources", project, source, "--copy")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual((project / "sources/report.md").read_text(encoding="utf-8"), TEXT)
                self.assertEqual(source.read_bytes(), raw)
                self.assertEqual((project / "sources/report.txt").read_bytes(), raw)

    def test_invalid_or_binary_text_never_reports_success(self) -> None:
        samples = {
            "undecodable": (b"\xff", "Save the source as UTF-8 text and retry"),
            "broken_utf16": (codecs.BOM_UTF16_LE + b"a", "Save the source as UTF-8 text and retry"),
            "broken_utf32": (
                codecs.BOM_UTF32_LE + b"a",
                "as utf-32. Save the source as UTF-8 text and retry",
            ),
            "utf32_nul": (codecs.BOM_UTF32_LE + "ok\x00bad".encode("utf-32-le"), "provide a text file"),
            "binary": (b"text\x00payload", "provide a text file"),
        }
        for name, (raw, repair) in samples.items():
            with self.subTest(input=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source = root / "report.txt"
                source.write_bytes(raw)
                direct = root / "direct.md"
                result = self._run("source_to_md.py", source, "-o", direct)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(repair, result.stdout + result.stderr)
                self.assertFalse(direct.exists())

                project = self._project(root)
                result = self._run("project_manager.py", "import-sources", project, source, "--copy")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(repair, result.stdout + result.stderr)
                self.assertNotIn("[OK] Imported sources", result.stdout)
                self.assertFalse((project / "sources/report.md").exists())
                self.assertEqual(source.read_bytes(), raw)
