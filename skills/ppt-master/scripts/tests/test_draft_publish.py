#!/usr/bin/env python3
"""
PPT Master - Draft and Publication Integration Tests

Exercise the exporter and delivery checker against a temporary Quick Mode project.

Usage:
    python3 -m unittest tests.test_draft_publish

Examples:
    python3 -m unittest tests.test_draft_publish.DraftPublishTests

Dependencies:
    Repository scripts and optional PyMuPDF for the PDF fixture.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import pptx_delivery_check  # noqa: E402
import svg_quality_checker  # noqa: E402
from pptx_delivery.pdf import load_pymupdf  # noqa: E402
from svg_to_pptx.pptx_package import cli as export_cli  # noqa: E402

_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
    'data-pptx-page-role="cover" font-family="Arial, sans-serif">'
    '<g id="cover-title" data-pptx-bounds="80 120 600 120">'
    '<text x="80" y="180" font-size="40" font-weight="bold" fill="#1A1A1A">Draft one</text>'
    '</g></svg>\n'
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class DraftPublishTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / "sample_ppt169_20261220"
        self.svg = self.project / "svg_output" / "01_cover.svg"
        self.svg.parent.mkdir(parents=True)
        self.svg.write_text(_SVG, encoding="utf-8")
        self.notes = self.project / "notes" / "01_cover.md"
        self.notes.parent.mkdir()
        self.notes.write_text("Speaker notes.", encoding="utf-8")
        self.animations = self.project / "animations.json"
        self.animations.write_text('{"defaults":{"transition":{"effect":"fade"}}}', encoding="utf-8")
        self.exports = self.project / "exports"
        self.backup = self.project / "backup"
        self.validation = self.project / "validation"
        self.preview = self.validation / "preview"
        self.draft = self.preview / "draft.pptx"
        self.report = self.preview / "draft.report.json"
        self.meta = self.preview / "draft_meta.json"
        self.receipt = self.preview / "delivery_receipt.json"
        self.pdf = self.preview / "draft.pdf"

    def _export(self, *args: str, reject: bool = False) -> str:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = export_cli.main([str(self.project), *args])
            except SystemExit as exc:
                code = exc.code
        if reject:
            self.assertNotEqual(code, 0, stdout.getvalue())
            self.assertTrue(stderr.getvalue().strip())
            self.assertEqual(list(self.exports.glob("*")), [])
            self.assertEqual(list(self.backup.glob("*")), [])
            self.assertEqual(list(self.validation.glob("*.report.json")), [])
            return stderr.getvalue()
        self.assertEqual(code, 0, stdout.getvalue() + stderr.getvalue())
        return stdout.getvalue()

    def _draft(self, *flags: str) -> dict:
        argv = [
            "svg_quality_checker.py", str(self.project), "--quick-generate",
            "--canonical-authoring", "--stage", "final", "--receipt", "json",
        ]
        with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as result:
                svg_quality_checker.main()
        self.assertEqual(result.exception.code, 0, output.getvalue())
        log = self._export("--quick-generate", "--draft", *flags)
        self.assertIn(f"[PPTX] {self.draft}", log)
        self.assertIn(f"[REPORT] {self.report}", log)
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertEqual(meta["draft_sha256"], _sha256(self.draft))
        self.assertEqual(meta["report_sha256"], _sha256(self.report))
        return meta

    def _check(self, *flags: str) -> dict:
        with redirect_stdout(io.StringIO()) as output:
            code = pptx_delivery_check.main([
                str(self.draft), "--json", "--receipt-out", str(self.receipt), *flags,
            ])
        self.assertEqual(code, 0, output.getvalue())
        receipt = json.loads(self.receipt.read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "passed")
        self.assertEqual(receipt["blocking_count"], 0)
        self.assertEqual(receipt["pptx_sha256"], _sha256(self.draft))
        return receipt

    def test_font_mode_is_bound_to_metadata_report_and_receipt(self) -> None:
        default = self._draft()
        self.assertEqual(default["build_options"]["font_embed"], "subset")
        staged = self._draft("--font-embed", "editable", "--no-font-download")
        self.assertNotEqual(staged["svg_fingerprint"], default["svg_fingerprint"])
        self.assertEqual(staged["build_options"], {"font_embed": "editable"})
        self.assertEqual(self._check()["font_embed"], "editable")
        checked = self._check("--source-report", str(self.report))
        self.assertEqual(checked["font_embed"], "editable")
        for flags in ([], ["--font-embed", "none"], ["--font-embed", "full"]):
            self.assertIn("--font-embed", self._export("--publish-draft", *flags, reject=True))
        publish = ("--publish-draft", "--font-embed", "editable")
        for change in ({"font_embed": "subset"}, {"embedded_fonts": {"fingerprint": "invalid"}}):
            self.receipt.write_text(json.dumps({**checked, **change}), encoding="utf-8")
            self._export(*publish, reject=True)
        self.receipt.write_text(json.dumps(checked), encoding="utf-8")
        self._export(*publish)
        deck, = self.exports.glob("*.pptx")
        self.assertEqual(_sha256(deck), checked["pptx_sha256"])

    def test_no_font_download_is_reported_in_offline_draft(self) -> None:
        self.svg.write_text(_SVG.replace("Arial", "Inter"), encoding="utf-8")
        with (
            patch.dict(os.environ, PPT_MASTER_FONT_CACHE_DIR=str(self.project / "absent"), PPT_MASTER_FONT_OFFLINE="0"),
            patch("font_assets.build_opener") as network,
        ):
            self._draft("--no-font-download")
            network.assert_not_called()
        report = json.loads(self.report.read_bytes())
        self.assertEqual(report["checks"]["font_portability"], "warning")
        self.assertTrue(any("offline" in entry for entry in report["warning_summaries"]))
        checked = self._check("--source-report", str(self.report))
        self.assertIn("inter", checked["font_warnings"][0])
        self.assertEqual(self._check()["font_warnings"], checked["font_warnings"])

    def test_polish_replaces_only_staged_files_and_records_effective_flags(self) -> None:
        first = self._draft("--native-charts-and-tables", "--kiosk")
        self.assertFalse(self.exports.exists())
        self.assertFalse(self.backup.exists())
        self.assertEqual(first["schema_version"], 1)
        self.assertEqual(first["project_name"], "sample")
        self.assertEqual(first["draft_path"], "validation/preview/draft.pptx")
        self.assertEqual(first["report_path"], "validation/preview/draft.report.json")
        self.assertEqual(first["svg_dir"], "svg_output")
        self.assertRegex(first["svg_fingerprint"], r"^[a-f0-9]{64}$")
        self.assertIs(first["diagnostic_source"], False)
        # The marker-free native request is a no-op after preflight.
        self.assertEqual(first["suffix_tags"], ["kiosk"])
        self.assertTrue(first["exported_at"].endswith("Z"))
        datetime.fromisoformat(first["exported_at"][:-1] + "+00:00")
        self.svg.write_text(_SVG.replace("one", "two"), encoding="utf-8")
        second = self._draft()
        self.assertEqual(second["suffix_tags"], [])
        for key in ("draft_sha256", "report_sha256", "svg_fingerprint"):
            self.assertNotEqual(first[key], second[key])
        self.assertEqual(list(self.validation.rglob("*.pptx")), [self.draft])
        self.assertEqual(list(self.validation.rglob("*.report.json")), [self.report])
        self.assertFalse(self.exports.exists())
        self.assertFalse(self.backup.exists())

    def test_same_second_revision_preserves_both_publications_and_snapshots(self) -> None:
        published = {}
        for title in ("one", "two"):
            self.svg.write_text(_SVG.replace("one", title), encoding="utf-8")
            meta = self._draft("--kiosk")
            verified = self.draft.read_bytes()
            original = json.loads(self.report.read_bytes())
            for path, expected in published.items():
                self.assertEqual(path.read_bytes(), expected)
            self._check()
            with patch.object(export_cli, "datetime") as clock:
                clock.now.return_value = datetime(2026, 12, 20, 12, 34, 56)
                log = self._export("--publish-draft")
            new = set(self.exports.iterdir()) - published.keys()
            self.assertEqual(len(new), 1)
            pptx = new.pop()
            self.assertRegex(pptx.name, r"^sample_\d{8}_\d{6}_kiosk\.pptx$")
            timestamp = pptx.stem[len("sample_"):-len("_kiosk")]
            report = self.validation / f"{pptx.stem}.report.json"
            snapshot = self.backup / timestamp / "svg_output" / self.svg.name
            self.assertIn(f"[PPTX] {pptx}", log)
            self.assertIn(f"[REPORT] {report}", log)
            published[pptx] = verified
            audit = json.loads(report.read_bytes())
            self.assertEqual(audit["output"]["path"], str(pptx))
            self.assertEqual(audit["backup_path"], str(snapshot.parent))
            self.assertEqual(audit["draft_source"]["output"], original["output"])
            self.assertEqual(audit["draft_source"]["output"]["path"], str(self.draft))
            self.assertEqual(audit["draft_source"]["report_sha256"], meta["report_sha256"])
            self.assertEqual(audit["draft_source"]["draft_sha256"], _sha256(pptx))
            for key in ("source", "checks", "package", "deck_motion", "resources"):
                self.assertEqual(audit[key], original[key])
            published[report] = report.read_bytes()
            published[snapshot] = self.svg.read_bytes()
        self.assertEqual(len(list(self.backup.iterdir())), 2)
        for path, expected in published.items():
            self.assertEqual(path.read_bytes(), expected)

    def test_publish_skips_occupied_timestamp_in_either_directory(self) -> None:
        self.exports.mkdir()
        old_pptx = self.exports / "sample_20261220_123456.pptx"
        old_pptx.write_bytes(b"previous delivery")
        old_backup = self.backup / "20261220_123457"
        old_backup.mkdir(parents=True)
        with patch.object(export_cli, "datetime") as clock:
            for second in (56, 57):
                self._draft()
                self._check()
                clock.now.return_value = datetime(2026, 12, 20, 12, 34, second)
                self._export("--publish-draft")
        self.assertEqual(old_pptx.read_bytes(), b"previous delivery")
        self.assertEqual(list(old_backup.iterdir()), [])
        self.assertEqual(len(list(self.exports.iterdir())), 3)
        self.assertEqual(len(list(self.backup.iterdir())), 3)

    def test_also_pdf_requires_the_verified_bytes(self) -> None:
        pymupdf = load_pymupdf()
        if pymupdf is None:
            self.skipTest("PDF check requires PyMuPDF")
        self._draft()
        with pymupdf.open() as doc:
            doc.new_page().insert_text((60, 100), "Draft one")
            doc.save(str(self.pdf))
        receipt = self._check("--pdf", str(self.pdf))
        self.assertEqual(receipt["pdf_sha256"], _sha256(self.pdf))
        verified_pptx = self.draft.read_bytes()
        verified = self.pdf.read_bytes()
        self.pdf.unlink()
        self._export("--publish-draft", "--also-pdf", reject=True)
        self.pdf.write_bytes(verified + b"changed")
        self._export("--publish-draft", "--also-pdf", reject=True)
        self.pdf.write_bytes(verified)
        log = self._export("--publish-draft", "--also-pdf")
        pptx, = self.exports.glob("*.pptx")
        pdf = pptx.with_suffix(".pdf")
        self.assertRegex(pptx.name, r"^sample_\d{8}_\d{6}\.pptx$")
        self.assertCountEqual(self.exports.iterdir(), [pptx, pdf])
        self.assertIn(f"[PDF] {pdf}", log)
        self.assertEqual(pdf.read_bytes(), verified)
        self.assertEqual(pptx.read_bytes(), verified_pptx)
        self.assertFalse(self.pdf.exists())
        self.assertFalse(self.draft.exists())

    def test_publication_consumes_only_disposable_draft_paths(self) -> None:
        self._draft()
        self._check()
        for name in ("png", "chartex_svg"):
            folder = self.preview / name
            folder.mkdir()
            (folder / "slide-01.png").write_bytes(b"preview")
        self.pdf.touch()
        self.draft.with_suffix(".odp").touch()
        kept = [self.preview / "contact_sheet.png", self.preview / "draft.trace.json",
                self.validation / "text_calibration.json", self.validation / "workflow.log"]
        for path in kept:
            path.write_bytes(b"keep")
        kept.extend([self.receipt, self.validation / "svg_quality_report.json"])
        originals = {path: path.read_bytes() for path in kept}
        self._export("--publish-draft")
        self.assertCountEqual(self.preview.iterdir(), [path for path in kept if path.parent == self.preview])
        for path, data in originals.items():
            self.assertEqual(path.read_bytes(), data)
        with self.assertRaisesRegex(ValueError, "quick-verify"):
            export_cli.export_artifacts.publish_draft(self.project, "sample", now=datetime.now(), also_pdf=False)
        self.assertEqual(len(list(self.exports.glob("*.pptx"))), 1)

    def test_cleanup_does_not_follow_preview_links(self) -> None:
        self._draft()
        self._check()
        try:
            (self.preview / "png").symlink_to(self.svg.parent, target_is_directory=True)
        except OSError:
            self.skipTest("Symlinks unavailable")
        self._export("--publish-draft")
        self.assertEqual(self.svg.read_text(encoding="utf-8"), _SVG)
        self.assertFalse(self.draft.exists())

    def test_cleanup_leaves_a_newly_staged_version_intact(self) -> None:
        meta = self._draft()
        self._check()
        link = os.link

        def stage_next_version(source, destination):
            link(source, destination)
            if destination.suffix == ".pptx":
                self.draft.write_bytes(b"new draft")
                self.meta.write_text(json.dumps({**meta, "draft_sha256": _sha256(self.draft)}), encoding="utf-8")

        with patch("os.link", side_effect=stage_next_version):
            self._export("--publish-draft")
        published, = self.exports.glob("*.pptx")
        self.assertEqual(_sha256(published), meta["draft_sha256"])
        self.assertEqual(self.draft.read_bytes(), b"new draft")
        self.assertTrue(self.meta.is_file())

    def test_pptx_only_receipt_cannot_publish_a_leftover_pdf(self) -> None:
        self._draft()
        self.pdf.write_bytes(b"left over from the previous round")
        self._check()
        error = self._export("--publish-draft", "--also-pdf", reject=True)
        self.assertIn("--pdf", error)
        self.assertIn("--receipt-out", error)
        self._export("--publish-draft")
        self.assertEqual(list(self.exports.glob("*.pdf")), [])

    def test_publish_rejects_changed_source_names_and_bytes(self) -> None:
        self._draft()
        self._check()
        for source in (self.svg, self.notes, self.animations):
            with self.subTest(source=source.name):
                original = source.read_bytes()
                source.write_bytes(original + b"\n")
                error = self._export("--publish-draft", reject=True)
                self.assertIn("stale", error.lower())
                self.assertIn("--draft", error)
                source.write_bytes(original)
        self.svg.rename(self.svg.with_name("02_cover.svg"))
        self._export("--publish-draft", reject=True)

    def test_draft_depends_on_specs_and_only_referenced_assets(self) -> None:
        from PIL import Image
        from svg_slide import Slide

        photo = self.project / "images/team photo.png"
        photo.parent.mkdir()
        Image.new("RGB", (120, 120), "#224466").save(photo)
        icon = self.project / "icons/chunk-filled/route.svg"
        icon.parent.mkdir(parents=True)
        icon.write_bytes((_SCRIPTS_DIR.parent / "templates/icons/chunk-filled/route.svg").read_bytes())
        design = self.project / "design_spec.md"
        design.write_text("## I. Project Information\n- Primary Language: en-US\n", encoding="utf-8")
        lock = self.project / "spec_lock.md"
        lock.write_text("## colors\n- accent: #224466\n", encoding="utf-8")
        cover = Slide(project_path=self.project, role="cover", lang="en-US")
        with cover.group("proof") as group:
            group.photo(72, 80, 120, 120, photo.name)
            group.icon("chunk-filled/route", 260, 80, 48, fill="#224466")
            group.text(72, 250, 450, "Team", size=48)
        cover.save(self.svg, force=True)
        self._draft()
        self._check()
        for source in (design, lock, photo, icon):
            with self.subTest(source=source):
                original = source.read_bytes()
                source.write_bytes(original + b"\n")
                self.assertIn("stale", self._export("--publish-draft", reject=True))
                source.write_bytes(original)
        photo.with_name("unused.png").write_bytes(b"unrelated")
        icon.with_name("unused.svg").write_bytes(b"unrelated")
        moved = photo.rename(photo.with_name("moved.png"))
        self.assertIn("stale", self._export("--publish-draft", reject=True))
        moved.rename(photo)
        self.project = Path(os.path.relpath(self.project))
        self._export("--publish-draft")

    def test_diagnostic_directory_resolves_legacy_xlink_assets_within_project(self) -> None:
        from svg_to_pptx.pptx_package import export_artifacts

        source = self.project / "diagnostic"
        source.mkdir()
        image = self.project / "images/demo (2).png"
        image.parent.mkdir()
        image.write_bytes(b"before")
        (source / self.svg.name).write_text(
            '<svg xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<image xlink:href="../images/demo%20%282%29.png"/></svg>', encoding="utf-8",
        )
        meta = export_artifacts.prepare_draft(
            self.project, project_name="sample", svg_dir="diagnostic", diagnostic_source=True,
            include_notes=False, animation_config=None,
        )
        image.write_bytes(b"after")
        with self.assertRaisesRegex(ValueError, "stale"):
            export_artifacts.finish_draft(self.project, meta, [])

    def test_publish_rejects_missing_or_changed_artifacts(self) -> None:
        self._draft()
        self._check()
        for path in (self.draft, self.report, self.meta):
            with self.subTest(file=path.name):
                original = path.read_bytes()
                path.unlink()
                self._export("--publish-draft", reject=True)
                path.write_bytes(b"corrupt")
                self._export("--publish-draft", reject=True)
                path.write_bytes(original)

    def test_publish_requires_a_passing_receipt_for_this_draft(self) -> None:
        self._draft()
        valid = self._check()
        self.receipt.unlink()
        for value in (
            None, "{", "[]", json.dumps({**valid, "pptx_sha256": "0" * 64}),
            json.dumps({**valid, "status": "failed"}), json.dumps({**valid, "blocking_count": 1}),
            json.dumps({**valid, "status": "passed-with-advisories", "blocking_count": 1}),
            json.dumps({**valid, "status": "unknown"}),
            json.dumps({**valid, "blocking_count": False}),
        ):
            with self.subTest(receipt=value):
                if value is not None:
                    self.receipt.write_text(value, encoding="utf-8")
                error = self._export("--publish-draft", reject=True)
                self.assertIn("pptx_delivery_check.py", error)
                self.assertIn(str(self.draft), error)
                self.assertIn("--receipt-out", error)
                self.assertIn(str(self.receipt), error)

        # Non-blocking advisories (status="passed-with-advisories", blocking_count=0)
        # must still be publishable, matching pptx_delivery_check.py's exit code 0.
        self.receipt.write_text(
            json.dumps({**valid, "status": "passed-with-advisories", "warning_count": 1}),
            encoding="utf-8",
        )
        self._export("--publish-draft")
        self.assertEqual(len(list(self.exports.glob("*.pptx"))), 1)

    def test_promotion_rejects_invalid_metadata_and_path_traversal(self) -> None:
        valid = self._draft()
        self._check()
        for change in (
            {"draft_sha256": None}, {"report_sha256": None}, {"schema_version": 2},
            {"draft_path": "validation/preview/../preview/draft.pptx"},
            {"report_path": str(self.report)}, {"project_name": "../unsafe"},
            {"suffix_tags": ["../../unsafe"]}, {"diagnostic_source": "false"},
            {"diagnostic_source": True, "svg_dir": "notes/../svg_output"},
            {"animation_config": "notes/../animations.json"},
        ):
            with self.subTest(change=change):
                self.meta.write_text(json.dumps({**valid, **change}), encoding="utf-8")
                self._export("--publish-draft", reject=True)

    def test_diagnostic_source_has_its_own_fingerprint_and_no_snapshot(self) -> None:
        final = self.project / "svg_final" / self.svg.name
        final.parent.mkdir()
        final.write_text(_SVG, encoding="utf-8")
        self._export("--draft", "-s", "final", "--kiosk", "--narration-audio-dir", "audio")
        meta = json.loads(self.meta.read_text(encoding="utf-8"))
        self.assertIs(meta["diagnostic_source"], True)
        self.assertEqual(meta["svg_dir"], "svg_final")
        self.assertEqual(meta["suffix_tags"], ["narrated", "kiosk"])
        self._check()
        final.write_text(_SVG + "\n", encoding="utf-8")
        self._export("--publish-draft", reject=True)
        final.write_text(_SVG, encoding="utf-8")
        self.svg.write_text(_SVG + "\n", encoding="utf-8")
        with patch.object(export_cli, "create_pptx_with_native_svg") as render:
            self._export("--publish-draft")
        render.assert_not_called()
        self.assertFalse(self.backup.exists())
        pptx, = self.exports.iterdir()
        self.assertTrue(pptx.name.endswith("_narrated_kiosk.pptx"))
        report = json.loads((self.validation / f"{pptx.stem}.report.json").read_bytes())
        self.assertIsNone(report["backup_path"])
        self.assertEqual(report["output"]["path"], str(pptx))

    def test_only_selected_sidecars_invalidate_the_draft(self) -> None:
        custom = self.project / "custom.json"
        custom.write_bytes(self.animations.read_bytes())
        self._draft("--no-notes", "--animation-config", custom.name)
        self._check()
        original = custom.read_bytes()
        custom.write_bytes(original + b"\n")
        self._export("--publish-draft", reject=True)
        custom.write_bytes(original)
        self.animations.unlink()
        self.notes.unlink()
        self._export("--publish-draft")

    def test_trace_cannot_write_into_delivered_versions(self) -> None:
        self._draft("--conversion-trace")
        self.assertTrue((self.preview / "draft.trace.json").is_file())
        for path in ("exports/leak.json", "backup/leak.json", "validation/preview/draft.pptx",
                     "validation/preview/draft.odp", "validation/preview/png/trace.json"):
            with self.subTest(trace=path):
                self._export("--quick-generate", "--draft", "--conversion-trace", path, reject=True)
        self.assertFalse(self.backup.exists())
        self.assertFalse(self.exports.exists())

    def test_partial_publish_rolls_back_report_and_backup(self) -> None:
        self._draft()
        self._check()
        link = os.link

        def fail_last_file(source, destination):
            if destination.suffix == ".pptx":
                raise OSError("publication interrupted")
            link(source, destination)

        with patch("os.link", side_effect=fail_last_file):
            error = self._export("--publish-draft", reject=True)
        self.assertIn("publication interrupted", error)
        self.assertTrue(all(p.is_file() for p in (self.draft, self.report, self.meta, self.receipt)))
        self._export("--publish-draft")
        self.assertEqual(len(list(self.exports.iterdir())), 1)
        self.assertEqual(len(list(self.backup.iterdir())), 1)

    def test_concurrent_claim_retries_without_overwriting_the_winner(self) -> None:
        self._draft()
        self._check()
        verified = self.draft.read_bytes()
        link = os.link
        winner = self.exports / "sample_20261220_235959.pptx"

        def claim_during_publish(source, destination):
            if destination == winner:
                winner.write_bytes(b"another delivery")
            link(source, destination)

        with patch.object(export_cli, "datetime") as clock, patch("os.link", side_effect=claim_during_publish):
            clock.now.return_value = datetime(2026, 12, 20, 23, 59, 59)
            self._export("--publish-draft")
        self.assertEqual(winner.read_bytes(), b"another delivery")
        expected = self.exports / "sample_20261221_000000.pptx"
        self.assertEqual(expected.read_bytes(), verified)
        self.assertEqual(list(self.backup.iterdir()), [self.backup / "20261221_000000"])
        self.assertEqual(list(self.validation.glob("*.report.json")), [
            self.validation / "sample_20261221_000000.report.json",
        ])

    def test_linked_preview_directory_blocks_draft_and_publish(self) -> None:
        self._draft()
        self._check()
        original = self.draft.read_bytes()
        target = self.preview.rename(self.project / "elsewhere")
        try:
            self.preview.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self._export("--quick-generate", "--draft", reject=True)
        self._export("--publish-draft", reject=True)
        self.assertEqual((target / "draft.pptx").read_bytes(), original)

    def test_draft_rejects_symlink_overwrites_and_indirect_animation_config(self) -> None:
        self._draft()
        target = self.project / "target.json"
        target.write_bytes(b"{}")
        for path in (self.draft, self.report, self.meta, self.animations):
            with self.subTest(path=path):
                previous = path.read_bytes()
                path.unlink()
                try:
                    path.symlink_to(target)
                except OSError as exc:
                    self.skipTest(f"Symlinks unavailable: {exc}")
                self._export(
                    "--quick-generate", "--draft", "--animation-config", self.animations.name,
                    reject=True,
                )
                self.assertTrue(path.is_symlink())
                self.assertEqual(target.read_bytes(), b"{}")
                path.unlink()
                path.write_bytes(previous)

    def test_publish_rejects_symlinks_even_to_identical_bytes(self) -> None:
        self._draft()
        self._check()
        for path in (self.draft, self.report, self.meta, self.receipt):
            with self.subTest(file=path.name):
                target = path.rename(self.project / path.name)
                try:
                    path.symlink_to(target)
                except OSError as exc:
                    self.skipTest(f"Symlinks unavailable: {exc}")
                self._export("--publish-draft", reject=True)
                path.unlink()
                target.rename(path)

    def test_invalid_combinations_are_cli_errors(self) -> None:
        output = self.project / "custom.pptx"
        for flags in (
            ("--draft", "--publish-draft"), ("--draft", "-o", str(output)),
            ("--publish-draft", "-o", str(output)), ("--draft", "--roundtrip"),
            ("--publish-draft", "--roundtrip"), ("--draft", "--also-pdf"), ("--also-pdf",),
        ):
            with self.subTest(flags=flags):
                error = self._export(*flags, reject=True)
                self.assertTrue(any(flag in error for flag in flags if flag.startswith("--")), error)
                self.assertFalse(self.preview.exists())
                self.assertFalse(output.exists())
