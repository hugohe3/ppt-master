#!/usr/bin/env python3
"""
PPT Master - PPTX Preview Tests

Exercise isolated conversions and rendering without requiring a desktop installation.

Usage:
    python3 -m unittest tests.test_pptx_preview

Examples:
    python3 -m unittest tests.test_pptx_preview.PreviewTests

Dependencies:
    Pillow, optional PyMuPDF
"""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import pptx_preview  # noqa: E402
from pptx_ooxml.ooxml import NS, REL_NS, SLIDE_REL_TYPE  # noqa: E402


_ENGINE = pptx_preview.load_pymupdf()
_XMLNS = " ".join(f'xmlns:{key}="{uri}"' for key, uri in NS.items())


def _shape(text: str, size: int, kind: str = "body") -> str:
    return (
        f'<p:sp><p:nvSpPr><p:nvPr><p:ph type="{kind}"/></p:nvPr></p:nvSpPr>'
        f'<p:txBody><a:p><a:r><a:rPr sz="{size}"/><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>'
    )


def _write_deck(path: Path, *, hide_first: bool = False, count: int = 3) -> None:
    slides = [
        _shape("Running label", 900) + _shape("First heading", 2400) + _shape("a", 11800),
        _shape("Body", 3000) + _shape("标题", 1800, "ctrTitle"),
        _shape("Footer", 1200, "ftr"),
    ]
    slides = slides[:count] + [""] * (count - len(slides))
    order = (2, 1, *range(3, count + 1)) if count >= 2 else (1,)
    ids = "".join(f'<p:sldId id="{256 + i}" r:id="rId{i}"/>' for i in order)
    links = "".join(
        f'<Relationship Id="rId{i}" Type="{SLIDE_REL_TYPE}" Target="slides/slide{i}.xml"/>'
        for i in order
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "ppt/presentation.xml",
            f'<p:presentation {_XMLNS}><p:sldIdLst>{ids}</p:sldIdLst></p:presentation>',
        )
        archive.writestr("ppt/_rels/presentation.xml.rels", f'<Relationships xmlns="{REL_NS}">{links}</Relationships>')
        for index, shapes in enumerate(slides, 1):
            show = 0 if hide_first and index == order[0] else 1
            archive.writestr(
                f"ppt/slides/slide{index}.xml",
                f'<p:sld {_XMLNS} show="{show}"><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld></p:sld>',
            )


def _add_chart_links(pptx: Path) -> None:
    # Slide parts 2, 1, 3 appear in that order in the presentation.
    chart = "http://schemas.microsoft.com/office/2014/relationships/chartEx"
    links = {
        2: f'<Relationship Id="x" Type="{chart}" Target="../charts/chartEx8.xml"/>'
           f'<Relationship Id="y" Type="{chart}" Target="/ppt/charts/chartEx3.xml"/>',
        1: f'<Relationship Id="x" Type="{chart}" Target="../charts/chartEx9.xml" TargetMode="External"/>'
           f'<Relationship Id="y" Type="{chart}" Target="../charts/chartEx404.xml"/>'
           f'<Relationship Id="z" Type="{NS["r"]}/chart" Target="../charts/chart1.xml"/>',
        3: f'<Relationship Id="x" Type="{chart}" Target="/ppt/charts/chartEx3.xml"/>',
    }
    with zipfile.ZipFile(pptx, "a") as archive:
        for name in ("chartEx8", "chartEx3", "chartEx9", "chartEx7", "chart1"):
            archive.writestr(f"ppt/charts/{name}.xml", "<chartSpace/>")
        for index, body in links.items():
            archive.writestr(f"ppt/slides/_rels/slide{index}.xml.rels",
                             f'<Relationships xmlns="{REL_NS}">{body}</Relationships>')


class PreviewTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        cache = patch.dict(os.environ, {"PPT_MASTER_FONT_CACHE_DIR": str(self.root / "empty-fonts")})
        cache.start()
        self.addCleanup(cache.stop)
        self.pptx = self.root / "my deck.pptx"
        _write_deck(self.pptx)
        self.out = self.root / "my deck_preview"
        self.tools = {"soffice": "soffice", "pdftoppm": "pdftoppm"}
        self.profiles = []
        self.formats = []
        self.pages = 3
        self.dpi = 150

    def _convert(self, command, **kwargs):
        if command[0] == "pdftoppm":
            self.assertEqual(command[1:3], ["-r", str(self.dpi)])
            self.assertNotIn("-png", command)
            self.assertTrue(Path(command[-2]).is_file())
            if "-singlefile" in command:
                page = int(command[command.index("-f") + 1])
                self.assertEqual(command[command.index("-l") + 1], str(page))
                if page <= self.pages:
                    Image.new("RGB", (80, 60), (page, 0, 0)).save(f"{command[-1]}.ppm")
            else:
                for i in reversed(range(1, self.pages + 1)):
                    Image.new("RGB", (80, 60), (i, 0, 0)).save(f"{command[-1]}-{i}.ppm")
        else:
            self.assertEqual(command[0], self.tools.get("soffice") or self.tools["libreoffice"])
            self.assertIn("--headless", command)
            self.assertEqual(command[-1], str(self.pptx))
            work = Path(command[command.index("--outdir") + 1])
            profile = work / "profile"
            self.assertTrue(profile.is_dir())
            self.assertIn(f"-env:UserInstallation={profile.as_uri()}", command)
            self.profiles.append(profile)
            fmt = command[command.index("--convert-to") + 1]
            self.formats.append(fmt)
            target = work / f"{self.pptx.stem}.{fmt}"
            if fmt == "pdf" and _ENGINE is not None:
                with _ENGINE.open() as doc:
                    for _ in range(self.pages):
                        doc.new_page(width=144, height=108)
                    doc.save(str(target))
            else:
                target.write_bytes(fmt.encode())
        return subprocess.CompletedProcess(command, 0, "", "")

    def _run(self, *options, runner=None):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(pptx_preview.shutil, "which", side_effect=self.tools.get),
            patch.object(pptx_preview.subprocess, "run", side_effect=runner or self._convert),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = pptx_preview.main([str(self.pptx), *map(str, options)])
        for profile in self.profiles:
            self.assertFalse(profile.parent.exists())
        return code, out.getvalue(), err.getvalue()

    def test_path_precedes_standard_installations_on_every_platform(self) -> None:
        for platform in ("darwin", "win32", "linux"):
            for first in ("bin/soffice", None):
                with (
                    self.subTest(platform=platform, first=first),
                    patch.object(sys, "platform", platform),
                    patch.object(pptx_preview.shutil, "which", side_effect=[first, "bin/libreoffice"]) as which,
                    patch.object(Path, "is_file") as is_file,
                ):
                    self.assertEqual(pptx_preview._find_soffice(), first or "bin/libreoffice")
                    expected = [call("soffice")] if first else [call("soffice"), call("libreoffice")]
                    self.assertEqual(which.call_args_list, expected)
                    is_file.assert_not_called()

    def test_macos_finds_system_then_home_application(self) -> None:
        relative = Path("Applications/LibreOffice.app/Contents/MacOS/soffice")
        locations = [Path("/") / relative, self.root / relative]
        with (
            patch.object(sys, "platform", "darwin"),
            patch.object(pptx_preview.shutil, "which", return_value=None),
            patch.object(Path, "home", return_value=self.root),
        ):
            for i, location in enumerate(locations):
                with patch.object(Path, "is_file", autospec=True, side_effect=[False] * i + [True]) as probe:
                    self.assertEqual(pptx_preview._find_soffice(), str(location))
                    self.assertEqual(probe.call_args_list, [call(path) for path in locations[:i + 1]])

    def test_windows_finds_all_install_roots_and_ignores_empty_values(self) -> None:
        variables = {
            "ProgramFiles": str(self.root / "Program Files"),
            "ProgramFiles(x86)": str(self.root / "Program Files (x86)"),
            "LOCALAPPDATA": str(self.root / "Local"),
        }
        with (
            patch.object(sys, "platform", "win32"),
            patch.object(pptx_preview.shutil, "which", return_value=None),
            patch.dict(os.environ, variables),
        ):
            for variable in reversed(variables):
                base = Path(variables[variable])
                if variable == "LOCALAPPDATA":
                    base /= "Programs"
                binary = base / "LibreOffice/program/soffice.exe"
                binary.parent.mkdir(parents=True)
                binary.touch()
                self.assertEqual(pptx_preview._find_soffice(), str(binary))
            with patch.dict(os.environ, {"ProgramFiles": "", "LOCALAPPDATA": "   "}, clear=True):
                with patch.object(Path, "is_file") as probe:
                    self.assertIsNone(pptx_preview._find_soffice())
                    probe.assert_not_called()

    def test_linux_only_isolates_office_for_both_conversions(self) -> None:
        keys = ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR")
        original = dict.fromkeys(keys, "/proc/nonexistent")
        original["HOME"] = str(self.root / "user")

        def convert(command, **kwargs):
            env = kwargs.get("env")
            if command[0] == "pdftoppm":
                self.assertIsNone(env)
            else:
                work = Path(command[command.index("--outdir") + 1])
                self.assertEqual(env["HOME"], original["HOME"])
                self.assertEqual(len({env[key] for key in keys}), 3)
                for key in keys:
                    self.assertEqual(Path(env[key]).parent, work)
                    self.assertTrue(Path(env[key]).is_dir())
                    self.assertEqual(os.environ[key], original[key])
                if os.name == "posix":
                    self.assertEqual(stat.S_IMODE(Path(env["XDG_RUNTIME_DIR"]).stat().st_mode), 0o700)
            return self._convert(command, **kwargs)

        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, original):
            code, _, err = self._run("--odp", "--json", runner=convert)
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(self.formats, ["pdf", "odp"])
            with patch.object(pptx_preview.shutil, "which", return_value=None):
                self.assertIsNone(pptx_preview._find_soffice())

    def test_other_platforms_inherit_environment_without_creating_xdg_dirs(self) -> None:
        before = os.environ.copy()
        for platform in ("darwin", "win32", "freebsd"):
            with self.subTest(platform=platform), patch.object(sys, "platform", platform):
                self.assertIsNone(pptx_preview._libreoffice_env(self.root))
                self.assertEqual(os.environ.copy(), before)
                self.assertEqual(list(self.root.iterdir()), [self.pptx])

    def test_embedded_office_requires_linux_library_and_denied_local_ipc(self) -> None:
        binary = str(self.root / "soffice")
        work = self.root / "work"
        work.mkdir()
        with (
            patch.object(sys, "platform", "linux"),
            patch.object(pptx_preview.socket, "AF_UNIX", create=True),
            patch.object(pptx_preview.socket, "socket") as socket,
        ):
            self.assertFalse(pptx_preview._needs_libreofficekit(binary))
            socket.assert_not_called()
            (self.root / "libmergedlo.so").touch()
            self.assertFalse(pptx_preview._needs_libreofficekit(binary))
            bind = socket.return_value.__enter__.return_value.bind
            bind.side_effect = PermissionError("local IPC unavailable")
            with patch.object(pptx_preview, "_run") as run:
                run.side_effect = lambda command, **kwargs: Path(command[-1]).write_bytes(b"pdf")
                result = pptx_preview._convert(binary, self.pptx, work, "pdf")
                command = run.call_args.args[0]
                self.assertEqual(command[0], sys.executable)
                self.assertEqual(Path(command[1]).name, "libreofficekit.py")
                self.assertEqual(command[2:], [binary, str(self.pptx), str(result)])
                self.assertEqual(run.call_args.kwargs["env"]["XDG_RUNTIME_DIR"], str(work / "runtime"))
            for platform in ("darwin", "win32"):
                with patch.object(sys, "platform", platform):
                    self.assertFalse(pptx_preview._needs_libreofficekit(binary))

    def test_windows_retries_busy_profile_without_losing_the_bundle(self) -> None:
        remove = pptx_preview.shutil.rmtree
        attempts = []

        def busy(work):
            attempts.append(work)
            if len(attempts) < 3:
                raise PermissionError("profile locked")
            remove(work)

        with (
            patch.object(sys, "platform", "win32"),
            patch.object(pptx_preview.shutil, "rmtree", side_effect=busy),
            patch.object(pptx_preview.time, "sleep") as sleep,
        ):
            code, out, err = self._run("--json")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(Path(json.loads(out)["pdf"]).is_file())
        self.assertEqual(attempts, [self.profiles[0].parent] * 3)
        self.assertEqual(sleep.call_count, 2)

    def test_windows_persistent_cleanup_error_is_a_warning(self) -> None:
        error = io.StringIO()
        with (
            patch.object(sys, "platform", "win32"),
            patch.object(pptx_preview.shutil, "rmtree", side_effect=PermissionError("profile locked")),
            patch.object(pptx_preview.time, "sleep"),
            redirect_stderr(error),
        ):
            pptx_preview._cleanup_work(self.root / "work")
        self.assertIn("profile locked", error.getvalue())

    def test_default_bundle_uses_fresh_profiles_and_sorted_poppler_outputs(self) -> None:
        self.pages = 10
        _write_deck(self.pptx, count=self.pages)
        (self.out / "png").mkdir(parents=True)
        stale = self.out / "png/slide-11.png"
        stale.write_bytes(b"old")
        original = self.pptx.read_bytes()
        for _ in range(2):
            with patch.object(pptx_preview, "load_pymupdf", return_value=None):
                code, out, err = self._run("--json")
            self.assertEqual((code, err), (0, ""))
            summary = json.loads(out)
            self.assertEqual(summary["pptx"], str(self.pptx))
            self.assertEqual(summary["pdf"], str(self.out / "my deck.pdf"))
            self.assertEqual(summary["pdf_toc_entries"], 0)
            self.assertEqual(summary["png_dir"], str(self.out / "png"))
            self.assertEqual(summary["png_count"], 10)
            self.assertEqual(summary["contact_sheet"], str(self.out / "contact_sheet.png"))
            self.assertTrue(Path(summary["contact_sheet"]).is_file())
            self.assertNotIn("odp", summary)
            for i, path in enumerate(summary["pngs"], 1):
                self.assertEqual(Path(path).name, f"slide-{i:02d}.png")
                with Image.open(path) as image:
                    self.assertEqual(image.getpixel((0, 0)), (i, 0, 0))
        self.assertEqual(stale.read_bytes(), b"old")
        self.assertEqual(self.pptx.read_bytes(), original)
        self.assertEqual(self.formats, ["pdf", "pdf"])
        self.assertNotEqual(*self.profiles)

    def test_poppler_keeps_rgb_and_dpi_and_removes_temporary_pages(self) -> None:
        pdf = self.root / "source.pdf"
        pdf.touch()
        pixels = bytes(range(256)) * 3
        ppm = self.root / "slide-1.ppm"
        Image.frombytes("RGB", (32, 8), pixels).save(ppm)
        with patch.object(pptx_preview, "_run") as run:
            paths = pptx_preview._render_pngs(pdf, 150, None, pdftoppm="pdftoppm")
        run.assert_called_once_with(["pdftoppm", "-r", "150", str(pdf), str(self.root / "slide")])
        self.assertFalse(ppm.exists())
        with Image.open(paths[0]) as png:
            self.assertEqual(png.format, "PNG")
            self.assertEqual(png.tobytes(), pixels)
            self.assertAlmostEqual(png.info["dpi"][0], 150, delta=0.02)
        ppm.write_bytes(b"truncated")
        with patch.object(pptx_preview, "_run"), self.assertRaises(OSError):
            pptx_preview._render_pngs(pdf, 150, None, pdftoppm="pdftoppm")
        self.assertFalse(ppm.exists())

    def test_poppler_without_pymupdf_rejects_a_gap_even_if_the_count_matches(self) -> None:
        for page in (1, 3, 4):
            Image.new("RGB", (16, 9)).save(self.root / f"slide-{page}.ppm")
        with patch.object(pptx_preview, "_run"), self.assertRaisesRegex(RuntimeError, "Nonconsecutive"):
            pptx_preview._render_pngs(self.root / "source.pdf", 72, None, pdftoppm="pdftoppm")

    def _stage_draft(self) -> Path:
        preview = self.root / "validation/preview"
        preview.mkdir(parents=True)
        self.pptx = self.pptx.rename(preview / "draft.pptx")
        return preview

    def _chart_draft(self) -> Path:
        preview = self._stage_draft()
        _add_chart_links(self.pptx)
        folder = self.root / "svg_output"
        folder.mkdir()
        for n in (10, 1, 2):
            (folder / f"{n}_chart.svg").write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 60"><text>{n}</text></svg>',
                encoding="utf-8",
            )
        return preview

    def test_chartex_uses_presentation_and_svg_roster_order_without_replacing_office_renders(self) -> None:
        preview = self._chart_draft()
        references = preview / "chartex_svg"
        seen = []

        def render(source, output, *args):
            seen.append(source)
            Image.new("RGB", (80, 60), "blue").save(output)
            return "test"

        with patch("svg_draft._render_png", side_effect=render):
            code, out, err = self._run("--json", "--no-pdf-toc")
        self.assertEqual((code, err), (0, ""))
        summary = json.loads(out)
        self.assertEqual(summary["chartex_slides"], [1, 3])
        self.assertEqual(len(seen), 2)
        self.assertIn(b">1<", seen[0])
        self.assertIn(b">10<", seen[1])
        self.assertIn("LibreOffice Impress", summary["chartex_preview_note"])
        self.assertIn("validation/preview/chartex_svg/slide-NN.png", summary["chartex_preview_note"])
        self.assertEqual(summary["chartex_svg_previews"], [str(references / f"slide-{i:02d}.png") for i in (1, 3)])
        self.assertFalse((references / "slide-02.png").exists())
        for path in summary["chartex_svg_previews"]:
            with Image.open(path) as image:
                self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))
        for i, path in enumerate(summary["pngs"], 1):
            with Image.open(path) as image:
                self.assertEqual(image.getpixel((0, 0)), (i, 0, 0))
        with Image.open(summary["contact_sheet"]) as image:
            colors = image.convert("RGB").getcolors(maxcolors=image.width * image.height)
            self.assertNotIn((0, 0, 255), {color for _, color in colors})

        _write_deck(self.pptx)
        code, out, err = self._run("--json")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("chartex_slides", json.loads(out))
        self.assertFalse(list(references.glob("slide-*.png")))

    def test_chartex_without_rasterizer_or_matching_sources_still_reports_limitation(self) -> None:
        self._chart_draft()
        with patch("svg_draft._render_png", side_effect=RuntimeError("No rasterizer")):
            code, out, err = self._run("--json")
        self.assertEqual(code, 0)
        self.assertIn("No rasterizer", err)
        receipt = json.loads(out)
        self.assertEqual(receipt["chartex_slides"], [1, 3])
        self.assertEqual(receipt["chartex_svg_previews"], [])
        self.assertIn("PowerPoint", receipt["chartex_preview_note"])
        (self.root / "svg_output/extra.svg").touch()
        with patch.object(pptx_preview, "_render_reference") as render:
            code, out, _ = self._run()
        render.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("Slides [1, 3]", out)
        self.assertIn("Office 2016+ ChartEx (cx:chart)", out)

    def test_chartex_cannot_alias_the_genuine_png_directory(self) -> None:
        preview = self._chart_draft()
        with patch.object(pptx_preview, "_render_reference") as render:
            code, out, err = self._run("--png-dir", preview / "chartex_svg", "--json")
        self.assertEqual((code, err), (0, ""))
        render.assert_not_called()
        self.assertEqual(json.loads(out)["chartex_svg_previews"], [])
        self.assertTrue((preview / "chartex_svg/slide-01.png").is_file())

    def test_chartex_stale_draft_metadata_omits_references_and_prunes_old_pages(self) -> None:
        from delivery_artifacts import file_sha256

        preview = self._chart_draft()
        metadata = {"draft_sha256": file_sha256(self.pptx), "svg_dir": "svg_output", "svg_fingerprint": "old"}
        (preview / "draft_meta.json").write_text(json.dumps(metadata), encoding="utf-8")
        stale = preview / "chartex_svg/slide-01.png"
        stale.parent.mkdir()
        stale.write_bytes(b"old")
        with patch.object(pptx_preview, "_render_reference") as render:
            code, out, err = self._run("--json")
        self.assertEqual(code, 0)
        render.assert_not_called()
        self.assertIn("stale", err)
        self.assertFalse(stale.exists())
        self.assertEqual(json.loads(out)["chartex_svg_previews"], [])

    def test_chartex_outside_a_project_warns_without_guessing_the_source(self) -> None:
        _add_chart_links(self.pptx)
        code, out, err = self._run("--json")
        self.assertEqual((code, err), (0, ""))
        receipt = json.loads(out)
        self.assertEqual(receipt["chartex_slides"], [1, 3])
        self.assertEqual(receipt["chartex_svg_previews"], [])
        self.assertIn("PowerPoint", receipt["chartex_preview_note"])
        self.assertFalse((self.out / "chartex_svg").exists())

    def test_draft_preview_is_replaced_in_place_after_slide_count_decreases(self) -> None:
        preview = self._stage_draft()
        code, out, err = self._run("--odp", "--json")
        self.assertEqual((code, err), (0, ""))
        summary = json.loads(out)
        self.assertEqual(summary["pdf"], str(preview / "draft.pdf"))
        self.assertEqual(summary["odp"], str(preview / "draft.odp"))
        self.assertEqual(summary["contact_sheet"], str(preview / "contact_sheet.png"))
        png = preview / "png"
        self.assertEqual(summary["png_dir"], str(png))
        self.assertTrue((png / "slide-03.png").is_file())
        unrelated = png / "slide-notes.png"
        unrelated.write_bytes(b"keep")
        self.pages = 2
        _write_deck(self.pptx, count=self.pages)
        build_sheet = pptx_preview.build_contact_sheet

        def check_pages(images, *args, **kwargs):
            self.assertTrue((png / "slide-03.png").exists())  # Keep the old bundle until staging succeeds.
            self.assertEqual(len(images), 2)
            return build_sheet(images, *args, **kwargs)

        with patch.object(pptx_preview, "build_contact_sheet", side_effect=check_pages):
            code, out, err = self._run("--png-dir", png, "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["png_count"], 2)
        self.assertFalse((png / "slide-03.png").exists())
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self.assertFalse((preview / "draft_preview").exists())

    def test_draft_out_dir_override_and_ordinary_draft_filename(self) -> None:
        self.pptx = self.pptx.rename(self.root / "draft.pptx")
        code, out, err = self._run("--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["pdf"], str(self.root / "draft_preview/draft.pdf"))
        preview = self._stage_draft()
        code, out, err = self._run("--out-dir", self.out, "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["pdf"], str(self.out / "draft.pdf"))
        self.assertEqual(list(preview.iterdir()), [self.pptx])

    def test_ordinary_preview_prunes_only_rendered_pages_after_success(self) -> None:
        self.assertEqual(self._run()[0], 0)
        stale = self.out / "png/slide-03.png"
        previous = stale.read_bytes()
        self.pages = 2
        _write_deck(self.pptx, count=self.pages)
        with patch.object(pptx_preview, "_render_pngs", side_effect=RuntimeError("no PNGs")):
            self.assertEqual(self._run()[0], 1)
        self.assertEqual(stale.read_bytes(), previous)
        self.assertEqual(self._run()[0], 0)
        self.assertFalse(stale.exists())

    def test_draft_preview_rejects_linked_png_directory(self) -> None:
        preview = self._stage_draft()
        previous = self.root / "slide-04.png"
        previous.write_bytes(b"keep")
        try:
            (preview / "png").symlink_to(self.root, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        code, out, err = self._run("--json")
        self.assertEqual((code, json.loads(out)["status"]), (1, "failed"))
        self.assertIn("symlink", err)
        self.assertEqual(previous.read_bytes(), b"keep")
        self.assertFalse(self.profiles)

    @unittest.skipIf(_ENGINE is None, "PyMuPDF unavailable")
    def test_bookmarks_in_presentation_order_and_pymupdf_fallback(self) -> None:
        self.tools = {"libreoffice": "libreoffice"}
        self.dpi = 72
        dest = self.root / "review"
        code, out, err = self._run(
            "--out-dir", dest, "--pdf", "--contact-sheet", "--odp", "--dpi", self.dpi, "--json",
        )
        self.assertEqual((code, err), (0, ""))
        summary = json.loads(out)
        self.assertEqual(self.formats, ["pdf", "odp"])
        self.assertEqual(*self.profiles)
        self.assertEqual(summary["odp"], str(dest / "my deck.odp"))
        self.assertEqual(Path(summary["odp"]).read_bytes(), b"odp")
        self.assertEqual(summary["pdf_toc_entries"], 3)
        with _ENGINE.open(summary["pdf"]) as doc:
            self.assertEqual(doc.get_toc(), [[1, "标题", 1], [1, "First heading", 2], [1, "Slide 03", 3]])
        self.assertEqual(summary["png_count"], 3)
        with Image.open(summary["pngs"][0]) as image:
            self.assertEqual(image.size, (144, 108))
        with Image.open(summary["contact_sheet"]) as sheet:
            self.assertEqual(sheet.format, "PNG")

    @unittest.skipIf(_ENGINE is None, "PyMuPDF unavailable")
    def test_bookmarks_skip_hidden_slide_when_pdf_omits_it(self) -> None:
        _write_deck(self.pptx, hide_first=True)
        self.pages = 2
        code, out, err = self._run("--json")
        self.assertEqual((code, err), (0, ""))
        with _ENGINE.open(json.loads(out)["pdf"]) as doc:
            self.assertEqual(doc.get_toc(), [[1, "First heading", 1], [1, "Slide 03", 2]])

    def test_explicit_output_paths_no_toc_and_human_summary(self) -> None:
        pdf = self.root / "docs/final.pdf"
        sheet = self.root / "overview/pages.png"
        odp = self.root / "editable/final.odp"
        pngs = self.root / "slides"
        self.dpi = 123
        code, out, err = self._run(
            "--pdf", pdf, "--contact-sheet", sheet, "--png-dir", pngs,
            "--odp", odp, "--no-pdf-toc", "--dpi", self.dpi,
        )
        self.assertEqual((code, err), (0, ""))
        for path in (pdf, sheet, odp, pngs):
            self.assertTrue(path.exists())
            self.assertIn(str(path), out)
        self.assertFalse(self.out.exists())
        if _ENGINE is not None:
            with _ENGINE.open(str(pdf)) as doc:
                self.assertEqual(doc.get_toc(), [])

    def test_missing_tools_have_actionable_errors(self) -> None:
        self.tools.clear()
        with patch.object(pptx_preview.renderers, "find_soffice", return_value=None):
            code, out, err = self._run()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("Install LibreOffice", err)
        self.tools["soffice"] = "soffice"
        with patch.object(pptx_preview, "load_pymupdf", return_value=None):
            code, out, err = self._run()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("pdftoppm", err)
        self.assertIn("PyMuPDF", err)

    def test_failed_or_empty_conversion_keeps_previous_pdf_and_cleans_profile(self) -> None:
        pdf = self.root / "old.pdf"
        pdf.write_bytes(b"previous")

        def fail(command, **kwargs):
            work = Path(command[command.index("--outdir") + 1])
            self.profiles.append(work / "profile")
            return subprocess.CompletedProcess(command, status, "", "export failed")

        for status, reason in ((0, "no PDF"), (1, "export failed")):
            with self.subTest(status=status):
                code, out, err = self._run("--pdf", pdf, "--json", runner=fail)
                self.assertEqual((code, json.loads(out)["status"]), (1, "failed"))
                self.assertIn(reason, json.loads(out)["error"])
                self.assertIn(reason, err)
                self.assertEqual(pdf.read_bytes(), b"previous")

    def test_late_conversion_timeout_keeps_the_previous_bundle(self) -> None:
        self.out.mkdir()
        previous = self.out / "my deck.pdf"
        previous.write_bytes(b"previous")

        def timeout(command, **kwargs):
            if "odp" in command:
                raise subprocess.TimeoutExpired(command, 300)
            return self._convert(command, **kwargs)

        code, out, err = self._run("--odp", "--json", runner=timeout)
        self.assertEqual((code, json.loads(out)["status"]), (1, "failed"))
        self.assertIn("timed out", err)
        self.assertEqual(list(self.out.iterdir()), [previous])
        self.assertEqual(previous.read_bytes(), b"previous")

    @unittest.skipIf(_ENGINE is None, "PyMuPDF unavailable")
    def test_partial_poppler_result_does_not_publish_a_truncated_review(self) -> None:
        def partial(command, **kwargs):
            if command[0] == "pdftoppm":
                self.pages = 1
            return self._convert(command, **kwargs)

        code, out, err = self._run("--json", runner=partial)
        self.assertEqual((code, json.loads(out)["status"]), (1, "failed"))
        self.assertIn("pdftoppm produced no image for page 2 of 3", err)
        self.assertFalse(list(self.out.iterdir()))

    def test_conflicting_output_cannot_overwrite_source(self) -> None:
        data = self.pptx.read_bytes()
        code, _, err = self._run("--contact-sheet", self.pptx)
        self.assertEqual(code, 1)
        self.assertIn("distinct", err)
        self.assertEqual(self.pptx.read_bytes(), data)
        self.assertEqual(self.formats, [])

    def test_invalid_dpi_stops_before_conversion(self) -> None:
        with self.assertRaises(SystemExit) as result:
            self._run("--dpi", 0)
        self.assertEqual(result.exception.code, 2)
        self.assertFalse(self.out.exists())
