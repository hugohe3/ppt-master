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
                    Path=object, PathOp=object, PathVerb=object,
                    FillType=object, PathOpsError=Exception, op=object, simplify=object,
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
                    Path=object, PathOp=object, PathVerb=object,
                    FillType=object, PathOpsError=Exception, op=object, simplify=object,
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

    def _pdf_report(
        self, *, version=None, module="pymupdf", tools=(), capabilities=("pdf-reference",),
        sources=(), check_all=False,
    ) -> preflight.PreflightReport:
        def fake_version(name: str) -> str:
            if name == "PyMuPDF":
                if version is None:
                    raise importlib.metadata.PackageNotFoundError(name)
                return version
            return "99.0.0"

        def fake_import(name: str) -> object:
            if name in {"pymupdf", "fitz"} and (version is None or name != module):
                raise ImportError(name)
            if name == "pathops":
                return types.SimpleNamespace(
                    Path=object, PathOp=object, PathVerb=object,
                    FillType=object, PathOpsError=Exception, op=object, simplify=object,
                )
            if name == "google.genai":
                return types.SimpleNamespace(types=types.SimpleNamespace(ImageConfig=lambda background: None))
            return types.SimpleNamespace()

        with patch.object(preflight.shutil, "which", side_effect=lambda cmd: cmd if cmd in tools else None):
            return preflight.check_environment(
                profile="quick", capabilities=capabilities, sources=sources, check_all=check_all,
                version_getter=fake_version, importer=fake_import,
            )

    def test_pdf_reference_prefers_pymupdf_including_legacy_import(self) -> None:
        args = preflight.build_parser().parse_args(["--require", "pdf-reference"])
        for module, tools in (("pymupdf", ()), ("pymupdf", ("pdfinfo", "pdftoppm")), ("fitz", ())):
            with self.subTest(module=module, tools=tools):
                report = self._pdf_report(
                    version="1.23.0", module=module, tools=tools, capabilities=iter(args.require),
                )
                self.assertTrue(report.ok, preflight.format_report(report))
                self.assertFalse(any("Poppler" in warning for warning in report.warnings))

    def test_pdf_reference_warns_on_poppler_without_requiring_pdffonts(self) -> None:
        for version, module in ((None, None), ("1.22.0", "pymupdf"), ("1.23.0", None)):
            with self.subTest(version=version, module=module):
                report = self._pdf_report(version=version, module=module, tools=("pdfinfo", "pdftoppm"))
                self.assertTrue(report.ok, preflight.format_report(report))
                self.assertTrue(any("Poppler" in w and "raster" in w for w in report.warnings))

    def test_pdf_reference_blocks_incomplete_poppler_and_unusable_pymupdf(self) -> None:
        for tools in ((), ("pdfinfo",), ("pdftoppm",), ("pdffonts", "pdftoppm")):
            with self.subTest(tools=tools):
                report = self._pdf_report(tools=tools)
                self.assertFalse(report.ok)
                self.assertEqual([issue.package for issue in report.missing], ["PyMuPDF"])
                rendered = preflight.format_report(report)
                self.assertIn("pdfinfo", rendered)
                self.assertIn("pdftoppm", rendered)
                self.assertIn(report.install_command, rendered)
        outdated = self._pdf_report(version="1.22.0")
        self.assertFalse(outdated.ok)
        self.assertIn("1.22.0", outdated.incompatible[0].reason)
        self.assertIn("pdfinfo", preflight.format_report(outdated))

    def test_pdf_conversion_and_all_stay_strict_even_with_poppler(self) -> None:
        for options in (
            {"sources": ("report.pdf",), "capabilities": ()},
            {"sources": ("report.pdf",)},
            {"capabilities": ("pdf",)},
            {"capabilities": ("pdf-reference", "pdf")},
            {"check_all": True, "capabilities": ()},
            {"check_all": True},
        ):
            with self.subTest(options=options):
                report = self._pdf_report(tools=("pdfinfo", "pdftoppm"), **options)
                self.assertFalse(report.ok)
                self.assertEqual([issue.package for issue in report.missing], ["PyMuPDF"])
                self.assertFalse(any("Poppler" in warning for warning in report.warnings))

    def test_quick_and_images_need_no_pdf_backend(self) -> None:
        for sources in ((), ("cover.png", "chart.webp")):
            with self.subTest(sources=sources):
                report = self._pdf_report(capabilities=(), sources=sources)
                self.assertTrue(report.ok, preflight.format_report(report))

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
            with patch.object(preflight, "check_environment", return_value=blocked):
                with self.assertRaises(preflight.EnvironmentPreflightError):
                    pm_cli.ProjectManager(tmp).init_project("direct_blocked", quick_generate=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_strict_pep440_fallback_rejects_prerelease_unparseable_missing_meta_and_missing_manifest(self) -> None:
        real_import = __import__

        def no_packaging(name, *args, **kwargs):
            if name == "packaging.version" or name == "packaging":
                raise ImportError("no packaging")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=no_packaging):
            self.assertFalse(preflight._version_satisfies_min("0.9.2rc1", "0.9.2"))
            self.assertFalse(preflight._version_satisfies_min("0.9.2.dev1", "0.9.2"))
            self.assertTrue(preflight._version_satisfies_min("0.9.2", "0.9.2"))
            self.assertTrue(preflight._version_satisfies_min("0.9.2.post1", "0.9.2"))
            self.assertIsNone(preflight._version_satisfies_min("unknown", "0.9.2"))

        def missing_meta(name: str) -> str:
            if name.lower() == "skia-pathops":
                raise importlib.metadata.PackageNotFoundError(name)
            return "99.0.0"

        def full_pathops(name: str) -> object:
            return types.SimpleNamespace(
                Path=object, PathOp=object, PathVerb=object,
                FillType=object, PathOpsError=Exception, op=object, simplify=object,
            )

        meta_report = preflight.check_environment(
            profile="quick", version_getter=missing_meta, importer=full_pathops,
        )
        self.assertFalse(meta_report.ok)
        self.assertEqual([i.package for i in meta_report.incompatible], ["skia-pathops"])
        self.assertIn("metadata is missing", meta_report.incompatible[0].reason)

        missing_req_report = preflight.check_environment(
            check_all=True,
            requirements_path=Path("/nonexistent/requirements.txt"),
            version_getter=lambda _: "99.0.0",
            importer=full_pathops,
        )
        self.assertFalse(missing_req_report.ok)
        self.assertEqual([i.package for i in missing_req_report.incompatible], ["requirements.txt"])

    def test_api_probes_catch_incomplete_pathops_and_google_genai_even_when_version_passes(self) -> None:
        def incomplete_import(name: str) -> object:
            if name == "pathops":
                return types.SimpleNamespace(Path=object, PathOp=object, PathVerb=object, op=object, simplify=object)
            if name == "google.genai":
                return types.SimpleNamespace()
            return types.SimpleNamespace()

        report = preflight.check_environment(
            profile="quick",
            capabilities=("gemini",),
            version_getter=lambda _: "99.0.0",
            importer=incomplete_import,
        )
        self.assertFalse(report.ok)
        incompat = {item.package: item.reason for item in report.incompatible}
        self.assertIn("FillType", incompat.get("skia-pathops", ""))
        self.assertIn("PathOpsError", incompat.get("skia-pathops", ""))
        self.assertIn("types", incompat.get("google-genai", ""))

    def test_remote_document_url_checks_converter_and_strips_userinfo(self) -> None:
        def fake_version(name: str) -> str:
            if name.lower() == "pymupdf":
                raise importlib.metadata.PackageNotFoundError(name)
            return "99.0.0"

        def fake_import(name: str) -> object:
            if name in {"pymupdf", "fitz"}:
                raise ImportError(name)
            return types.SimpleNamespace(
                Path=object, PathOp=object, PathVerb=object,
                FillType=object, PathOpsError=Exception, op=object, simplify=object,
            )

        report = preflight.check_environment(
            profile="quick",
            sources=("https://alice:topsecret@example.org/docs/report.pdf",),
            version_getter=fake_version,
            importer=fake_import,
        )
        self.assertFalse(report.ok)
        self.assertEqual([item.package for item in report.missing], ["PyMuPDF"])
        rendered = preflight.format_report(report)
        serialized = json.dumps(report.to_dict())
        self.assertNotIn("topsecret", rendered)
        self.assertNotIn("alice", rendered)
        self.assertNotIn("topsecret", serialized)

    def test_libreoffice_without_pdftoppm_or_pymupdf_emits_preview_warning(self) -> None:
        def fake_which(cmd: str) -> str | None:
            return "/usr/bin/soffice" if cmd == "soffice" else None

        def fake_version(name: str) -> str:
            if name.lower() == "pymupdf":
                raise importlib.metadata.PackageNotFoundError(name)
            return "99.0.0"

        def fake_import(name: str) -> object:
            if name in {"pymupdf", "fitz"}:
                raise ImportError(name)
            return types.SimpleNamespace(
                Path=object, PathOp=object, PathVerb=object,
                FillType=object, PathOpsError=Exception, op=object, simplify=object,
            )

        with patch.object(preflight.shutil, "which", side_effect=fake_which):
            report = preflight.check_environment(
                profile="quick", version_getter=fake_version, importer=fake_import,
            )
        self.assertTrue(report.ok)
        self.assertTrue(any("pdftoppm" in w and "PyMuPDF" in w for w in report.warnings))

    def test_curated_fonts_warn_by_default_and_block_only_when_required(self) -> None:
        def ok_version(name: str) -> str:
            return "99.0.0"

        def ok_import(name: str) -> object:
            return types.SimpleNamespace(
                Path=object, PathOp=object, PathVerb=object,
                FillType=object, PathOpsError=Exception, op=object, simplify=object,
            )

        def missing_fonts(py_exec: str) -> dict[str, object]:
            return {
                "total": 23, "cached": 10, "installed": 0,
                "missing_cached": ["fredoka"], "missing_installed": ["fredoka"],
                "dest_dir": "/tmp/fonts",
                "install_command": f"{py_exec} font_assets.py install",
            }

        def cached_only_fonts(py_exec: str) -> dict[str, object]:
            return {
                "total": 23, "cached": 23, "installed": 0,
                "missing_cached": [], "missing_installed": ["fredoka"],
                "dest_dir": "/tmp/fonts",
                "install_command": f"{py_exec} font_assets.py install",
            }

        def complete_fonts(py_exec: str) -> dict[str, object]:
            return {
                "total": 23, "cached": 23, "installed": 23,
                "missing_cached": [], "missing_installed": [],
                "dest_dir": "/tmp/fonts",
                "install_command": f"{py_exec} font_assets.py install",
            }

        warn_report = preflight.check_environment(
            profile="quick", version_getter=ok_version, importer=ok_import, font_probe=missing_fonts,
        )
        self.assertTrue(warn_report.ok)
        self.assertTrue(any("font_assets.py install" in w and "0/23" in w for w in warn_report.warnings))
        self.assertEqual(warn_report.to_dict()["curated_fonts"]["installed"], 0)

        cached_report = preflight.check_environment(
            profile="quick", version_getter=ok_version, importer=ok_import, font_probe=cached_only_fonts,
        )
        self.assertTrue(cached_report.ok)
        self.assertTrue(any("EOT subsets" in w for w in cached_report.warnings))

        strict_report = preflight.check_environment(
            profile="quick", capabilities=("fonts",),
            version_getter=ok_version, importer=ok_import, font_probe=missing_fonts,
        )
        self.assertFalse(strict_report.ok)
        self.assertEqual([item.package for item in strict_report.missing], ["curated-ofl-fonts"])
        rendered = preflight.format_report(strict_report)
        self.assertIn("[BLOCKED]", rendered)
        self.assertIn("font_assets.py install", rendered)

        clean_report = preflight.check_environment(
            profile="quick", capabilities=("fonts",),
            version_getter=ok_version, importer=ok_import, font_probe=complete_fonts,
        )
        self.assertTrue(clean_report.ok)
        self.assertFalse(any("Curated OFL fonts" in w for w in clean_report.warnings))

    def test_format_cli_command_uses_windows_quoting_without_single_quotes(self) -> None:
        win_plain = pm_commands.format_cli_command(
            [r"C:\venv\Scripts\python.exe", "-m", "pip", "install"], platform="win32",
        )
        self.assertEqual(win_plain, r"C:\venv\Scripts\python.exe -m pip install")
        self.assertNotIn("'", win_plain)
        win_space = preflight.format_cli_command(
            [r"C:\Program Files\Python314\python.exe", "-m", "pip"], platform="win32",
        )
        self.assertTrue(win_space.startswith(r'"C:\Program Files\Python314\python.exe" '))
        self.assertNotIn("'", win_space)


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

    def test_import_sources_fails_when_pptx_intake_succeeds_but_ppt_to_md_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "demo_20261230"
            (project / "svg_output").mkdir(parents=True)
            deck = Path(tmp) / "only.pptx"
            deck.write_bytes(b"PK\x03\x04")
            out, err = io.StringIO(), io.StringIO()
            with patch.object(
                pm_cli.ProjectManager,
                "_import_pptx_intake",
                return_value=project / "analysis",
            ), patch.object(
                pm_cli.ProjectManager,
                "_import_presentation",
                side_effect=RuntimeError("ppt_to_md failed"),
            ), redirect_stdout(out), redirect_stderr(err):
                code = project_manager.main(["import-sources", str(project), str(deck), "--copy"])
            self.assertEqual(code, 1, out.getvalue() + err.getvalue())
            self.assertIn("No usable sources imported", err.getvalue())

    def test_import_sources_fails_when_only_failed_pdf_and_conversion_profile_sidecar_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "demo_20261230"
            (project / "svg_output").mkdir(parents=True)
            pdf = Path(tmp) / "only.pdf"
            pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
            sidecar = Path(tmp) / "only.conversion_profile.json"
            sidecar.write_text('{"converter": "pdf_to_md.py"}\n', encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with patch.object(
                pm_cli.ProjectManager,
                "_import_pdf",
                side_effect=RuntimeError("PyMuPDF is not installed"),
            ), redirect_stdout(out), redirect_stderr(err):
                code = project_manager.main(
                    ["import-sources", str(project), str(pdf), str(sidecar), "--copy"],
                )
            self.assertEqual(code, 1, out.getvalue() + err.getvalue())
            self.assertIn("No usable sources imported", err.getvalue())

    def test_import_sources_warns_when_url_fails_in_mixed_batch_and_forwards_tool_stderr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "demo_20261230"
            (project / "svg_output").mkdir(parents=True)
            notes = Path(tmp) / "notes.md"
            notes.write_text("# Notes\n\nBody.\n", encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with patch.object(
                pm_cli.ProjectManager,
                "_import_url",
                side_effect=RuntimeError("verification page"),
            ), redirect_stdout(out), redirect_stderr(err):
                code = project_manager.main(
                    ["import-sources", str(project), str(notes), "https://example.invalid/a", "--copy"],
                )
            self.assertEqual(code, 0, out.getvalue() + err.getvalue())
            self.assertIn("1 source conversion(s) failed", err.getvalue())

        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            pm_cli.ProjectManager()._run_tool(
                [sys.executable, "-c", "import sys; print('ok'); print('[WARN] skipped bad img', file=sys.stderr)"]
            )
        self.assertIn("ok", out.getvalue())
        self.assertIn("[WARN] skipped bad img", err.getvalue())

    def test_remote_document_checks_only_converter_dependency_before_writing_file(self) -> None:
        sys.path.insert(0, str(SCRIPTS_DIR / "source_to_md"))
        import web_to_md

        # Source-only preflight must not require PPTX export packages (python-pptx / XlsxWriter).
        def only_pymupdf_version(name: str) -> str:
            if name.lower() == "pymupdf":
                return "1.25.0"
            raise importlib.metadata.PackageNotFoundError(name)

        def only_pymupdf_import(name: str) -> object:
            if name in {"pymupdf", "fitz"}:
                return types.SimpleNamespace()
            raise ImportError(name)

        slim_ok = preflight.check_environment(
            profile=None,
            sources=("remote.pdf",),
            version_getter=only_pymupdf_version,
            importer=only_pymupdf_import,
        )
        self.assertTrue(slim_ok.ok, slim_ok.to_dict())

        # Missing PyMuPDF blocks before writing any raw PDF to disk, without reporting PPTX packages.
        def missing_pymupdf_version(name: str) -> str:
            raise importlib.metadata.PackageNotFoundError(name)

        def missing_pymupdf_import(name: str) -> object:
            raise ImportError(name)

        real_check = preflight.check_environment
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            preflight,
            "check_environment",
            side_effect=lambda **kwargs: real_check(
                **kwargs,
                version_getter=missing_pymupdf_version,
                importer=missing_pymupdf_import,
            ),
        ):
            out_md = Path(tmp) / "report.md"
            ok, _, err, saved = web_to_md._convert_remote_document(
                "https://example.org/report.pdf", b"%PDF-1.4\n", ".pdf", str(out_md),
            )
            self.assertFalse(ok)
            self.assertIsNone(saved)
            self.assertIn("PyMuPDF", err or "")
            self.assertNotIn("python-pptx", err or "")
            self.assertNotIn("XlsxWriter", err or "")
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
