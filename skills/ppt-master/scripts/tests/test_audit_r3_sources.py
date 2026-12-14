#!/usr/bin/env python3
"""PPT Master - Third-Round Source Regression Tests

Exercise HTTP boundaries, archived source imports, and DOCX conversion offline.

Usage:
    python3 -m unittest discover -s skills/ppt-master/scripts/tests -p test_audit_r3_sources.py

Dependencies:
    requests, beautifulsoup4, mammoth, PyMuPDF
"""

from __future__ import annotations

import contextlib
import base64
import io
import json
import socket
import sys
import tempfile
import unittest
import zipfile
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
BACKEND_DIR = SCRIPTS_DIR / "source_to_md"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import doc_to_md  # noqa: E402
import web_to_md  # noqa: E402
from _conversion_profile import profile_path_for  # noqa: E402
from project_management import cli as project_cli  # noqa: E402


@contextlib.contextmanager
def _memory_transport(routes):
    """Keep requests' redirect engine and replace only adapter transmission."""
    visited = []
    responses = []

    def send(adapter, request, **kwargs):
        visited.append(request)
        status, headers, content = routes[request.url]
        response = requests.Response()
        response.request = request
        response.url = request.url
        response.status_code = status
        response.headers.update(headers)
        response.raw = io.BytesIO(content)
        response._content = content
        responses.append(response)
        return response

    with patch.object(requests.adapters.HTTPAdapter, "send", send):
        yield visited, responses


class SourceHttpSecurityTests(unittest.TestCase):
    START = "http://8.8.8.8/start"
    PRIVATE = "http://127.0.0.1/side-effect"
    FINAL = "http://8.8.8.8/finished"
    NON_PUBLIC = (
        "127.0.0.1", "10.0.0.1", "100.64.0.0", "100.64.0.1",
        "100.127.255.254", "100.127.255.255", "224.0.0.0", "239.255.255.255",
        "0.0.0.1", "0.255.255.255", "240.0.0.0", "255.255.255.255",
        "[ff00::]", "[ff02::1]", "[ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff]",
        "[fc00::1]", "[fdff:ffff::1]", "[fe80::1]", "[::]", "[::1]",
        "[::ffff:100.64.0.1]", "[::ffff:224.0.0.1]", "[::ffff:240.0.0.1]",
    )

    def setUp(self) -> None:
        for guard in (
            patch.dict(web_to_md.CONFIG, allow_private_hosts=False),
            patch.object(web_to_md, "curl_requests", None),
            patch.object(socket, "getaddrinfo", side_effect=AssertionError("Unexpected DNS")),
            patch.object(socket.socket, "connect", side_effect=AssertionError("Unexpected network")),
        ):
            guard.start()
            self.addCleanup(guard.stop)

    def test_a01_private_redirect_never_enters_requests_transport(self) -> None:
        for return_public in (False, True):
            routes = {
                self.START: (302, {"Location": self.PRIVATE}, b""),
                self.PRIVATE: (302, {"Location": self.FINAL}, b"") if return_public else (200, {}, b""),
                self.FINAL: (200, {}, b"ok"),
            }
            with self.subTest(return_public=return_public), _memory_transport(routes) as (visited, responses):
                with self.assertRaisesRegex(ValueError, "Refusing non-public URL target"):
                    web_to_md._http_get(self.START)
                self.assertEqual([request.url for request in visited], [self.START])
                self.assertTrue(responses[0].raw.closed)

    def test_a01_public_redirects_keep_relative_targets_and_response_history(self) -> None:
        for status in (301, 302, 303, 307, 308):
            routes = {
                self.START: (status, {"Location": "/finished"}, b""),
                self.FINAL: (200, {}, b"ok"),
            }
            with self.subTest(status=status), _memory_transport(routes) as (visited, _):
                response = web_to_md._http_get(self.START)
                self.assertEqual(response.url, self.FINAL)
                self.assertEqual(response.content, b"ok")
                self.assertEqual([entry.url for entry in response.history], [self.START])
                self.assertEqual(len(visited), 2)

    def test_a01_private_opt_in_preserves_redirect_chain(self) -> None:
        routes = {
            self.START: (302, {"Location": self.PRIVATE}, b""),
            self.PRIVATE: (302, {"Location": self.FINAL}, b""),
            self.FINAL: (200, {}, b"ok"),
        }
        with patch.dict(web_to_md.CONFIG, allow_private_hosts=True), _memory_transport(routes) as (visited, _):
            response = web_to_md._http_get(self.START)
        self.assertEqual([request.url for request in visited], [self.START, self.PRIVATE, self.FINAL])
        self.assertEqual(response.url, self.FINAL)

    def test_a01_requests_redirect_limit_remains_enforced(self) -> None:
        routes = {self.START: (302, {"Location": self.START}, b"")}
        with _memory_transport(routes) as (visited, _):
            with self.assertRaises(requests.exceptions.TooManyRedirects):
                web_to_md._http_get(self.START)
        self.assertEqual(len(visited), 31)

    def test_a01_refused_page_redirect_returns_nonzero_without_output(self) -> None:
        routes = {self.START: (302, {"Location": self.PRIVATE}, b"")}
        with tempfile.TemporaryDirectory() as tmp, _memory_transport(routes), \
                contextlib.redirect_stdout(io.StringIO()) as log, contextlib.redirect_stderr(io.StringIO()):
            output = Path(tmp) / "page.md"
            rc = web_to_md.main([self.START, "-o", str(output)])
            self.assertEqual(rc, 1)
            self.assertIn("non-public", log.getvalue())
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_a17_non_public_literals_are_rejected_before_transport(self) -> None:
        for use_curl in (False, True):
            for host in self.NON_PUBLIC:
                backend = Mock()
                with self.subTest(host=host, curl=use_curl), \
                        patch.object(web_to_md, "curl_requests", backend if use_curl else None), \
                        patch.object(requests.Session, "get", backend.get):
                    with self.assertRaisesRegex(ValueError, "non-public"):
                        web_to_md._http_get(f"http://{host}/")
                    backend.get.assert_not_called()

    def test_a17_every_dns_answer_must_be_public_before_transport(self) -> None:
        public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 0))
        for host in self.NON_PUBLIC:
            address = host.strip("[]")
            family = socket.AF_INET6 if ":" in address else socket.AF_INET
            non_public = (family, socket.SOCK_STREAM, 6, "", (address, 0))
            with self.subTest(host=host), \
                    patch.object(socket, "getaddrinfo", return_value=[public, non_public]), \
                    patch.object(requests.Session, "get") as transport:
                with self.assertRaisesRegex(ValueError, "non-public"):
                    web_to_md._http_get("https://source.example/")
                transport.assert_not_called()

    def test_a17_public_addresses_and_cgnat_neighbors_still_reach_transport(self) -> None:
        for host in ("8.8.8.8", "100.63.255.255", "100.128.0.0", "[2001:4860:4860::8888]"):
            url = f"http://{host}/"
            with self.subTest(host=host), _memory_transport({url: (200, {}, b"ok")}) as (visited, _):
                self.assertEqual(web_to_md._http_get(url).content, b"ok")
                self.assertEqual(len(visited), 1)

    def test_a17_private_opt_in_keeps_literal_targets_available(self) -> None:
        with patch.dict(web_to_md.CONFIG, allow_private_hosts=True):
            for host in self.NON_PUBLIC:
                with self.subTest(host=host):
                    url = f"http://{host}/"
                    response = Mock(url=url)
                    with patch.object(requests.Session, "get", return_value=response) as transport:
                        self.assertIs(web_to_md._http_get(url), response)
                        transport.assert_called_once()


class RemoteDocumentRedirectTests(unittest.TestCase):
    def _convert(self, root: Path, body: bytes, suffix: str, content_type: str):
        start = "http://8.8.8.8/download?id=123"
        final = f"http://8.8.8.8/report{suffix}"
        routes = {
            start: (302, {"Location": final}, b""),
            final: (200, {"Content-Type": content_type}, body),
        }
        output = root / "converted.md"
        with patch.object(web_to_md, "curl_requests", None), \
                patch.dict(web_to_md.CONFIG, allow_private_hosts=False), \
                patch.object(socket, "getaddrinfo", side_effect=AssertionError("Unexpected DNS")), \
                patch.object(socket.socket, "connect", side_effect=AssertionError("Unexpected network")), \
                _memory_transport(routes) as (visited, _), contextlib.redirect_stdout(io.StringIO()):
            result = web_to_md.process_url(start, str(output), download_images=False)
        self.assertTrue(result[0], result)
        self.assertEqual([request.url for request in visited], [start, final])
        profile = json.loads(profile_path_for(output).read_text(encoding="utf-8"))
        self.assertEqual(profile["source"]["url"], start)
        return output, profile

    def test_a05_redirected_octet_stream_docx_uses_document_backend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = DocxSourceRegressionTests()._docx(root)
            body = source.read_bytes()
            output, profile = self._convert(root, body, ".docx", "application/octet-stream")
            self.assertIn("Source data", output.read_text(encoding="utf-8"))
            self.assertIn("| 2026 | 54321 |", output.read_text(encoding="utf-8"))
            self.assertEqual(output.with_suffix(".docx").read_bytes(), body)
            self.assertEqual(profile["converter"], "doc_to_md.py")

    def test_a05_redirected_pdf_magic_still_uses_pdf_backend(self) -> None:
        import fitz

        with tempfile.TemporaryDirectory() as tmp, fitz.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), "Expected revenue 54321")
            body = document.tobytes()
            output, profile = self._convert(Path(tmp), body, "", "application/octet-stream")
            self.assertIn("Expected revenue 54321", output.read_text(encoding="utf-8"))
            self.assertEqual(output.with_suffix(".pdf").read_bytes(), body)
            self.assertEqual(profile["converter"], "pdf_to_md.py")


class DocxSourceRegressionTests(unittest.TestCase):
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
    PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
    CHART = (
        f'<c:chartSpace xmlns:c="{C}"><c:chart><c:plotArea><c:barChart>'
        '<c:barDir val="col"/><c:grouping val="clustered"/>'
        '<c:ser><c:idx val="0"/><c:order val="0"/>'
        '<c:tx><c:v>Revenue</c:v></c:tx>'
        '<c:cat><c:strRef><c:f>Sheet1!$A$2</c:f><c:strCache><c:ptCount val="1"/>'
        '<c:pt idx="0"><c:v>2026</c:v></c:pt></c:strCache></c:strRef></c:cat>'
        '<c:val><c:numRef><c:f>Sheet1!$B$2</c:f><c:numCache><c:ptCount val="1"/>'
        '<c:pt idx="0"><c:v>54321</c:v></c:pt></c:numCache></c:numRef></c:val>'
        '</c:ser></c:barChart></c:plotArea></c:chart></c:chartSpace>'
    )

    def _docx(
        self, root: Path, *, note_type: str | None = None,
        chart_target: str = "charts/chart1.xml", include_chart: bool = True,
    ) -> Path:
        note_attr = f' w:type="{note_type}"' if note_type is not None else ""
        parts = {
            "[Content_Types].xml": (
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" '
                'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                'officedocument.wordprocessingml.document.main+xml"/>'
                '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-'
                'officedocument.wordprocessingml.footnotes+xml"/>'
                '<Override PartName="/word/charts/chart1.xml" ContentType="application/vnd.openxmlformats-'
                'officedocument.drawingml.chart+xml"/></Types>'
            ),
            "_rels/.rels": (
                f'<Relationships xmlns="{self.PKG}"><Relationship Id="document" '
                f'Type="{self.R}/officeDocument" Target="word/document.xml"/></Relationships>'
            ),
            "word/document.xml": (
                f'<w:document xmlns:w="{self.W}" xmlns:r="{self.R}" xmlns:c="{self.C}" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
                '<w:body><w:p><w:r><w:t>Source data</w:t></w:r></w:p>'
                '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Measure</w:t></w:r></w:p></w:tc></w:tr>'
                '<w:tr><w:tc><w:p><w:r><w:t>Amount</w:t></w:r>'
                '<w:r><w:footnoteReference w:id="2"/></w:r></w:p></w:tc></w:tr></w:tbl>'
                '<w:p><w:r><w:t>Chart follows</w:t></w:r>'
                '<w:r><w:drawing><wp:inline><wp:extent cx="4000000" cy="2500000"/>'
                '<wp:docPr id="1" name="Revenue"/><a:graphic>'
                f'<a:graphicData uri="{self.C}"><c:chart r:id="chart"/></a:graphicData>'
                '</a:graphic></wp:inline></w:drawing></w:r></w:p>'
                '</w:body></w:document>'
            ),
            "word/_rels/document.xml.rels": (
                f'<Relationships xmlns="{self.PKG}"><Relationship Id="notes" '
                f'Type="{self.R}/footnotes" Target="footnotes.xml"/>'
                f'<Relationship Id="chart" Type="{self.R}/chart" Target="{chart_target}"/>'
                '</Relationships>'
            ),
            "word/footnotes.xml": (
                f'<w:footnotes xmlns:w="{self.W}"><w:footnote w:id="2"{note_attr}>'
                '<w:p><w:r><w:t>Amount excludes tax.</w:t></w:r></w:p></w:footnote></w:footnotes>'
            ),
        }
        if include_chart:
            parts["word/charts/chart1.xml"] = self.CHART
        source = root / "report.docx"
        with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as package:
            for name, contents in parts.items():
                package.writestr(name, contents)
        return source

    def _convert(self, source: Path) -> tuple[str, list[str]]:
        output = source.with_suffix(".md")
        with contextlib.redirect_stdout(io.StringIO()):
            markdown = doc_to_md.convert_to_markdown(str(source), str(output))
        self.assertEqual(output.read_text(encoding="utf-8"), markdown)
        profile = json.loads(profile_path_for(output).read_text(encoding="utf-8"))
        return markdown, profile["warnings"]

    def test_a03_normal_and_omitted_footnote_types_preserve_body(self) -> None:
        outputs = []
        for note_type in (None, "normal"):
            with self.subTest(note_type=note_type), tempfile.TemporaryDirectory() as tmp:
                markdown, warnings = self._convert(self._docx(Path(tmp), note_type=note_type))
                self.assertIn("Amount[^2]", markdown)
                self.assertIn("[^2]: Amount excludes tax.", markdown)
                self.assertEqual(warnings, [])
                outputs.append(markdown)
        self.assertEqual(outputs[0], outputs[1])

    def test_a03_separator_footnote_types_are_not_body(self) -> None:
        for note_type in ("separator", "continuationSeparator", "continuationNotice"):
            with self.subTest(note_type=note_type), tempfile.TemporaryDirectory() as tmp:
                markdown, warnings = self._convert(self._docx(Path(tmp), note_type=note_type))
                self.assertNotIn("Amount excludes tax.", markdown)
                self.assertEqual(warnings, [])

    def test_a04_absolute_and_relative_chart_targets_preserve_data(self) -> None:
        outputs = []
        for target in ("charts/chart1.xml", "/word/charts/chart1.xml"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as tmp:
                markdown, warnings = self._convert(self._docx(Path(tmp), chart_target=target))
                self.assertIn("| 2026 | 54321 |", markdown)
                self.assertEqual(warnings, [])
                outputs.append(markdown)
        self.assertEqual(outputs[0], outputs[1])

    def test_a04_missing_chart_part_keeps_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            markdown, warnings = self._convert(self._docx(Path(tmp), include_chart=False))
        self.assertIn("Chart 1 — data unavailable (KeyError)", markdown)
        self.assertEqual(warnings, ["Chart 1 (word/charts/chart1.xml): chart data unavailable"])


class ArchivedProjectImportTests(unittest.TestCase):
    def _assert_import_behavior(
        self,
        relative: str,
        *,
        initialized: bool,
        preserved: bool,
        quick_generate: bool = False,
        move: bool = False,
        copy: bool = False,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            projects = Path(tmp) / "projects"
            projects.mkdir()
            # The shared projects README must not turn scratch into a project.
            (projects / "README.md").write_text("# Projects\n", encoding="utf-8")
            manager = project_cli.ProjectManager(base_dir=projects)
            with contextlib.redirect_stdout(io.StringIO()):
                target = Path(manager.init_project("new_project", quick_generate=True))
                if initialized:
                    old = Path(manager.init_project(
                        "old_project",
                        base_dir=str(projects / relative),
                        quick_generate=quick_generate,
                    ))
                    source_dir = old / "sources" / "nested"
                else:
                    source_dir = projects / relative
            source_dir.mkdir(parents=True, exist_ok=True)
            source = source_dir / "source.md"
            content = "# Source\n\nKeep the original project intact.\n"
            source.write_text(content, encoding="utf-8")
            log = io.StringIO()
            with patch.object(project_cli, "PROJECTS_ROOT", projects), contextlib.redirect_stderr(log):
                result = manager.import_sources(str(target), [str(source)], move=move, copy=copy)
            self.assertEqual(result["skipped"], [])
            self.assertEqual(len(result["markdown"]), 1)
            self.assertEqual(Path(result["markdown"][0]).read_text(encoding="utf-8"), content)
            self.assertEqual(source.exists(), preserved)
            if initialized and not move and not copy:
                self.assertIn("belongs to another project; copied", log.getvalue())

    def test_initialized_projects_copy_sources_by_default(self) -> None:
        for relative in ("", "archive/2026-09"):
            for quick_generate in (False, True):
                with self.subTest(relative=relative, quick_generate=quick_generate):
                    self._assert_import_behavior(
                        relative,
                        initialized=True,
                        preserved=True,
                        quick_generate=quick_generate,
                    )

    def test_project_source_explicit_move_and_copy(self) -> None:
        for relative in ("", "archive/2026-09"):
            for move in (False, True):
                with self.subTest(relative=relative, move=move):
                    self._assert_import_behavior(
                        relative, initialized=True, preserved=not move, move=move, copy=not move,
                    )

    def test_scratch_sources_keep_default_move_and_explicit_copy(self) -> None:
        for relative in ("", "topic_web_sources", "archive/2026-09/topic_web_sources"):
            for copy in (False, True):
                with self.subTest(relative=relative, copy=copy):
                    self._assert_import_behavior(
                        relative, initialized=False, preserved=copy, copy=copy,
                    )


class SameStemProjectImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.manager = project_cli.ProjectManager(base_dir=self.root / "projects")

    def _project(self, name="target") -> Path:
        with contextlib.redirect_stdout(io.StringIO()):
            return Path(self.manager.init_project(name, quick_generate=True))

    def _workbooks(self, root: Path) -> list[Path]:
        from openpyxl import Workbook

        root.mkdir(parents=True)
        sources = []
        for suffix, total in ((".xlsx", 20000), (".xlsm", 22500)):
            workbook = Workbook()
            workbook.active.append(["Category", "Amount"])
            workbook.active.append(["Total", total])
            source = root / f"budget{suffix}"
            workbook.save(source)
            workbook.close()
            sources.append(source)
        return sources

    def _import(self, project: Path, sources: list[Path]) -> dict:
        with contextlib.redirect_stdout(io.StringIO()):
            return self.manager.import_sources(str(project), list(map(str, sources)), copy=True)

    def _assert_conversions(self, project: Path, summary: dict, labels: list[str]) -> None:
        self.assertEqual(summary["skipped"], [])
        self.assertEqual(len(summary["markdown"]), len(labels))
        self.assertEqual(len(set(summary["markdown"])), len(labels))
        for raw_path, markdown_path, label in zip(summary["archived"], summary["markdown"], labels):
            source = Path(raw_path)
            markdown = Path(markdown_path)
            self.assertEqual(source.stem, markdown.stem)
            content = markdown.read_text(encoding="utf-8").replace(r"\-", "-")
            self.assertIn(label, content)
            for other_label in labels:
                if other_label != label:
                    self.assertNotIn(other_label, content)
            profile = json.loads(profile_path_for(markdown).read_text(encoding="utf-8"))
            self.assertEqual(profile["source"]["name"], source.name)
            self.assertEqual(profile["outputs"]["markdown"], markdown.name)

    def test_same_stem_workbooks_each_convert_with_matching_archived_names(self) -> None:
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                sources = self._workbooks(self.root / f"inputs_{reverse}")
                labels = ["20000", "22500"]
                if reverse:
                    sources.reverse()
                    labels.reverse()
                originals = {source: source.read_bytes() for source in sources}
                project = self._project(f"target_{reverse}")
                summary = self._import(project, sources)
                self._assert_conversions(project, summary, labels)
                self.assertEqual([Path(path).name for path in summary["markdown"]],
                                 ["budget.md", "budget_2.md"])
                for source, archived in zip(sources, summary["archived"]):
                    self.assertEqual(Path(archived).read_bytes(), originals[source])
                    self.assertEqual(source.read_bytes(), originals[source])

    def test_document_and_presentation_assets_and_intake_keep_each_source(self) -> None:
        from docx import Document
        from PIL import Image
        from pptx import Presentation
        from pptx.util import Inches

        for kind in ("document", "presentation"):
            with self.subTest(kind=kind):
                inputs = self.root / kind
                inputs.mkdir()
                sources = []
                expected_images = []
                labels = ["FIRST-SOURCE-20000", "SECOND-SOURCE-22500"]
                for index, color in enumerate(("red", "blue")):
                    buffer = io.BytesIO()
                    Image.new("RGB", (16, 16), color).save(buffer, format="PNG")
                    raw = buffer.getvalue()
                    expected_images.append(raw)
                    if kind == "document":
                        source = inputs / ("report.docx" if index == 0 else "report.html")
                        if index == 0:
                            document = Document()
                            document.add_paragraph(labels[index])
                            document.add_picture(io.BytesIO(raw))
                            document.save(source)
                        else:
                            encoded = base64.b64encode(raw).decode("ascii")
                            source.write_text(
                                f'<p>{labels[index]}</p><img src="data:image/png;base64,{encoded}">',
                                encoding="utf-8",
                            )
                    else:
                        source = inputs / ("deck.pptx" if index == 0 else "deck.potx")
                        presentation = Presentation()
                        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
                        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text = labels[index]
                        slide.shapes.add_picture(io.BytesIO(raw), Inches(1), Inches(2))
                        presentation.save(source)
                    sources.append(source)
                project = self._project(kind)
                summary = self._import(project, sources)
                self._assert_conversions(project, summary, labels)
                stems = {Path(path).stem for path in summary["archived"]}
                manifest = json.loads((project / "images/image_manifest.json").read_text(encoding="utf-8"))
                self.assertEqual({row["source_namespace"] for row in manifest}, stems)
                self.assertEqual({(project / "images" / row["filename"]).read_bytes() for row in manifest},
                                 set(expected_images))
                for source, raw in zip(summary["archived"], expected_images):
                    assets = project / "sources" / f"{Path(source).stem}_files"
                    self.assertEqual(len(list(assets.glob("*.png"))), 1)
                    self.assertEqual(next(assets.glob("*.png")).read_bytes(), raw)
                if kind == "presentation":
                    index = json.loads((project / "analysis/source_profile.json").read_text(encoding="utf-8"))
                    self.assertEqual(index["deck_count"], 2)
                    self.assertEqual({deck["stem"] for deck in index["decks"]}, stems)
                    self.assertEqual({deck["source_pptx"] for deck in index["decks"]}, set(summary["archived"]))
                    for stem, label in zip(("deck", "deck_2"), labels):
                        self.assertTrue((project / "analysis" / f"{stem}.identity.json").is_file())
                        library = project / "analysis" / f"{stem}.slide_library.json"
                        self.assertIn(label, library.read_text(encoding="utf-8"))

    def test_reused_markdown_does_not_merge_same_stem_presentation_intake(self) -> None:
        from pptx import Presentation
        from pptx.util import Inches

        for explicit in (False, True):
            with self.subTest(explicit=explicit):
                inputs = self.root / f"companion_{explicit}"
                inputs.mkdir()
                sources = []
                labels = ["FIRST-SOURCE-20000", "SECOND-SOURCE-22500"]
                for suffix, label in zip((".pptx", ".potx"), labels):
                    presentation = Presentation()
                    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
                    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text = label
                    source = inputs / f"deck{suffix}"
                    presentation.save(source)
                    sources.append(source)
                project = self._project(f"companion_{explicit}")
                (project / "sources").mkdir()
                markdown = (inputs if explicit else project / "sources") / "deck.md"
                markdown.write_text("# Authoritative Markdown\n", encoding="utf-8")
                summary = self._import(project, [*sources, markdown] if explicit else sources)
                self.assertEqual(summary["skipped"], [])
                self.assertEqual([Path(path).name for path in summary["archived"][:2]],
                                 ["deck.pptx", "deck_2.potx"])
                self.assertEqual((project / "sources/deck.md").read_text(encoding="utf-8"),
                                 "# Authoritative Markdown\n")
                self.assertEqual(list((project / "sources").glob("*.conversion_profile.json")), [])
                self.assertEqual(sum("skipped presentation auto-conversion" in note
                                     for note in summary["notes"]), 2)
                index = json.loads((project / "analysis/source_profile.json").read_text(encoding="utf-8"))
                self.assertEqual(index["deck_count"], 2)
                self.assertEqual({deck["stem"] for deck in index["decks"]}, {"deck", "deck_2"})
                self.assertEqual({deck["source_pptx"] for deck in index["decks"]},
                                 set(summary["archived"][:2]))
                for stem, label, other_label in zip(("deck", "deck_2"), labels, reversed(labels)):
                    self.assertTrue((project / "analysis" / f"{stem}.identity.json").is_file())
                    library = (project / "analysis" / f"{stem}.slide_library.json").read_text(encoding="utf-8")
                    self.assertIn(label, library)
                    self.assertNotIn(other_label, library)

    def test_explicit_markdown_still_suppresses_both_conversions(self) -> None:
        for markdown_first in (False, True):
            with self.subTest(markdown_first=markdown_first):
                sources = self._workbooks(self.root / f"explicit_{markdown_first}")
                markdown = sources[0].with_suffix(".md")
                markdown.write_text("# Authoritative Markdown\n", encoding="utf-8")
                inputs = [markdown, *sources] if markdown_first else [*sources, markdown]
                project = self._project(f"explicit_{markdown_first}")
                summary = self._import(project, inputs)
                self.assertEqual(summary["skipped"], [])
                self.assertEqual((project / "sources/budget.md").read_text(encoding="utf-8"),
                                 "# Authoritative Markdown\n")
                self.assertEqual(list((project / "sources").glob("*.conversion_profile.json")), [])
                self.assertEqual(sum("same-stem Markdown source was provided" in note
                                     for note in summary["notes"]), 2)

    def test_markdown_existing_before_import_is_reused(self) -> None:
        sources = self._workbooks(self.root / "existing")
        project = self._project()
        (project / "sources").mkdir()
        markdown = project / "sources/budget.md"
        markdown.write_text("# Previous conversion\n", encoding="utf-8")
        summary = self._import(project, sources)
        self.assertEqual(summary["markdown"], [str(markdown), str(markdown)])
        self.assertEqual(markdown.read_text(encoding="utf-8"), "# Previous conversion\n")
        self.assertEqual(sum("budget.md already exists" in note for note in summary["notes"]), 2)
        self.assertEqual(list((project / "sources").glob("*.conversion_profile.json")), [])

    def test_generated_suffix_avoids_existing_markdown_and_source_names(self) -> None:
        sources = self._workbooks(self.root / "suffixes")
        project = self._project()
        (project / "sources").mkdir()
        existing = project / "sources/budget_2.md"
        existing.write_text("# Unrelated existing source\n", encoding="utf-8")
        occupied = project / "sources/budget_3.xlsm"
        occupied.write_bytes(b"archived original")
        summary = self._import(project, sources)
        self._assert_conversions(project, summary, ["20000", "22500"])
        self.assertEqual([Path(path).name for path in summary["markdown"]],
                         ["budget.md", "budget_4.md"])
        self.assertEqual(existing.read_text(encoding="utf-8"), "# Unrelated existing source\n")
        self.assertEqual(occupied.read_bytes(), b"archived original")

    def test_failed_conversion_still_reserves_its_source_stem(self) -> None:
        sources = self._workbooks(self.root / "failure")
        sources[0].write_bytes(b"invalid workbook")
        project = self._project()
        summary = self._import(project, sources)
        self.assertEqual(len(summary["skipped"]), 1)
        self.assertEqual([Path(path).name for path in summary["markdown"]], ["budget_2.md"])
        self.assertIn("22500", Path(summary["markdown"][0]).read_text(encoding="utf-8"))


class TextSourceEncodingTests(unittest.TestCase):
    def test_gb18030_text_source_is_decoded_not_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = project_cli.ProjectManager(base_dir=root / "projects")
            with contextlib.redirect_stdout(io.StringIO()):
                project = Path(manager.init_project("target", quick_generate=True))
            source = root / "report.txt"
            source.write_bytes("收入增长和利润说明".encode("gb18030"))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                result = manager.import_sources(str(project), [str(source)], copy=True)
            text = Path(result["markdown"][0]).read_text(encoding="utf-8")
        self.assertIn("收入增长和利润说明", text)


class MarkdownDuplicateAssetTests(unittest.TestCase):
    @contextlib.contextmanager
    def _companion_import(self, filename: str = "photo.png", data: bytes = b"photo"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "projects" / "target"
            project.mkdir(parents=True)
            source = root / "projects" / "old" / "article.md"
            assets = source.with_name("article_files")
            assets.mkdir(parents=True)
            (source.parent / "README.md").touch()  # Other projects copy by default.
            source.write_text(f"![photo](article_files/{filename})", encoding="utf-8")
            (assets / filename).write_bytes(data)
            (assets / "image_manifest.json").write_text(json.dumps([{"filename": filename}]), encoding="utf-8")
            with patch.object(project_cli, "PROJECTS_ROOT", root / "projects"), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                yield project_cli.ProjectManager(), project, source, assets

    def test_explicit_companion_directory_or_bitmap_in_either_order(self) -> None:
        for move, directory, markdown_first, propagate in product((False, True), repeat=4):
            with self.subTest(move=move, directory=directory, markdown_first=markdown_first,
                              propagate=propagate), self._companion_import() as (manager, project, md, assets):
                explicit = assets if directory else assets / "photo.png"
                items = [md, explicit] if markdown_first else [explicit, md]
                result = manager.import_sources(str(project), list(map(str, items)),
                                                move=move, propagate_images=propagate)
                self.assertEqual(result["skipped"], [])
                self.assertEqual(sorted(p.name for p in (project / "images").glob("*.png")), ["photo.png"])
                self.assertEqual((project / "images/photo.png").read_bytes(), b"photo")
                self.assertEqual((project / "images/image_manifest.json").exists(), propagate)
                self.assertEqual((project / "sources/photo.png").exists(), not propagate)
                self.assertEqual((project / "sources/image_manifest.json").exists(), directory)
                self.assertTrue((project / "sources/article_files/image_manifest.json").is_file())
                self.assertEqual((project / "sources/article_files/photo.png").read_bytes(), b"photo")
                self.assertEqual(assets.exists(), not move)
                self.assertEqual(md.exists(), not move)

    def test_move_vector_only_companion_directory_in_either_order(self) -> None:
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
        for markdown_first in (True, False):
            with self.subTest(markdown_first=markdown_first), self._companion_import("diagram.svg", svg) as fixture:
                manager, project, md, assets = fixture
                markdown = md.read_text(encoding="utf-8")
                items = [md, assets] if markdown_first else [assets, md]
                result = manager.import_sources(str(project), list(map(str, items)), move=True)
                self.assertEqual(result["skipped"], [])
                sources = project / "sources"
                self.assertEqual((sources / md.name).read_text(encoding="utf-8"), markdown)
                self.assertEqual((sources / "article_files/diagram.svg").read_bytes(), svg)
                self.assertTrue((sources / "article_files/image_manifest.json").is_file())
                self.assertEqual((sources / "diagram.svg").read_bytes(), svg)
                self.assertFalse(md.exists())
                self.assertFalse(assets.exists())

    def test_move_nested_markdown_bundles_sharing_the_first_input(self) -> None:
        detail = b"![diagram](detail_files/diagram.svg)"
        with self._companion_import("detail.md", detail) as (manager, project, md, assets):
            diagram = assets / "detail_files/diagram.svg"
            diagram.parent.mkdir()
            diagram.write_bytes(b"<svg/>")
            items = [diagram, assets / "detail.md", md]
            result = manager.import_sources(str(project), list(map(str, items)), move=True, propagate_images=False)
            self.assertEqual(result["skipped"], [])
            bundle = project / "sources/article_files"
            self.assertEqual((bundle / "detail.md").read_bytes(), detail)
            self.assertEqual((bundle / "detail_files/diagram.svg").read_bytes(), b"<svg/>")

    def test_repeated_explicit_bitmap_without_propagation_is_imported_once(self) -> None:
        for move, propagate in product((True, False), repeat=2):
            with self.subTest(move=move, propagate=propagate), self._companion_import() as fixture:
                manager, project, md, assets = fixture
                if propagate:
                    (assets / "image_manifest.json").write_text("{}", encoding="utf-8")
                items = [assets, md, assets / "photo.png"]
                result = manager.import_sources(str(project), list(map(str, items)),
                                                move=move, propagate_images=propagate)
                self.assertEqual(result["skipped"], [])
                self.assertEqual(result["images"], [str(project / "images/photo.png")])
                self.assertEqual(list((project / "images").glob("*.png")), [project / "images/photo.png"])
                self.assertEqual(list((project / "sources").glob("*.png")), [project / "sources/photo.png"])
                self.assertEqual((project / "sources/article_files/photo.png").read_bytes(), b"photo")

    def test_unpropagated_explicit_images_still_import(self) -> None:
        for manifest in (None, "{}", "invalid"):
            with self.subTest(manifest=manifest), self._companion_import() as (manager, project, md, assets):
                path = assets / "image_manifest.json"
                if manifest is None:
                    path.unlink()
                else:
                    path.write_text(manifest, encoding="utf-8")
                result = manager.import_sources(str(project), [str(assets), str(md)], move=True)
                self.assertEqual(result["skipped"], [])
                self.assertEqual(result["images"], [str(project / "images/photo.png")])
                self.assertEqual((project / "images/photo.png").read_bytes(), b"photo")

    def test_only_same_call_and_resolved_path_overlap_is_suppressed(self) -> None:
        with self._companion_import() as (manager, project, md, assets):
            alias = md.parent / "alias.png"
            alias.symlink_to(assets / "photo.png")
            standalone = md.parent / "other"
            standalone.mkdir()
            (standalone / "photo.png").write_bytes(b"photo")
            result = manager.import_sources(str(project), list(map(str, [alias, md, standalone])))
            self.assertEqual(result["images"], [str(project / "images/photo_2.png")])
            self.assertEqual(sorted(p.name for p in (project / "images").glob("*.png")),
                             ["photo.png", "photo_2.png"])
            result = manager.import_sources(str(project), [str(assets / "photo.png"), str(standalone / "photo.png")])
            self.assertEqual([Path(path).read_bytes() for path in result["images"]], [b"photo", b"photo"])
            self.assertEqual(len(list((project / "images").glob("*.png"))), 4)

    def test_explicit_nested_bitmap_is_archived_but_needs_standalone_import(self) -> None:
        with self._companion_import() as (manager, project, md, assets):
            nested = assets / "raw/detail.png"
            nested.parent.mkdir()
            nested.write_bytes(b"detail")
            result = manager.import_sources(str(project), [str(nested), str(md)], move=True)
            self.assertEqual(result["skipped"], [])
            self.assertEqual(result["images"], [str(project / "images/detail.png")])
            self.assertEqual((project / "sources/article_files/raw/detail.png").read_bytes(), b"detail")

    def test_equivalent_archived_markdown_propagates_the_explicit_image_once(self) -> None:
        with self._companion_import() as (manager, project, md, assets):
            manager.import_sources(str(project), [str(md)], propagate_images=False)
            outside_alias = project.parent.parent / "outside.png"
            outside_alias.symlink_to(assets / "photo.png")
            items = [outside_alias, assets / "photo.png", md]
            result = manager.import_sources(str(project), list(map(str, items)), move=True)
            self.assertEqual(result["skipped"], [])
            self.assertEqual(sorted(p.name for p in (project / "images").glob("*.png")), ["photo.png"])
            self.assertEqual(result["images"], [])
            self.assertFalse(md.exists())
            self.assertFalse((assets / "photo.png").exists())
            self.assertTrue(outside_alias.is_symlink())
            self.assertEqual((project / "sources/article_files/photo.png").read_bytes(), b"photo")

    def test_same_text_with_different_companion_assets_is_not_a_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = project_cli.ProjectManager(base_dir=root / "projects")
            with contextlib.redirect_stdout(io.StringIO()):
                project = Path(manager.init_project("deck", quick_generate=True))

            def export(folder: str, stem: str, revenue: int) -> Path:
                directory = root / folder
                (directory / f"{stem}_files").mkdir(parents=True)
                (directory / f"{stem}_files" / "chart.svg").write_text(
                    f"<svg><text>Revenue {revenue}</text></svg>", encoding="utf-8")
                source = directory / f"{stem}.md"
                source.write_text(f"# R\n\n![chart]({stem}_files/chart.svg)\n", encoding="utf-8")
                return source

            imports = [export("a", "old", 10), export("b", "new", 20), export("c", "same", 10)]
            results = []
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                for source in imports:
                    results.append(manager.import_sources(str(project), [str(source)], copy=True))
        self.assertEqual([Path(item).name for item in results[1]["markdown"]], ["new.md"])
        self.assertEqual([Path(item).name for item in results[2]["markdown"]], ["old.md"])


class _CurlHeaders(dict):
    """Represent repeated curl headers without importing optional curl_cffi."""

    def __init__(self, entries=()):
        self.entries = list(entries.items()) if isinstance(entries, dict) else list(entries)
        super().__init__(self.entries)

    def get_list(self, name):
        return [value for key, value in self.entries if key.lower() == name.lower()]


@contextlib.contextmanager
def _memory_curl(routes):
    visited = []
    responses = []

    def get(url, **kwargs):
        prepared = requests.Request("GET", url).prepare()
        cookies = kwargs["cookies"]
        visited.append({
            "url": url,
            "headers": dict(kwargs["headers"]),
            "cookie_header": requests.cookies.get_cookie_header(cookies, prepared) or "",
            "cookies": {(cookie.name, cookie.domain, cookie.domain_specified, cookie.path)
                        for cookie in cookies},
            "kwargs": kwargs,
        })
        status, headers = routes[url]
        response = Mock(url=url, status_code=status, headers=_CurlHeaders(headers))
        responses.append(response)
        return response

    backend = SimpleNamespace(get=Mock(side_effect=get))
    with patch.object(web_to_md, "curl_requests", backend):
        yield visited, responses


class CurlSourceRedirectTests(unittest.TestCase):
    START = "https://8.8.8.8/start"
    MIDDLE = "https://8.8.8.8/middle"
    PRIVATE = "http://127.0.0.1/side-effect"
    FINAL = "https://1.1.1.1/finished"

    def setUp(self) -> None:
        for guard in (
            patch.dict(web_to_md.CONFIG, allow_private_hosts=False),
            patch.object(web_to_md, "CurlOpt", SimpleNamespace(RESOLVE=10203, PROXY=10004)),
            patch.object(socket, "getaddrinfo", side_effect=AssertionError("Unexpected DNS")),
            patch.object(socket.socket, "connect", side_effect=AssertionError("Unexpected network")),
        ):
            guard.start()
            self.addCleanup(guard.stop)

    def test_a01_curl_private_hops_never_enter_transport(self) -> None:
        for intermediate_public in (False, True):
            routes = {
                self.START: (302, {"Location": self.MIDDLE if intermediate_public else self.PRIVATE}),
                self.MIDDLE: (302, {"Location": self.PRIVATE}),
                self.PRIVATE: (302, {"Location": self.FINAL}),
                self.FINAL: (200, {}),
            }
            with self.subTest(intermediate_public=intermediate_public), _memory_curl(routes) as (visited, responses):
                with self.assertRaisesRegex(ValueError, "non-public"):
                    web_to_md._http_get(self.START)
                expected = [self.START, self.MIDDLE] if intermediate_public else [self.START]
                self.assertEqual([item["url"] for item in visited], expected)
                for response in responses:
                    response.close.assert_called_once_with()

    def test_a01_curl_follows_relative_public_redirects(self) -> None:
        for status in (301, 302, 303, 307, 308):
            routes = {self.START: (status, {"Location": "/middle"}), self.MIDDLE: (200, {})}
            with self.subTest(status=status), _memory_curl(routes) as (visited, responses):
                result = web_to_md._http_get(self.START, verify=False, stream=True)
                self.assertIs(result, responses[-1])
                self.assertEqual([item["url"] for item in visited], [self.START, self.MIDDLE])
                for item in visited:
                    self.assertIs(item["kwargs"]["allow_redirects"], False)
                    self.assertIs(item["kwargs"]["verify"], False)
                    self.assertIs(item["kwargs"]["stream"], True)
                responses[0].close.assert_called_once_with()
                responses[-1].close.assert_not_called()

    def test_a01_curl_retains_cookie_scope_and_strips_cross_host_credentials(self) -> None:
        scoped = "https://8.8.8.8/only/step"
        routes = {
            self.START: (302, [
                ("Location", "/only/step"),
                ("Set-Cookie", "host=kept; Path=/"),
                ("Set-Cookie", "domain=kept; Domain=8.8.8.8; Path=/"),
                ("Set-Cookie", "scoped=kept; Path=/only"),
                ("Set-Cookie", "expired=gone; Max-Age=0; Path=/"),
            ]),
            scoped: (302, {"Location": "/middle"}),
            self.MIDDLE: (302, {"Location": self.FINAL}),
            self.FINAL: (200, {}),
        }
        headers = {"Authorization": "secret", "Cookie": "explicit=secret", "User-Agent": "test"}
        with _memory_curl(routes) as (visited, _):
            web_to_md._http_get(self.START, headers=headers)
        self.assertIn("host=kept", visited[1]["cookie_header"])
        self.assertIn("domain=kept", visited[1]["cookie_header"])
        self.assertIn("scoped=kept", visited[1]["cookie_header"])
        self.assertNotIn("expired=", visited[1]["cookie_header"])
        self.assertIn(("host", "8.8.8.8", False, "/"), visited[1]["cookies"])
        self.assertIn(("domain", ".8.8.8.8", True, "/"), visited[1]["cookies"])
        self.assertNotIn("scoped=", visited[2]["cookie_header"])
        self.assertEqual(visited[2]["headers"]["Authorization"], "secret")
        self.assertEqual(visited[3]["cookie_header"], "")
        self.assertNotIn("Authorization", visited[3]["headers"])
        self.assertNotIn("Cookie", visited[3]["headers"])
        self.assertEqual(visited[3]["headers"]["User-Agent"], "test")
        self.assertEqual(headers["Authorization"], "secret")

    def test_a01_curl_redirect_limit_closes_last_response(self) -> None:
        routes = {self.START: (302, {"Location": self.START})}
        with _memory_curl(routes) as (visited, responses):
            with self.assertRaisesRegex(requests.exceptions.TooManyRedirects, "Exceeded 30 redirects"):
                web_to_md._http_get(self.START)
            self.assertEqual(len(visited), 31)
            for response in responses:
                response.close.assert_called_once_with()

    def test_a01_curl_private_opt_in_keeps_redirects_without_pinning(self) -> None:
        routes = {
            self.START: (302, {"Location": self.PRIVATE}),
            self.PRIVATE: (302, {"Location": self.FINAL}),
            self.FINAL: (200, {}),
        }
        with patch.dict(web_to_md.CONFIG, allow_private_hosts=True), \
                _memory_curl(routes) as (visited, responses):
            self.assertIs(web_to_md._http_get(self.START), responses[-1])
        self.assertEqual([item["url"] for item in visited], [self.START, self.PRIVATE, self.FINAL])
        for item in visited:
            self.assertEqual(item["kwargs"]["curl_options"], {})
            self.assertIs(item["kwargs"]["allow_redirects"], False)
        responses[-1].close.assert_not_called()

    def test_a01_curl_nonredirect_or_missing_location_returns_response(self) -> None:
        for status, headers in ((200, {"Location": self.PRIVATE}), (302, {})):
            with self.subTest(status=status), _memory_curl({self.START: (status, headers)}) as (visited, responses):
                self.assertIs(web_to_md._http_get(self.START), responses[0])
                self.assertEqual(len(visited), 1)
                responses[0].close.assert_not_called()
