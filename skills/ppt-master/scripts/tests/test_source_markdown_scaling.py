#!/usr/bin/env python3
"""PPT Master - Source-to-Markdown scanning regressions.

Check preserved markup and bound the runtime of malformed or long inputs.

Usage:
    python3 -m unittest tests.test_source_markdown_scaling

Examples:
    python3 -m unittest tests.test_source_markdown_scaling.SourceScanningTests

Dependencies:
    Standard library only.
"""

import json
import subprocess
import sys
import tempfile
import time
import timeit
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS_DIR / "source_to_md"))

import doc_to_md  # noqa: E402
from _conversion_profile import markdown_stats  # noqa: E402
from _markdown_text import escape_markdown_text  # noqa: E402


def _timings(size: int) -> dict[str, float]:
    """Measure CPU time outside fixture creation and interpreter startup."""
    with tempfile.TemporaryDirectory() as tmp:
        rtf = Path(tmp) / "nested.rtf"
        rtf.write_text(r"{\fldrslt " + "\\" * size + "{nested}}", encoding="ascii")
        markdown = Path(tmp) / "broken.md"
        markdown.write_text("[" * size, encoding="utf-8")
        images = Path(tmp) / "images.md"
        images.write_text("![" * size, encoding="utf-8")
        prefix = "> " * size
        tag = '<img src="x.png" ' + " " * size + "x"
        word = "A" + "_" * size + "B"
        cases = {
            "number": lambda: doc_to_md._clean_mammoth_markdown(prefix + r"a\."),
            "blockquote": lambda: doc_to_md._clean_mammoth_markdown(prefix + r"a\>"),
            "rtf": lambda: doc_to_md._prepare_rtf_for_pandoc(rtf),
            "img": lambda: doc_to_md._html_img_to_md(tag),
            "underscore": lambda: escape_markdown_text(word),
            "references": lambda: markdown_stats(markdown),
            "images": lambda: markdown_stats(images),
        }
        return {
            name: min(timeit.repeat(call, timer=time.process_time, number=1, repeat=3))
            for name, call in cases.items()
        }


class SourceScanningTests(unittest.TestCase):
    def test_scans_scale_linearly(self) -> None:
        # Bound even a regression to exponential backtracking. An 8x input
        # should take about 8x the CPU time, versus 64x for quadratic scans.
        result = subprocess.run(
            [sys.executable, "-c",
             "import json; from tests.test_source_markdown_scaling import _timings; "
             "print(json.dumps([_timings(8192), _timings(65536)]))"],
            cwd=SCRIPTS_DIR, capture_output=True, encoding="utf-8", timeout=10, check=True,
        )
        small, large = json.loads(result.stdout)
        for name, elapsed in large.items():
            with self.subTest(scan=name):
                self.assertLess(elapsed, 24 * small[name] + 0.001)

    def test_mixed_containers_preserve_only_active_markers(self) -> None:
        prefix = " \t>  - \t2)  >> "
        for suffix in (r"13\. text", r"10\) text", r"\> text"):
            line = prefix + suffix
            self.assertEqual(doc_to_md._clean_mammoth_markdown(line), line)
        self.assertEqual(doc_to_md._clean_mammoth_markdown(prefix + r"a\."), prefix + "a.")

    def test_rtf_escapes_and_control_words_stay_in_the_field(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "flat.rtf"
            field = r"test \{a\} \\ \b word\b0"
            nested = r"{\fldrslt \\{inner}}"
            source.write_text(r"{\fldrslt " + field + "}" + nested, encoding="ascii")
            prepared = doc_to_md._prepare_rtf_for_pandoc(source)
            try:
                self.assertNotEqual(prepared, source)
                self.assertEqual(prepared.read_text(encoding="ascii"), r"{\fldrslt {" + field + "}}" + nested)
            finally:
                if prepared != source:
                    prepared.unlink()

    def test_image_attributes_accept_exact_names_in_either_order(self) -> None:
        for tag in (
            '<img data-src="dummy.png" src="x.png" alt="ALT">',
            """<IMG ALT='ALT' data-alt="bad" SRC = 'x.png' />""",
            """<img title='src="dummy" > alt="dummy"' src=x.png alt=ALT>""",
        ):
            with self.subTest(tag=tag):
                self.assertEqual(doc_to_md._html_img_to_md(tag), "![ALT](x.png)")
        for literal in ('<img data-src="dummy.png">', '<img src="x.png"  x', '<img src="x.png>'):
            self.assertEqual(doc_to_md._html_img_to_md(literal), literal)
        self.assertEqual(doc_to_md._html_img_to_md('<img src="x.png">'), "![x](x.png)")
        self.assertEqual(doc_to_md._html_img_to_md('<img src="x.png" alt="">'), "![](x.png)")

    def test_underscore_runs_keep_unicode_word_boundaries(self) -> None:
        self.assertEqual(
            escape_markdown_text("__A___B__ 中__文 _ end__"),
            r"\_\_A___B\_\_ 中__文 \_ end\_\_",
        )

    def test_counts_distinguish_links_images_and_empty_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.md"
            path.write_text(
                "![logo](a) [link](b) ![](c) [](d) [empty]() ![empty]() "
                "[![linked](e)](f) [unclosed ![also unclosed",
                encoding="utf-8",
            )
            stats = markdown_stats(path)
            self.assertEqual((stats["image_ref_count"], stats["link_count"]), (3, 2))
