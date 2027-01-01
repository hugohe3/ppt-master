#!/usr/bin/env python3
"""PPT Master - Offline web content preservation regressions.

Usage: python3 -m unittest tests.test_source_to_md_content_loss_web
Dependencies: beautifulsoup4, requests, Pillow, Pandoc
"""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import requests
from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(SCRIPTS_DIR / 'source_to_md'))
import web_to_md  # noqa: E402


class WebContentLossTests(unittest.TestCase):
    def test_automatic_latin1_does_not_win_a_tie_with_strict_utf8(self) -> None:
        response = requests.Response()
        response.headers["Content-Type"] = "text/html"
        response.encoding = requests.utils.get_encoding_from_headers(response.headers)
        self.assertEqual(response.encoding, "ISO-8859-1")
        html = "<p>收入</p>"
        response._content = html.encode("utf-8")
        self.assertEqual(web_to_md._decode_response_text(response), html)

        # GBK "漏" also decodes as a valid UTF-8 copyright sign.
        html = '<meta charset="gbk"><p>漏</p>'
        response._content = html.encode("gbk")
        self.assertEqual(web_to_md._decode_response_text(response), html)
        response.headers["Content-Type"] = "text/html; charset=utf-8"
        self.assertEqual(web_to_md._decode_response_text(response), html.replace("漏", "©"))
        response._content = html.encode("utf-16")
        self.assertEqual(web_to_md._decode_response_text(response), html)

    def test_non_http_lazy_candidates_are_skipped_before_url_validation(self) -> None:
        for value in ("DATA:image/png;base64,A\nA", "JaVaScRiPt:void( 0 )", "BLOB:a b", "#a b"):
            with self.subTest(value=value):
                md = self._convert(f'<img data-src="{value}" src="ok.png">')
                self.assertIn("![](https://example.invalid/ok.png)", md)

    def test_local_image_paths_are_encoded_with_per_occurrence_fragments(self) -> None:
        page = "https://example.invalid/page"
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
        image = SimpleNamespace(
            content=svg, headers={"Content-Type": "image/svg+xml"}, raise_for_status=lambda: None,
        )
        # Selection intentionally omits .svg candidates, but accepts extensionless URLs.
        for name, limit in (("sprite.svg", None), ("sprite", 1)):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                url = f"https://example.invalid/{name}?v=1"
                html = f'<body><img src="{url}#left"><img data-src="{url}#right"></body>'
                response = SimpleNamespace(
                    url=page, content=html.encode(), headers={"Content-Type": "text/html"},
                )
                output = Path(tmp) / "my report.md"
                with patch.object(web_to_md, "fetch_response", return_value=response), \
                        patch.object(web_to_md, "_http_get", return_value=image) as get, \
                        redirect_stdout(io.StringIO()):
                    options = web_to_md.ImageOptions(limit=limit)
                    result = web_to_md.process_url(page, str(output), images=options)
                self.assertTrue(result[0], result)
                self.assertEqual([call.args[0] for call in get.call_args_list], [url])
                parsed = subprocess.run(
                    ["pandoc", "--from=commonmark", "--to=html"],
                    input=output.read_text(encoding="utf-8"), encoding="utf-8",
                    capture_output=True, check=True,
                )
                images = web_to_md.BeautifulSoup(parsed.stdout, "html.parser").find_all("img")
                self.assertEqual([img["src"] for img in images], [
                    "my%20report_files/sprite.svg#left", "my%20report_files/sprite.svg#right",
                ])
                assets = output.parent / "my report_files"
                item, = json.loads((assets / "image_manifest.json").read_text(encoding="utf-8"))
                self.assertEqual((assets / item["filename"]).read_bytes(), svg)
                self.assertEqual((item["source_url"], item["usage_count"]), (url, 2))
                sources = [occ["source_url"] for occ in item["occurrences"]]
                self.assertEqual(sources, [url + "#left", url + "#right"])

    def _assert_raw_webp_saved(self, payload: bytes) -> None:
        image = SimpleNamespace(
            content=payload, headers={"Content-Type": "image/webp"}, raise_for_status=lambda: None,
        )
        soup = web_to_md.BeautifulSoup('<img src="photo.webp">', "html.parser")
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(web_to_md, "_http_get", return_value=image):
            count = web_to_md.download_and_rewrite_images(soup, "https://example.invalid/", tmp, "files")
            self.assertEqual(count, 1)
            self.assertEqual(soup.img["src"], "files/photo.webp")
            self.assertEqual((Path(tmp) / "photo.webp").read_bytes(), payload)
            self.assertFalse(list(Path(tmp).glob("*.png")))
            item, = json.loads((Path(tmp) / "image_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(item["filename"], "photo.webp")

    def test_animated_webp_keeps_original_frames(self) -> None:
        stream = io.BytesIO()
        with Image.new("RGB", (4, 4), "red") as first, Image.new("RGB", (4, 4), "blue") as second:
            first.save(stream, "WEBP", save_all=True, append_images=[second], duration=100)
        with Image.open(stream) as original:
            self.assertEqual(original.n_frames, 2)
        self._assert_raw_webp_saved(stream.getvalue())

    def test_failed_png_transcode_keeps_webp_name_and_bytes(self) -> None:
        stream = io.BytesIO()
        with Image.new("RGB", (4, 4), "red") as image:
            image.save(stream, "WEBP")
        with patch.object(Image.Image, "save", side_effect=OSError("encoder failure")), \
                redirect_stderr(io.StringIO()) as warnings:
            self._assert_raw_webp_saved(stream.getvalue())
        self.assertIn("encoder failure", warnings.getvalue())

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
