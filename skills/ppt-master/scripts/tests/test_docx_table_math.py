#!/usr/bin/env python3
"""PPT Master - DOCX table OMML pipe-escaping regressions.

Usage:
    python3 -m unittest tests.test_docx_table_math

Examples:
    python3 -m unittest tests.test_docx_table_math.DocxTableMathTests

Dependencies:
    mammoth
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(SCRIPTS_DIR / "source_to_md") not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR / "source_to_md"))

import doc_to_md  # noqa: E402

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>
  <Override PartName="/word/endnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml"/>
</Types>"""

_ROOT_RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

_DOC_RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdFn" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/>
  <Relationship Id="rIdEn" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes" Target="endnotes.xml"/>
</Relationships>"""


def _write_docx(
    path: Path,
    body_xml: str,
    footnotes_xml: str = "",
    endnotes_xml: str = "",
) -> None:
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        ' xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        f"<w:body>{body_xml}</w:body></w:document>"
    )
    if not footnotes_xml:
        footnotes_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            ' xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"/>'
        )
    if not endnotes_xml:
        endnotes_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:endnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            ' xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"/>'
        )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _ROOT_RELS)
        archive.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        archive.writestr("word/document.xml", document_xml)
        archive.writestr("word/footnotes.xml", footnotes_xml)
        archive.writestr("word/endnotes.xml", endnotes_xml)


def _unescaped_pipe_count(row: str) -> int:
    return len(re.findall(r"(?<!\\)\|", row))


def _collect_pandoc_math(node: object, out: list[str]) -> None:
    if isinstance(node, dict):
        if node.get("t") == "Math" and isinstance(node.get("c"), list) and len(node["c"]) == 2:
            out.append(node["c"][1])
        for value in node.values():
            _collect_pandoc_math(value, out)
    elif isinstance(node, list):
        for item in node:
            _collect_pandoc_math(item, out)


class DocxTableMathTests(unittest.TestCase):
    def test_omml_pipes_inside_table_cells_are_escaped_without_affecting_body_or_notes(self) -> None:
        body_xml = """
        <w:p>
          <w:r><w:t xml:space="preserve">Outside: </w:t></w:r>
          <m:oMath><m:r><m:t>P(A|B)</m:t></m:r></m:oMath>
        </w:p>
        <w:tbl>
          <w:tr>
            <w:tc><w:p><w:r><w:t>Expression</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>Description</w:t></w:r></w:p></w:tc>
          </w:tr>
          <w:tr>
            <w:tc><w:p>
              <m:oMath>
                <m:d>
                  <m:dPr><m:begChr m:val="|"/><m:endChr m:val="|"/></m:dPr>
                  <m:e><m:r><m:t>x</m:t></m:r></m:e>
                </m:d>
              </m:oMath>
            </w:p></w:tc>
            <w:tc><w:p>
              <w:r><w:t>Absolute value</w:t></w:r>
              <w:r><w:footnoteReference w:id="1"/></w:r>
            </w:p></w:tc>
          </w:tr>
          <w:tr>
            <w:tc><w:p>
              <m:oMath><m:r><m:t>P(A|B)</m:t></m:r></m:oMath>
            </w:p></w:tc>
            <w:tc><w:p>
              <w:r><w:t>Conditional probability\u2028label</w:t></w:r>
              <w:r><w:endnoteReference w:id="2"/></w:r>
            </w:p></w:tc>
          </w:tr>
        </w:tbl>
        """
        footnotes_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
                     xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">
          <w:footnote w:id="1">
            <w:p>
              <w:r><w:t xml:space="preserve">Footnote:\n| </w:t></w:r>
              <m:oMath><m:r><m:t>|z|=1</m:t></m:r></m:oMath>
            </w:p>
          </w:footnote>
        </w:footnotes>"""
        endnotes_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <w:endnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
                    xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">
          <w:endnote w:id="2">
            <w:p>
              <w:r><w:t xml:space="preserve">Endnote: </w:t></w:r>
              <m:oMath><m:r><m:t>P(C|D)</m:t></m:r></m:oMath>
            </w:p>
          </w:endnote>
        </w:endnotes>"""

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "table_math.docx"
            output = Path(tmp) / "table_math.md"
            _write_docx(source, body_xml, footnotes_xml, endnotes_xml)
            with redirect_stdout(io.StringIO()):
                markdown = doc_to_md.convert_to_markdown(str(source), str(output))

        # Body, pipe-prefixed footnote continuation, and endnote math stay unescaped.
        self.assertIn("Outside: $P(A|B)$", markdown)
        self.assertIn("[^1]: Footnote:\n| $|z|=1$", markdown)
        self.assertIn("[^endnote-2]: Endnote: $P(C|D)$", markdown)

        # Every table row stays intact (2 columns = 3 unescaped pipes, U+2028 not split into LF).
        table_section = markdown.split("\n\n[^1]:")[0]
        table_rows = [line for line in table_section.split("\n") if line.startswith("|")]
        self.assertEqual(len(table_rows), 4, markdown)
        for row in table_rows:
            self.assertEqual(_unescaped_pipe_count(row), 3, row)
        self.assertIn(r"| $\left\|x\right\|$ | Absolute value[^1] |", table_rows)
        self.assertIn("| $P(A\\|B)$ | Conditional probability\u2028label[^endnote-2] |", table_rows)

        if shutil.which("pandoc"):
            proc = subprocess.run(
                ["pandoc", "-f", "gfm+tex_math_dollars", "-t", "json"],
                input="\n".join(table_rows),
                text=True,
                capture_output=True,
                check=True,
            )
            ast = json.loads(proc.stdout)
            math_nodes: list[str] = []
            _collect_pandoc_math(ast, math_nodes)
            self.assertEqual(math_nodes, [r"\left|x\right|", "P(A|B)"])

    def test_multiline_omml_inside_table_cell_is_flattened_and_escaped(self) -> None:
        body_xml = """
        <w:tbl>
          <w:tr>
            <w:tc><w:p><w:r><w:t>Formula</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>Note</w:t></w:r></w:p></w:tc>
          </w:tr>
          <w:tr>
            <w:tc><w:p>
              <m:oMathPara><m:oMath><m:r><m:t>a\n| b</m:t></m:r></m:oMath></m:oMathPara>
            </w:p></w:tc>
            <w:tc><w:p><w:r><w:t>ok</w:t></w:r></w:p></w:tc>
          </w:tr>
        </w:tbl>
        """
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "multiline_math.docx"
            output = Path(tmp) / "multiline_math.md"
            _write_docx(source, body_xml)
            with redirect_stdout(io.StringIO()):
                markdown = doc_to_md.convert_to_markdown(str(source), str(output))

        table_rows = [line for line in markdown.split("\n") if line.startswith("|")]
        self.assertEqual(len(table_rows), 3, markdown)
        self.assertIn(r"| $$a \| b$$ | ok |", table_rows)


if __name__ == "__main__":
    unittest.main()
