#!/usr/bin/env python3
"""PPT Master - Cross-Format Project Adaptation CLI tests.

Usage:
    python3 -m unittest tests.test_project_adapt

Examples:
    python3 -m unittest tests.test_project_adapt.ProjectAdaptTests

Dependencies:
    Standard library, Pillow, openpyxl (optional for XLSX supplement test), and local PPT Master modules.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import project_manager  # noqa: E402
from project_management import adapt as project_adapt  # noqa: E402


def _make_png(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, color)
    try:
        image.save(path, format="PNG")
    finally:
        image.close()


class ProjectAdaptTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.parent = self.root / "tea_master_ppt169_20261231"
        self.dest = self.root / "adapted_outputs"
        self.dest.mkdir(parents=True)
        self._build_parent_fixture()

    def _write(self, base: Path, rel: str, data: str | dict | list) -> Path:
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, (dict, list)):
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            path.write_text(data, encoding="utf-8")
        return path

    def _build_parent_fixture(self) -> None:
        self._write(
            self.parent,
            "sources/tea.md",
            "# Chinese Six Tea Classes\n\nGreen tea is unfermented.\n\n![Chart](tea_files/chart.png)\n\n### Speaker Notes\nDo not show internal note.\n",
        )
        _make_png(self.parent / "sources/tea_files/chart.png", (400, 300), (220, 40, 40))
        self._write(self.parent, "sources/tea.facts.json", {"facts": [{"id": "F1", "text": "Six tea classes"}]})
        self._write(self.parent, "sources/tea.conversion_profile.json", {"converter": "test"})
        self._write(self.parent, "sources/draft_private.md", "# Internal unpublished draft\n")

        _make_png(self.parent / "images/photo_01_green.png", (1200, 900), (30, 120, 60))
        _make_png(self.parent / "images/web_tea.png", (1600, 1000), (180, 150, 90))
        _make_png(self.parent / "images/hero_raw.png", (1920, 1080), (40, 80, 130))
        _make_png(self.parent / "images/hero_cropped.png", (900, 900), (45, 85, 135))
        _make_png(self.parent / "images/orphan_crop.png", (800, 800), (90, 90, 90))
        _make_png(self.parent / "images/motif_slice.png", (300, 300), (60, 140, 80))
        _make_png(self.parent / "images/motifs_sheet.png", (1200, 800), (60, 140, 80))
        _make_png(self.parent / "images/untracked.png", (640, 480), (200, 180, 160))
        _make_png(self.parent / "images/unused.png", (500, 500), (10, 10, 10))

        self._write(
            self.parent,
            "images/image_sources.json",
            {
                "schema": "ppt-master.image-sources.v1",
                "items": [
                    {
                        "filename": "photo_01_green.png",
                        "provider": "ai:gemini",
                        "generated_by": "image_gen.py",
                        "backend": "gemini",
                        "attribution_required": False,
                    },
                    {
                        "filename": "web_tea.png",
                        "source_path": "sources/web_tea.png",
                        "provider": "pexels",
                        "author": "Alice Photographer",
                        "license_name": "CC-BY-4.0",
                        "license_tier": "attribution-required",
                        "source_page_url": "https://example.com/tea",
                        "attribution_required": True,
                        "attribution_text": "Photo by Alice Photographer",
                    },
                    {
                        "filename": "hero_raw.png",
                        "provider": "unsplash",
                        "license_tier": "no-attribution",
                        "attribution_required": False,
                    },
                    {
                        "filename": "hero_cropped.png",
                        "provider": "unsplash",
                        "license_tier": "no-attribution",
                        "attribution_required": False,
                        "derived_from": "hero_raw.png",
                        "treatments": [{"op": "crop", "aspect": "1:1"}],
                    },
                    {
                        "filename": "orphan_crop.png",
                        "provider": "unsplash",
                        "license_tier": "no-attribution",
                        "attribution_required": False,
                        "derived_from": "missing_raw.png",
                        "treatments": [{"op": "crop", "aspect": "1:1"}],
                    },
                    {
                        "filename": "motifs_sheet.png",
                        "provider": "ai:gemini",
                        "generated_by": "image_gen.py",
                        "attribution_required": False,
                    },
                    {
                        "filename": "motif_slice.png",
                        "provider": "slice_images",
                        "generated_by": "slice_images.py",
                        "source_sheet": "motifs_sheet.png",
                        "reference_image": "missing_ref.png",
                        "attribution_required": False,
                    },
                    {
                        "filename": "unused.png",
                        "provider": "ai:gemini",
                        "attribution_required": False,
                    },
                ],
            },
        )

        self._write(
            self.parent,
            "icons/tabler-outline/leaf.svg",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M5 19L19 5"/></svg>',
        )
        self._write(
            self.parent,
            "svg_output/01_cover.svg",
            """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" data-pptx-page-role="cover">
  <rect x="0" y="0" width="1280" height="720" fill="#F6F2E9"/>
  <text id="slide-title" x="80" y="120" font-family="Noto Serif SC, Georgia" font-size="48" fill="#1F3A2E">Six Classes of Chinese Tea</text>
  <image href="../images/hero_raw.png" x="80" y="200" width="600" height="338"/>
</svg>""",
        )
        self._write(
            self.parent,
            "svg_output/02_green.svg",
            """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" data-pptx-page-role="content">
  <rect x="0" y="0" width="1280" height="720" fill="#F6F2E9"/>
  <text x="80" y="96" font-family="Microsoft YaHei, Arial" font-size="32" fill="#2A5C45">Green Tea Process</text>
  <image href="../images/photo_01_green.png" x="80" y="160" width="480" height="360"/>
</svg>""",
        )
        self._write(self.parent, "notes/total.md", "# 01_cover\nPrivate speaker note.\n")
        self._write(self.parent, "animations.json", {"slides": {}})
        self._write(self.parent, "design_spec.md", "# Master spec\n")
        self._write(self.parent, "spec_lock.md", "# Master lock\n")
        self._write(self.parent, "backup/20261231/01_cover.svg", "<svg/>")
        self._write(self.parent, "exports/master.pptx", "fake-pptx-bytes")
        self._write(self.parent, "svg_final/01_cover.svg", "<svg/>")
        self._write(self.parent, "confirm_ui/result.json", {"stage": "final", "status": "confirmed"})
        self._write(
            self.parent,
            "analysis/reference_decks/ref_deck/summary.json",
            {"source_type": "pdf", "secret_ref_fact": "NEVER_IMPORT"},
        )
        self._write(self.parent, "validation/workflow.log", "=== INITIAL PARENT LOG ===\n")

    def _snapshot(self, directory: Path) -> dict[str, tuple[int, bytes]]:
        return {
            path.relative_to(directory).as_posix(): (path.stat().st_mtime_ns, path.read_bytes())
            for path in sorted(directory.rglob("*"))
            if path.is_file()
        }

    def _run_adapt(self, *args: str, expected_code: int = 0) -> dict:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = project_manager.main(["adapt", *args, "--json"])
        self.assertEqual(code, expected_code, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue())

    def _dry_digest(self, target_format: str = "wechat") -> str:
        return self._run_adapt(str(self.parent), "--to", target_format, "--dry-run")["input_digest"]

    def test_dry_run_is_strictly_read_only_even_with_env_and_symlinked_entrypoint(self) -> None:
        """B2 + M2: dry-run never touches parent log even via alias symlink or stale env."""
        before = self._snapshot(self.parent)
        alias_script = self.root / "pm_alias.py"
        os.symlink(SCRIPTS_DIR / "project_manager.py", alias_script)

        env = os.environ.copy()
        env["PPT_MASTER_PROJECT_PATH"] = str(self.parent)
        proc = subprocess.run(
            [sys.executable, str(alias_script), "adapt", str(self.parent), "--to", "xhs", "--dry-run", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        receipt = json.loads(proc.stdout)

        self.assertEqual(before, self._snapshot(self.parent))
        self.assertEqual(receipt["target"]["format"], "xiaohongshu")
        self.assertTrue(receipt["target"]["default_static"])

        gap_codes = {gap["code"] for gap in receipt["gaps"]}
        self.assertTrue(
            {
                "origin_conflict",
                "missing_derived_parent",
                "missing_provenance",
                "missing_reference_image",
                "source_contains_speaker_notes",
            }
            <= gap_codes
        )

    def test_help_works_without_pillow_installed(self) -> None:
        """M5: CLI help must not hard-require Pillow at import time."""
        code = (
            "import sys\n"
            "class BlockPIL:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name == 'PIL' or name.startswith('PIL.'):\n"
            "            raise ImportError('blocked PIL for test')\n"
            "sys.meta_path.insert(0, BlockPIL())\n"
            f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
            "import project_manager\n"
            "for argv in (['--help'], ['adapt', '--help'], ['adapt-uses', '--help']):\n"
            "    try:\n"
            "        project_manager.main(argv)\n"
            "    except SystemExit as exc:\n"
            "        assert exc.code == 0, (argv, exc.code)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_dry_run_never_reads_symlinked_svgs_or_images(self) -> None:
        """H2: symlinked SVGs and images are excluded from theme font and asset observation."""
        sym_parent = self.root / "symlink_only_parent"
        (sym_parent / "svg_output").mkdir(parents=True)
        (sym_parent / "images").mkdir(parents=True)
        ext_svg = self.root / "outside_slide.svg"
        ext_svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<text x="40" y="80" font-family="SecretFontXYZ" font-size="36">Secret</text></svg>',
            encoding="utf-8",
        )
        ext_img = self.root / "outside_img.png"
        _make_png(ext_img, (400, 300), (10, 20, 30))
        os.symlink(ext_svg, sym_parent / "svg_output/01_cover.svg")
        os.symlink(ext_img, sym_parent / "images/linked.png")

        receipt = self._run_adapt(str(sym_parent), "--to", "wechat", "--dry-run")
        self.assertEqual(receipt["parent"]["page_count"], 0)
        self.assertEqual(receipt["slides"], [])
        self.assertEqual(receipt["observations"], [])
        self.assertEqual(receipt["assets"], [])

    def test_expect_mandatory_and_catches_pre_and_mid_staging_drift(self) -> None:
        """H1 + B3: --expect is required; pre-staging and mid-staging drift both abort cleanly."""
        missing_expect = self._run_adapt(
            str(self.parent), "--to", "wechat", "--dir", str(self.dest), expected_code=1
        )
        self.assertIn("--expect", missing_expect["error"])
        self.assertEqual(list(self.dest.iterdir()), [])

        digest = self._dry_digest("wechat")
        # Simulate mid-staging TOCTOU drift right after _copy_selected_sources finishes
        orig_copy_sources = project_adapt._copy_selected_sources

        def mutate_mid_copy(*args, **kwargs):
            res = orig_copy_sources(*args, **kwargs)
            (self.parent / "sources/tea.md").write_text("# Mutated Mid-Copy\n", encoding="utf-8")
            return res

        with mock.patch.object(project_adapt, "_copy_selected_sources", side_effect=mutate_mid_copy):
            drifted = self._run_adapt(
                str(self.parent),
                "--to",
                "wechat",
                "--name",
                "tea_drift",
                "--dir",
                str(self.dest),
                "--source",
                "sources/tea.md",
                "--expect",
                digest,
                expected_code=1,
            )
        self.assertIn("drifted", drifted["error"])
        # B3: Failed staging leaves destination completely clean (no half-built dir or lock files)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_security_guards_cover_supplement_parent_escape_nested_assets_and_overwrite(self) -> None:
        """B1 + B3 + H3: reject parent supplements, URLs, dirs, symlinks, nested assets, overwrites."""
        digest = self._dry_digest("wechat")

        # B1: Parent-internal notes/total.md cannot be smuggled via --supplement
        err_parent_sup = self._run_adapt(
            str(self.parent),
            "--to",
            "wechat",
            "--dir",
            str(self.dest),
            "--supplement",
            str(self.parent / "notes/total.md"),
            "--expect",
            digest,
            expected_code=1,
        )
        self.assertIn("parent project", err_parent_sup["error"])

        # B1: URLs and directories rejected in --supplement
        err_url = self._run_adapt(
            str(self.parent),
            "--to",
            "wechat",
            "--dir",
            str(self.dest),
            "--supplement",
            "https://example.com/brief",
            "--expect",
            digest,
            expected_code=1,
        )
        self.assertIn("local regular files", err_url["error"])

        ext_dir = self.root / "ext_folder"
        ext_dir.mkdir()
        err_dir = self._run_adapt(
            str(self.parent),
            "--to",
            "wechat",
            "--dir",
            str(self.dest),
            "--supplement",
            str(ext_dir),
            "--expect",
            digest,
            expected_code=1,
        )
        self.assertIn("regular file", err_dir["error"])

        # H3: Nested images/nested/original.png cannot flatten onto root images/original.png
        _make_png(self.parent / "images/nested/web_tea.png", (200, 200), (1, 2, 3))
        digest2 = self._dry_digest("wechat")
        err_nested = self._run_adapt(
            str(self.parent),
            "--to",
            "wechat",
            "--dir",
            str(self.dest),
            "--asset",
            "images/nested/web_tea.png",
            "--expect",
            digest2,
            expected_code=1,
        )
        self.assertIn("top-level bare filename", err_nested["error"])
        shutil.rmtree(self.parent / "images/nested")

        # Overwrite rejected without altering existing child
        digest3 = self._dry_digest("wechat")
        first = self._run_adapt(
            str(self.parent),
            "--to",
            "wechat",
            "--name",
            "tea_cover",
            "--dir",
            str(self.dest),
            "--source",
            "sources/tea.md",
            "--expect",
            digest3,
        )
        self.assertEqual(first["status"], "prepared")
        second = self._run_adapt(
            str(self.parent),
            "--to",
            "wechat",
            "--name",
            "tea_cover",
            "--dir",
            str(self.dest),
            "--source",
            "sources/tea.md",
            "--expect",
            digest3,
            expected_code=1,
        )
        self.assertIn("already exists", second["error"])

    def test_supplement_lineage_isolation_stem_reservation_and_failure_gating(self) -> None:
        """H4 + H5 + H6: parent provenance/lineage protected; same-stem supplements convert cleanly; failures abort."""
        ext_dir = self.root / "ext_supplements"
        ext_dir.mkdir()

        # 1) Same-name image supplement as parent web_tea.png (whose source_path was sources/web_tea.png)
        #    and as missing derived_from target missing_raw.png
        sup_web_tea = ext_dir / "web_tea.png"
        _make_png(sup_web_tea, (500, 500), (0, 255, 0))
        sup_missing = ext_dir / "missing_raw.png"
        _make_png(sup_missing, (500, 500), (255, 255, 0))

        # 2) Same-stem updated Markdown + .facts.json pair (talk.md already exists as tea.md? Use tea.md!)
        sup_md = ext_dir / "tea.md"
        sup_md.write_text("# Updated Tea Supplement\n\nNew harvest data 2026.\n", encoding="utf-8")
        sup_facts = ext_dir / "tea.facts.json"
        sup_facts.write_text(json.dumps({"facts": [{"id": "S1", "text": "2026 harvest"}]}), encoding="utf-8")

        # 3) Cross-project image in an arbitrary --dir outside PROJECTS_ROOT (H4)
        external_dir_root = self.root / "custom_dir_projects"
        other_proj = external_dir_root / "other_deck"
        (other_proj / "svg_output").mkdir(parents=True)
        other_img = other_proj / "images/cited_photo.png"
        _make_png(other_img, (800, 600), (12, 34, 56))
        other_nested_img = other_proj / "images/nested/cited_photo.png"
        _make_png(other_nested_img, (300, 300), (1, 2, 3))
        self._write(
            other_proj,
            "images/image_sources.json",
            {
                "items": [
                    {
                        "filename": "cited_photo.png",
                        "provider": "wikimedia",
                        "author": "Bob Archivist",
                        "license_tier": "attribution-required",
                        "attribution_required": True,
                        "attribution_text": "Photo by Bob Archivist (CC-BY)",
                    }
                ]
            },
        )
        untracked_other_img = other_proj / "images/no_license.png"
        _make_png(untracked_other_img, (400, 400), (99, 99, 99))

        digest = self._dry_digest("xiaohongshu")
        # Cross-project untracked image & nested cross-project image both fail closed (H4)
        err_unverified = self._run_adapt(
            str(self.parent),
            "--to",
            "xiaohongshu",
            "--name",
            "fail_cross",
            "--dir",
            str(self.dest),
            "--supplement",
            str(untracked_other_img),
            "--expect",
            digest,
            expected_code=1,
        )
        self.assertIn("lacks verifiable provenance", err_unverified["error"])

        err_nested_cross = self._run_adapt(
            str(self.parent),
            "--to",
            "xiaohongshu",
            "--name",
            "fail_cross_nested",
            "--dir",
            str(self.dest),
            "--supplement",
            str(other_nested_img),
            "--expect",
            digest,
            expected_code=1,
        )
        self.assertIn("top-level file", err_nested_cross["error"])

        # Valid batch succeeds cleanly
        receipt = self._run_adapt(
            str(self.parent),
            "--to",
            "xiaohongshu",
            "--name",
            "tea_h45",
            "--dir",
            str(self.dest),
            "--source",
            "sources/tea.md",
            "--asset",
            "images/web_tea.png",
            "--asset",
            "images/orphan_crop.png",
            "--asset",
            "images/motif_slice.png",
            "--supplement",
            str(sup_web_tea),
            "--supplement",
            str(sup_missing),
            "--supplement",
            str(sup_md),
            "--supplement",
            str(other_img),
            "--expect",
            digest,
        )

        child = Path(receipt["project_path"])
        prov = json.loads((child / "images/image_sources.json").read_text(encoding="utf-8"))
        by_name = {item["filename"]: item for item in prov["items"]}

        # H4: parent web_tea.png source_path decoupled to parent_source_path; supplement got web_tea_2.png
        self.assertNotIn("source_path", by_name["web_tea.png"])
        self.assertEqual(by_name["web_tea.png"]["parent_source_path"], "sources/web_tea.png")
        self.assertEqual(by_name["web_tea.png"]["author"], "Alice Photographer")
        self.assertIn("web_tea_2.png", by_name)

        # H4: missing_raw.png was reserved so supplement could NOT squat on derived_from target!
        self.assertNotIn("missing_raw.png", by_name)
        self.assertFalse((child / "images/missing_raw.png").exists())
        self.assertIn("missing_raw_2.png", by_name)

        # H4: cross-project cited_photo.png preserved attribution_required=True!
        self.assertEqual(by_name["cited_photo.png"]["author"], "Bob Archivist")
        self.assertTrue(by_name["cited_photo.png"]["attribution_required"])

        # M3: motif_slice.png recorded historical source_sheet & missing reference_image
        self.assertFalse(by_name["motif_slice.png"]["source_sheet_local"])
        self.assertEqual(by_name["motif_slice.png"]["source_sheet_provider"], "ai:gemini")
        self.assertFalse(by_name["motif_slice.png"]["reference_image_local"])

        # H5: same-stem supplement tea.md + tea.facts.json paired as tea_2.md + tea_2.facts.json!
        self.assertTrue((child / "sources/tea_2.md").is_file())
        self.assertTrue((child / "sources/tea_2.facts.json").is_file())
        self.assertFalse((child / "sources/tea.facts_2.json").exists())

        # H5 + B2: real same-stem XLSX supplement converts via subprocess without reusing parent tea.md or touching parent log
        try:
            import openpyxl
        except ImportError:
            openpyxl = None
        if openpyxl is not None:
            before_parent = self._snapshot(self.parent)
            sup_xlsx = ext_dir / "tea.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Harvest2026"
            ws.append(["Class", "OutputTons"])
            ws.append(["Longjing", 4280])
            wb.save(sup_xlsx)
            wb.close()

            env = os.environ.copy()
            env["PPT_MASTER_PROJECT_PATH"] = str(self.parent)
            xlsx_proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "project_manager.py"),
                    "adapt",
                    str(self.parent),
                    "--to",
                    "a4",
                    "--name",
                    "tea_xlsx_h5",
                    "--dir",
                    str(self.dest),
                    "--source",
                    "sources/tea.md",
                    "--supplement",
                    str(sup_xlsx),
                    "--expect",
                    digest,
                    "--json",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                check=False,
            )
            self.assertEqual(xlsx_proc.returncode, 0, xlsx_proc.stdout + xlsx_proc.stderr)
            self.assertEqual(before_parent, self._snapshot(self.parent))
            xlsx_child = Path(json.loads(xlsx_proc.stdout)["project_path"])
            converted_md = xlsx_child / "sources/tea_2.md"
            self.assertTrue(converted_md.is_file(), list((xlsx_child / "sources").iterdir()))
            self.assertIn("4280", converted_md.read_text(encoding="utf-8"))

        # H6: Failed convertible supplement aborts staging (never returns prepared or leaks abs path)
        bad_xlsx = ext_dir / "broken_data.xlsx"
        bad_xlsx.write_bytes(b"not-a-valid-zip-xlsx")
        err_bad = self._run_adapt(
            str(self.parent),
            "--to",
            "xiaohongshu",
            "--name",
            "tea_bad_sup",
            "--dir",
            str(self.dest),
            "--supplement",
            str(bad_xlsx),
            "--expect",
            digest,
            expected_code=1,
        )
        self.assertIn("failed", err_bad["error"].lower())
        self.assertNotIn(str(self.root), err_bad["error"])
        self.assertFalse((self.dest / "tea_bad_sup_xiaohongshu_20261231").exists())

    def test_manifest_written_before_image_analysis_for_manifest_only_vector(self) -> None:
        """M4: image_manifest.json is copied before analyze_images runs so EMF display_ratio lands in CSV."""
        vec_parent = self.root / "emf_parent"
        (vec_parent / "images").mkdir(parents=True)
        (vec_parent / "svg_output").mkdir(parents=True)
        (vec_parent / "images/diagram.emf").write_bytes(b"stub-emf")
        self._write(
            vec_parent,
            "images/image_manifest.json",
            [{"filename": "diagram.emf", "display_ratio": 1.6, "display_width_in": 4.0, "display_height_in": 2.5}],
        )
        self._write(
            vec_parent,
            "images/image_sources.json",
            {"items": [{"filename": "diagram.emf", "provider": "provided", "license_tier": "manual", "attribution_required": False}]},
        )
        digest = self._run_adapt(str(vec_parent), "--to", "a4", "--dry-run")["input_digest"]
        receipt = self._run_adapt(
            str(vec_parent),
            "--to",
            "a4",
            "--name",
            "vec_child",
            "--dir",
            str(self.dest),
            "--asset",
            "images/diagram.emf",
            "--expect",
            digest,
        )
        child = Path(receipt["project_path"])
        csv_path = child / "analysis/image_analysis.csv"
        self.assertTrue(csv_path.is_file())
        self.assertIn("diagram.emf", csv_path.read_text(encoding="utf-8"))

    def test_end_to_end_canvas_enforcement_uses_recording_and_published_lifecycle(self) -> None:
        """B2 + H7 + H8: wrong canvas blocked; valid canvas records uses, verified, published, and exact sldSz."""
        before_parent = self._snapshot(self.parent)
        digest = self._dry_digest("wechat")
        receipt = self._run_adapt(
            str(self.parent),
            "--to",
            "wechat",
            "--name",
            "tea_wechat",
            "--dir",
            str(self.dest),
            "--source",
            "sources/tea.md",
            "--asset",
            "images/hero_raw.png",
            "--expect",
            digest,
        )
        child = Path(receipt["project_path"])

        # H7 negative test: writing a 1280x720 parent-sized SVG into a wechat (900x383) child MUST FAIL
        self._write(
            child,
            "svg_output/01_cover.svg",
            """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" data-pptx-page-role="cover">
  <rect x="0" y="0" width="1280" height="720" fill="#F6F2E9"/>
  <text x="80" y="160" font-family="Microsoft YaHei, Arial" font-size="48" fill="#1F3A2E">Wrong Canvas</text>
</svg>""",
        )
        env_stale_parent = os.environ.copy()
        env_stale_parent["PPT_MASTER_PROJECT_PATH"] = str(self.parent)

        bad_qv = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS_DIR / "project_manager.py"),
                "quick-verify",
                str(child),
                "--no-notes",
                "--no-animations",
                "--skip-preview",
                "--json",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env_stale_parent,
            check=False,
        )
        self.assertNotEqual(bad_qv.returncode, 0, bad_qv.stdout + bad_qv.stderr)

        bad_export = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS_DIR / "svg_to_pptx.py"),
                str(child),
                "--quick-generate",
                "--draft",
                "--no-notes",
                "--no-animations",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env_stale_parent,
            check=False,
        )
        self.assertNotEqual(bad_export.returncode, 0, bad_export.stdout + bad_export.stderr)

        # B2: Even with PPT_MASTER_PROJECT_PATH=<parent>, parent workflow.log is STILL untouched!
        self.assertEqual(before_parent, self._snapshot(self.parent))

        # Delete parent completely before valid child build/verify/publish
        shutil.rmtree(self.parent)
        self.assertFalse(self.parent.exists())

        # Write valid 900x383 WeChat cover SVG
        self._write(
            child,
            "svg_output/01_cover.svg",
            """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 383" lang="zh-CN" data-pptx-page-role="cover">
  <rect x="0" y="0" width="900" height="383" fill="#F6F2E9"/>
  <image href="../images/hero_raw.png" x="520" y="40" width="320" height="303" preserveAspectRatio="xMidYMid slice"/>
  <text x="270" y="176" font-family="Microsoft YaHei, Arial" font-size="52" font-weight="700" fill="#1F3A2E">Six Tea Classes</text>
  <text x="270" y="232" font-family="Microsoft YaHei, Arial" font-size="24" fill="#2A5C45">Standalone WeChat Header</text>
</svg>""",
        )

        # H8: adapt-uses rejects invalid page keys and records valid line + fact locators
        bad_uses = self.root / "bad_uses.json"
        bad_uses.write_text(json.dumps([{"source": "tea", "locator": "L1", "pages": ["P99"]}]), encoding="utf-8")
        out_bad, err_bad = io.StringIO(), io.StringIO()
        with redirect_stdout(out_bad), redirect_stderr(err_bad):
            bad_code = project_manager.main(["adapt-uses", str(child), "--uses", str(bad_uses), "--json"])
        self.assertEqual(bad_code, 1)

        good_uses = self.root / "good_uses.json"
        good_uses.write_text(
            json.dumps([
                {"source": "tea", "locator": "L1-L3", "pages": ["P01"], "aspect": "headline"},
                {"source": "tea", "locator": "fact:F1", "pages": ["P01"], "aspect": "taxonomy"},
            ]),
            encoding="utf-8",
        )
        out_uses, err_uses = io.StringIO(), io.StringIO()
        with redirect_stdout(out_uses), redirect_stderr(err_uses):
            uses_code = project_manager.main(["adapt-uses", str(child), "--uses", str(good_uses), "--json"])
        self.assertEqual(uses_code, 0, out_uses.getvalue() + err_uses.getvalue())
        uses_receipt = json.loads(out_uses.getvalue())
        self.assertEqual(uses_receipt["recorded_count"], 2)

        # Run quick-verify -> advances adaptation.json output.status to "verified"
        qv_proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS_DIR / "project_manager.py"),
                "quick-verify",
                str(child),
                "--no-notes",
                "--no-animations",
                "--skip-preview",
                "--json",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(qv_proc.returncode, 0, qv_proc.stdout + qv_proc.stderr)
        verified_doc = json.loads((child / "analysis/adaptation.json").read_text(encoding="utf-8"))
        self.assertEqual(verified_doc["output"]["status"], "verified")
        self.assertEqual(len(verified_doc["output"]["verified_revision"]), 64)
        self.assertEqual(len(verified_doc["uses"]), 2)

        # Publish draft -> advances adaptation.json output.status to "published" & verifies p:sldSz (900x383)
        pub_proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "svg_to_pptx.py"), str(child), "--publish-draft"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(pub_proc.returncode, 0, pub_proc.stdout + pub_proc.stderr)

        published_doc = json.loads((child / "analysis/adaptation.json").read_text(encoding="utf-8"))
        self.assertEqual(published_doc["output"]["status"], "published")
        self.assertEqual(
            published_doc["output"]["verified_revision"],
            verified_doc["output"]["verified_revision"],
        )
        pptx_rel = published_doc["output"]["published_pptx"]
        pptx_path = child / pptx_rel
        self.assertTrue(pptx_path.is_file())

        # Verify PPTX p:sldSz matches 900x383 (900*9525=8572500, 383*9525=3648075 EMUs)
        with zipfile.ZipFile(pptx_path, "r") as zf:
            pres_xml = ET.fromstring(zf.read("ppt/presentation.xml"))
        sld_sz = pres_xml.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}sldSz")
        self.assertIsNotNone(sld_sz)
        self.assertEqual(int(sld_sz.attrib["cx"]), 900 * 9525)
        self.assertEqual(int(sld_sz.attrib["cy"]), 383 * 9525)

    def test_round2_edge_cases_companion_overlap_xls_cycles_relocation_fingerprint_and_hidden_pptx(self) -> None:
        """Verify Codex Round-2 edge cases: B1, B2, H3, H4, H5, H6, H7, H8, M1, M2, M3, and staging rebase."""
        from svg_quality.image_references import read_image_sources_manifest

        # M1: Repeated --to rejected
        dup_to = self._run_adapt(
            str(self.parent), "--to", "xiaohongshu", "--to", "wechat", "--dry-run", expected_code=1
        )
        self.assertIn("only be specified once", dup_to["error"])

        # B1: Supplement whose companion *_files/ directory contains parent project rejected
        wrap = self.root / "wrap_bundle"
        nested_parent = wrap / "bundle_files/inner_parent"
        (nested_parent / "sources").mkdir(parents=True)
        (nested_parent / "sources/a.md").write_text("# Inner\n", encoding="utf-8")
        (nested_parent / "notes").mkdir(parents=True)
        (nested_parent / "notes/total.md").write_text("secret note\n", encoding="utf-8")
        bundle_md = wrap / "bundle.md"
        bundle_md.write_text("# Wrapper\n", encoding="utf-8")
        inner_digest = self._run_adapt(str(nested_parent), "--to", "wechat", "--dry-run")["input_digest"]
        err_overlap = self._run_adapt(
            str(nested_parent),
            "--to",
            "wechat",
            "--dir",
            str(self.dest),
            "--supplement",
            str(bundle_md),
            "--expect",
            inner_digest,
            expected_code=1,
        )
        self.assertIn("overlaps parent", err_overlap["error"])

        # B2: Child WITHOUT workflow.log + stale PPT_MASTER_PROJECT_PATH=<parent> must NOT log into parent
        before_parent = self._snapshot(self.parent)
        env = os.environ.copy()
        env["PPT_MASTER_PROJECT_PATH"] = str(self.parent)
        preflight_proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "preflight.py"), "--profile", "quick", "--source", str(self.parent / "sources/tea.md")],
            capture_output=True, text=True, env=env, check=False,
        )
        self.assertEqual(preflight_proc.returncode, 0, preflight_proc.stderr)
        no_log_child = self.root / "no_log_child"
        (no_log_child / "svg_output").mkdir(parents=True)
        subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "project_manager.py"), "info", str(no_log_child)],
            capture_output=True, text=True, env=env, check=False,
        )
        self.assertEqual(before_parent, self._snapshot(self.parent))

        # H4: Relocation of missing.png when missing_2.png ALREADY exists must rename to missing_3.png (zero overwrite!)
        reloc_dir = self.root / "reloc_images"
        reloc_dir.mkdir()
        _make_png(reloc_dir / "missing.png", (100, 100), (255, 0, 0))
        _make_png(reloc_dir / "missing_2.png", (100, 100), (0, 255, 0))
        self._write(
            reloc_dir,
            "image_sources.json",
            {"items": [
                {"filename": "missing.png", "provider": "provided"},
                {"filename": "missing_2.png", "provider": "provided"},
            ]},
        )
        project_adapt._relocate_reserved_collisions(reloc_dir, set(), {"missing.png"})
        self.assertFalse((reloc_dir / "missing.png").exists())
        self.assertTrue((reloc_dir / "missing_2.png").is_file())
        self.assertTrue((reloc_dir / "missing_3.png").is_file())
        with Image.open(reloc_dir / "missing_2.png") as im2:
            self.assertEqual(im2.getpixel((0, 0)), (0, 255, 0))
        with Image.open(reloc_dir / "missing_3.png") as im3:
            self.assertEqual(im3.getpixel((0, 0)), (255, 0, 0))
        _, prov_err = read_image_sources_manifest(reloc_dir / "image_sources.json")
        self.assertIsNone(prov_err)

        # H5: Same-body Markdown with DIFFERENT .facts.json must NOT be deduplicated
        ext_same_md = self.root / "ext_same_body"
        ext_same_md.mkdir()
        (ext_same_md / "tea.md").write_text((self.parent / "sources/tea.md").read_text(encoding="utf-8"), encoding="utf-8")
        (ext_same_md / "tea.facts.json").write_text(json.dumps({"facts": [{"id": "NEW1", "text": "Updated fact"}]}), encoding="utf-8")

        # H6: Legacy .xls supplement rejected upfront (never reported prepared)
        bad_xls = ext_same_md / "legacy.xls"
        bad_xls.write_bytes(b"legacy-xls-stub")
        digest = self._dry_digest("a4")
        err_xls = self._run_adapt(
            str(self.parent), "--to", "a4", "--dir", str(self.dest),
            "--supplement", str(bad_xls), "--expect", digest, expected_code=1,
        )
        self.assertIn(".xlsx", err_xls["error"])

        same_receipt = self._run_adapt(
            str(self.parent), "--to", "a4", "--name", "same_body_diff_facts", "--dir", str(self.dest),
            "--source", "sources/tea.md", "--supplement", str(ext_same_md / "tea.md"), "--expect", digest,
        )
        same_child = Path(same_receipt["project_path"])
        self.assertTrue((same_child / "sources/tea_2.md").is_file())
        self.assertTrue((same_child / "sources/tea_2.facts.json").is_file())

        # M3: Multi-node cycle (A -> B -> A) reported, absolute ref sanitized, 2nd-gen AI origin preserved
        cyc_parent = self.root / "cycle_parent"
        (cyc_parent / "images").mkdir(parents=True)
        (cyc_parent / "svg_output").mkdir(parents=True)
        _make_png(cyc_parent / "images/a.png", (200, 200), (1, 1, 1))
        _make_png(cyc_parent / "images/b.png", (200, 200), (2, 2, 2))
        _make_png(cyc_parent / "images/photo_sliced.png", (200, 200), (3, 3, 3))
        _make_png(cyc_parent / "images/ai_sheet.png", (400, 400), (4, 4, 4))
        self._write(
            cyc_parent,
            "images/image_sources.json",
            {"items": [
                {"filename": "a.png", "provider": "unsplash", "derived_from": "b.png", "reference_image": "/secret/host/path.png"},
                {"filename": "b.png", "provider": "unsplash", "derived_from": "a.png"},
                {"filename": "ai_sheet.png", "provider": "ai:gemini", "generated_by": "image_gen.py"},
                {"filename": "photo_sliced.png", "provider": "slice_images", "source_sheet": "ai_sheet.png"},
            ]},
        )
        cyc_digest = self._run_adapt(str(cyc_parent), "--to", "moments", "--dry-run")["input_digest"]
        gen1 = self._run_adapt(
            str(cyc_parent), "--to", "moments", "--name", "gen1_cyc", "--dir", str(self.dest),
            "--asset", "images/a.png", "--asset", "images/photo_sliced.png", "--expect", cyc_digest,
        )
        gen1_child = Path(gen1["project_path"])
        gen1_adapt_raw = (gen1_child / "analysis/adaptation.json").read_text(encoding="utf-8")
        self.assertNotIn("/secret/host/path.png", gen1_adapt_raw)
        gen1_adapt = json.loads(gen1_adapt_raw)
        self.assertTrue(any(r["issue"] == "cyclic_derived_parent" for r in gen1_adapt["review"]))
        # 2nd-generation adaptation from gen1_child STILL catches origin_conflict on photo_sliced.png!
        gen2_dry = self._run_adapt(str(gen1_child), "--to", "wechat", "--dry-run")
        gen2_assets = {a["filename"]: a for a in gen2_dry["assets"]}
        self.assertIn("origin_conflict", gen2_assets["photo_sliced.png"]["flags"])

        # M2 + #6: Real PPTX supplement with hidden slide (<p:sld show="0">) flags hidden slide AND rebases staging paths
        try:
            from pptx import Presentation
        except ImportError:
            Presentation = None
        if Presentation is not None:
            sup_pptx = ext_same_md / "brief_deck.pptx"
            prs = Presentation()
            s1 = prs.slides.add_slide(prs.slide_layouts[6])
            s1.shapes.add_textbox(100000, 100000, 5000000, 1000000).text = "Visible slide content"
            s2 = prs.slides.add_slide(prs.slide_layouts[6])
            s2.shapes.add_textbox(100000, 100000, 5000000, 1000000).text = "Hidden confidential slide"
            s2._element.set("show", "0")
            prs.save(sup_pptx)

            pptx_rec = self._run_adapt(
                str(self.parent), "--to", "a4", "--name", "pptx_sup_child", "--dir", str(self.dest),
                "--supplement", str(sup_pptx), "--expect", digest,
            )
            pptx_child = Path(pptx_rec["project_path"])
            pptx_adapt = json.loads((pptx_child / "analysis/adaptation.json").read_text(encoding="utf-8"))
            hidden_reviews = [r for r in pptx_adapt["review"] if r["issue"] == "source_contains_hidden_slides"]
            self.assertEqual(len(hidden_reviews), 1)
            self.assertEqual(hidden_reviews[0]["hidden_slides"], [2])
            # #6: No dead .adapt-staging. paths left inside analysis/*.json
            for jf in (pptx_child / "analysis").glob("*.json"):
                self.assertNotIn(".adapt-staging.", jf.read_text(encoding="utf-8"), jf.name)

        # H7 + H8: Tampering target.format or cited source AFTER quick-verify blocks --publish-draft;
        #          ambiguous bare stem rejected; empty uses rejected!
        f_rec = self._run_adapt(
            str(self.parent), "--to", "wechat", "--name", "fp_child_20261231", "--dir", str(self.dest),
            "--source", "sources/tea.md", "--expect", digest,
        )
        f_child = Path(f_rec["project_path"])
        # Create ambiguous same-stem file sources/tea.txt alongside sources/tea.md
        (f_child / "sources/tea.txt").write_text("ambiguous sibling\n", encoding="utf-8")
        self._write(
            f_child,
            "svg_output/01_cover.svg",
            """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 383" lang="zh-CN" data-pptx-page-role="cover">
  <rect x="0" y="0" width="900" height="383" fill="#F6F2E9"/>
  <text x="270" y="190" font-family="Microsoft YaHei, Arial" font-size="48" fill="#1F3A2E">Six Tea Classes</text>
</svg>""",
        )
        # Empty uses rejected
        empty_uses = self.root / "empty_uses.json"
        empty_uses.write_text("[]", encoding="utf-8")
        out_e, err_e = io.StringIO(), io.StringIO()
        with redirect_stdout(out_e), redirect_stderr(err_e):
            self.assertEqual(project_manager.main(["adapt-uses", str(f_child), "--uses", str(empty_uses), "--json"]), 1)

        # Ambiguous bare stem "tea" rejected; explicit "sources/tea.md" accepted
        amb_uses = self.root / "amb_uses.json"
        amb_uses.write_text(json.dumps([{"source": "tea", "locator": "L1", "pages": ["P01"]}]), encoding="utf-8")
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(project_manager.main(["adapt-uses", str(f_child), "--uses", str(amb_uses), "--json"]), 1)

        exp_uses = self.root / "exp_uses.json"
        exp_uses.write_text(json.dumps([{"source": "sources/tea.md", "locator": "L1", "pages": ["P01"]}]), encoding="utf-8")
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(project_manager.main(["adapt-uses", str(f_child), "--uses", str(exp_uses), "--json"]), 0)

        qv = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "project_manager.py"), "quick-verify", str(f_child), "--no-notes", "--no-animations", "--skip-preview", "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(qv.returncode, 0, qv.stdout + qv.stderr)

        # Tamper cited source line -> --publish-draft MUST FAIL
        orig_tea = (f_child / "sources/tea.md").read_text(encoding="utf-8")
        (f_child / "sources/tea.md").write_text("# Tampered Headline\n" + orig_tea, encoding="utf-8")
        pub_tampered_src = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "svg_to_pptx.py"), str(f_child), "--publish-draft"],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(pub_tampered_src.returncode, 0)
        (f_child / "sources/tea.md").write_text(orig_tea, encoding="utf-8")

        # Tamper target.format in adaptation.json -> --publish-draft MUST FAIL
        ad_path = f_child / "analysis/adaptation.json"
        orig_ad = ad_path.read_text(encoding="utf-8")
        tampered_ad = json.loads(orig_ad)
        tampered_ad["target"]["format"] = "ppt169"
        ad_path.write_text(json.dumps(tampered_ad, indent=2), encoding="utf-8")
        pub_tampered_fmt = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "svg_to_pptx.py"), str(f_child), "--publish-draft"],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(pub_tampered_fmt.returncode, 0)
        ad_path.write_text(orig_ad, encoding="utf-8")

        # Restoring valid files -> --publish-draft SUCCEEDS, and re-verifying clears stale published_pptx
        pub_ok = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "svg_to_pptx.py"), str(f_child), "--publish-draft"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(pub_ok.returncode, 0, pub_ok.stdout + pub_ok.stderr)
        self.assertIn("published_pptx", json.loads(ad_path.read_text(encoding="utf-8"))["output"])

        qv2 = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "project_manager.py"), "quick-verify", str(f_child), "--no-notes", "--no-animations", "--skip-preview", "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(qv2.returncode, 0, qv2.stdout + qv2.stderr)
        reverified = json.loads(ad_path.read_text(encoding="utf-8"))["output"]
        self.assertEqual(reverified["status"], "verified")
        self.assertNotIn("published_pptx", reverified)

    def test_round3_fixes_uses_flag_cross_project_lineage_facts_collision_html_hidden_md_and_uses_gate(self) -> None:
        """Verify Round-3 fixes: B2 (--uses flag), H4/M3 (cross-project remap & AI/sanitize), H5 (.facts stem), H6 (.html), H8 (uses gate & deleted page), M2 (persisted hidden marker)."""
        # H5: Parent has standalone sources/one.facts.json; supplement one.md + one.facts.json must NOT overwrite it
        facts_parent = self.root / "facts_only_parent"
        (facts_parent / "sources").mkdir(parents=True)
        (facts_parent / "svg_output").mkdir(parents=True)
        (facts_parent / "sources/one.facts.json").write_text(
            json.dumps({"facts": [{"id": "OLD", "text": "Parent fact"}]}), encoding="utf-8"
        )
        ext = self.root / "r3_ext"
        ext.mkdir()
        (ext / "one.md").write_text("# Supplement One\n", encoding="utf-8")
        (ext / "one.facts.json").write_text(
            json.dumps({"facts": [{"id": "NEW", "text": "Supplement fact"}]}), encoding="utf-8"
        )
        fp_digest = self._run_adapt(str(facts_parent), "--to", "a4", "--dry-run")["input_digest"]
        fp_rec = self._run_adapt(
            str(facts_parent), "--to", "a4", "--name", "facts_safe", "--dir", str(self.dest),
            "--all-sources", "--supplement", str(ext / "one.md"), "--expect", fp_digest,
        )
        fp_child = Path(fp_rec["project_path"])
        self.assertIn("Parent fact", (fp_child / "sources/one.facts.json").read_text(encoding="utf-8"))
        self.assertTrue((fp_child / "sources/one_2.md").is_file())
        self.assertIn("Supplement fact", (fp_child / "sources/one_2.facts.json").read_text(encoding="utf-8"))

        # H4 + M3: Cross-project B supplies original.png (renamed to original_2.png) + cropped.png (derived_from original.png)
        #          + photo_ai_slice.png (AI source_sheet + absolute reference_image)
        proj_b = self.root / "other_dir_proj_b"
        (proj_b / "svg_output").mkdir(parents=True)
        _make_png(proj_b / "images/hero_raw.png", (600, 400), (11, 22, 33))
        _make_png(proj_b / "images/cropped_b.png", (300, 300), (44, 55, 66))
        _make_png(proj_b / "images/ai_sheet_b.png", (800, 600), (77, 88, 99))
        _make_png(proj_b / "images/photo_ai_slice.png", (200, 200), (99, 88, 77))
        self._write(
            proj_b,
            "images/image_sources.json",
            {"items": [
                {"filename": "hero_raw.png", "provider": "pexels", "author": "B-Author", "attribution_required": True},
                {"filename": "cropped_b.png", "provider": "pexels", "derived_from": "hero_raw.png"},
                {"filename": "ai_sheet_b.png", "provider": "ai:gemini", "generated_by": "image_gen.py"},
                {"filename": "photo_ai_slice.png", "provider": "slice_images", "source_sheet": "ai_sheet_b.png", "reference_image": "/secret/abs/ref.png"},
            ]},
        )
        p_digest = self._dry_digest("moments")
        xb_rec = self._run_adapt(
            str(self.parent), "--to", "moments", "--name", "cross_lineage", "--dir", str(self.dest),
            "--asset", "images/hero_raw.png",
            "--supplement", str(proj_b / "images/hero_raw.png"),
            "--supplement", str(proj_b / "images/cropped_b.png"),
            "--supplement", str(proj_b / "images/photo_ai_slice.png"),
            "--expect", p_digest,
        )
        xb_child = Path(xb_rec["project_path"])
        xb_prov_raw = (xb_child / "images/image_sources.json").read_text(encoding="utf-8")
        self.assertNotIn("/secret/abs/ref.png", xb_prov_raw)
        xb_prov = {i["filename"]: i for i in json.loads(xb_prov_raw)["items"]}
        self.assertEqual(xb_prov["hero_raw.png"]["provider"], "unsplash")
        self.assertEqual(xb_prov["hero_raw_2.png"]["author"], "B-Author")
        # cropped_b.png MUST point to hero_raw_2.png (project B), NOT hero_raw.png (parent A)!
        self.assertEqual(xb_prov["cropped_b.png"]["derived_from"], "hero_raw_2.png")
        self.assertTrue(xb_prov["cropped_b.png"]["derived_from_local"])
        self.assertTrue(xb_prov["photo_ai_slice.png"]["lineage_ai_origin"])
        xb_adapt = json.loads((xb_child / "analysis/adaptation.json").read_text(encoding="utf-8"))
        self.assertTrue(any(r["item"] == "photo_ai_slice.png" and r["issue"] == "origin_conflict" for r in xb_adapt["review"]))

        # H6: HTML supplement accepted via _dispatcher suffixes (not rejected by a narrow whitelist)
        html_file = ext / "press_release.html"
        html_file.write_text("<html><body><h1>Tea Launch 2026</h1><p>Open daily at 10:00.</p></body></html>", encoding="utf-8")
        # Verify suffix recognition directly (full pandoc conversion runs if pandoc is installed)
        self.assertIn(".html", project_adapt._CONVERTIBLE_DOC_SUFFIXES)

        # M2: Real PPTX with hidden slide emits <!-- hidden --> in converted Markdown, surviving standalone reuse
        try:
            from pptx import Presentation
        except ImportError:
            Presentation = None
        if Presentation is not None:
            sup_pptx = ext / "hidden_deck.pptx"
            prs = Presentation()
            s1 = prs.slides.add_slide(prs.slide_layouts[6])
            s1.shapes.add_textbox(100000, 100000, 5000000, 1000000).text = "Public slide"
            s2 = prs.slides.add_slide(prs.slide_layouts[6])
            s2.shapes.add_textbox(100000, 100000, 5000000, 1000000).text = "Hidden slide"
            s2._element.set("show", "0")
            prs.save(sup_pptx)

            pptx_rec = self._run_adapt(
                str(self.parent), "--to", "a4", "--name", "m2_hidden_md", "--dir", str(self.dest),
                "--supplement", str(sup_pptx), "--expect", p_digest,
            )
            pptx_child = Path(pptx_rec["project_path"])
            md_text = (pptx_child / "sources/hidden_deck.md").read_text(encoding="utf-8")
            self.assertIn("<!-- hidden -->", md_text)
            # Standalone Markdown copied without .pptx STILL triggers hidden-slide detection in next dry-run!
            md_only_parent = self.root / "md_only_hidden_parent"
            (md_only_parent / "sources").mkdir(parents=True)
            (md_only_parent / "sources/hidden_deck.md").write_text(md_text, encoding="utf-8")
            md_only_dry = self._run_adapt(str(md_only_parent), "--to", "wechat", "--dry-run")
            self.assertTrue(any(g["code"] == "source_contains_hidden_slides" for g in md_only_dry["gaps"]))

        # B2 + H8: adapt-uses --uses <parent>/uses.json <child> never writes parent log;
        #          skipping adapt-uses or referencing deleted P02 blocks quick-verify!
        before_parent = self._snapshot(self.parent)
        h8_rec = self._run_adapt(
            str(self.parent), "--to", "wechat", "--name", "h8_gate", "--dir", str(self.dest),
            "--source", "sources/tea.md", "--expect", p_digest,
        )
        h8_child = Path(h8_rec["project_path"])
        svg_900 = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 383" lang="zh-CN" data-pptx-page-role="cover">
  <rect x="0" y="0" width="900" height="383" fill="#F6F2E9"/>
  <text x="270" y="190" font-family="Microsoft YaHei, Arial" font-size="48" fill="#1F3A2E">Slide Content</text>
</svg>"""
        self._write(h8_child, "svg_output/01_cover.svg", svg_900)
        self._write(h8_child, "svg_output/02_detail.svg", svg_900)

        # Skipping adapt-uses MUST block quick-verify when child has text/Markdown sources
        qv_no_uses = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "project_manager.py"), "quick-verify", str(h8_child), "--no-notes", "--no-animations", "--skip-preview", "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(qv_no_uses.returncode, 0)
        self.assertIn("uses[] is empty", qv_no_uses.stdout + qv_no_uses.stderr)

        # B2: Passing --uses <parent>/uses.json BEFORE <child> must log to <child>, NEVER <parent>!
        uses_in_parent = self.parent / "uses_tmp.json"
        uses_in_parent.write_text(
            json.dumps([{"source": "sources/tea.md", "locator": "L1", "pages": ["P01", "P02"]}]),
            encoding="utf-8",
        )
        before_parent_with_uses = self._snapshot(self.parent)
        uses_proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "project_manager.py"), "adapt-uses", "--uses", str(uses_in_parent), str(h8_child), "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(uses_proc.returncode, 0, uses_proc.stdout + uses_proc.stderr)
        self.assertEqual(before_parent_with_uses, self._snapshot(self.parent))
        uses_in_parent.unlink()
        self.assertEqual(before_parent, self._snapshot(self.parent))

        # H8: Deleting P02 after recording uses on P02 MUST fail quick-verify!
        (h8_child / "svg_output/02_detail.svg").unlink()
        qv_deleted_p2 = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "project_manager.py"), "quick-verify", str(h8_child), "--no-notes", "--no-animations", "--skip-preview", "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(qv_deleted_p2.returncode, 0)
        self.assertIn("deleted or missing slide", qv_deleted_p2.stdout + qv_deleted_p2.stderr)

        # B2 (R4/R5): Abbreviated --use / --u / unknown flags rejected and NEVER touch parent log!
        uses_in_parent.write_text("[]", encoding="utf-8")
        before_abbr = self._snapshot(self.parent)
        for bad_flag in ("--use", "--u", "--bogus"):
            abbr_proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "project_manager.py"), "adapt-uses", bad_flag, str(uses_in_parent), str(h8_child), "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(abbr_proc.returncode, 0)
            self.assertEqual(before_abbr, self._snapshot(self.parent))
        uses_in_parent.unlink()

        # H8 (R4): Child created with NO sources that later adds sources/extra.md via import-sources MUST require uses[]
        no_src_rec = self._run_adapt(
            str(self.parent), "--to", "wechat", "--name", "late_import_gate", "--dir", str(self.dest),
            "--expect", p_digest,
        )
        late_child = Path(no_src_rec["project_path"])
        self._write(late_child, "sources/extra_late.md", "# Late Imported Facts\n")
        self._write(late_child, "svg_output/01_cover.svg", svg_900)
        qv_late = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "project_manager.py"), "quick-verify", str(late_child), "--no-notes", "--no-animations", "--skip-preview", "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(qv_late.returncode, 0)
        self.assertIn("uses[] is empty", qv_late.stdout + qv_late.stderr)

        # M3 (R4): Cross-project cycle reported AND renaming non-AI photo onto another project's AI filename causes NO false AI conflict
        proj_c = self.root / "other_proj_c"
        (proj_c / "svg_output").mkdir(parents=True)
        _make_png(proj_c / "images/photo_real.png", (300, 300), (10, 20, 30))
        _make_png(proj_c / "images/photo_real_2.png", (300, 300), (40, 50, 60))
        _make_png(proj_c / "images/photo_cropped.png", (300, 300), (70, 80, 90))
        _make_png(proj_c / "images/cyc_a.png", (200, 200), (1, 1, 1))
        _make_png(proj_c / "images/cyc_b.png", (200, 200), (2, 2, 2))
        self._write(
            proj_c,
            "images/image_sources.json",
            {"items": [
                {"filename": "photo_real.png", "provider": "unsplash", "attribution_required": False},
                {"filename": "photo_real_2.png", "provider": "ai:gemini", "generated_by": "image_gen.py"},
                {"filename": "photo_cropped.png", "provider": "unsplash", "derived_from": "photo_real.png"},
                {"filename": "cyc_a.png", "provider": "unsplash", "derived_from": "cyc_b.png"},
                {"filename": "cyc_b.png", "provider": "unsplash", "derived_from": "cyc_a.png"},
            ]},
        )
        # Put photo_real.png in parent so proj_c/photo_real.png gets renamed to photo_real_2.png (matching proj_c's unrelated AI entry!)
        _make_png(self.parent / "images/photo_real.png", (300, 300), (5, 5, 5))
        p_prov_file = self.parent / "images/image_sources.json"
        p_prov_doc = json.loads(p_prov_file.read_text(encoding="utf-8"))
        p_prov_doc["items"].append({"filename": "photo_real.png", "provider": "unsplash", "attribution_required": False})
        p_prov_file.write_text(json.dumps(p_prov_doc, indent=2), encoding="utf-8")
        p_digest_r4 = self._dry_digest("moments")

        r4_rec = self._run_adapt(
            str(self.parent), "--to", "moments", "--name", "r4_cross_m3", "--dir", str(self.dest),
            "--asset", "images/photo_real.png",
            "--supplement", str(proj_c / "images/photo_real.png"),
            "--supplement", str(proj_c / "images/photo_cropped.png"),
            "--supplement", str(proj_c / "images/cyc_a.png"),
            "--expect", p_digest_r4,
        )
        r4_child = Path(r4_rec["project_path"])
        r4_adapt = json.loads((r4_child / "analysis/adaptation.json").read_text(encoding="utf-8"))
        # photo_cropped.png derived from non-AI photo_real.png (renamed to photo_real_2.png) MUST NOT false-flag origin_conflict!
        self.assertFalse(any(r["item"] == "photo_cropped.png" and r["issue"] == "origin_conflict" for r in r4_adapt["review"]))
        # Cross-project derived_from cycle on cyc_a.png MUST be reported!
        self.assertTrue(any(r["item"] == "cyc_a.png" and r["issue"] == "cyclic_derived_parent" for r in r4_adapt["review"]))
