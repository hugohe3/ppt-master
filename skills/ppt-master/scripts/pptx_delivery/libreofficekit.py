#!/usr/bin/env python3
"""
PPT Master - LibreOfficeKit Preview Worker

Convert one presentation in an isolated process on Linux hosts without local IPC.

Usage:
    Called by pptx_preview.py with the selected soffice, source and staging path.

Examples:
    python3 scripts/pptx_preview.py deck.pptx --odp --json

Dependencies:
    The selected LibreOffice installation's libmergedlo.so.
"""

from __future__ import annotations

import argparse
import ctypes as ct
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()


# Stable leading members of LibreOfficeKit.h. Each handle points to its class table.
class _Document(ct.Structure):
    _fields_ = [
        ("size", ct.c_size_t),
        ("destroy", ct.CFUNCTYPE(None, ct.c_void_p)),
        ("save_as", ct.CFUNCTYPE(ct.c_int, ct.c_void_p, ct.c_char_p, ct.c_char_p, ct.c_char_p)),
    ]


class _Office(ct.Structure):
    _fields_ = [
        ("size", ct.c_size_t),
        ("destroy", ct.CFUNCTYPE(None, ct.c_void_p)),
        ("load", ct.CFUNCTYPE(ct.POINTER(ct.POINTER(_Document)), ct.c_void_p, ct.c_char_p)),
        ("error", ct.CFUNCTYPE(ct.c_char_p, ct.c_void_p)),
    ]


def _convert(soffice: Path, source: Path, target: Path) -> None:
    program = soffice.resolve().parent
    profile = target.parent / "profile"
    boot = ct.CDLL(str(program / "libmergedlo.so")).libreofficekit_hook_2
    boot.argtypes = (ct.c_char_p, ct.c_char_p)
    boot.restype = ct.POINTER(ct.POINTER(_Office))
    office = boot(bytes(program), profile.as_uri().encode())
    if not office:
        raise RuntimeError(f"Cannot initialize LibreOfficeKit from {program}")
    api = office.contents.contents
    try:
        doc = api.load(office, source.as_uri().encode())
        if not doc:
            raise RuntimeError(api.error(office))
        view = doc.contents.contents
        try:
            if not view.save_as(doc, target.as_uri().encode(), target.suffix[1:].encode(), None):
                raise RuntimeError(api.error(office))
        finally:
            view.destroy(doc)
    finally:
        api.destroy(office)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Internal conversion worker for pptx_preview.py.")
    parser.add_argument("soffice", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args(argv)
    if args.target.suffix not in {".pdf", ".odp"} or args.target.exists():
        parser.error("Use a fresh PDF or ODP staging path.")
    try:
        _convert(args.soffice, args.source.resolve(), args.target.absolute())
    except (AttributeError, OSError, RuntimeError) as exc:
        print(f"LibreOfficeKit conversion failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
