#!/usr/bin/env python3
"""Regression tests for document conversion content survival."""

from __future__ import annotations

import codecs
import contextlib
import io
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[1] / "source_to_md"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import doc_to_md  # noqa: E402


class EpubSurvivalTests(unittest.TestCase):
    def _book(
        self,
        path: Path,
        *,
        note: bytes | str | None = None,
        extra_images: tuple[tuple[str, str], ...] = (),
    ) -> None:
        items = "".join(
            f'<item id="extra{i}" href="{name}" media-type="image/svg+xml" '
            f'properties="{properties}"/>'
            for i, (name, properties) in enumerate(extra_images)
        )
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("mimetype", "application/epub+zip")
            archive.writestr("META-INF/container.xml", (
                '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                '<rootfiles><rootfile full-path="content.opf" '
                'media-type="application/oebps-package+xml"/></rootfiles></container>'
            ))
            archive.writestr("content.opf", (
                '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
                '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                '<dc:identifier id="id">book</dc:identifier><dc:title>Book</dc:title>'
                '<dc:language>en</dc:language></metadata><manifest>'
                '<item id="a" href="a/ch.xhtml" media-type="application/xhtml+xml"/>'
                '<item id="b" href="b/ch.xhtml" media-type="application/xhtml+xml"/>'
                '<item id="note" href="note.xhtml" media-type="application/xhtml+xml"/>'
                f"{items}"
                '<item id="ia" href="a/pic.svg" media-type="image/svg+xml"/>'
                '<item id="ib" href="b/pic.svg" media-type="image/svg+xml"/>'
                '</manifest><spine><itemref idref="b"/><itemref idref="a"/></spine></package>'
            ))
            for chapter in ("a", "b"):
                archive.writestr(f"{chapter}/ch.xhtml", (
                    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter</title></head>'
                    f'<body><p>CHAPTER{chapter}</p><img src="pic.svg" alt="IMAGE{chapter}"/>'
                    '<p hidden="hidden">INTERACTIVEHIDDEN</p>'
                    '<p style="display:none">INTERACTIVECSS</p>'
                    '<template>INERTTEMPLATE</template><script>INERTSCRIPT</script>'
                    '<style>INERTSTYLE</style><a href="../note.xhtml">NOTELINK</a></body></html>'
                ))
                archive.writestr(f"{chapter}/pic.svg", (
                    '<svg xmlns="http://www.w3.org/2000/svg">'
                    f'<text>PIXELS{chapter}</text></svg>'
                ))
            for name in dict.fromkeys(name for name, _ in extra_images):
                svg = f'<svg xmlns="http://www.w3.org/2000/svg"><text>{name}</text></svg>'
                archive.writestr(name, svg)
            archive.writestr("note.xhtml", note or (
                '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Note</title></head>'
                '<body><p>LINKEDNOTE</p></body></html>'
            ))

    def _convert(self, root: Path) -> str:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return doc_to_md.convert_to_markdown(str(root / "book.epub"), str(root / "book.md"))

    def test_unicode_chapter_bom_with_and_without_xml_declaration(self) -> None:
        for encoding, bom in (
            ("utf-16-le", codecs.BOM_UTF16_LE),
            ("utf-16-be", codecs.BOM_UTF16_BE),
            ("utf-32-le", codecs.BOM_UTF32_LE),
            ("utf-32-be", codecs.BOM_UTF32_BE),
        ):
            charset = encoding.rsplit("-", 1)[0]
            for prefix, declaration in (
                (bom, ""),
                (bom, f'<?xml version="1.0" encoding="{charset}"?>'),
                (b"", f'<?xml version="1.0" encoding="{charset}{encoding[-2:]}"?>'),
            ):
                case = self.subTest(encoding=encoding, declaration=declaration)
                with case, tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    chapter = (
                        f'{declaration}<html xmlns="http://www.w3.org/1999/xhtml">'
                        '<body><p>收入增长</p></body></html>'
                    )
                    self._book(root / "book.epub", note=prefix + chapter.encode(encoding))
                    text = self._convert(root)
                    self.assertIn("收入增长", text)
                    self.assertNotIn("\ufffd", text)
                    self.assertNotIn("\x00", text)

    def test_xml_declared_charset_precedes_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chapter = '<?xml version="1.0" encoding="gbk"?><html><body><p>漏</p></body></html>'
            self._book(root / "book.epub", note=chapter.encode("gbk"))
            self.assertIn("漏", self._convert(root))

    def test_root_and_nested_paths_take_precedence_over_basename_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            note = (
                '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                '<img src="pic.svg" alt="ROOT"/><img src="missing/pic.svg" alt="AMBIGUOUS"/>'
                '<img src="missing/only.svg" alt="UNIQUE"/></body></html>'
            )
            images = (("pic.svg", ""), ("a/only.svg", ""))
            self._book(root / "book.epub", note=note, extra_images=images)
            text = self._convert(root)
            targets = dict(re.findall(r"!\[([^]]+)\]\(([^)]+)\)", text))
            self.assertEqual(targets["AMBIGUOUS"], "missing/pic.svg")
            markers = (("ROOT", "<text>pic.svg"), ("IMAGEb", "PIXELSb"), ("UNIQUE", "a/only.svg"))
            for alt, marker in markers:
                self.assertIn(marker, (root / targets[alt]).read_text(encoding="utf-8"))

    def test_cover_image_is_rewritten_and_extracted_once_per_archive_path(self) -> None:
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                images = (("cover.svg", "cover-image"),)
                if duplicate:
                    images += (("cover.svg", ""),)
                note = (
                    '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                    '<img src="cover.svg" alt="COVER"/></body></html>'
                )
                self._book(root / "book.epub", note=note, extra_images=images)
                text = self._convert(root)
                match = re.search(r"!\[COVER\]\((book_files/[^)]+)\)", text)
                self.assertIsNotNone(match)
                self.assertIn("cover.svg", (root / match[1]).read_text(encoding="utf-8"))
                self.assertEqual(len(list((root / "book_files").glob("*.svg"))), 3)

    def test_spine_supplemental_text_and_inert_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "book.epub"
            self._book(source)
            diagnostics = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(diagnostics):
                text = doc_to_md.convert_to_markdown(str(source), str(root / "book.md"))
            for marker in ("CHAPTERa", "CHAPTERb", "LINKEDNOTE", "INTERACTIVEHIDDEN", "INTERACTIVECSS"):
                self.assertIn(marker, text)
            for marker in ("INERTTEMPLATE", "INERTSCRIPT", "INERTSTYLE"):
                self.assertNotIn(marker, text)
            self.assertLess(text.index("CHAPTERb"), text.index("CHAPTERa"))
            self.assertLess(text.index("CHAPTERa"), text.index("LINKEDNOTE"))
            self.assertIn("outside the reading spine", diagnostics.getvalue())
            self.assertIn("non-rendered", diagnostics.getvalue())

    def test_navigation_document_is_not_appended_as_text(self) -> None:
        from ebooklib import epub

        book = epub.EpubBook()
        book.set_identifier("nav-test")
        book.set_title("Book")
        book.set_language("en")
        chapter = epub.EpubHtml(title="Chapter", file_name="c1.xhtml")
        chapter.content = "<h1>Chapter</h1><p>CHAPTERBODY</p>"
        book.add_item(chapter)
        book.toc = (chapter,)
        book.add_item(epub.EpubNcx())
        book.add_item(epub.EpubNav())
        book.spine = [chapter]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            epub.write_epub(root / "book.epub", book)
            diagnostics = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(diagnostics):
                text = doc_to_md.convert_to_markdown(str(root / "book.epub"), str(root / "book.md"))
        self.assertIn("CHAPTERBODY", text)
        self.assertNotIn("](c1.xhtml)", text)
        self.assertNotIn("outside the reading spine", diagnostics.getvalue())

    def test_same_basename_images_resolve_relative_to_each_chapter(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "book.epub"
            self._book(source)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                text = doc_to_md.convert_to_markdown(str(source), str(root / "book.md"))
            for chapter in ("a", "b"):
                match = re.search(rf"!\[IMAGE{chapter}\]\(([^)]+)\)", text)
                self.assertIsNotNone(match)
                self.assertIn(f"PIXELS{chapter}", (root / match[1]).read_text())
