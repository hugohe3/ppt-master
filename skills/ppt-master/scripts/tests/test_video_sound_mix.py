#!/usr/bin/env python3
"""PPT Master - Verify sound placement against raw and mixed audio.

Usage / Examples:
    python3 -m unittest tests.test_video_sound_mix

Dependencies:
    NumPy and the local video sound mixer.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import video_sound_mix as mix  # noqa: E402


class SoundMixVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rng = np.random.default_rng(37)
        self.stem = np.zeros(8000)
        self.stem[800:1600] = self.rng.normal(size=800)
        self.stem[4000:4800] = self.rng.normal(size=800)
        self.raw = self.rng.normal(size=8000) * 0.2

    def _verify(self, raw, output, starts=(100, 500)) -> list[dict]:
        cues = [
            mix.SoundCue(
                kind="transition", slide_num=1, slide_name="slide", row_index=None,
                shape_id=None, group_id=None, relationship_id="rId2", sound_name="cue",
                package_part="", media_sha256="", media_path=Path("cue.wav"),
                source_duration_ms=100, powerpoint_time_ms=start, video_time_ms=start, gain_db=0,
            )
            for start in starts
        ]
        checks = []
        with patch.object(mix, "_decode_audio_f32", side_effect=(raw, output, self.stem)):
            mix._sound_mix_correlation(
                raw_video_path=Path("raw"), mixed_video_path=Path("mixed"), stem_path=Path("stem"),
                cues=cues, duration_ms=1000, ffmpeg_path="", cue_checks=checks,
            )
        return checks

    def test_every_cue_must_be_added_once(self) -> None:
        for copies in (0, 2):
            with self.subTest(copies=copies):
                added = self.stem.copy()
                added[4000:4800] *= copies
                with self.assertRaisesRegex(RuntimeError, "500ms.*one added copy"):
                    self._verify(self.raw, self.raw + added)
        checks = self._verify(self.raw, self.raw + np.roll(self.stem, 4))
        self.assertEqual([item["scope"] for item in checks], ["isolated", "isolated"])

    def test_raw_sound_prevents_double_mix(self) -> None:
        raw = self.raw + self.stem
        with self.assertRaisesRegex(RuntimeError, "already matches the raw"):
            self._verify(raw, raw + self.stem)

    def test_overlap_reports_only_verifiable_scope(self) -> None:
        checks = self._verify(self.raw, self.raw + self.stem, (100, 100, 500))
        self.assertEqual([item["scope"] for item in checks],
                         ["combined_overlap", "combined_overlap", "isolated"])
        self.stem[1600:2000] = self.rng.normal(size=400)
        checks = self._verify(self.raw, self.raw + self.stem, (100, 150, 500))
        self.assertEqual([item["samples"] for item in checks], [400, 400, 800])
