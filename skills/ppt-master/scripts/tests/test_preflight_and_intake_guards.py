#!/usr/bin/env python3
"""
PPT Master - Preflight, Interpreter Preservation, and Source-Import Guard Tests

Usage:
    python3 -m unittest tests.test_preflight_and_intake_guards

Dependencies:
    Standard library and local PPT Master scripts.
"""

from __future__ import annotations

import importlib.metadata
import io
import json
import shlex
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if not sys.path or sys.path[0] != str(SCRIPTS_DIR):
    sys.path.insert(0, str(SCRIPTS_DIR))

import preflight  # noqa: E402
import project_manager  # noqa: E402
from project_management import cli as pm_cli  # noqa: E402
from project_management import commands as pm_commands  # noqa: E402


class PreflightTests(unittest.TestCase):
    def test_parse_requirements_evaluates_python_version_markers(self) -> None:
        req_314 = preflight.parse_requirements(python_version=(3, 14))
        req_310 = preflight.parse_requirements(python_version=(3, 10))
        self.assertEqual(req_314["google-genai"][1], "3.8.0")
        self.assertEqual(req_310["google-genai"][1], "1.0.0")
        self.assertEqual(req_314["skia-pathops"][1], "0.9.2")
        self.assertEqual(req_314["uharfbuzz"][1], "0.50.0")

    def test_quick_profile_blocks_missing_skia_pathops(self) -> None:
        def fake_version(name: str) -> str:
            if name.lower() == "skia-pathops":
                raise importlib.metadata.PackageNotFoundError(name)
            return "99.0.0"

        def fake_import(name: str) -> object:
            if name == "pathops":
                raise ImportError("No module named 'pathops'")
            return types.SimpleNamespace()

        report = preflight.check_environment(
            profile="quick",
            version_getter=fake_version,
            importer=fake_import,
        )
        self.assertFalse(report.ok)
        self.assertEqual([item.package for item in report.missing], ["skia-pathops"])
        rendered = preflight.format_report(report)
        self.assertIn("[BLOCKED]", rendered)
        self.assertIn("skia-pathops", rendered)
        self.assertIn(sys.executable, rendered)

    def test_edit_native_profile_does_not_require_skia_pathops(self) -> None:
        def fake_version(name: str) -> str:
            if name.lower() in {"skia-pathops", "uharfbuzz", "numpy"}:
                raise importlib.metadata.PackageNotFoundError(name)
            return "99.0.0"

        def fake_import(name: str) -> object:
            if name in {"pathops", "uharfbuzz", "numpy"}:
                raise ImportError(name)
            return types.SimpleNamespace()

        report = preflight.check_environment(
            profile="edit-native-pptx",
            version_getter=fake_version,
            importer=fake_import,
        )
        self.assertTrue(report.ok)

    def test_version_and_api_mismatch_reports_incompatible(self) -> None:
        def fake_version(name: str) -> str:
            if name.lower() == "google-genai":
                return "1.68.0"
            return "99.0.0"

        def fake_import(name: str) -> object:
            if name == "pathops":
                return types.SimpleNamespace(
                    Path=object, PathOp=object, PathVerb=object, op=object, simplify=object,
                )
            return types.SimpleNamespace()

        report = preflight.check_environment(
            profile="edit-native-pptx",
            capabilities=("gemini",),
            version_getter=fake_version,
            importer=fake_import,
        )
        if sys.version_info >= (3, 11):
            self.assertFalse(report.ok)
            self.assertEqual([item.package for item in report.incompatible], ["google-genai"])
            self.assertIn("1.68.0", report.incompatible[0].reason)

    def test_source_flags_require_matching_converters_and_advise_curl_cffi_for_wechat(self) -> None:
        def fake_version(name: str) -> str:
            if name.lower() in {"pymupdf", "curl_cffi"}:
                raise importlib.metadata.PackageNotFoundError(name)
            return "99.0.0"

        def fake_import(name: str) -> object:
            if name in {"pymupdf", "fitz", "curl_cffi"}:
                raise ImportError(name)
            if name == "pathops":
                return types.SimpleNamespace(
                    Path=object, PathOp=object, PathVerb=object, op=object, simplify=object,
                )
            return types.SimpleNamespace()

        pdf_report = preflight.check_environment(
            profile="quick",
            sources=("report.pdf",),
            version_getter=fake_version,
            importer=fake_import,
        )
        self.assertFalse(pdf_report.ok)
        self.assertEqual([item.package for item in pdf_report.missing], ["PyMuPDF"])

        web_report = preflight.check_environment(
            profile="quick",
            sources=("https://mp.weixin.qq.com/s/example",),
            version_getter=fake_version,
            importer=fake_import,
        )
        self.assertTrue(web_report.ok)
        self.assertEqual([item.package for item in web_report.advisory], ["curl_cffi"])

    def test_cli_json_output_and_active_environment_pass(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = preflight.main(["--profile", "quick", "--json"])
        self.assertEqual(code, 0, err.getvalue())
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["python"], sys.executable)

    def test_project_init_blocks_before_creating_directory_when_preflight_fails(self) -> None:
        blocked = preflight.PreflightReport(
            profile="quick",
            python_executable="/fake/python",
            python_version="3.12.0",
            missing=[
                preflight.DependencyIssue(
                    package="skia-pathops",
                    required_version=">=0.9.2",
                    installed_version=None,
                    reason="module 'pathops' not installed",
                    required_by=("quick",),
                )
            ],
            install_command="/fake/python -m pip install -r requirements.txt",
        )
        with tempfile.TemporaryDirectory() as tmp:
            out, err = io.StringIO(), io.StringIO()
            with patch.object(preflight, "check_environment", return_value=blocked), redirect_stdout(
                out
            ), redirect_stderr(err):
                code = project_manager.main(["init", "blocked_demo", "--dir", tmp, "--quick-generate"])
            self.assertEqual(code, 1)
            self.assertIn("[BLOCKED]", err.getvalue())
            self.assertIn("skia-pathops", err.getvalue())
            self.assertEqual(list(Path(tmp).iterdir()), [])


class InterpreterAndImportGuardTests(unittest.TestCase):
    def test_script_command_preserves_active_interpreter_without_resolving_venv(self) -> None:
        venv_python = "/tmp/demo-venv/bin/python"
        with patch.object(sys, "executable", venv_python):
            cmd = pm_commands.script_command("svg_to_pptx.py", "projects/demo", "--publish-draft")
        argv = shlex.split(cmd)
        self.assertEqual(argv[0], venv_python)
        self.assertTrue(argv[1].endswith("/svg_to_pptx.py"))
        self.assertEqual(argv[2:], ["projects/demo", "--publish-draft"])

    def test_import_sources_fails_when_sole_convertible_source_fails_conversion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "demo_20261230"
            (project / "svg_output").mkdir(parents=True)
            pdf = Path(tmp) / "only.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
            out, err = io.StringIO(), io.StringIO()
            with patch.object(
                pm_cli.ProjectManager,
                "_import_pdf",
                side_effect=RuntimeError("PyMuPDF is not installed"),
            ), redirect_stdout(out), redirect_stderr(err):
                code = project_manager.main(
                    ["import-sources", str(project), str(pdf), "--copy"],
                )
            self.assertEqual(code, 1, out.getvalue() + err.getvalue())
            self.assertIn("No usable sources imported", err.getvalue())
            self.assertIn("PDF conversion failed", out.getvalue())

    def test_import_sources_warns_on_partial_conversion_failure_when_other_source_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "demo_20261230"
            (project / "svg_output").mkdir(parents=True)
            notes = Path(tmp) / "notes.md"
            notes.write_text("# Notes\n\nContent.\n", encoding="utf-8")
            pdf = Path(tmp) / "broken.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
            out, err = io.StringIO(), io.StringIO()
            with patch.object(
                pm_cli.ProjectManager,
                "_import_pdf",
                side_effect=RuntimeError("PyMuPDF is not installed"),
            ), redirect_stdout(out), redirect_stderr(err):
                code = project_manager.main(
                    ["import-sources", str(project), str(notes), str(pdf), "--copy"],
                )
            self.assertEqual(code, 0, out.getvalue() + err.getvalue())
            self.assertIn("[OK] Imported sources", out.getvalue())
            self.assertIn("1 source conversion(s) failed", err.getvalue())


if __name__ == "__main__":
    unittest.main()
