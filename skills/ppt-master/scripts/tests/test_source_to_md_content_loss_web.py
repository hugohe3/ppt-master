#!/usr/bin/env python3
"""PPT Master - Offline web content preservation regressions.

Usage: python3 -m unittest tests.test_source_to_md_content_loss_web
Dependencies: beautifulsoup4, requests
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(SCRIPTS_DIR / 'source_to_md'))
import web_to_md  # noqa: E402


class WebContentLossTests(unittest.TestCase):
    def test_selective_images_use_inspection_order_and_standard_manifest(self):
        html = """<html><title>Photos</title><base href="/news/"><body>
            <img src="data:image/gif;base64,AA"><img src="icon.SVG?v=1"><img src="pixel" width="1">
            <figure><img data-src="a.jpg" alt="A"><figcaption>First photo</figcaption></figure>
            <img src="a.jpg"><img src="b.jpg"><p>Second photo</p><img src="c.jpg"></body></html>"""
        page = "https://example.invalid/story"

        def get(url, **kwargs):
            jpeg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
            body = html.encode() if url == page else jpeg
            mime = "text/html" if url == page else "image/jpeg"
            return SimpleNamespace(url=url, content=body, headers={"Content-Type": mime},
                                   encoding="utf-8", apparent_encoding="utf-8", raise_for_status=lambda: None)

        with tempfile.TemporaryDirectory() as tmp, patch.object(web_to_md, "_http_get", side_effect=get) as http:
            output = Path(tmp) / "report.md"
            args = [page, "-o", str(output)]
            with redirect_stdout(io.StringIO()) as stream:
                self.assertEqual(web_to_md.main(args + ["--inspect-images"]), 0)
            data = json.loads(stream.getvalue())
            self.assertEqual((data["title"], data["count"]), ("Photos", 3))
            self.assertEqual(data["images"][0], dict(index=1, url="https://example.invalid/news/a.jpg",
                                                     alt="A", caption="First photo"))
            self.assertEqual(data["images"][1]["caption"], "Second photo")
            self.assertEqual(http.call_count, 1)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            for flags, indices in [(["--select-images", "1,3"], [1, 3]), (["--max-images", "1"], [1]),
                                   (["--select-images", "3,1", "--max-images", "1"], [3])]:
                http.reset_mock()
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(web_to_md.main(args + flags + ["--image-timeout", "2.5"]), 0)
                expected = [data["images"][i - 1]["url"] for i in indices]
                self.assertEqual([c.args[0] for c in http.call_args_list], [page, *expected])
                self.assertEqual(http.call_args_list[0].kwargs["timeout"], web_to_md.CONFIG["timeout"])
                self.assertTrue(all(c.kwargs["timeout"] == 2.5 for c in http.call_args_list[1:]))
                manifest = json.loads((Path(tmp) / "report_files/image_manifest.json").read_text(encoding="utf-8"))
                self.assertEqual([m["source_url"] for m in manifest], expected)
                self.assertTrue(all(m["source_page_url"] == page for m in manifest))
                self.assertTrue(all((Path(tmp) / "report_files" / m["filename"]).is_file() for m in manifest))
                if 1 in indices:
                    self.assertEqual(manifest[0]["usage_count"], 2)
                self.assertIn("https://example.invalid/news/b.jpg", output.read_text(encoding="utf-8"))

    def test_image_constraints_fail_before_downloading(self):
        page = "https://example.invalid/story"
        with patch.object(web_to_md, "_http_get") as http, redirect_stderr(io.StringIO()):
            for flags in [["--select-images", "0"], ["--max-images", "-1"],
                          ["--image-timeout", "nan"], ["--inspect-images", "--select-images", "1"]]:
                with self.assertRaises(SystemExit) as exit_status:
                    web_to_md.main([page, *flags])
                self.assertEqual(exit_status.exception.code, 2)
            http.assert_not_called()
            response = SimpleNamespace(url=page, headers={"Content-Type": "text/html; charset=utf-8"},
                                       content=b'<body><img src="a.jpg"></body>', raise_for_status=lambda: None)
            http.return_value = response
            with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
                args = [page, "-o", str(Path(tmp) / "story.md"), "--select-images", "2"]
                self.assertNotEqual(web_to_md.main(args), 0)
                self.assertEqual(http.call_count, 1)
                self.assertFalse(list(Path(tmp).iterdir()))

    def _convert(self, body, head='<title>Test page</title>'):
        html = '<html><head>' + head + '</head><body>' + body + '</body></html>'
        response = SimpleNamespace(url='https://example.invalid/page', content=html.encode(),
            headers={'Content-Type': 'text/html; charset=utf-8'}, text=html,
            encoding='utf-8', apparent_encoding='utf-8')
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            output = Path(tmp) / 'page.md'
            with patch.object(web_to_md, 'fetch_response', return_value=response):
                result = web_to_md.process_url(response.url, str(output), download_images=False)
            self.assertTrue(result[0], result)
            return output.read_text(encoding='utf-8')

    def test_f06_article_semantic_content_survives_shell_cleanup(self) -> None:
        for container in ('article', 'main', 'div class="article-content"'):
            with self.subTest(container=container):
                tag = container.split()[0]
                md = self._convert('<header>SITE_HEADER</header><nav>SITE_NAV</nav><' + container + '>'
                    '<header><h1>ARTICLE_TITLE</h1></header><p>' + 'Body text. ' * 30 + '</p><aside>BODY_NOTE</aside>'
                    '<footer>AUTHOR_SIGNATURE</footer><nav>ARTICLE_NAV</nav></' + tag + '>'
                    '<footer>SITE_FOOTER</footer><aside>SITE_AD</aside>')
                for text in ('ARTICLE_TITLE', 'BODY_NOTE', 'AUTHOR_SIGNATURE'):
                    self.assertIn(text, md)
                for text in ('SITE_HEADER', 'SITE_NAV', 'SITE_FOOTER', 'SITE_AD', 'ARTICLE_NAV'):
                    self.assertNotIn(text, md)

    def test_f07_parallel_articles_are_retained_in_source_order(self) -> None:
        md = self._convert('<article><p>' + 'First body. ' * 40 + '</p></article>'
                          '<article><p>' + 'SECOND_BODY ' * 30 + '</p></article>')
        self.assertIn('SECOND_BODY', md)
        self.assertLess(md.index('First body.'), md.index('SECOND_BODY'))

    def test_f07_parallel_identified_content_blocks_are_retained(self) -> None:
        md = self._convert('<div class="article-content"><p>' + 'First body. ' * 40 + '</p></div>'
                          '<div class="article-content"><p>' + 'SECOND_BODY ' * 30 + '</p></div>')
        self.assertIn('SECOND_BODY', md)

    def test_f08_title_is_not_cut_by_site_keyword(self) -> None:
        md = self._convert('<p>Body</p>', '<title>预算-政府补贴3000000元方案</title>')
        self.assertIn('# 预算-政府补贴3000000元方案', md)

    def test_f08_only_verified_site_suffix_is_removed(self) -> None:
        md = self._convert('<p>Body</p>', '<title>Budget | Example Portal</title>'
                          '<meta property="og:site_name" content="Example Portal">')
        self.assertIn('# Budget\n', md)
        self.assertNotIn('# Budget |', md)

    def test_f26_ordered_list_start_and_value_are_preserved(self) -> None:
        md = self._convert('<ol start="5"><li>Fifth</li><li value="9">Ninth</li></ol>')
        # Markdown renderers renumber discontinuous lists; retain HTML for jumps.
        self.assertIn('<ol start="5">', md)
        self.assertIn('<li value="9">', md)
        self.assertIn('Fifth', md)
        self.assertIn('Ninth', md)

    def test_f26_continuous_and_nested_lists_keep_numbers_and_links(self) -> None:
        md = self._convert('<ol start="5"><li><a href="/proof">Fifth</a>'
                          '<ul><li>Child</li></ul></li><li>Sixth</li></ol>')
        self.assertIn('5. [Fifth](https://example.invalid/proof)', md)
        self.assertIn('6. Sixth', md)
        self.assertIn('  - Child', md)

    def test_short_selector_matches_fall_back_to_dense_body(self) -> None:
        body = ''.join(f'<p>Paragraph {i}: ' + 'Project investment details. ' * 12 + '</p>' for i in range(8))
        for clutter in ('<div class="content">当前位置：首页 &gt; 新闻</div>',
                        '<div class="related"><article>Related story</article><article>Another story</article></div>'):
            with self.subTest(clutter=clutter):
                md = self._convert(clutter + '<div class="article-body">' + body + '</div>')
                self.assertIn('Paragraph 7:', md)
                self.assertNotIn('Related story', md)
                self.assertNotIn('当前位置', md)

    def test_selector_score_gate_and_nested_bodies(self) -> None:
        md = self._convert('<article><p>' + 'x' * 150 + '</p></article>'
                           '<div><p>' + 'DENSE_BODY ' * 40 + '</p></div>')
        self.assertIn('DENSE_BODY', md)
        md = self._convert('<main><article><p>' + 'NESTED_BODY ' * 40 + '</p></article></main>')
        self.assertEqual(md.count('NESTED_BODY'), 40)


class PlainTextDetectionTests(unittest.TestCase):
    URL = "https://raw.githubusercontent.com/example/repo/main/README.md"

    def test_markdown_showing_html_in_a_code_fence_stays_markdown(self) -> None:
        body = "# HTML guide\n\nBefore\n\n```html\n<body>Example</body>\n```\n\nAfter\n"
        self.assertTrue(web_to_md.is_plain_text_document(self.URL, body))

    def test_html_page_at_a_markdown_url_is_html(self) -> None:
        self.assertFalse(
            web_to_md.is_plain_text_document(self.URL, "<!DOCTYPE html><html><body>x</body></html>")
        )


class SameTitleBatchTests(unittest.TestCase):
    def test_pages_with_the_same_title_get_distinct_outputs(self) -> None:
        def response(url: str) -> SimpleNamespace:
            paragraph = f"BODY-{url[-1]} " + "long paragraph text " * 30
            html = (f"<html><head><title>Report</title></head><body><article>"
                    f"<h1>Report</h1><p>{paragraph}</p></article></body></html>")
            return SimpleNamespace(url=url, headers={"Content-Type": "text/html; charset=utf-8"},
                                   content=html.encode(), status_code=200)

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(web_to_md, "fetch_response", side_effect=response), \
                redirect_stdout(io.StringIO()):
            code = web_to_md.main(["https://example.com/A", "https://example.com/B",
                                   "--no-images", "-d", tmp])
            first = (Path(tmp) / "Report.md").read_text(encoding="utf-8")
            second = (Path(tmp) / "Report_2.md").read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertIn("BODY-A", first)
        self.assertIn("BODY-B", second)
