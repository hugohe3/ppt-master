#!/usr/bin/env python3
"""PPT Master - SVG write guard regression tests.

Usage:
    python3 -m unittest tests.test_svg_write_guard

Examples:
    python3 -m unittest tests.test_svg_write_guard.SvgWriteGuardTests

Dependencies:
    Standard library only.
"""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import svg_write_guard  # noqa: E402


class SvgWriteGuardTests(unittest.TestCase):
    def test_macos_system_root_symlinks_are_allowed(self) -> None:
        for root, target in (
            (Path("/var"), "private/var"),
            (Path("/tmp"), "/private/tmp"),
            (Path("/etc"), "private/etc"),
        ):
            child = root / "project" / "svg_output" / "01.svg"
            with (
                self.subTest(root=str(root), target=target),
                patch.object(svg_write_guard.sys, "platform", "darwin"),
                patch.object(Path, "is_symlink", lambda p, r=root: p == r),
                patch.object(svg_write_guard.os, "readlink", return_value=target),
            ):
                svg_write_guard.reject_svg_symlinks(child)

    def test_non_darwin_still_rejects_var_and_tmp_symlinks(self) -> None:
        var_root = Path("/var")
        child = var_root / "project" / "svg_output" / "01.svg"
        with (
            patch.object(svg_write_guard.sys, "platform", "linux"),
            patch.object(Path, "is_symlink", lambda p: p == var_root),
        ):
            with self.assertRaisesRegex(svg_write_guard.SvgWriteConflict, re.escape(str(var_root))):
                svg_write_guard.reject_svg_symlinks(child)

    def test_macos_unexpected_root_target_or_readlink_error_is_still_rejected(self) -> None:
        tmp_root = Path("/tmp")
        child = tmp_root / "project" / "01.svg"
        for effect in ("/other/tmp", OSError("cannot read link")):
            readlink_patch = (
                patch.object(svg_write_guard.os, "readlink", side_effect=effect)
                if isinstance(effect, Exception)
                else patch.object(svg_write_guard.os, "readlink", return_value=effect)
            )
            with (
                self.subTest(effect=effect),
                patch.object(svg_write_guard.sys, "platform", "darwin"),
                patch.object(Path, "is_symlink", lambda p: p == tmp_root),
                readlink_patch,
            ):
                with self.assertRaisesRegex(svg_write_guard.SvgWriteConflict, re.escape(str(tmp_root))):
                    svg_write_guard.reject_svg_symlinks(child)

    def test_macos_user_symlink_under_system_root_is_still_rejected(self) -> None:
        tmp_root = Path("/tmp")
        linked_file = tmp_root / "project" / "linked.svg"
        with (
            patch.object(svg_write_guard.sys, "platform", "darwin"),
            patch.object(Path, "is_symlink", lambda p: p in (tmp_root, linked_file)),
            patch.object(svg_write_guard.os, "readlink", return_value="private/tmp"),
        ):
            with self.assertRaisesRegex(svg_write_guard.SvgWriteConflict, re.escape(str(linked_file))):
                svg_write_guard.reject_svg_symlinks(linked_file)

    def test_user_symlinks_inside_tempdir_are_still_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_dir = root / "svg_output"
            real_dir.mkdir()
            slide = real_dir / "01.svg"
            slide.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")

            # Unresolved TemporaryDirectory path works (including /var/folders on macOS).
            svg_write_guard.reject_svg_symlinks(slide)

            linked_file = root / "linked.svg"
            linked_dir = root / "linked_dir"
            try:
                linked_file.symlink_to(slide)
                linked_dir.symlink_to(real_dir, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"Cannot create symlinks: {exc}")

            for candidate in (linked_file, linked_dir, linked_dir / "01.svg"):
                with self.subTest(candidate=str(candidate)):
                    with self.assertRaisesRegex(svg_write_guard.SvgWriteConflict, "symlink"):
                        svg_write_guard.reject_svg_symlinks(candidate)

    def test_non_path_stub_remains_compatible(self) -> None:
        parent = SimpleNamespace(is_symlink=lambda: False)
        child = SimpleNamespace(parents=[parent], is_symlink=lambda: False)
        with (
            patch.object(svg_write_guard.sys, "platform", "darwin"),
            patch.object(svg_write_guard.os, "lstat", return_value=SimpleNamespace()),
        ):
            svg_write_guard.reject_svg_symlinks(child)


if __name__ == "__main__":
    unittest.main()
