#!/usr/bin/env python3
"""PPT Master - Explicit denominator checks for authored slides

Review labeled ratios against one unambiguous local Markdown table.

Usage:
    Import from svg_quality.checker for canonical authoring.

Examples:
    from svg_quality.source_ratios import read_basis, review_ratios

Dependencies:
    Standard library and the shared diagnostics recorder.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from . import diagnostics

_BASIS = re.compile(
    r'(?:按|以|用)\s*([\u4e00-\u9fffA-Za-z0-9 ]{2,24}?)\s*(?:做|作为|为|作)分母'
    r'|\buse\s+([a-z][a-z0-9 -]{1,30}?)\s+as\s+(?:the\s+)?denominator\b', re.I,
)
_NEGATED = re.compile(r'(?:不要|不能|不得|勿|别|不应|并非|错误示例|\bdo not\b|\bnever\b|\bnot\b)', re.I)
_DIVISOR = re.compile(r'(?:÷|除以|\bdivided by\b)\s*([\w -]{1,32})', re.I)
_SEPARATOR = re.compile(r':?-{3,}:?')
Basis = tuple[str, dict[str, str]]


def _plain(text: str) -> str:
    return unicodedata.normalize('NFKC', text).replace('**', '').replace('`', '').strip().casefold()


def read_basis(project: Path) -> Basis | None:
    """Skip mixed corpora, conflicting instructions and unsupported table formats."""
    sources = project / 'sources'
    if not sources.is_dir() or sources.is_symlink():
        return None
    try:
        paths = list(sources.glob('*.md'))
        if len(paths) != 1 or paths[0].is_symlink() or not paths[0].is_file() or paths[0].stat().st_size > 2_000_000:
            return None
        raw = paths[0].read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        return None
    if '分母' not in raw and 'denominator' not in raw.lower():
        return None
    text = _plain(raw)
    declared = {m[1] or m[2] for m in _BASIS.finditer(text)
                if not _NEGATED.search(text[max(0, m.start() - 8):m.start()])}
    if len(declared) != 1:
        return None
    expected = declared.pop()
    lines = [line.strip() for line in text.splitlines()]
    found = []
    for title, line in zip(lines, lines[1:]):
        if '|' not in title or '|' not in line:
            continue
        columns = [cell.strip() for cell in title.strip('|').split('|')]
        rules = line.strip('|').split('|')
        if (expected in columns and len(columns) == len(rules)
                and all(_SEPARATOR.fullmatch(cell.strip()) for cell in rules)):
            found.append(columns)
    if len(found) != 1:
        return None
    aliases: dict[str, str] = {}
    for header in found[0]:
        # Use only unambiguous abbreviations. Columns counting people and
        # visits, for instance, may share the same stem while measuring different things.
        stem = re.sub(r'(?:人次|[人户件份笔台场项次]数|数量|数)$', '', header)
        for name in (header, header.removesuffix('数'), stem):
            if len(name) >= 2:
                aliases[name] = header if aliases.get(name, header) == header else ''
    return expected, aliases


def review_ratios(blocks: list[str], project: Path, result: dict) -> None:
    """Compare only explicit formula terms that name a column in the same source table."""
    if not any(_DIVISOR.search(block) for block in blocks):
        return
    basis = read_basis(project)
    if basis is None:
        return
    expected, aliases = basis
    for block in blocks:
        text = _plain(block)
        for match in _DIVISOR.finditer(text):
            actual = aliases.get(match[1].strip())
            if not actual or actual == expected or _NEGATED.search(text[:match.start()]):
                continue
            diagnostics.record(
                result, 'warning',
                f'Source denominator "{expected}" differs from "{actual}" in a visible formula. '
                'Recheck the numerator, denominator, value and claim before publication.',
                rule='source_denominator', metrics=dict(expected=expected, displayed=actual),
                fix_hint='Use the stated denominator or distinguish a permitted supplementary comparison.',
            )
            return
