#!/usr/bin/env python3
"""Test final-video transcript ordering, cue splitting, and clause merging."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import narration_sync  # noqa: E402
import video_subtitles  # noqa: E402
from authoring_roundtrip import ROUNDTRIP_PAGE_PLAN_SCHEMA  # noqa: E402
from slide_roster import sort_slide_paths  # noqa: E402


PAGE_SRT = """1
00:00:00,000 --> 00:00:04,000
We plan, we build, we ship.

2
00:00:04,000 --> 00:00:08,000
Design first, then measure, then iterate.
"""


class ClauseMergeTests(unittest.TestCase):
    def test_merged_clauses_keep_the_space_that_separated_them(self) -> None:
        self.assertEqual(
            video_subtitles._split_sentence("We plan, we build, we ship.", 20),
            ["We plan, we build,", "we ship."],
        )
        self.assertEqual(
            video_subtitles._split_sentence(
                "Alpha, beta, gamma, delta and epsilon.", 20
            ),
            ["Alpha, beta, gamma,", "delta and epsilon."],
        )

    def test_cjk_clauses_merge_without_inventing_a_space(self) -> None:
        self.assertEqual(
            video_subtitles._split_sentence(
                "第一步是调研，第二步是设计，第三步是交付。", 20
            ),
            ["第一步是调研，第二步是设计，", "第三步是交付。"],
        )

    def test_short_sentence_is_returned_unsplit(self) -> None:
        self.assertEqual(
            video_subtitles._split_sentence("We ship, we learn.", 20),
            ["We ship, we learn."],
        )

    def test_every_cue_is_a_trimmed_slice_within_the_character_budget(self) -> None:
        sentences = (
            "We plan, we build, we ship.",
            "Design first, then measure, then iterate on the result.",
            "Alpha, beta, gamma, delta and epsilon.",
            "第一步是调研，第二步是设计，第三步是交付。",
            "One extraordinarily long unbreakable token: supercalifragilistic.",
        )
        for max_chars in (3, 8, 20):
            for sentence in sentences:
                lines = video_subtitles._split_sentence(sentence, max_chars)
                with self.subTest(sentence=sentence, max_chars=max_chars):
                    self.assertTrue(lines)
                    for line in lines:
                        self.assertIn(line, " ".join(sentence.split()))
                        self.assertEqual(line, line.strip())
                        self.assertLessEqual(
                            sum(not c.isspace() for c in line), max_chars
                        )
                    self.assertEqual(
                        "".join(c for line in lines for c in line if not c.isspace()),
                        "".join(c for c in sentence if not c.isspace()),
                    )


class FrozenTranscriptTests(unittest.TestCase):
    def test_page_local_srt_text_reaches_the_transcript_with_its_spacing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subtitle_dir = Path(tmp) / "audio"
            subtitle_dir.mkdir()
            (subtitle_dir / "01-cover.srt").write_text(PAGE_SRT, encoding="utf-8")
            self.assertEqual(
                video_subtitles._frozen_transcript_lines(subtitle_dir, 20),
                [
                    "We plan, we build,",
                    "we ship.",
                    "Design first,",
                    "then measure,",
                    "then iterate.",
                ],
            )


class PageSubtitleOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / "project"
        self.audio = self.project / "audio"
        self.audio.mkdir(parents=True)

    def _write_srts(self, *stems: str) -> None:
        for stem in stems:
            (self.audio / f"{stem}.srt").write_text(
                f"1\n00:00:00,000 --> 00:00:01,000\n{stem}\n", encoding="utf-8"
            )

    def _write_plan(self, pages: list[dict]) -> None:
        (self.project / "page_plan.json").write_text(
            json.dumps({"schema": ROUNDTRIP_PAGE_PLAN_SCHEMA, "pages": pages}),
            encoding="utf-8",
        )

    def _write_slide_index(self, *note_files: str) -> None:
        analysis = self.project / "analysis"
        analysis.mkdir()
        index = {
            "slide_count": len(note_files),
            "slides": [{"note_file": name} for name in note_files],
        }
        (analysis / "slide_index.json").write_text(json.dumps(index), encoding="utf-8")

    def _write_timing(self, *stems: str) -> None:
        paths = sort_slide_paths(self.audio / f"{stem}.srt" for stem in stems)
        timing = {
            "version": 1,
            "srt_sha256": narration_sync._subtitle_fingerprint([p.stem for p in paths], self.audio),
            "narration_padding": 0.5,
            "slides": {stem: {"groups": []} for stem in stems},
        }
        (self.project / "narration_timing.json").write_text(json.dumps(timing), encoding="utf-8")

    def _assert_cli_rejected(self, message: str, *args: str) -> None:
        errors = io.StringIO()
        with patch.object(video_subtitles.shutil, "which", return_value="ffmpeg"), \
                patch.object(video_subtitles, "_require_stable_whisper") as load, \
                redirect_stderr(errors):
            code = video_subtitles.main([
                str(self.project), "--language", "en", "--force", *args,
            ])
        self.assertEqual(code, 1)
        self.assertIn(message, errors.getvalue())
        load.assert_not_called()

    def test_standalone_srts_keep_numeric_slide_order_and_skip_total(self) -> None:
        self._write_srts("slide_9", "slide_10", "slide_100", "slide_11", "total")
        expected = ["slide_9", "slide_10", "slide_11", "slide_100"]
        self.assertEqual(video_subtitles._frozen_transcript_lines(self.audio, 20), expected)
        self.assertEqual(narration_sync._page_subtitle_names(self.audio), expected)

    def test_svg_roster_excludes_stale_srts_before_parsing(self) -> None:
        output = self.project / "svg_output"
        output.mkdir()
        for stem in ("slide_10", "slide_2"):
            (output / f"{stem}.svg").touch()
        self._write_srts("slide_10", "slide_3", "slide_2", "total")
        self._write_timing("slide_10", "slide_3", "slide_2")
        (self.audio / "slide_3.srt").write_text("obsolete", encoding="utf-8")
        self.assertEqual(
            video_subtitles._frozen_transcript_lines(self.audio, 20), ["slide_2", "slide_10"]
        )

    def test_roundtrip_plan_reorders_omits_and_copies_slides(self) -> None:
        authoring = self.project / "authoring-svg-flat"
        authoring.mkdir()
        for stem in ("slide_01", "slide_02", "slide_03", "copy.v2"):
            (authoring / f"{stem}.svg").touch()
        self._write_plan([
            {"source_slide": 2},
            {"source_slide": 2, "svg": "copy.v2.svg"},
            {"source_slide": 1},
        ])
        self._write_srts("slide_01", "slide_02", "slide_03", "copy.v2", "total")
        self._write_timing("slide_01", "slide_02", "slide_03")
        self.assertEqual(
            video_subtitles._frozen_transcript_lines(self.audio, 20),
            ["slide_02", "copy.v2", "slide_01"],
        )

    def test_roundtrip_inherits_source_filenames_by_index_until_overridden(self) -> None:
        analysis = self.project / "analysis"
        analysis.mkdir()
        manifest = {"slides": [
            {"index": 2, "flatSvg": "flat/alpha.svg"},
            {"index": 1, "flatSvg": "flat/beta.svg"},
        ]}
        (analysis / "roundtrip_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self._write_srts("alpha", "beta", "copy", "slide_01")
        self.assertEqual(video_subtitles._frozen_transcript_lines(self.audio, 20), ["beta", "alpha"])
        self._write_plan([{"source_slide": 2}, {"source_slide": 1, "svg": "copy.svg"}])
        self.assertEqual(video_subtitles._frozen_transcript_lines(self.audio, 20), ["alpha", "copy"])
        self._write_plan([{"source_slide": 2, "svg": "slide_01.svg"}])
        self.assertEqual(video_subtitles._frozen_transcript_lines(self.audio, 20), ["slide_01"])

    def test_missing_copy_srt_cannot_inherit_a_stale_source_srt(self) -> None:
        self._write_plan([{"source_slide": 1, "svg": "renamed.svg"}])
        self._write_srts("slide_01")
        with self.assertRaisesRegex(FileNotFoundError, r"renamed\.srt"):
            video_subtitles._frozen_transcript_lines(self.audio, 20)

    def test_timing_roster_uses_numeric_playback_order_even_with_reversed_keys(self) -> None:
        self._write_srts("slide_2", "slide_10", "omitted")
        self._write_timing("slide_10", "slide_2")
        self.assertEqual(
            video_subtitles._frozen_transcript_lines(self.audio, 20), ["slide_2", "slide_10"]
        )

    def test_timing_requires_valid_stems_and_a_fingerprint(self) -> None:
        self._write_srts("slide_2")
        timing_path = self.project / "narration_timing.json"
        timing_path.write_text(json.dumps({"slides": {"slide_2": {}}}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "srt_sha256"):
            video_subtitles._frozen_transcript_lines(self.audio, 20)
        self._write_timing("slide_2")
        timing = json.loads(timing_path.read_text(encoding="utf-8"))
        for slides in ([], {}, {"": {}}, {"total": {}}, {"../page": {}}, {"dir\\page": {}}):
            with self.subTest(slides=slides):
                timing["slides"] = slides
                timing_path.write_text(json.dumps(timing), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "slides object|subtitle stem"):
                    video_subtitles._frozen_transcript_lines(self.audio, 20)

    def test_timing_checks_the_selected_subtitle_directory_before_alignment(self) -> None:
        self._write_srts("slide_2")
        self._write_timing("slide_2")
        external = self.project.parent / "external"
        external.mkdir()
        (external / "slide_2.srt").write_text(PAGE_SRT, encoding="utf-8")
        (self.project / "final.mp4").touch()
        with self.assertRaisesRegex(ValueError, "srt_sha256"):
            video_subtitles._frozen_transcript_lines(external, 20, self.project)
        self._assert_cli_rejected(
            "srt_sha256", "--video", "final.mp4", "--subtitle-dir", str(external)
        )
        self.assertFalse((self.project / "final.srt").exists())

    def test_slide_index_order_precedes_timing_and_excludes_stale_srts(self) -> None:
        self._write_slide_index("notes/slide_02.md", "slide_01.md")
        self._write_srts("slide_01", "slide_02", "old")
        self._write_timing("slide_01", "slide_02", "old")
        self.assertEqual(
            video_subtitles._frozen_transcript_lines(self.audio, 20), ["slide_02", "slide_01"]
        )

    def test_invalid_slide_index_never_falls_back_to_timing_or_srt_scan(self) -> None:
        analysis = self.project / "analysis"
        analysis.mkdir()
        self._write_srts("slide_01")
        self._write_timing("slide_01")
        valid_slides = [{"note_file": "slide_01.md"}]
        for index in (
            [],
            {"slides": valid_slides},
            {"slide_count": True, "slides": valid_slides},
            {"slide_count": 2, "slides": valid_slides},
            {"slide_count": 0, "slides": []},
            {"slide_count": 1, "slides": {}},
            {"slide_count": 1, "slides": [None]},
            {"slide_count": 1, "slides": [{}]},
            {"slide_count": 1, "slides": [{"note_file": "slide_01.txt"}]},
        ):
            with self.subTest(index=index):
                (analysis / "slide_index.json").write_text(json.dumps(index), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, r"slide_index\.json"):
                    video_subtitles._frozen_transcript_lines(self.audio, 20)

    def test_slide_index_overrides_bare_authoring_svgs(self) -> None:
        authoring = self.project / "authoring-svg-flat"
        authoring.mkdir()
        (authoring / "old.svg").touch()
        self._write_srts("slide_01", "slide_02", "old")
        self.assertEqual(video_subtitles._frozen_transcript_lines(self.audio, 20), ["old"])

        self._write_slide_index("slide_02.md", "slide_01.md")
        self.assertEqual(
            video_subtitles._frozen_transcript_lines(self.audio, 20), ["slide_02", "slide_01"]
        )

    def test_corrupt_slide_index_never_falls_back_to_bare_authoring_svgs(self) -> None:
        authoring = self.project / "authoring-svg-flat"
        authoring.mkdir()
        (authoring / "slide_01.svg").touch()
        self._write_srts("slide_01")
        analysis = self.project / "analysis"
        analysis.mkdir()
        (analysis / "slide_index.json").write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"slide_index\.json"):
            video_subtitles._frozen_transcript_lines(self.audio, 20)

    def test_plan_requires_schema_and_rejects_unknown_root_and_page_fields(self) -> None:
        self._write_srts("slide_01")
        pages = [{"source_slide": 1}]
        for plan, message in (
            ({"pages": pages}, "schema"),
            ({"schema": "other", "pages": pages}, "schema"),
            ({"schema": ROUNDTRIP_PAGE_PLAN_SCHEMA, "pages": pages, "extra": 1}, "extra"),
            ({
                "schema": ROUNDTRIP_PAGE_PLAN_SCHEMA,
                "pages": [{"source_slide": 1, "filename": "copy.svg"}],
            }, "filename"),
        ):
            with self.subTest(plan=plan):
                (self.project / "page_plan.json").write_text(json.dumps(plan), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, message):
                    video_subtitles._frozen_transcript_lines(self.audio, 20)

    def test_plan_checks_canonical_svg_ownership_without_manifest(self) -> None:
        self._write_srts("slide_01", "SLIDE_1", "slide_02", "slide_02_copy")
        for name in ("slide_01.svg", "SLIDE_1.SVG"):
            with self.subTest(name=name):
                self._write_plan([{"source_slide": 2, "svg": name}])
                with self.assertRaisesRegex(ValueError, "belongs to source slide 1, not 2"):
                    video_subtitles._frozen_transcript_lines(self.audio, 20)
        self._write_plan([
            {"source_slide": 2, "svg": "slide_02.svg"},
            {"source_slide": 2, "svg": "slide_02_copy.svg"},
        ])
        self.assertEqual(
            video_subtitles._frozen_transcript_lines(self.audio, 20), ["slide_02", "slide_02_copy"]
        )

    def test_plan_rejects_wrong_svg_owner_without_local_svgs(self) -> None:
        analysis = self.project / "analysis"
        analysis.mkdir()
        manifest = {"slides": [
            {"index": 1, "flatSvg": "flat/slide_01.svg"},
            {"index": 2, "flatSvg": "flat/slide_02.svg"},
        ]}
        (analysis / "roundtrip_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self._write_plan([{"source_slide": 2, "svg": "slide_01.svg"}])
        self._write_srts("slide_01", "slide_02")
        with self.assertRaisesRegex(ValueError, "belongs to source slide 1"):
            video_subtitles._frozen_transcript_lines(self.audio, 20)

    def test_invalid_plan_does_not_revert_to_all_subtitles(self) -> None:
        self._write_srts("slide_01")
        for pages in ([], [{"source_slide": 0}], [{"source_slide": 1}] * 2):
            with self.subTest(pages=pages):
                self._write_plan(pages)
                with self.assertRaisesRegex(ValueError, r"page_plan\.json"):
                    video_subtitles._frozen_transcript_lines(self.audio, 20)

    def test_cli_missing_middle_slide_in_external_directory_stops_before_alignment(self) -> None:
        output = self.project / "svg_output"
        output.mkdir()
        for stem in ("01", "02", "03"):
            (output / f"{stem}.svg").touch()
        self.audio = self.project.parent / "subtitles"
        self.audio.mkdir()
        self._write_srts("01", "03", "old")
        (self.project / "final.mp4").touch()
        published = self.project / "final.srt"
        published.write_text("previous", encoding="utf-8")
        self._assert_cli_rejected(
            "02.srt", "--video", "final.mp4", "--subtitle-dir", str(self.audio)
        )
        self.assertEqual(published.read_text(encoding="utf-8"), "previous")

    def test_force_cannot_overwrite_a_page_srt_with_default_or_explicit_output(self) -> None:
        self._write_srts("01", "02")
        page = self.audio / "01.srt"
        original = page.read_bytes()
        (self.audio / "01.mp4").touch()
        (self.project / "final.mp4").touch()
        for args in (("--video", "audio/01.mp4"), ("--video", "final.mp4", "-o", "audio/01.srt")):
            with self.subTest(args=args):
                self._assert_cli_rejected("must not overwrite a page-local SRT", *args)
                self.assertEqual(page.read_bytes(), original)
