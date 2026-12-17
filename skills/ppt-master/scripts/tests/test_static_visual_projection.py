#!/usr/bin/env python3
"""Exercise native export preflight against the bundled static chart fixtures."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from stamp_native_fallbacks import prepare_native_fallback_baselines  # noqa: E402
from svg_to_pptx.pptx_package.cli import _native_object_preflight_findings  # noqa: E402


class StaticVisualProjectionTests(unittest.TestCase):
    def test_native_chart_fallbacks_are_current_and_projectable(self) -> None:
        charts = SCRIPTS_DIR.parent / "templates" / "charts"
        native_files = []
        for path in sorted(charts.glob("*.svg")):
            with self.subTest(chart=path.stem):
                source = path.read_bytes()
                stamped, count, json_first, changed = prepare_native_fallback_baselines(source, path)
                self.assertEqual(json_first, 0)
                if count:
                    native_files.append(path)
                    self.assertEqual(changed, 0, "Reconcile and re-stamp the visible fallback")
                    self.assertEqual(stamped, source)

        self.assertEqual(len(native_files), 12)
        self.assertEqual(_native_object_preflight_findings(native_files), ([], []))
