#!/usr/bin/env python3
"""
PPT Master - Embedded Chart Workbook Reader

Read stored worksheet values through XLSX package relationships without
evaluating formulas or depending on an Excel runtime.

Usage:
    Import read_workbook from the chart delivery check.

Examples:
    sheets = read_workbook(archive.read(workbook_part))

Dependencies:
    Standard library and shared OPC helpers.
"""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree as ET

from pptx_ooxml.ooxml import (
    CT_NS,
    NS,
    REL_NS,
    XLSX_CONTENT_TYPE,
    _rels_name_for_part,
)
from pptx_opc_validation import canonical_opc_part_path, resolve_internal_opc_target


_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _targets(book: zipfile.ZipFile, owner: str) -> dict[str, tuple[str, str]]:
    """Resolve internal workbook relationships to actual ZIP member names."""
    path = _rels_name_for_part(owner)
    root = ET.fromstring(book.read(path))
    names = {canonical_opc_part_path(name): name for name in book.namelist()}
    targets = {}
    seen = set()
    for rel in root.findall(f"{{{REL_NS}}}Relationship"):
        rid = rel.attrib["Id"]
        if not rid or rid in seen:
            raise ValueError(f"Invalid relationship Id {rid!r} in {path}")
        seen.add(rid)
        if rel.get("TargetMode", "").lower() == "external":
            continue
        key = resolve_internal_opc_target(path, rel.get("Target", ""))
        if key is None or key not in names:
            raise ValueError(f"Cannot resolve relationship {rid!r} in {path}")
        targets[rid] = (names[key], rel.attrib["Type"])
    return targets


def _string(node: ET.Element) -> str:
    # Use plain or rich-text runs, excluding phonetic annotations.
    runs = node.findall(f"{_S}t") + node.findall(f"{_S}r/{_S}t")
    return "".join(run.text or "" for run in runs)


def _cells(sheet: ET.Element, strings: list[str]) -> dict[str, str]:
    if sheet.tag != f"{_S}worksheet":
        raise ValueError("Expected a worksheet part")
    values = {}
    for cell in sheet.iterfind(f"{_S}sheetData/{_S}row/{_S}c"):
        address = cell.attrib["r"].upper()
        value = cell.findtext(f"{_S}v", "")
        kind = cell.get("t")
        if kind == "s":
            if not value.isdecimal() or int(value) >= len(strings):
                raise ValueError(f"Invalid shared-string index at {address}")
            value = strings[int(value)]
        elif kind == "inlineStr":
            inline = cell.find(f"{_S}is")
            value = _string(inline) if inline is not None else ""
        values[address] = value
    return values


def read_workbook(data: bytes) -> dict[str, dict[str, str]]:
    """Map case-insensitive worksheet names to stored A1 cell values."""
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        corrupt = book.testzip()
        if corrupt is not None:
            raise ValueError(f"Corrupt workbook part {corrupt}")
        offices = [path for path, kind in _targets(book, "").values()
                   if kind == f"{NS['r']}/officeDocument"]
        if len(offices) != 1:
            raise ValueError("Expected one workbook relationship")
        part = offices[0]
        types = ET.fromstring(book.read("[Content_Types].xml"))
        if not any(entry.get("PartName") == "/" + part
                   and entry.get("ContentType") == XLSX_CONTENT_TYPE + ".main+xml"
                   for entry in types.findall(f"{{{CT_NS}}}Override")):
            raise ValueError(f"Missing XLSX workbook content type for {part}")
        root = ET.fromstring(book.read(part))
        if root.tag != f"{_S}workbook":
            raise ValueError(f"Expected workbook XML in {part}")
        targets = _targets(book, part)
        strings = []
        for path, kind in targets.values():
            if kind == f"{NS['r']}/sharedStrings":
                table = ET.fromstring(book.read(path))
                strings = [_string(item) for item in table.findall(f"{_S}si")]
        sheets = {}
        for sheet in root.iterfind(f"{_S}sheets/{_S}sheet"):
            path, kind = targets[sheet.attrib[f"{{{NS['r']}}}id"]]
            if kind == f"{NS['r']}/worksheet":
                name = sheet.attrib["name"].casefold()
                sheets[name] = _cells(ET.fromstring(book.read(path)), strings)
        if not sheets:
            raise ValueError("No reachable worksheets in the embedded workbook")
        return sheets
