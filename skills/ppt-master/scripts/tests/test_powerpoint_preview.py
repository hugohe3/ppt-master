#!/usr/bin/env python3
"""
PPT Master - Windows Preview Boundary Tests

Exercise the PowerShell worker contract and slide comparisons without Office.

Usage:
    python3 -m unittest tests.test_powerpoint_preview

Examples:
    python3 -m unittest tests.test_powerpoint_preview.PowerPointExportTests

Dependencies:
    Pillow, optional PyMuPDF
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import powerpoint_diff  # noqa: E402
from pptx_delivery import powerpoint  # noqa: E402
from pptx_delivery.pdf import load_pymupdf  # noqa: E402

_ENGINE = load_pymupdf()


class PowerPointExportTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.pptx = self.root / "deck [会议] O'Neil $foo & (2).pptx"
        self.pptx.touch()
        self.target = self.root / "preview [会议] $x ' &.pdf"

    def _export(self, worker) -> dict:
        with (
            patch.object(sys, "platform", "win32"),
            patch.object(powerpoint, "find_powershell", return_value="powershell.exe"),
            patch.object(subprocess, "run", side_effect=worker) as run,
        ):
            try:
                return powerpoint.export_powerpoint_pdf(self.pptx, self.target, timeout=45)
            finally:
                self.assertEqual(run.call_count, 1)

    def test_worker_receives_paths_as_data_and_returns_the_actual_method(self) -> None:
        def run(command, **kwargs):
            self.assertEqual(command[:5], ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-STA"])
            self.assertEqual(command[-2], "-EncodedCommand")
            self.assertLess(len(subprocess.list2cmdline(command)), 32767)
            self.assertFalse(kwargs.get("shell"))
            self.assertNotIn("Bypass", command)
            script = base64.b64decode(command[-1]).decode("utf-16-le")
            self.assertNotIn(str(self.pptx), script)
            self.assertNotIn(str(self.target), script)
            env = kwargs["env"]
            self.assertEqual(env["PPT_MASTER_DIFF_INPUT"], str(self.pptx))
            self.assertEqual(env["PPT_MASTER_DIFF_OUTPUT"], str(self.target))
            self.assertEqual(env["PPT_MASTER_DIFF_TIMEOUT"], "45")
            self.assertEqual(env["PPT_MASTER_DIFF_FORMAT"], "pdf")
            self.assertEqual(kwargs["timeout"], 45)
            self.assertEqual(os.environ["PPT_MASTER_DIFF_OUTPUT"], "untrusted")
            Image.new("RGB", (64, 48), "red").save(self.target, "PDF")
            return subprocess.CompletedProcess(command, 0, json.dumps(metadata), "")

        for method in ("ExportAsFixedFormat", "SaveAs"):
            with self.subTest(method=method), patch.dict(os.environ, {"PPT_MASTER_DIFF_OUTPUT": "untrusted"}):
                self.target = self.root / f"{method} [会议] $x ' &.pdf"
                metadata = {"export_method": method, "backend_version": "16.0"}
                if method == "SaveAs":
                    metadata["binding_hresult"] = -2147352571
                self.assertEqual(self._export(run), metadata)
                self.assertTrue(self.target.read_bytes().startswith(b"%PDF-"))

    def test_session_checks_precede_com_and_guard_close_and_quit(self) -> None:
        script = powerpoint._EXPORT_SCRIPT
        self.assertIn('GetProcessesByName("POWERPNT")', script)
        self.assertIn("SessionId -eq $session", script)
        busy = script.index("if ($existing.Count -gt 0)")
        self.assertLess(script.index("$mutex.WaitOne"), busy)
        self.assertLess(busy, script.index("if ($isPdf) { throw"))
        self.assertLess(script.index("if ($isPdf) { throw"), script.index("GetActiveObject"))
        self.assertIn("} else {", script[script.index("GetActiveObject"):script.index("New-Object -ComObject")])
        self.assertIn("$current[0].Id -eq $serverId", script)
        self.assertIn("$current[0].StartTime -eq $serverStart", script)
        self.assertIn("$server.CommandLine -match", script)
        self.assertLess(script.index("if ($isPdf -and (!$ownsApplication"), script.index("DisplayAlerts = 1"))
        for collection in ("Windows", "ProtectedViewWindows", "SlideShowWindows"):
            self.assertIn(f"$powerPoint.{collection}.Count -eq 0", script)
        self.assertIn("$presentation.FullName -ne $inputPath", script)
        self.assertIn("$presentations.Count -ne ($before + 1)", script)
        self.assertNotIn("ActivePresentation", script)
        self.assertEqual(script.count(".Close()"), 1)
        self.assertEqual(script.count(".Quit()"), 1)
        self.assertRegex(script, r"(?s)if \(\$ownsPresentation -and .*?\) \{\s*\$presentation.Close\(\)")
        self.assertRegex(script, r"if \(\$ownsApplication -and \(Test-OwnedProcess\).*Count -eq 0\) \{"
                                 r"\s*\$powerPoint.Quit\(\)")
        self.assertRegex(script, r"(?s)DisplayAlerts = 1.*?AutomationSecurity = 3\s+"
                                 r".*?Open\(\$inputPath, -1, 0, 0\)\s+\} finally \{"
                                 r"\s+\$powerPoint.AutomationSecurity = \$previousSecurity.*?\} finally \{"
                                 r"\s+if \(\$isPdf\) \{ \$powerPoint.DisplayAlerts = \$previousAlerts")
        self.assertIn("$mutex.ReleaseMutex()", script)
        self.assertNotIn("stop-process", script.lower())
        self.assertNotIn("taskkill", script.lower())

    def test_pdf_fallback_is_limited_to_dispatch_binding_errors(self) -> None:
        script = powerpoint._EXPORT_SCRIPT
        self.assertIn("ExportAsFixedFormat($outputPath, 2, 2, 0, 1, 1, 0, $null, 1)", script)
        self.assertEqual(script.count(".SaveAs("), 1)
        handler = script.split("ExportAsFixedFormat(", 1)[1].split("$presentation.SaveAs($fallback, 32)", 1)[0]
        self.assertIn("$_.Exception.GetBaseException().HResult", handler)
        self.assertIn("if ($hr -notin @(0x80020005, 0x8002000E, 0x80020004, 0x8002000F)) { throw }", handler)
        self.assertIn("[IO.File]::Exists($outputPath)", handler)
        self.assertIn("[DateTime]::UtcNow -ge $deadline", handler)
        self.assertIn('ChangeExtension($outputPath, "fallback.pdf")', handler)

    def test_busy_denied_and_timeout_never_trigger_a_second_command(self) -> None:
        for code, stage in (("powerpoint_busy", "startup"), ("powerpoint_protected_view", "open"),
                            ("powerpoint_export_failed", "export")):
            failure = {"error": "blocked", "error_code": code, "native_error": -2147024891, "stage": stage}
            worker = [subprocess.CompletedProcess([], 1, "", json.dumps(failure))]
            with self.subTest(code=code), self.assertRaises(powerpoint.PowerPointError) as error:
                self._export(worker)
            self.assertEqual(error.exception.error_code, code)
            self.assertEqual(error.exception.stage, stage)
            self.assertEqual(error.exception.native_error, -2147024891)
        with self.assertRaises(powerpoint.PowerPointError) as error:
            self._export(subprocess.TimeoutExpired("powershell.exe", 45))
        self.assertEqual(error.exception.error_code, "powerpoint_timeout")

    def test_missing_empty_or_damaged_exports_cannot_pass(self) -> None:
        for index, content in enumerate((None, b"", b"broken", b"%PDF-1.7\nstartxref\n0\n%%EOF\n")):
            self.target = self.root / f"bad-{index}.pdf"

            def run(command, **kwargs):
                if content is not None:
                    self.target.write_bytes(content)
                return subprocess.CompletedProcess(command, 0, '{"export_method":"ExportAsFixedFormat"}', "")

            with self.subTest(content=content), self.assertRaises(powerpoint.PowerPointError) as error:
                self._export(run)
            self.assertEqual(error.exception.error_code, "pdf_invalid")

    def test_without_pymupdf_check_the_export_before_poppler_runs(self) -> None:
        with patch("pptx_delivery.pdf.load_pymupdf", return_value=None):
            Image.new("RGB", (64, 48), "blue").save(self.target, "PDF")
            powerpoint._validate_pdf(self.target)
            self.target.write_bytes(b"%PDF-1.7\ncorrupt\nstartxref\n9\n%%EOF\n")
            with self.assertRaises(powerpoint.PowerPointError) as error:
                powerpoint._validate_pdf(self.target)
            self.assertEqual(error.exception.error_code, "pdf_invalid")

    @unittest.skipUnless(_ENGINE, "PyMuPDF required to construct encrypted PDF fixtures")
    def test_encrypted_export_including_empty_user_password_is_never_rewritten(self) -> None:
        with _ENGINE.open() as document:
            document.new_page()
            for password in ("", "password"):
                self.target = self.root / f"protected-{password}.pdf"
                data = document.tobytes(encryption=_ENGINE.PDF_ENCRYPT_AES_128, owner_pw="owner", user_pw=password)
                self.target.write_bytes(data)
                for engine in (_ENGINE, None):
                    with (
                        self.subTest(password=password, engine=engine),
                        patch("pptx_delivery.pdf.load_pymupdf", return_value=engine),
                        self.assertRaises(powerpoint.PowerPointError) as error,
                    ):
                        powerpoint._validate_pdf(self.target)
                    self.assertEqual(error.exception.error_code, "pdf_protected")
                    self.assertEqual(self.target.read_bytes(), data)

    def test_preexisting_pdf_is_never_accepted_or_overwritten(self) -> None:
        self.target.write_bytes(b"original")
        with patch.object(subprocess, "run") as worker, self.assertRaises(ValueError):
            powerpoint.export_powerpoint_pdf(self.pptx, self.target)
        worker.assert_not_called()
        self.assertEqual(self.target.read_bytes(), b"original")


class MappedDiffTests(unittest.TestCase):
    def test_preview_compares_only_this_runs_images_at_original_slide_numbers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.object(powerpoint_diff, "_export_powerpoint") as export:
            root = Path(tmp)
            deck = root / "deck.pptx"
            full = root / "all"
            current = root / "current"
            full.mkdir()
            current.mkdir()
            files = []
            for i, color in enumerate(("red", "green", "red", "blue", "red"), 1):
                image = Image.new("RGB", (64, 48), color)
                image.save(full / f"{i:02d}.png")
                if i in (2, 4):
                    files.append(current / f"slide-{len(files) + 1:02d}.png")
                    image.save(files[-1])
            (current / "slide-03.png").write_bytes(b"stale")
            result = powerpoint_diff.compare_with_powerpoint(deck, full, actual_pngs=files, pdf_slide_indices=[2, 4])
            self.assertEqual(result["status"], "passed")
            self.assertEqual([item["slide"] for item in result["slides"]], [2, 4])
            reverse = powerpoint_diff.compare_with_powerpoint(
                deck, current, actual_dir=full, reference_pngs=files, pdf_slide_indices=[2, 4],
            )
            self.assertEqual(reverse["status"], "passed")
            self.assertEqual([item["slide"] for item in reverse["slides"]], [2, 4])
            partial = powerpoint_diff.compare_with_powerpoint(
                deck, full, actual_pngs=files, pdf_slide_indices=[2, 4],
                reference_pngs=[full / "02.png", full / "04.png"],
            )
            self.assertEqual(partial["status"], "passed")
            skipped = powerpoint_diff.compare_with_powerpoint(deck, current, actual_pngs=files)
            self.assertEqual(skipped["status"], "skipped_no_independent_reference")
            missing = powerpoint_diff.compare_with_powerpoint(
                deck, full, actual_pngs=files, pdf_slide_indices=[2, 4],
                reference_pngs=[full / f"{i:02d}.png" for i in (1, 3, 4, 5)],
            )
            self.assertEqual(missing["status"], "render_failed")
            self.assertIn("Incomplete", missing["reason"])
            export.assert_not_called()
