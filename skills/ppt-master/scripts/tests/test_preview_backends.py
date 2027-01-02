#!/usr/bin/env python3
"""
PPT Master - Preview Backend Tests

Check discovery, backend selection and preview receipts without desktop Office.

Usage:
    python3 -m unittest tests.test_preview_backends

Examples:
    python3 -m unittest tests.test_preview_backends.DiscoveryTests

Dependencies:
    Pillow, python-pptx, optional PyMuPDF
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from pptx import Presentation
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI

_SCRIPTS = Path(__file__).resolve().parents[1]
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import pptx_preview  # noqa: E402
import preflight  # noqa: E402
from pptx_delivery import renderers  # noqa: E402
from pptx_delivery.powerpoint import PowerPointError  # noqa: E402
from project_management import quick_verify  # noqa: E402

_ENGINE = pptx_preview.load_pymupdf()
_WINDOWS = renderers.PreviewCapabilities("win32", powerpoint=True, powershell="powershell.exe", pymupdf=True)


class DiscoveryTests(unittest.TestCase):
    def test_com_registration_checks_both_views_and_real_local_server_without_launch(self) -> None:
        clsid = "{91493441-5A91-11CF-8700-00AA0060263B}"
        keys = {r"PowerPoint.Application\CLSID": clsid}
        server = rf"CLSID\{clsid}\LocalServer32"
        calls = []

        def key(root, name, reserved, access):
            calls.append((name, access))
            if access != 0x201 or name not in keys:
                raise FileNotFoundError(name)
            return nullcontext(keys[name])

        registry = SimpleNamespace(
            KEY_READ=1, KEY_WOW64_64KEY=0x100, KEY_WOW64_32KEY=0x200, HKEY_CLASSES_ROOT=0,
            REG_SZ=1, REG_EXPAND_SZ=2, OpenKey=key, QueryValueEx=lambda value, name: (value, 1),
        )
        with (
            tempfile.TemporaryDirectory(prefix="Program Files ") as tmp,
            patch.dict(sys.modules, winreg=registry),
            patch.object(sys, "platform", "win32"),
            patch.dict(os.environ, {"SystemRoot": tmp}),
            patch.object(renderers, "find_soffice", return_value=None),
            patch.object(subprocess, "Popen", side_effect=AssertionError("Office probe launched a process")),
        ):
            exe = Path(tmp) / "POWERPNT.EXE"
            shell = Path(tmp) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            self.assertFalse(renderers.powerpoint_registered())
            keys[server] = f'"{exe}" /automation'
            self.assertFalse(renderers.powerpoint_registered())
            exe.touch()
            with patch.object(renderers.shutil, "which", side_effect={str(shell): str(shell)}.get):
                caps = renderers.probe_preview_capabilities(pymupdf_available=True)
            self.assertTrue(caps.powerpoint)
            self.assertEqual(caps.powershell, str(shell))
            self.assertEqual(calls[-3:], [
                (r"PowerPoint.Application\CLSID", 0x101), (r"PowerPoint.Application\CLSID", 0x201), (server, 0x201),
            ])
            keys[server] = f"{exe} -Embedding"
            self.assertTrue(renderers.powerpoint_registered())
            keys[r"PowerPoint.Application\CLSID"] = "broken"
            self.assertFalse(renderers.powerpoint_registered())

    def test_explicit_choices_and_optional_automation_never_guess_another_renderer(self) -> None:
        select = renderers.select_preview_backend
        both = replace(_WINDOWS, soffice="soffice")
        self.assertEqual(select(both, "auto").backend, "libreoffice")
        self.assertTrue(select(both, "auto", require_odp=True).supports_impress_odp)
        self.assertEqual(select(both, "powerpoint").backend, "powerpoint")
        self.assertEqual(select(_WINDOWS, "auto").backend, "powerpoint")
        self.assertFalse(select(_WINDOWS, "auto").supports_impress_odp)
        with self.assertRaisesRegex(RuntimeError, "LibreOffice"):
            select(_WINDOWS, "libreoffice")
        with self.assertRaisesRegex(RuntimeError, "Impress"):
            select(_WINDOWS, "auto", require_odp=True)
        with self.assertRaisesRegex(ValueError, "--odp"):
            select(both, "powerpoint", require_odp=True)
        self.assertIsNone(select(_WINDOWS, "auto", allow_desktop_automation=False).backend)
        with self.assertRaisesRegex(RuntimeError, "disabled"):
            select(both, "powerpoint", allow_desktop_automation=False)
        for caps in (replace(_WINDOWS, platform="linux"), replace(_WINDOWS, platform="darwin"),
                     replace(_WINDOWS, powershell=None), replace(_WINDOWS, powerpoint=False)):
            with self.subTest(caps=caps):
                self.assertIsNone(select(caps, "auto").backend)
                with self.assertRaises(RuntimeError):
                    select(replace(caps, soffice="soffice"), "powerpoint")

    def test_preflight_separates_static_desktop_rasterizer_and_impress_capabilities(self) -> None:
        for caps in (_WINDOWS, replace(_WINDOWS, pdftoppm="pdftoppm", pymupdf=False)):
            with self.subTest(caps=caps), patch.object(renderers, "probe_preview_capabilities", return_value=caps):
                report = preflight.check_environment(profile=None, capabilities=("pptx-preview",))
                self.assertTrue(report.ok)
                self.assertEqual(report.preview["backend"], "powerpoint")
                self.assertEqual(report.preview["rasterizer"], caps.rasterizer)
                self.assertEqual(report.preview["pdf_audit"], caps.pymupdf)
                self.assertFalse(report.preview["impress_odp"])
                self.assertIn("has not been started", preflight.format_report(report))
                self.assertTrue(any("Impress ODP" in note for note in report.warnings))
                blocked = preflight.check_environment(profile=None, capabilities=("impress-odp",))
                self.assertFalse(blocked.ok)
                self.assertNotIn("pip install", preflight.format_report(blocked))
        with patch.object(renderers, "probe_preview_capabilities", return_value=replace(_WINDOWS, pymupdf=False)):
            blocked = preflight.check_environment(profile=None, capabilities=("powerpoint-preview",))
            self.assertFalse(blocked.ok)
            self.assertIn("pdftoppm", preflight.format_report(blocked))


class PreviewBundleTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name).resolve() / "validation/preview"
        self.out.mkdir(parents=True)
        self.pptx = self.out / "draft.pptx"
        deck = Presentation()
        chart = Part(PackURI("/ppt/charts/chartEx7.xml"), "application/xml", deck.part.package, b"<chartSpace/>")
        for i in range(1, 6):
            slide = deck.slides.add_slide(deck.slide_layouts[5])
            slide.shapes.title.text = f"Title {i}"
            if i % 2:
                slide._element.set("show", "0")
            if i in (1, 4):
                slide.part.relate_to(chart, "http://schemas.microsoft.com/office/2014/relationships/chartEx")
        slide.shapes.title.click_action.hyperlink.address = "https://example.org/"
        deck.save(self.pptx)

    def _run(self, export, *args, expected=0, caps=_WINDOWS):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(renderers, "probe_preview_capabilities", return_value=caps),
            patch.object(pptx_preview, "export_powerpoint_pdf", side_effect=export),
            patch.object(pptx_preview, "_convert", side_effect=AssertionError("unexpected LibreOffice conversion")),
            patch.object(pptx_preview, "fontconfig_env", side_effect=AssertionError("unexpected Fontconfig overlay")),
            redirect_stdout(out), redirect_stderr(err),
        ):
            code = pptx_preview.main([str(self.pptx), "--json", "--dpi", "24", *args])
        self.assertEqual(code, expected, err.getvalue())
        return json.loads(out.getvalue())

    @staticmethod
    def _export(source, path, *, timeout):
        with _ENGINE.open() as doc:
            for i in (2, 4):
                doc.new_page(width=144, height=108).insert_text((15, 20), f"Title {i}")
            doc.save(path)
        return {"export_method": "ExportAsFixedFormat"}

    @unittest.skipUnless(_ENGINE, "PyMuPDF required to inspect bookmarks")
    def test_hidden_slides_are_omitted_from_pdf_bookmarks_png_badges_and_chartex(self) -> None:
        stale = self.out / "chartex_svg/slide-01.png"
        stale.parent.mkdir()
        stale.write_bytes(b"old")
        with (
            patch.object(pptx_preview, "_draft_svgs", side_effect=AssertionError("unexpected SVG preview")),
            patch("powerpoint_diff._export_powerpoint", side_effect=AssertionError("duplicate COM export")),
            patch.object(pptx_preview, "build_contact_sheet", wraps=pptx_preview.build_contact_sheet) as sheet,
        ):
            result = self._run(self._export, "--office-diff")
        self.assertEqual(result["backend"], "powerpoint")
        self.assertEqual(result["renderer"], "powerpoint-com")
        self.assertEqual(result["page_scope"], "visible")
        self.assertEqual(result["pdf_slide_indices"], [2, 4])
        self.assertEqual(result["hidden_slides"], [1, 3, 5])
        self.assertEqual(result["chartex_slides"], [4])
        self.assertNotIn("chartex_preview_note", result)
        self.assertNotIn("chartex_svg_previews", result)
        self.assertFalse(stale.exists())
        self.assertEqual(result["odp_status"], "not_supported")
        self.assertNotIn("odp", result)
        self.assertEqual(result["office_diff"]["status"], "skipped_no_independent_reference")
        names = ["slide-02.png", "slide-04.png"]
        self.assertEqual([Path(p).name for p in result["pngs"]], names)
        self.assertEqual([p.name for p in sheet.call_args.args[0]], names)
        with _ENGINE.open(result["pdf"]) as pdf:
            self.assertEqual(pdf.get_toc(), [[1, "Title 2", 1], [1, "Title 4", 2]])

    @unittest.skipUnless(_ENGINE, "PyMuPDF required to inspect bookmarks")
    def test_native_hierarchical_outline_is_preserved_without_rewriting(self) -> None:
        toc = [[1, "A", 1], [2, "Detail", 1], [1, "B", 2]]
        with _ENGINE.open() as doc:
            doc.new_page()
            doc.new_page()
            doc.set_toc(toc)
            data = doc.tobytes()

        def export(source, target, *, timeout):
            target.write_bytes(data)
            return {"export_method": "SaveAs"}

        result = self._run(export, "--backend", "powerpoint", caps=replace(_WINDOWS, soffice="soffice"))
        self.assertEqual(result["pdf_toc_source"], "native")
        self.assertEqual(result["pdf_toc_entries"], 3)
        self.assertEqual(Path(result["pdf"]).read_bytes(), data)

    def test_poppler_only_rejects_missing_or_extra_pages_before_replacing_outputs(self) -> None:
        def export(source, target, *, timeout):
            target.write_bytes(b"mock")
            return {"export_method": "SaveAs"}

        def poppler(command, **kwargs):
            for i in range(pages):
                Image.new("RGB", (20, 10)).save(command[-1] + f"-{i+1}.ppm")
            return subprocess.CompletedProcess(command, 0)

        old = self.out / "draft.pdf"
        old.write_bytes(b"keep")
        caps = replace(_WINDOWS, pdftoppm="pdftoppm", pymupdf=False)
        with (
            patch.object(pptx_preview, "load_pymupdf", return_value=None),
            patch("subprocess.run", side_effect=poppler),
        ):
            for pages in (1, 3, 5):
                result = self._run(export, expected=1, caps=caps)
                self.assertEqual(result["error_code"], "pdf_page_mapping_mismatch")
                self.assertEqual(old.read_bytes(), b"keep")
                self.assertFalse((self.out / "contact_sheet.png").exists())
            pages = 2
            self.assertEqual(self._run(export, caps=caps)["pdf_slide_indices"], [2, 4])

    def test_cli_conflicts_and_missing_tools_never_start_powerpoint(self) -> None:
        unexpected = AssertionError("unexpected COM call")
        with self.assertRaises(SystemExit) as error:
            self._run(unexpected, "--backend", "powerpoint", "--odp")
        self.assertEqual(error.exception.code, 2)
        self.assertIn("Impress", self._run(unexpected, "--odp", expected=1)["error"])
        failure = self._run(unexpected, expected=1, caps=replace(_WINDOWS, pymupdf=False))
        self.assertEqual(failure["error_code"], "rasterizer_not_found")
        failure = self._run(PowerPointError("busy", "powerpoint_busy", "startup"), expected=1)
        self.assertEqual(failure["backend"], "powerpoint")
        self.assertEqual((failure["error_code"], failure["stage"]), ("powerpoint_busy", "startup"))

    def test_linked_media_and_hard_linked_outputs_stop_before_automation(self) -> None:
        deck = Presentation(self.pptx)
        deck.slides[1].part.relate_to(
            "https://example.org/image.png",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image", is_external=True,
        )
        deck.save(self.pptx)
        unexpected = AssertionError("unexpected COM call")
        failure = self._run(unexpected, expected=1)
        self.assertEqual(failure["error_code"], "powerpoint_external_content")
        before = self.pptx.read_bytes()
        alias = self.out / "contact_sheet.png"
        alias.hardlink_to(self.pptx)
        self.assertIn("hard links", self._run(unexpected, expected=1)["error"])
        self.assertEqual(self.pptx.read_bytes(), before)


class QuickReceiptTests(unittest.TestCase):
    def test_busy_is_optional_only_for_auto_and_other_failures_always_block(self) -> None:
        failure = {"status": "failed", "error_code": "powerpoint_busy", "error": "busy"}
        with (
            patch.object(renderers, "probe_preview_capabilities", return_value=_WINDOWS),
            patch.object(quick_verify, "_run", return_value=failure),
        ):
            draft = Path("draft.pptx")
            summary = {}
            self.assertEqual(quick_verify._preview(draft, False, summary, check_motion=True), [])
            self.assertEqual(summary["preview_status"], "skipped_renderer_busy")
            for options in ({"required": True}, {"requested": "powerpoint"}):
                with self.assertRaisesRegex(RuntimeError, "busy"):
                    quick_verify._preview(draft, False, {}, check_motion=True, **options)
            failure.update(error_code="powerpoint_timeout", error="timeout")
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                quick_verify._preview(draft, False, {}, check_motion=True)

    def test_budget_keeps_coverage_and_complete_command_with_large_reports(self) -> None:
        core = {
            "status": "passed", "preview_status": "passed", "preview_backend": "powerpoint",
            "preview_rasterizer": "pdftoppm", "odp_status": "skipped_backend_unsupported",
            "publish_command": "python export.py " + "稿" * 500,
        }
        coverage = {"status": "passed-with-advisories", "pdf_checked": False, "odp_checked": False}
        encoded = quick_verify._json_receipt({
            **core, "delivery": {**coverage, "source_reconciliation": {"notes": "\x01" * 10000}},
            "contact_sheet": "图" * 500, "postflight": {"details": "x" * 5000},
        })
        self.assertLess(len(encoded.encode("utf-8")) + 1, 2400)
        receipt = json.loads(encoded)
        self.assertEqual({key: receipt[key] for key in core}, core)
        self.assertEqual(receipt["delivery"], coverage)
