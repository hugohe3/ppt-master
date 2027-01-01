#!/usr/bin/env python3
"""PPT Master - Source resource and link preservation regressions.

Usage:
    python3 -m unittest tests.test_source_resource_links

Examples:
    python3 -m unittest tests.test_source_resource_links.HtmlResourceTests

Dependencies:
    Document conversion dependencies and Pandoc for the CommonMark oracle.
"""

import base64
import codecs
import contextlib
import html
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

BACKEND = Path(__file__).resolve().parents[1] / "source_to_md"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import doc_to_md  # noqa: E402
from _image_validation import detect_image_format  # noqa: E402


def _convert(source: Path) -> tuple[str, Path]:
    output = source.parent / "result.md"
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        markdown = doc_to_md.convert_to_markdown(str(source), str(output))
    return markdown, output


def _commonmark(markdown: str) -> dict:
    result = subprocess.run(
        ["pandoc", "--from=commonmark", "--to=json"],
        input=markdown, encoding="utf-8", capture_output=True, check=True,
    )
    return json.loads(result.stdout)


def _nodes(value: object, kind: str) -> list[dict]:
    found = []
    if isinstance(value, dict):
        if value.get("t") == kind:
            found.append(value)
        for child in value.values():
            found.extend(_nodes(child, kind))
    elif isinstance(value, list):
        for child in value:
            found.extend(_nodes(child, kind))
    return found


def _targets(markdown: str, kind: str) -> list[str]:
    return [node["c"][-1][0] for node in _nodes(_commonmark(markdown), kind)]


def _svg(marker: str) -> bytes:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
        f'<text>{marker}</text></svg>'
    ).encode("utf-8")


def _epub(path: Path, chapters: dict[str, str], images: dict[str, bytes]) -> None:
    manifest = []
    spine = []
    for index, name in enumerate(chapters):
        manifest.append(
            f'<item id="c{index}" href="{name}" media-type="application/xhtml+xml"/>'
        )
        spine.append(f'<itemref idref="c{index}"/>')
    for index, name in enumerate(images):
        manifest.append(f'<item id="i{index}" href="{name}" media-type="image/svg+xml"/>')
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
            '<dc:identifier id="id">resource-links</dc:identifier><dc:title>Resources</dc:title>'
            '<dc:language>en</dc:language></metadata>'
            f'<manifest>{"".join(manifest)}</manifest><spine>{"".join(spine)}</spine></package>'
        ))
        for name, body in chapters.items():
            archive.writestr(name, (
                '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter</title></head>'
                f'<body>{body}</body></html>'
            ))
        for name, content in images.items():
            archive.writestr(name, content)


class SvgPayloadTests(unittest.TestCase):
    ENCODINGS = (
        (b"", "utf-8", "UTF-8"),
        (codecs.BOM_UTF8, "utf-8", "UTF-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le", "UTF-16"),
        (codecs.BOM_UTF16_BE, "utf-16-be", "UTF-16"),
        (codecs.BOM_UTF32_LE, "utf-32-le", "UTF-32"),
        (codecs.BOM_UTF32_BE, "utf-32-be", "UTF-32"),
    )

    def test_svg_root_is_matched_by_namespace_after_bom_decoding(self) -> None:
        for bom, codec, label in self.ENCODINGS:
            for text in (
                '<svg:svg xmlns:svg="http://www.w3.org/2000/svg"/>',
                f'<?xml version="1.0" encoding="{codec}"?><svg/>',
                f'<?xml version="1.0" encoding="{label}"?>'
                '<svg xmlns="http://www.w3.org/2000/svg"><text>收入</text></svg>',
                '<!-- legacy --><svg/>',
            ):
                with self.subTest(bom=bom, text=text):
                    result = detect_image_format(bom + text.encode(codec), "text/xml")
                    self.assertEqual(result, (".svg", "vector", None))

    def test_entities_and_non_images_are_rejected_in_every_encoding(self) -> None:
        for bom, codec, _ in self.ENCODINGS:
            for text in (
                '<!DOCTYPE svg [<!ENTITY x "boom">]><svg>&x;</svg>',
                '<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///missing">]><svg/>',
                '<!-- notice --><html><body><svg/></body></html>',
                '%PDF-1.7',
                '{"error":"<svg/>"}',
                '<svg:svg xmlns:svg="urn:unrelated"/>',
                '<svg:svg/>',
                '<?xml version="1.0" encoding="bogus-enc"?><svg/>',
                '<svg><text></svg>',
            ):
                with self.subTest(bom=bom, text=text):
                    ext, kind, error = detect_image_format(bom + text.encode(codec), "image/svg+xml")
                    self.assertIsNone(ext)
                    self.assertIsNone(kind)
                    self.assertTrue(error)

    def test_svg_declaration_must_agree_with_wide_bom(self) -> None:
        for bom, codec, _ in self.ENCODINGS:
            if codec == "utf-8":
                continue
            opposite = codec[:-2] + ("be" if codec.endswith("le") else "le")
            text = f'<?xml version="1.0" encoding="{opposite}"?><svg/>'
            with self.subTest(codec=codec):
                self.assertIsNone(detect_image_format(bom + text.encode(codec))[0])


class HtmlResourceTests(unittest.TestCase):
    def test_file_uri_path_is_decoded_once(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = root / "literal%20.svg"
            image.write_bytes(_svg("PERCENT"))
            source = root / "page.html"
            source.write_text(f'<img src="{image.as_uri()}?v=2#left" alt="asset"/>', encoding="utf-8")
            markdown, output = _convert(source)
            ref = urlsplit(_targets(markdown, "Image")[0])
            self.assertEqual((output.parent / unquote(ref.path)).read_bytes(), image.read_bytes())
            self.assertEqual((ref.query, ref.fragment), ("v=2", "left"))

    def test_local_image_uri_suffixes_preserve_bytes_and_suffix(self) -> None:
        for suffix in ("", "?v=2", "#left", "?v=2#left"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                payload = _svg("LOCAL")
                (root / "with space.svg").write_bytes(payload)
                source = root / "page.html"
                source.write_text(
                    f'<p><img src="with%20space.svg{suffix}" alt="asset"/></p>', encoding="utf-8",
                )
                markdown, output = _convert(source)
                targets = _targets(markdown, "Image")
                self.assertEqual(len(targets), 1)
                target = urlsplit(targets[0])
                self.assertEqual((output.parent / unquote(target.path)).read_bytes(), payload)
                self.assertEqual((target.query, target.fragment),
                                 (urlsplit("asset.svg" + suffix).query,
                                  urlsplit("asset.svg" + suffix).fragment))
                manifest = json.loads(
                    (output.parent / "result_files/image_manifest.json").read_text(encoding="utf-8")
                )
                self.assertEqual(len(manifest[0]["occurrences"]), 1)

    def test_first_base_href_resolves_directories_files_and_file_uris(self) -> None:
        cases = ("none", "current", "directory", "file", "first", "file_uri")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                assets = root / "assets"
                assets.mkdir()
                local = _svg("LOCAL")
                selected = _svg("SELECTED")
                (root / "pic.svg").write_bytes(local)
                (assets / "pic.svg").write_bytes(selected)
                bases = {
                    "none": "",
                    "current": '<base href="./"/>',
                    "directory": '<base href="assets/"/>',
                    "file": '<base href="assets/another.html"/>',
                    "first": '<base target="_blank"/><base href="assets/"/><base href="./"/>',
                    "file_uri": f'<base href="{assets.as_uri()}/"/>',
                }
                source = root / "page.html"
                source.write_text(
                    f'<html><head>{bases[case]}</head><body><img src="pic.svg" alt="asset"/>'
                    '</body></html>', encoding="utf-8",
                )
                markdown, output = _convert(source)
                targets = _targets(markdown, "Image")
                self.assertEqual(len(targets), 1)
                copied = output.parent / unquote(urlsplit(targets[0]).path)
                self.assertEqual(copied.read_bytes(), local if case in {"none", "current"} else selected)

    def test_data_uri_supports_multiline_base64_params_case_and_webp_ext(self) -> None:
        svg_payload = _svg("MULTILINE-PAYLOAD-" + ("A" * 120))
        b64 = base64.b64encode(svg_payload).decode("ascii")
        wrapped_b64 = "\n".join(b64[i:i + 40] for i in range(0, len(b64), 40))
        webp_payload = b"RIFF\x14\x00\x00\x00WEBPVP8 \x08\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
        webp_b64 = base64.b64encode(webp_payload).decode("ascii")

        cases = (
            ("multiline_svg", f"data:image/svg+xml;base64,{wrapped_b64}", svg_payload, ".svg"),
            ("charset_param", f"data:image/svg+xml;charset=utf-8;base64,{b64}", svg_payload, ".svg"),
            ("spaced_base64", f"data:image/svg+xml; base64,{b64}", svg_payload, ".svg"),
            ("uppercase_scheme", f"DATA:IMAGE/SVG+XML;BASE64,{b64}", svg_payload, ".svg"),
            (
                "combined_percent_and_unpadded",
                f"DATA:IMAGE/SVG+XML;charset=utf-8; base64,{wrapped_b64.rstrip('=').replace(chr(10), '%0A')}",
                svg_payload,
                ".svg",
            ),
            ("webp_magic_ext", f"data:image/webp;base64,{webp_b64}", webp_payload, ".webp"),
        )
        for name, uri, expected_bytes, expected_ext in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / "page.html"
                source.write_text(f'<p><img src="{uri}" alt="{name}"/></p>', encoding="utf-8")
                markdown, output = _convert(source)
                expected_ref = f"result_files/image_001{expected_ext}"
                self.assertIn(f"![{name}]({expected_ref})", markdown)
                extracted = output.parent / expected_ref
                self.assertTrue(extracted.is_file(), f"missing {expected_ref}")
                self.assertEqual(extracted.read_bytes(), expected_bytes)
                manifest = json.loads(
                    (output.parent / "result_files/image_manifest.json").read_text(encoding="utf-8")
                )
                self.assertEqual(manifest[0]["filename"], f"image_001{expected_ext}")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "page.html"
            source.write_text(f'<p><img src="data:image/webp;base64,{webp_b64}" alt="webp"/></p>', encoding="utf-8")
            with patch.object(doc_to_md.mimetypes, "guess_extension", return_value=None):
                markdown, output = _convert(source)
            self.assertIn("![webp](result_files/image_001.webp)", markdown)
            self.assertEqual((output.parent / "result_files/image_001.webp").read_bytes(), webp_payload)

    def test_data_uri_fragments_and_param_queries_stay_clean(self) -> None:
        svg_payload = _svg("FRAG-AND-PARAM")
        b64 = base64.b64encode(svg_payload).decode("ascii")
        unpadded_b64 = b64.rstrip("=")
        cases = (
            ("svg_fragment", f"data:image/svg+xml;base64,{unpadded_b64}#left", "result_files/image_001.svg#left"),
            ("param_question_mark", f"DATA:IMAGE/SVG+XML;name=a?b=1;BASE64,{b64}", "result_files/image_001.svg"),
            (
                "param_question_and_fragment",
                f"DATA:IMAGE/SVG+XML;name=a?b=1;BASE64,{b64}#view1",
                "result_files/image_001.svg#view1",
            ),
        )
        for name, uri, expected_ref in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / "page.html"
                source.write_text(f'<p><img src="{uri}" alt="{name}"/></p>', encoding="utf-8")
                markdown, output = _convert(source)
                self.assertIn(f"![{name}]({expected_ref})", markdown)
                extracted = output.parent / "result_files/image_001.svg"
                self.assertEqual(extracted.read_bytes(), svg_payload)

    def test_data_uri_rejects_non_images_invalid_xml_encoding_and_redos_inputs(self) -> None:
        html_b64 = base64.b64encode(b"<html><body>not an image</body></html>").decode("ascii")
        entity_svg_b64 = base64.b64encode(
            b'<!DOCTYPE svg [<!ENTITY x "boom">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>'
        ).decode("ascii")
        bad_enc_xml_b64 = base64.b64encode(
            b'<?xml version="1.0" encoding="bogus-enc"?><svg xmlns="http://www.w3.org/2000/svg"/>'
        ).decode("ascii")
        bad_uris = (
            ("redos_semicolons", "data:image/png" + "; " * 64 + ";notbase64"),
            ("text_html_mime", f"data:text/html;base64,{html_b64}"),
            ("spoofed_png_html", f"data:image/png;base64,{html_b64}"),
            ("xxe_entity_svg", f"data:image/svg+xml;base64,{entity_svg_b64}"),
            ("unknown_xml_encoding", f"data:application/x-unknown;base64,{bad_enc_xml_b64}"),
            ("corrupt_mid_padding", "data:image/svg+xml;base64,PHN2=Zz4="),
        )
        for name, uri in bad_uris:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / "page.html"
                source.write_text(f'<p>Body text</p><p><img src="{uri}" alt="{name}"/></p>', encoding="utf-8")
                stderr = io.StringIO()
                output = root / "result.md"
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                    markdown = doc_to_md.convert_to_markdown(str(source), str(output))
                self.assertIn("Body text", markdown)
                self.assertFalse((root / "result_files").exists())
                if name != "redos_semicolons":
                    self.assertIn("[WARN] Skipping HTML data URI image #1:", stderr.getvalue())

        svg_b64 = base64.b64encode(_svg("TOO-BIG")).decode("ascii")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "page.html"
            source.write_text(f'<p>Keep text</p><img src="data:image/svg+xml;base64,{svg_b64}" alt="big"/>', encoding="utf-8")
            stderr = io.StringIO()
            output = root / "result.md"
            with patch.object(doc_to_md, "MAX_IMAGE_BYTES", 16), \
                 contextlib.redirect_stdout(io.StringIO()), \
                 contextlib.redirect_stderr(stderr):
                markdown = doc_to_md.convert_to_markdown(str(source), str(output))
            self.assertIn("Keep text", markdown)
            self.assertFalse((root / "result_files").exists())
            self.assertIn("exceeds 16 byte limit", stderr.getvalue())


class EpubResourceTests(unittest.TestCase):
    def test_chapter_relative_images_keep_uri_suffixes_and_identity(self) -> None:
        for suffix in ("", "?v=2", "#left", "?v=2#left"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / "book.epub"
                images = {f"{name}/pic space.svg": _svg(name) for name in ("a", "b")}
                chapters = {
                    f"{name}/text/ch.xhtml":
                    f'<p>{name}</p><img src="../pic%20space.svg{suffix}" alt="{name}"/>'
                    for name in ("a", "b")
                }
                _epub(source, chapters, images)
                markdown, output = _convert(source)
                targets = _targets(markdown, "Image")
                self.assertEqual(len(targets), 2)
                for name, ref in zip(("a", "b"), targets):
                    target = urlsplit(ref)
                    self.assertEqual((output.parent / unquote(target.path)).read_bytes(), _svg(name))
                    expected = urlsplit("asset.svg" + suffix)
                    self.assertEqual((target.query, target.fragment), (expected.query, expected.fragment))


class NotebookResourceTests(unittest.TestCase):
    def _notebook(self, root: Path, text: str, attachments: dict) -> tuple[str, str]:
        import nbformat

        source = root / "my book.ipynb"
        cell = nbformat.v4.new_markdown_cell(text, attachments=attachments)
        notebook = nbformat.v4.new_notebook(cells=[cell])
        nbformat.validate(notebook)
        source.write_text(json.dumps(notebook), encoding="utf-8")
        warnings = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(warnings):
            markdown = doc_to_md.convert_to_markdown(str(source))
        return markdown, warnings.getvalue()

    def test_only_markdown_targets_rewrite_unpadded_attachment(self) -> None:
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", (2, 2), "red").save(buffer, "PNG")
        png = buffer.getvalue()
        encoded = base64.b64encode(png).decode("ascii").rstrip("=")
        self.assertNotEqual(len(encoded) % 4, 0)
        attachments = {"e f.png": {
            "image/png": " \n" + encoded[:20] + "\t" + encoded[20:],
            "image/svg+xml": base64.b64encode(_svg("UNUSED")).decode("ascii"),
        }}
        literal = (
            "attachment:e f.png and attachment:e%20f.png\n\n"
            "`attachment:e f.png` and ``![literal](attachment:e%20f.png)``\n\n"
            "```md\n![sample](attachment:e%20f.png)\n```\n\n"
            "~~~\n[sample](<attachment:e f.png>)\n~~~"
        )
        text = (
            '![figure](attachment:e%20f.png "attachment:e f.png")\n\n'
            '[save](<attachment:e f.png>)\n\n'
            '[again][ref]\n\n[ref]: attachment:e%20f.png#left\n\n' + literal
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            markdown, _ = self._notebook(root, text, attachments)
            target = "my%20book_files/attachment_001.png"
            self.assertEqual(_targets(markdown, "Image"), [target])
            self.assertEqual(_targets(markdown, "Link"), [target, target + "#left"])
            self.assertIn(literal, markdown)
            self.assertIn('"attachment:e f.png"', markdown)
            saved = root / unquote(target)
            self.assertEqual(saved.read_bytes(), png)
            self.assertEqual(list(saved.parent.glob("attachment_*")), [saved])

    def test_invalid_representations_warn_and_only_first_valid_image_is_saved(self) -> None:
        svg = _svg("FALLBACK1")
        encoded = base64.b64encode(svg).decode("ascii")
        self.assertTrue(encoded.endswith("=="))
        attachments = {
            "bad": {"image/png": "!!!!", "image/svg+xml": encoded[:-1]},
            "blank": {"image/png": " \t\n"},
            "wrong": {"image/png": encoded},
            "other": {"image/png": base64.b64encode(b"not an image").decode("ascii")},
        }
        text = "\n\n".join(f"![{name}](attachment:{name})" for name in attachments)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            markdown, warnings = self._notebook(root, text, attachments)
            target = "my%20book_files/attachment_001.svg"
            self.assertEqual(_targets(markdown, "Image"), [
                target, "attachment:blank", "attachment:wrong", "attachment:other",
            ])
            saved = root / unquote(target)
            self.assertEqual(saved.read_bytes(), svg)
            self.assertEqual(list(saved.parent.glob("attachment_*")), [saved])
            for reason in ("invalid base64", "empty base64", "does not match", "non-image"):
                self.assertIn(reason, warnings)

    def test_attachment_limit_before_and_after_padding(self) -> None:
        # The shorter payload fits the encoded length limit but exceeds it once decoded.
        for data in (b"<svg/>", _svg("TOO LARGE")):
            with self.subTest(data=data), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                attachments = {"big": {"image/svg+xml": base64.b64encode(data).decode("ascii")}}
                with patch.object(doc_to_md, "MAX_IMAGE_BYTES", 5):
                    markdown, warnings = self._notebook(root, "![big](attachment:big)", attachments)
                self.assertIn("attachment:big", markdown)
                self.assertIn("exceeds 5 byte limit", warnings)
                self.assertFalse(list((root / "my book_files").glob("attachment_*")))

    def test_attachment_prefixes_are_independent_in_both_orders(self) -> None:
        for names in (("a.png", "a.png@2x"), ("a.png@2x", "a.png"), ("a.png", "b.png")):
            with self.subTest(names=names), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / "book.ipynb"
                payloads = [_svg(name) for name in names]
                notebook = {
                    "nbformat": 4, "nbformat_minor": 5, "metadata": {},
                    "cells": [{
                        "cell_type": "markdown", "id": "attachments", "metadata": {},
                        "source": "\n\n".join(f"![{name}](attachment:{name})" for name in names),
                        "attachments": {
                            name: {"image/svg+xml": base64.b64encode(payload).decode("ascii")}
                            for name, payload in zip(names, payloads)
                        },
                    }],
                }
                source.write_text(json.dumps(notebook), encoding="utf-8")
                markdown, output = _convert(source)
                refs = _targets(markdown, "Image")
                self.assertEqual(len(refs), 2)
                self.assertEqual(len(set(refs)), 2)
                self.assertEqual(
                    [(output.parent / unquote(urlsplit(ref).path)).read_bytes() for ref in refs], payloads,
                )


class MarkdownLinkTests(unittest.TestCase):
    TARGETS = (
        "https://example.invalid/report)2026.pdf",
        "https://example.invalid/report(2026.pdf",
        "https://example.invalid/report(2026).pdf",
        "https://example.invalid/report%292026.pdf",
        "https://example.invalid/report?q=cost)&n=2",
        "https://example.invalid/report?q=(cost&n=2",
        "https://example.invalid/plain.pdf",
    )

    def _body(self) -> str:
        return "".join(
            f'<p><a href="{html.escape(target, quote=True)}">link {index}</a></p>'
            for index, target in enumerate(self.TARGETS)
        )

    def _assert_targets(self, markdown: str) -> None:
        self.assertEqual(
            [unquote(target) for target in _targets(markdown, "Link")],
            [unquote(target) for target in self.TARGETS],
        )

    def test_html_links_round_trip_through_commonmark(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "links.html"
            source.write_text(self._body(), encoding="utf-8")
            markdown, _ = _convert(source)
            self._assert_targets(markdown)

    def test_epub_links_round_trip_through_commonmark(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "links.epub"
            _epub(source, {"chapter.xhtml": self._body()}, {})
            markdown, _ = _convert(source)
            self._assert_targets(markdown)

    def test_docx_image_target_with_spaces_resolves_to_manifest_file(self) -> None:
        from docx import Document
        from PIL import Image

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            picture = root / "chart.png"
            Image.new("RGB", (3, 2), "green").save(picture)
            document = Document()
            document.add_picture(str(picture))
            source = root / "body.docx"
            document.save(source)
            output = root / "my report.md"
            with contextlib.redirect_stdout(io.StringIO()):
                markdown = doc_to_md.convert_to_markdown(str(source), str(output))
            targets = _targets(markdown, "Image")
            self.assertEqual(targets, ["my%20report_files/image_001.png"])
            saved = root / unquote(targets[0])
            self.assertEqual(saved.read_bytes(), picture.read_bytes())
            manifest = json.loads((saved.parent / "image_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual([row["filename"] for row in manifest], [saved.name])

    def test_docx_body_and_table_links_round_trip_through_commonmark(self) -> None:
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.opc.constants import RELATIONSHIP_TYPE

        for location in ("body", "table"):
            with self.subTest(location=location), tempfile.TemporaryDirectory() as temporary:
                doc = Document()
                for target in self.TARGETS:
                    paragraph = (doc.add_paragraph() if location == "body"
                                 else doc.add_table(rows=1, cols=1).cell(0, 0).paragraphs[0])
                    relationship = paragraph.part.relate_to(
                        target, RELATIONSHIP_TYPE.HYPERLINK, is_external=True,
                    )
                    hyperlink = OxmlElement("w:hyperlink")
                    hyperlink.set(qn("r:id"), relationship)
                    run = OxmlElement("w:r")
                    text = OxmlElement("w:t")
                    text.text = "Evidence"
                    run.append(text)
                    hyperlink.append(run)
                    paragraph._p.append(hyperlink)
                source = Path(temporary) / "links.docx"
                doc.save(source)
                markdown, _ = _convert(source)
                self._assert_targets(markdown)

    def test_docx_literal_numbered_paragraphs_remain_paragraphs(self) -> None:
        from docx import Document

        for marker in (")", "."):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as temporary:
                doc = Document()
                doc.add_paragraph(f"5{marker} Fifth independent paragraph")
                doc.add_paragraph(f"9{marker} Ninth independent paragraph")
                source = Path(temporary) / "numbers.docx"
                doc.save(source)
                markdown, _ = _convert(source)
                parsed = _commonmark(markdown)
                self.assertFalse(_nodes(parsed, "OrderedList"), markdown)
                words = [node["c"] for node in _nodes(parsed, "Str")]
                self.assertIn(f"5{marker}", words)
                self.assertIn(f"9{marker}", words)

    def test_docx_prose_parentheses_have_no_backslashes(self) -> None:
        from docx import Document

        with tempfile.TemporaryDirectory() as temporary:
            doc = Document()
            text = "收入增长 (见附注 3) 与成本 (2024)."
            doc.add_paragraph(text)
            source = Path(temporary) / "prose.docx"
            doc.save(source)
            markdown, _ = _convert(source)
            self.assertEqual(markdown.strip(), text)

    def test_cleanup_preserves_only_target_and_number_marker_parentheses(self) -> None:
        source = (
            r"Body \(note\), inline 3\) remains prose." "\n\n"
            r'[Label \(note\)](https://example.invalid/a\)b "Title \(note\)")' "\n\n"
            r"![Alt \(note\)](assets/a\(b.png)" "\n\n"
            r"![Angle](<assets/a\)b.svg>)" "\n\n"
            "[reference][report]\n\n"
            r"[report]: https://example.invalid/a\(b" "\n\n"
            r"  5\) Fifth \(note\)" "\n\n"
            r"  9\) Ninth \(note\)" "\n\n"
            "\t" r"7\) Tabbed \(note\)" "\n\n"
            r"  5\. Dotted \(note\)" "\n"
        )
        expected = (
            "Body (note), inline 3) remains prose.\n\n"
            r'[Label (note)](https://example.invalid/a\)b "Title (note)")' "\n\n"
            r"![Alt (note)](assets/a\(b.png)" "\n\n"
            r"![Angle](<assets/a\)b.svg>)" "\n\n"
            "[reference][report]\n\n"
            r"[report]: https://example.invalid/a\(b" "\n\n"
            r"  5\) Fifth (note)" "\n\n"
            r"  9\) Ninth (note)" "\n\n"
            "\t" r"7\) Tabbed (note)" "\n\n"
            r"  5\. Dotted (note)" "\n"
        )
        cleaned = doc_to_md._clean_mammoth_markdown(source)
        self.assertEqual(cleaned, expected)
        self.assertEqual(_targets(cleaned, "Link"), [
            "https://example.invalid/a)b", "https://example.invalid/a(b",
        ])
        self.assertEqual(_targets(cleaned, "Image"), ["assets/a(b.png", "assets/a)b.svg"])
        self.assertFalse(_nodes(_commonmark(cleaned), "OrderedList"))

    def test_mammoth_cleanup_removes_html_punctuation_escapes(self) -> None:
        for source, expected in (
            (r"R\&D, a \< b, x \> y", "R&D, a < b, x > y"),
            (r"literal \\\& stays", r"literal \\& stays"),
            (r"\<b\>bold\</b\> \&copy; \&#60;", r"\<b>bold\</b> \&copy; \&#60;"),
            (r"\> not a quote", r"\> not a quote"),
            ("- item\n\t1. " r"\> not a quote", "- item\n\t1. " r"\> not a quote"),
            (r"\<123@example\.org\> and a \< 10", r"\<123@example.org> and a < 10"),
            (r"[doc](\<1\>/test) and [only](\<1\>)", r"[doc](\<1\>/test) and [only](\<1\>)"),
            (r"> \> not nested quote", r"> \> not nested quote"),
            (r"1) \> not quote in ordered item", r"1) \> not quote in ordered item"),
            (r"- 1\) \> literal bullet item", r"- 1\) > literal bullet item"),
            ("    " r"\> code", "    > code"),
            ("\t" r"\> tabbed code", "\t> tabbed code"),
        ):
            with self.subTest(source=source):
                self.assertEqual(doc_to_md._clean_mammoth_markdown(source), expected)

        email_doc = doc_to_md._clean_mammoth_markdown(r"\<123@example\.org\>")
        self.assertFalse(_nodes(_commonmark(email_doc), "Link"))

        links_doc = doc_to_md._clean_mammoth_markdown(r"[doc](\<1\>/test) [only](\<1\>)")
        self.assertEqual(_targets(links_doc, "Link"), ["<1>/test", "<1>"])
        self.assertEqual(doc_to_md._docx_link_target("<1>/test"), "%3C1%3E/test")

        bullet_doc = doc_to_md._clean_mammoth_markdown(r"- 1\) \> x")
        ast = _commonmark(bullet_doc)
        self.assertFalse(_nodes(ast, "OrderedList"))
        self.assertFalse(_nodes(ast, "BlockQuote"))

        nested_quote = doc_to_md._clean_mammoth_markdown(r"> \> x")
        self.assertEqual(len(_nodes(_commonmark(nested_quote), "BlockQuote")), 1)

        code_doc = doc_to_md._clean_mammoth_markdown("    " r"\> code")
        code_blocks = _nodes(_commonmark(code_doc), "CodeBlock")
        self.assertEqual([node["c"][1] for node in code_blocks], ["> code"])
