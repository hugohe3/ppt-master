#!/usr/bin/env python3
"""Focused tests for Quick Generate default speaker-notes embedding."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_to_pptx.pptx_package import cli as export_cli  # noqa: E402


SLIDE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
    'lang="zh-CN" data-pptx-page-role="cover" font-family="Microsoft YaHei, Arial, sans-serif">'
    '<g id="cover-title" data-pptx-bounds="80 120 600 120">'
    '<text x="80" y="180" font-size="40" font-weight="bold" fill="#1A1A1A">快速模式标题</text>'
    '</g>'
    '</svg>\n'
)


def _prepare_quick_project(root: Path, *, with_note_file: bool = True) -> Path:
    project = root / "quick_notes_demo"
    (project / "svg_output").mkdir(parents=True)
    (project / "notes").mkdir(parents=True)
    (project / "exports").mkdir(parents=True)
    (project / "svg_output" / "01_cover.svg").write_text(SLIDE_SVG, encoding="utf-8")
    if with_note_file:
        (project / "notes" / "01_cover.md").write_text("这是快速模式的默认演讲稿。", encoding="utf-8")
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "svg_quality_checker.py"),
            str(project),
            "--quick-generate",
            "--canonical-authoring",
            "--stage",
            "final",
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"expected quick final quality check to pass, got rc={proc.returncode}: {proc.stdout}\n{proc.stderr}"
    return project


def _notes_slide_xmls(pptx_path: Path) -> list[str]:
    with zipfile.ZipFile(pptx_path) as archive:
        return [
            name
            for name in archive.namelist()
            if name.startswith("ppt/notesSlides/notesSlide") and name.endswith(".xml")
        ]


class QuickNotesDefaultTests(unittest.TestCase):
    def test_quick_generate_embeds_notes_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _prepare_quick_project(Path(tmp), with_note_file=True)
            out = project / "exports" / "default_notes.pptx"
            rc = export_cli.main([str(project), "--quick-generate", "-o", str(out), "--quiet"])
            self.assertEqual(rc, 0)
            note_files = _notes_slide_xmls(out)
            self.assertEqual(len(note_files), 1)
            with zipfile.ZipFile(out) as archive:
                xml = archive.read(note_files[0]).decode("utf-8")
            self.assertIn("这是快速模式的默认演讲稿。", xml)

    def test_quick_generate_no_notes_opts_out(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _prepare_quick_project(Path(tmp), with_note_file=True)
            out = project / "exports" / "no_notes.pptx"
            rc = export_cli.main(
                [str(project), "--quick-generate", "--no-notes", "-o", str(out), "--quiet"]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(_notes_slide_xmls(out), [])

    def test_quick_generate_with_notes_flag_remains_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _prepare_quick_project(Path(tmp), with_note_file=True)
            out = project / "exports" / "explicit_notes.pptx"
            rc = export_cli.main(
                [str(project), "--quick-generate", "--with-notes", "-o", str(out), "--quiet"]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(len(_notes_slide_xmls(out)), 1)

    def test_quick_generate_without_notes_files_creates_no_empty_notes_slides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _prepare_quick_project(Path(tmp), with_note_file=False)
            out = project / "exports" / "absent_notes.pptx"
            rc = export_cli.main([str(project), "--quick-generate", "-o", str(out), "--quiet"])
            self.assertEqual(rc, 0)
            self.assertEqual(_notes_slide_xmls(out), [])


if __name__ == "__main__":
    unittest.main()
