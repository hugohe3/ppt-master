#!/usr/bin/env python3
"""PPT Master - Text Measurement

Measure, wrap, calibrate, or calculate bounds with the SVG checker's width estimator.

Usage:
    python3 scripts/text_measure.py <measure|wrap|box|calibrate> [options]
Examples:
    python3 scripts/text_measure.py measure "Editable text" --size 22
    python3 scripts/text_measure.py calibrate projects/example --outline
Dependencies:
    Standard library and PPT Master sibling modules. Optional fc-match for preview diagnostics.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import re
import subprocess
import sys
import unicodedata
from collections.abc import Sequence
from datetime import datetime, timezone
from functools import cache, partial
from pathlib import Path
from xml.etree import ElementTree as ET


_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio, read_utf8_stdin  # noqa: E402
from font_assets import fontconfig_env  # noqa: E402
from font_resolver import face_has_real_weight, resolve_font_face  # noqa: E402
from project_specs import parse_markdown_artifact, parse_spec_lock  # noqa: E402
from svg_to_pptx.drawingml.elements import (  # noqa: E402
    _monospace_advance_em, estimate_single_line_text_frame_width,
)
from svg_to_pptx.drawingml.text_baseline import font_vertical_metrics  # noqa: E402
from svg_to_pptx.drawingml.text_properties import parse_project_font_weight  # noqa: E402
from svg_to_pptx.drawingml.utils import (  # noqa: E402
    get_font_advances,
    is_cjk_char,
    parse_font_family,
    split_project_text_clusters,
)


# Optical alignment estimates ink below the baseline. Frame checks keep the full descent.
FRAME_ASCENT_EM = 0.85
FRAME_DESCENT_EM = 0.35
VISUAL_DESCENT_EM = 0.10

_CLOSING_PUNCTUATION = frozenset(',.;:!?)]}、，。；：！？）》」』】”’،؛؟')
_OPENING_PUNCTUATION = frozenset('([{（《「『【“‘')
# Japanese line-start prohibitions beyond punctuation: small kana, the long
# vowel mark, iteration marks, and the middle dot never open a line.
_NO_LINE_START = _CLOSING_PUNCTUATION | frozenset(
    'ぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶㇰㇱㇲㇳㇴㇵㇶㇷㇸㇹㇺㇻㇼㇽㇾㇿ'
    'ー々ゝゞヽヾ・'
)
_DIRECTIONAL_MARKS = frozenset('\u061c\u200e\u200f')
_PREFERRED_BREAK_PUNCTUATION = frozenset('，。；：')
# A CJK clause break is preferred over the greedy break only while it keeps
# this share of the greedy line; below it the punctuation break would leave a
# visibly short line, so the greedy fill wins.
_PREFERRED_BREAK_MIN_FILL = 0.75
# Each of these characters is exactly one full-width cluster in the shared
# estimator. Exclude half-width forms, combining marks and context-sensitive quotes.
_FULL_WIDTH_LINE_RE = re.compile(r'[\u4e00-\u9fff，。；：、！？（）]+')
# Explicit non-breaking spaces (UAX #14 GL) stay verbatim and glue adjacent
# units instead of collapsing into ordinary breakable ASCII spaces.
_NON_BREAKING_SPACES = frozenset('\u00a0\u2007\u202f')
_BREAKABLE_SPACE_RE = re.compile(r'[^\S\u00a0\u2007\u202f]+')
# Characters that remain standalone break opportunities even inside a
# space-delimited run (soft hyphen, zero-width space, em-dash).
_STANDALONE_BREAK_CHARS = frozenset('\u00ad\u200b\u2014')
_WEIGHTS = ('normal', 'bold', '100', '200', '300', '400', '500', '600', '700', '800', '900')
_BOLD_WEIGHTS = frozenset(weight for weight in _WEIGHTS if parse_project_font_weight(weight).value)
_ROLE_METAVAR = 'NAME:FAMILY:SIZE[:WEIGHT]'
_CALIBRATION_CJK_SAMPLE = '天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往'
_CALIBRATION_LATIN_SAMPLE = 'Clear Slides Make Big Ideas Easy to See.'
_CALIBRATION_CAPS_SAMPLE = 'CLEAR SLIDES MAKE BIG IDEAS EASY TO SEE.'
_CALIBRATION_DIGITS_SAMPLE = '0123456789'
# A source line: dataset ids, years, brackets and caps mixed into prose.
_CALIBRATION_CITATION_SAMPLE = 'NYC DOE, dataset sgsi-66kk (2018-19 to 2022-23), v2.1'
_CORE_CALIBRATION_ROLES = ('body', 'title', 'subtitle', 'annotation')
# Scripts the CJK/Latin columns do not describe; a rate column is added for
# each one the planned outline (or --sample) actually uses.
_SCRIPT_RATE_LABELS = {
    'THAI': 'Thai', 'LAO': 'Lao', 'KHMER': 'Khmer', 'MYANMAR': 'Myanmar',
    'TIBETAN': 'Tibetan', 'DEVANAGARI': 'Devanagari', 'BENGALI': 'Bengali',
    'GURMUKHI': 'Gurmukhi', 'GUJARATI': 'Gujarati', 'TAMIL': 'Tamil',
    'TELUGU': 'Telugu', 'KANNADA': 'Kannada', 'MALAYALAM': 'Malayalam',
    'SINHALA': 'Sinhala', 'ARABIC': 'Arabic', 'HEBREW': 'Hebrew',
    'CYRILLIC': 'Cyrillic', 'GREEK': 'Greek', 'ARMENIAN': 'Armenian',
    'GEORGIAN': 'Georgian', 'ETHIOPIC': 'Ethiopic',
}
_SCRIPT_SAMPLE_MIN_CLUSTERS = 12
_SCRIPT_SAMPLE_MAX_CLUSTERS = 40


def _cluster_script(cluster: str) -> str | None:
    """Return the rate label of a grapheme cluster's base letter, if any."""
    for ch in cluster:
        if unicodedata.category(ch)[0] not in {'L', 'N'}:
            continue
        prefix = unicodedata.name(ch, '').split(' ', 1)[0]
        return _SCRIPT_RATE_LABELS.get(prefix)
    return None


def _script_rate_samples(texts: list[str]) -> dict[str, str]:
    """Collect one measurement sample per script used by the planned text."""
    clusters_by_script: dict[str, list[str]] = {}
    for text in texts:
        for cluster in split_project_text_clusters(text):
            label = _cluster_script(cluster)
            if label is not None:
                clusters_by_script.setdefault(label, []).append(cluster)
    return {
        label: ''.join(clusters[:_SCRIPT_SAMPLE_MAX_CLUSTERS])
        for label, clusters in clusters_by_script.items()
        if len(clusters) >= _SCRIPT_SAMPLE_MIN_CLUSTERS
    }
_SLIDE_HEADING_RE = re.compile(
    r'^#{3,6}[ \t]+Slide[ \t]+([0-9]+|NN)\b.*$',
    flags=re.IGNORECASE | re.MULTILINE,
)
_OUTLINE_FIELD_RE = re.compile(
    r'^(?P<indent>[ \t]*)-[ \t]+(?:\*\*)?'
    r'(?P<label>Title|Core message|Content)(?:\*\*)?[ \t]*:[ \t]*(?P<value>.*)$',
    flags=re.IGNORECASE,
)
_OUTLINE_DATA_LINE_RE = re.compile(
    r'^(?P<indent>[ \t]*)-[ \t]+(?:\*\*)?[^:\n*]+?(?:\*\*)?[ \t]*:',
)


def _bounded_float(value: str, *, minimum: float | None = None, strict: bool = False) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise argparse.ArgumentTypeError('must be a finite number')
    if minimum is not None and (number < minimum or strict and number == minimum):
        relation = 'greater than' if strict else 'at least'
        raise argparse.ArgumentTypeError(f'must be {relation} {minimum:g}')
    return number


_positive_float = partial(_bounded_float, minimum=0.0, strict=True)
_nonnegative_float = partial(_bounded_float, minimum=0.0)


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('must be at least 1')
    return number


def _format_number(value: float) -> str:
    rounded = round(value, 2)
    return '0' if rounded == 0 else f'{rounded:.2f}'.rstrip('0').rstrip('.')


def measure_text(
    text: str, *, size: float, family: str = 'Calibri',
    weight: str = 'normal', letter_spacing: float = 0.0,
    include_headroom: bool = True,
) -> float:
    """Measure one line with the checker-owned DrawingML estimator."""
    run = dict(
        text=text, font_size=size, font_family=family,
        font_weight=weight, font_style='normal', letter_spacing=letter_spacing,
    )
    return estimate_single_line_text_frame_width(
        [run],
        include_headroom=include_headroom,
    )


# Scripts written without spaces between words; everything else that is a
# letter or digit (Latin, Cyrillic, Greek, Arabic, Hebrew, Devanagari, ...)
# forms words that only break at spaces.
_UNSPACED_SCRIPT_PREFIXES = ('THAI ', 'LAO ', 'KHMER ', 'MYANMAR ', 'TIBETAN ')


def _is_hangul_cluster(cluster: str) -> bool:
    """Return whether a rendered cluster is a Hangul syllable or jamo."""
    return any(
        '\uac00' <= ch <= '\ud7a3' or '\u1100' <= ch <= '\u11ff' or '\u3130' <= ch <= '\u318f'
        for ch in cluster
    )


def _normalize_wrap_whitespace(text: str) -> str:
    """Collapse ordinary whitespace while keeping explicit non-breaking spaces verbatim."""
    return _BREAKABLE_SPACE_RE.sub(' ', text).strip(' ')


def _is_non_breaking_space_cluster(cluster: str) -> bool:
    """Return whether a cluster is based on an explicit non-breaking space."""
    return bool(cluster) and cluster[0] in _NON_BREAKING_SPACES


def _is_unspaced_cluster(cluster: str) -> bool:
    """Return whether a cluster breaks without inter-word spaces (CJK, Kana, Thai, etc.)."""
    if _is_hangul_cluster(cluster):
        return False
    for ch in cluster:
        if ch in _STANDALONE_BREAK_CHARS:
            return True
        if unicodedata.category(ch) in {'Mn', 'Mc', 'Me', 'Cf'}:
            continue
        if ch.isdigit() or unicodedata.category(ch) == 'Sc':
            return False
        if unicodedata.east_asian_width(ch) in {'W', 'F'}:
            return True
        if unicodedata.name(ch, '').startswith(_UNSPACED_SCRIPT_PREFIXES):
            return True
        return False
    return False


def _first_base_char(text: str) -> str:
    """Return the first non-combining, non-format character in text, or ''."""
    for ch in text:
        if unicodedata.category(ch) not in {'Mn', 'Mc', 'Me', 'Cf'}:
            return ch
    return ''


def _last_base_char(text: str) -> str:
    """Return the last non-combining, non-format character in text, or ''."""
    for ch in reversed(text):
        if unicodedata.category(ch) not in {'Mn', 'Mc', 'Me', 'Cf'}:
            return ch
    return ''


def _lexical_units(text: str, *, preserve_space: bool = False) -> list[str]:
    """Split a paragraph while keeping space-delimited runs atomic and unspaced scripts breakable."""
    text = re.sub(r'[\t\r\n]', ' ', text) if preserve_space else _normalize_wrap_whitespace(text)
    clusters = split_project_text_clusters(text)
    units: list[str] = []
    pending_spaces = 0
    index = 0
    while index < len(clusters):
        cluster = clusters[index]
        if cluster == ' ':
            pending_spaces += 1
            index += 1
            continue

        end = index + 1
        if not _is_non_breaking_space_cluster(cluster) and not _is_unspaced_cluster(cluster):
            while end < len(clusters):
                next_cluster = clusters[end]
                if (
                    next_cluster == ' '
                    or next_cluster.startswith(' ')
                    or _is_non_breaking_space_cluster(next_cluster)
                    or _is_unspaced_cluster(next_cluster)
                    or (
                        _last_base_char(clusters[end - 1]) in _CLOSING_PUNCTUATION
                        and _first_base_char(next_cluster) in _OPENING_PUNCTUATION
                    )
                ):
                    break
                end += 1

        units.append(' ' * pending_spaces + ''.join(clusters[index:end]))
        pending_spaces = 0
        index = end
    if units and pending_spaces:
        units[-1] += ' ' * pending_spaces
    return units


def _protected_units(text: str, *, preserve_space: bool = False) -> list[str]:
    units = _lexical_units(text, preserve_space=preserve_space)
    groups: list[list[str]] = []
    last_visible: list[str] = []
    prev_glues_right = False
    for unit in units:
        has_breakable_space = unit.startswith(' ')
        content = unit.lstrip(' ')
        is_nbsp_unit = _is_non_breaking_space_cluster(content)
        is_dir_mark = content in _DIRECTIONAL_MARKS
        first_visible = '' if is_nbsp_unit else _first_base_char(content)
        visible_char = '' if is_nbsp_unit else _last_base_char(content)
        glues_right = is_nbsp_unit
        if groups and first_visible in _NO_LINE_START:
            target = len(groups) - 1
            while target > 0 and not last_visible[target]:
                target -= 1
            if target < len(groups) - 1:
                for group in groups[target + 1:]:
                    groups[target].extend(group)
                del groups[target + 1:]
                del last_visible[target + 1:]
            groups[-1].append(unit)
            if visible_char:
                last_visible[-1] = visible_char
        elif groups and (
            last_visible[-1] in _OPENING_PUNCTUATION
            or (
                not has_breakable_space
                and (is_nbsp_unit or is_dir_mark or prev_glues_right)
            )
        ):
            groups[-1].append(unit)
            if visible_char:
                last_visible[-1] = visible_char
            if is_dir_mark and prev_glues_right:
                glues_right = True
        else:
            groups.append([unit])
            last_visible.append(visible_char)
            if is_dir_mark:
                glues_right = True
        prev_glues_right = glues_right
    return [''.join(parts) for parts in groups]


def _joined_units(units: list[str], start: int, end: int) -> str:
    # Drop only spaces consumed by a soft break, never preserved indentation.
    line = ''.join(units[start:end])
    return line.lstrip(' ') if start else line


def _preferred_break_after(text: str) -> bool:
    for ch in reversed(text):
        if (
            ch == ' '
            or ch in _NON_BREAKING_SPACES
            or unicodedata.category(ch) in {'Mn', 'Mc', 'Me', 'Cf'}
            or (
                ch in _CLOSING_PUNCTUATION
                and ch not in _PREFERRED_BREAK_PUNCTUATION
            )
        ):
            continue
        return ch in _PREFERRED_BREAK_PUNCTUATION
    return False


def wrap_text(
    text: str, *, size: float, max_width: float, family: str = 'Calibri',
    weight: str = 'normal', letter_spacing: float = 0.0,
    include_headroom: bool = True,
) -> tuple[list[str], list[float], list[tuple[str, float]]]:
    """Greedily wrap text and return lines, widths, and oversized units."""
    return wrap_text_with_joins(
        text, size=size, max_width=max_width, family=family, weight=weight,
        letter_spacing=letter_spacing, include_headroom=include_headroom,
    )[:3]


def wrap_text_with_joins(
    text: str, *, size: float, max_width: float, balance_short_cjk: bool = False, **style: str | float,
) -> tuple[list[str], list[float], list[tuple[str, float]], list[bool]]:
    """Also report whether each soft wrap consumed a space before the next line."""
    lines, widths, oversized, joins = [], [], [], []
    units = _protected_units(text)
    wrapped = _wrap_units(
        units, max_width, lambda _, s: measure_text(s, size=size, **style), uniform_style=True,
        balance_short_cjk=balance_short_cjk,
    )
    for start, line, width in wrapped:
        lines.append(line)
        widths.append(width)
        if start:
            joins.append(units[start].startswith(' '))
        if line and width > max_width:
            oversized.append((line, width))
    return lines, widths, oversized, joins


def write_wrapped_text(
    text: ET.Element, lines: list[str], joins: Sequence[bool | None], dy: str,
) -> None:
    """Write positioned rows. None marks an authored break between paragraphs."""
    text.text = lines[0]
    for line, join in zip(lines[1:], joins, strict=True):
        span = ET.SubElement(text, "tspan", x=text.attrib["x"], dy=dy)
        if join is None:
            span.set("data-paragraph-soft-break", "0")
            span.set("data-paragraph-line-break", "1")
        else:
            span.set("data-paragraph-join-space", str(int(join)))
        span.text = line


def cjk_orphan_length(previous: str, tail: str, *, display_title: bool = False) -> int:
    """Return the length of a stranded Han ending, excluding surrounding punctuation."""
    if not previous or not tail or tail[0] in '·•●▪■◆◇◦‣-–—' or previous[-1] in '。！？；：.?!;:':
        return 0
    core = tail.strip(' \t\r\n。！？；：、，.?!,;:"\'“”‘’（）()【】[]〔〕《》〈〉「」『』—–-·…')
    if not re.fullmatch(r'[\u4e00-\u9fff]{1,2}', core) or not re.search(r'[\u4e00-\u9fff]', previous):
        return 0
    minimum = 12 if len(core) == 2 else (4 if display_title else 8)
    return len(core) if len(''.join(previous.split())) >= minimum else 0


def _wrap_units(units, max_width, measure, *, uniform_style=False, balance_short_cjk=False):
    """Yield the start unit, text and measured width, preserving oversized units intact."""
    if not units:
        yield 0, '', 0.0
        return

    # With one style, equal-length full-width lines have identical advances,
    # tracking and headroom. Other lines need the exact text. Avoid retaining
    # long prefixes when the wrapping width is effectively unbounded.
    widths: dict[int | str, float] = {}

    def candidate_width(start, line):
        if not uniform_style or len(line) > 256:
            return measure(start, line)
        key = len(line) if _FULL_WIDTH_LINE_RE.fullmatch(line) else line
        if key not in widths:
            widths[key] = measure(start, line)
        return widths[key]

    @cache
    def fit(start):
        """Measure each visited start once, including any lookahead by the clause rule."""
        end = start
        width = 0.0
        preferred = None
        while end < len(units):
            candidate = _joined_units(units, start, end + 1)
            measured = candidate_width(start, candidate)
            if measured > max_width:
                if end == start:
                    return start + 1, measured, None
                return end, width, preferred
            end += 1
            width = measured
            if _preferred_break_after(candidate):
                preferred = end, width
        return end, width, None

    # Follow only greedy edges. A later clause break must pass the same check,
    # so several individually attractive breaks cannot add a line together.
    remaining = {len(units): 0}

    def greedy_lines(start):
        path = []
        while start not in remaining:
            path.append(start)
            start = fit(start)[0]
        count = remaining[start]
        for index in reversed(path):
            count += 1
            remaining[index] = count
        return count

    start = 0
    while start < len(units):
        end, width, preferred = fit(start)
        if preferred is not None:
            preferred_end, preferred_width = preferred
            if (
                preferred_end < end
                and preferred_width >= width * _PREFERRED_BREAK_MIN_FILL - 1e-6
                and greedy_lines(preferred_end) <= greedy_lines(end)
            ):
                end, width = preferred
        line = _joined_units(units, start, end)
        # Rebalance only the final automatic break. Move whole Han units and
        # remeasure both sides with their actual styles, never adding a line.
        if 0 < len(units) - end <= 2 and width <= max_width:
            orphan = cjk_orphan_length(line, _joined_units(units, end, len(units)))
            split = end - (3 - orphan)
            if orphan and split > start and all(re.fullmatch(r'[\u4e00-\u9fff]', u) for u in units[split:end]):
                shorter = _joined_units(units, start, split)
                measured = candidate_width(start, shorter)
                if (width * _PREFERRED_BREAK_MIN_FILL - 1e-6 <= measured <= max_width
                        and fit(split)[0] == len(units)):
                    line, width, end = shorter, measured, split
            # Narrow table cells may have too little text for the prose rule.
            # Keep at least two protected units on each side of the break.
            if (balance_short_cjk and end == len(units) - 1 and end - start >= 3
                    and all(re.fullmatch(r'[\u4e00-\u9fff]', u.lstrip(' ')) for u in units[-2:])
                    and fit(end - 1)[0] == len(units)):
                shorter = _joined_units(units, start, end - 1)
                measured = candidate_width(start, shorter)
                if measured <= max_width:
                    line, width, end = shorter, measured, end - 1
        yield start, line, width
        start = end


def _validate_unbreakable_width(line, runs, max_width):
    """Reject a protected unit only when its unpadded advance clearly exceeds the box."""
    raw = estimate_single_line_text_frame_width(runs, include_headroom=False)
    if raw > max_width + max(1.0, 0.05 * max_width):
        token = line if len(line) <= 60 else line[:57] + '...'
        raise ValueError(
            f'Unbreakable token {token!r} requires {raw:.2f}px without headroom, '
            f'but only {max_width:.2f}px is available (overflow {raw - max_width:.2f}px). '
            'Widen the text box or reflow the content with an explicit break.'
        )


def _render_wrapped_svg(
    lines: list[str], *, x: float, dy: float, y: float | None, joins: list[bool] | None = None,
) -> str:
    escaped = [html.escape(line, quote=False) for line in lines]
    position = f'x="{_format_number(x)}" dy="{_format_number(dy)}"'
    parts = [escaped[0]]
    for index, line in enumerate(escaped[1:]):
        join = f' data-paragraph-join-space="{int(joins[index])}"' if joins is not None else ''
        parts.append(f'<tspan {position}{join}>{line}</tspan>')
    inner = ''.join(parts)
    return inner if y is None else (
        f'<text x="{_format_number(x)}" y="{_format_number(y)}">{inner}</text>'
    )


def text_box(
    *, x: float, baseline_y: float, size: float, lines: int, dy: float,
    width: float, anchor: str,
) -> dict[str, float]:
    """Calculate the module bounds for a positioned text block."""
    left = x - width / 2 if anchor == 'middle' else x - width if anchor == 'end' else x
    top = baseline_y - FRAME_ASCENT_EM * size
    bottom = baseline_y + (lines - 1) * dy + FRAME_DESCENT_EM * size
    return dict(x=left, y=top, width=width, height=bottom - top, top=top, bottom=bottom)


def _role_argument(value: str) -> tuple[str, str, float, str]:
    parts = value.split(':')
    if len(parts) not in (3, 4):
        raise argparse.ArgumentTypeError(f'expected {_ROLE_METAVAR}')
    name, family, raw_size = parts[:3]
    weight = parts[3].strip().casefold() if len(parts) == 4 else 'normal'
    if weight not in _WEIGHTS:
        raise argparse.ArgumentTypeError(f'invalid WEIGHT {weight!r}, choose from {", ".join(_WEIGHTS)}')
    name, family = name.strip().casefold(), family.strip()
    if not name or not family:
        raise argparse.ArgumentTypeError('expected non-empty NAME and FAMILY')
    try:
        size = _positive_float(raw_size)
    except (argparse.ArgumentTypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError('SIZE must be a positive finite number') from exc
    return name, family, size, weight


def _ordered_roles(roles: dict[str, tuple[str, float]]) -> list[tuple[str, str, float]]:
    names = [name for name in _CORE_CALIBRATION_ROLES if name in roles]
    names.extend(sorted(set(roles) - set(names)))
    return [(name, *roles[name]) for name in names]


def _roles_from_spec_lock(
    lock_path: Path,
    fallbacks: dict[str, str] | None = None,
    weights: dict[str, str] | None = None,
) -> dict[str, tuple[str, float]]:
    lock = parse_spec_lock(lock_path, report_duplicate_fields=True)
    typography = next(
        (
            fields
            for heading, fields in lock.items()
            if heading.strip().casefold() == 'typography'
        ),
        {},
    )
    rows = {
        str(key).strip().casefold(): str(value).strip()
        for key, value in typography.items()
    }
    roles: dict[str, tuple[str, float]] = {}
    for role, raw_size in rows.items():
        if role == 'font_family' or role.endswith('_family'):
            continue
        try:
            size = _positive_float(raw_size)
        except (argparse.ArgumentTypeError, ValueError) as exc:
            raise ValueError(
                f'spec_lock.md typography role {role!r} has invalid size {raw_size!r}'
            ) from exc
        family = rows.get(f'{role}_family', '')
        if not family:
            display_role = (
                'title' in role
                or 'numeral' in role
                or role in {'cover', 'chapter'}
            )
            fallback = 'title_family' if display_role else 'body_family'
            family = rows.get(fallback, '') or rows.get('font_family', '')
            if family and fallbacks is not None:
                fallbacks[role] = fallback
        # Size-only locks leave the face open until an explicit --role is supplied.
        if family:
            roles[role] = (family, size)
    return roles


def _clean_planned_line(raw: str) -> str:
    text = re.sub(r'^(?:[-*+]|\d+[.)])[ \t]+', '', raw.strip())
    if not text or re.fullmatch(r'[|:\- \t]+', text):
        return ''
    text = re.sub(r'!\[([^]]*)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'\[([^]]+)\]\([^)]*\)', r'\1', text)
    text = text.replace('**', '').replace('__', '').replace('`', '')
    return ' '.join(text.split())


_JOINED_BLOCK_SEPARATOR_RE = re.compile(r'\s+[·•|/]\s+|；|;(?=\s|[^\x00-\x7f])')


def _split_joined_blocks(text: str) -> list[str]:
    """Split one outline value joined by spaced separators into planned lines.

    A brief-depth Content field lists a page's blocks as ``A · B · C`` or
    ``A；B；C`` on one line; each block is a planned line, not the whole list.
    Unspaced ``·`` inside a name (``让·努维尔``) is left alone.
    """
    parts = [part.strip() for part in _JOINED_BLOCK_SEPARATOR_RE.split(text)]
    return [part for part in parts if part]


def _slide_id(token: str) -> str:
    return 'PNN' if token.upper() == 'NN' else f'P{int(token):02d}'


def _outline_candidates(
    design_path: Path,
    role_names: set[str],
) -> dict[str, list[tuple[str, str]]]:
    candidates = {name: [] for name in role_names}
    if not design_path.is_file():
        return candidates
    from project_management.spec_blocks import is_reference_heading, outline_mode

    raw_text = design_path.read_text(encoding='utf-8-sig')
    if outline_mode(raw_text) == 'unrestricted':
        return candidates
    sections = parse_markdown_artifact(design_path)
    outline_sec = next(
        (
            section
            for section in sections
            if re.match(
                r'^IX\.[ \t]+Content Outline\b',
                str(section.get('heading', '')),
                flags=re.IGNORECASE,
            )
        ),
        None,
    )
    if outline_sec is None or is_reference_heading(str(outline_sec.get('heading', ''))):
        return candidates
    outline = str(outline_sec.get('body', ''))
    slide_matches = list(_SLIDE_HEADING_RE.finditer(outline))
    for slide_index, slide_match in enumerate(slide_matches):
        block_end = (
            slide_matches[slide_index + 1].start()
            if slide_index + 1 < len(slide_matches)
            else len(outline)
        )
        slide = _slide_id(slide_match.group(1))
        lines = outline[slide_match.end():block_end].splitlines()
        field_matches = [match for line in lines if (match := _OUTLINE_FIELD_RE.match(line))]
        if not field_matches:
            continue
        base_indent = min(len(match.group('indent').expandtabs()) for match in field_matches)
        line_index = 0
        while line_index < len(lines):
            field_match = _OUTLINE_FIELD_RE.match(lines[line_index])
            if (
                field_match is None
                or len(field_match.group('indent').expandtabs()) != base_indent
            ):
                line_index += 1
                continue
            label = field_match.group('label').casefold()
            value = _clean_planned_line(field_match.group('value'))
            if label == 'title':
                if value and 'title' in candidates:
                    candidates['title'].extend(
                        (slide, part) for part in _split_joined_blocks(value)
                    )
                line_index += 1
                continue
            if label == 'core message':
                role = 'subtitle' if 'subtitle' in candidates else 'body'
                if value and role in candidates:
                    candidates[role].extend(
                        (slide, part) for part in _split_joined_blocks(value)
                    )
                line_index += 1
                continue

            content_lines = _split_joined_blocks(value) if value else []
            next_index = line_index + 1
            while next_index < len(lines):
                next_field = _OUTLINE_DATA_LINE_RE.match(lines[next_index])
                if (
                    next_field is not None
                    and len(next_field.group('indent').expandtabs()) <= base_indent
                ):
                    break
                planned_line = _clean_planned_line(lines[next_index])
                if planned_line:
                    content_lines.extend(_split_joined_blocks(planned_line))
                next_index += 1
            if 'body' in candidates:
                candidates['body'].extend((slide, text) for text in content_lines)
            line_index = next_index
    return candidates


def _truncate_planned_line(text: str, limit: int = 40) -> str:
    clusters = split_project_text_clusters(text)
    return text if len(clusters) <= limit else ''.join(clusters[:limit - 1]) + '…'


def _longest_planned_lines(
    project_path: Path,
    roles: list[tuple[str, str, float]],
    weights: dict[str, str] | None = None,
) -> dict[str, dict[str, object] | None]:
    weights = weights or {}
    candidates = _outline_candidates(
        project_path / 'design_spec.md',
        {name for name, _family, _size in roles},
    )
    longest: dict[str, dict[str, object] | None] = {}
    for name, family, size in roles:
        best: tuple[float, str, str] | None = None
        for slide, planned_line in candidates[name]:
            width = measure_text(
                planned_line, size=size, family=family,
                weight=weights.get(name, 'normal'),
            )
            if best is None or width > best[0]:
                best = (width, slide, planned_line)
        longest[name] = None if best is None else {
            'px': round(best[0], 1),
            'slide': best[1],
            'text': _truncate_planned_line(best[2]),
        }
    return longest


def _calibration_payload(
    roles: list[tuple[str, str, float]],
    *,
    project_path: Path,
    source: str,
    include_outline: bool,
    weights: dict[str, str] | None = None,
    samples: list[str] | None = None,
    previous_samples: dict[str, str] | None = None,
) -> dict[str, object]:
    weights = weights or {}
    longest = (
        _longest_planned_lines(project_path, roles, weights)
        if include_outline
        else {name: None for name, _family, _size in roles}
    )
    planned_texts = list(samples or [])
    outline_candidates = _outline_candidates(
        project_path / 'design_spec.md',
        {name for name, _family, _size in roles},
    )
    planned_texts.extend(text for rows in outline_candidates.values() for _slide, text in rows)
    script_samples = _script_rate_samples(planned_texts)
    # Retained rates refer to these exact samples; new roles use them too.
    script_samples.update(previous_samples or {})
    cjk_length = len(split_project_text_clusters(_CALIBRATION_CJK_SAMPLE))
    latin_length = len(split_project_text_clusters(_CALIBRATION_LATIN_SAMPLE))
    digits_length = len(split_project_text_clusters(_CALIBRATION_DIGITS_SAMPLE))
    citation_length = len(split_project_text_clusters(_CALIBRATION_CITATION_SAMPLE))
    role_rows = {}
    for name, family, size in roles:
        weight = weights.get(name, 'normal')
        style = dict(size=size, family=family, weight=weight)
        cjk_width = measure_text(_CALIBRATION_CJK_SAMPLE, **style)
        latin_width = measure_text(_CALIBRATION_LATIN_SAMPLE, **style)
        caps_width = measure_text(_CALIBRATION_CAPS_SAMPLE, **style)
        digits_width = measure_text(_CALIBRATION_DIGITS_SAMPLE, **style)
        citation_width = measure_text(_CALIBRATION_CITATION_SAMPLE, **style)
        role_rows[name] = {
            'family': family,
            'size': size,
            'weight': weight,
            'cjk_chars_per_100px': round(100.0 * cjk_length / cjk_width, 1),
            'latin_chars_per_100px': round(100.0 * latin_length / latin_width, 1),
            'caps_chars_per_100px': round(100.0 * latin_length / caps_width, 1),
            'digits_chars_per_100px': round(100.0 * digits_length / digits_width, 1),
            'citation_chars_per_100px': round(100.0 * citation_length / citation_width, 1),
            'script_clusters_per_100px': {
                label: round(
                    100.0 * len(split_project_text_clusters(sample))
                    / measure_text(sample, **style),
                    1,
                )
                for label, sample in script_samples.items()
            },
            'longest_planned_line': longest[name],
        }
    return {
        'roles': role_rows,
        'script_samples': script_samples,
        'source': source,
        'generated_at': datetime.now(timezone.utc)
        .isoformat(timespec='seconds')
        .replace('+00:00', 'Z'),
    }


def _preview_face(
    target: str,
    weight: str,
    characters: set[str],
    *,
    env: dict[str, str] | None = None,
) -> dict:
    """Check the matched face's own coverage before any glyph fallback."""
    pattern = target + (':weight=bold' if weight in _BOLD_WEIGHTS else '')
    face = resolve_font_face(target)
    expected = {target.casefold()}
    if face.catalog_id and face.family != face.base_family:
        # Fontconfig maps standalone named-weight families back to the base family.
        expected.add(face.base_family.casefold())
    try:
        kwargs = {'env': env} if env is not None else {}
        result = subprocess.run(
            ['fc-match', '-f', '%{family}\n%{charset}', '--', pattern],
            capture_output=True, check=True, timeout=3, encoding='utf-8',
            **kwargs,
        )
        families, charset = result.stdout.split('\n', 1)
        if not families or not charset.strip():
            raise ValueError('incomplete fc-match output')
        aliases = families.split(',')
        matched = next((f for f in aliases if f.casefold() in expected), None)
        missing = set(characters)
        for item in charset.split():
            if not missing:
                break
            first, _, last = item.partition('-')
            start, end = int(first, 16), int(last or first, 16)
            missing = {ch for ch in missing if not start <= ord(ch) <= end}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {'preview': None, 'substituted': None, 'missing_glyphs': None}
    return {
        'preview': matched or aliases[0],
        'substituted': matched is None,
        'missing_glyphs': sorted(missing),
    }


def _digit_diagnostics(family: str, weight: str, target: str) -> dict:
    """Keep proportional widths separate from known old-style figure shapes."""
    fixed = _monospace_advance_em({'font_family': family})
    advances = get_font_advances(family, weight)
    if fixed is not None:
        source, widths = 'fixed-pitch', [fixed]
    elif advances:
        source = 'bundled'
        widths = sorted({advances[d] for d in _CALIBRATION_DIGITS_SAMPLE})
    else:
        source, widths = 'heuristic', []
    return {
        'advance_source': source,
        'digit_widths_em': widths,
        'old_style_numerals': target.casefold() == 'georgia',
    }


def _font_diagnostics(roles: dict, samples: list[str]) -> list[dict]:
    """Report local preview separately from deterministic target metrics."""
    characters = {ch for sample in samples for ch in sample if ch.isprintable() and not ch.isspace()}
    east_asian = {ch for ch in characters if is_cjk_char(ch)}
    previews = {}
    diagnostics = []
    with fontconfig_env() as env:
        fc_env = env if env.get('FONTCONFIG_FILE') != os.environ.get('FONTCONFIG_FILE') else None
        for name, row in roles.items():
            family, weight = row['family'], row.get('weight', 'normal')
            fonts = parse_font_family(family, row.get('language'))
            samples_by_slot = {'latin': characters}
            if row.get('slots'):
                # Quick verification records painted slots without persisting slide text.
                samples_by_slot = {slot: set() for slot in row['slots']}
            elif east_asian and fonts['ea'] != fonts['latin']:
                samples_by_slot = {'latin': characters - east_asian, 'ea': east_asian}
            for slot, chars in samples_by_slot.items():
                target = fonts[slot]
                key = target, weight, frozenset(chars)
                if key not in previews:
                    previews[key] = _preview_face(target, weight, chars, env=fc_env)
                info = dict(role=name, slot=slot, target=target, weight=weight, **previews[key])
                face = resolve_font_face(target)
                if face.catalog_id:
                    info['availability'] = face.availability
                    info['real_bold'] = face_has_real_weight(face, 700)
                metrics = font_vertical_metrics(target, weight)
                if metrics:
                    info['vertical_metrics'] = {
                        'units_per_em': metrics['units_per_em'],
                        'ascent': metrics['hhea'][0], 'descent': metrics['hhea'][1],
                        'win_ascent': metrics['win'][0], 'win_descent': metrics['win'][1],
                    }
                if slot == 'latin':
                    info.update(_digit_diagnostics(family, weight, target))
                diagnostics.append(info)
    return diagnostics


def _format_font_diagnostic(info: dict) -> str:
    preview = info['preview'] or 'unavailable'
    parts = [
        f"[FONT] {info['role']} {info['slot']} ({info['weight']})",
        f"target={info['target']}", f"fc-match preview={preview}",
    ]
    if 'availability' in info:
        parts.append(f"availability={info['availability']}")
        if info['weight'] in _BOLD_WEIGHTS and not info['real_bold']:
            parts.append('no cataloged 700 face')
    if info['substituted']:
        parts.append('WARNING: local font substitution')
    if info['missing_glyphs']:
        glyphs = info['missing_glyphs']
        missing = ' '.join(f'{ch} (U+{ord(ch):04X})' for ch in glyphs[:12])
        if len(glyphs) > 12:
            missing += f' and {len(glyphs) - 12} more'
        parts.append(f'WARNING: missing preview glyphs: {missing}')
    if 'advance_source' in info:
        parts.append(f"advances={info['advance_source']}")
        widths = info['digit_widths_em']
        if len(widths) == 1:
            parts.append(f'tabular digits 0–9: {widths[0]:.3f}em')
        elif widths:
            parts.append(f'WARNING: digits 0–9 have {len(widths)} widths ({widths[0]:.3f}–{widths[-1]:.3f}em)')
        else:
            parts.append('digit widths unknown')
        if info['old_style_numerals']:
            parts.append('WARNING: old-style numerals have varying heights')
    return ' | '.join(parts)


def _fallback_notes(
    roles: dict[str, tuple[str, float]],
    fallbacks: dict[str, str],
) -> list[str]:
    """Flag display-sized roles that inherited body_family by default."""
    body = roles.get('body')
    if body is None:
        return []
    notes = []
    for role, fallback in sorted(fallbacks.items()):
        size = roles[role][1]
        if fallback == 'body_family' and size >= 2 * body[1]:
            notes.append(
                f'role {role} ({_format_number(size)}px, at least twice body) has '
                f'no {role}_family and uses body_family; declare {role}_family '
                'if it is display type'
            )
    return notes


def _render_calibration_table(payload: dict[str, object], *, include_outline: bool) -> str:
    role_rows = payload['roles']
    assert isinstance(role_rows, dict)
    headers = ['role', 'family', 'size', 'CJK ≈chars/100px', 'Latin ≈chars/100px', 'CAPS ≈chars/100px', 'DIGITS ≈chars/100px', 'CITE ≈chars/100px']
    script_labels = sorted(
        set(payload.get('script_samples') or {})
        | {label for row in role_rows.values() for label in row.get('script_clusters_per_100px', {})}
    )
    headers.extend(f'{label} ≈clusters/100px' for label in script_labels)
    if include_outline:
        headers.append('longest planned line (px, slide, text)')
    lines = [
        f'[CALIBRATION] roles: {len(role_rows)} | source: {payload["source"]}',
        ' | '.join(headers),
        ' | '.join('---' for _header in headers),
    ]
    for name, raw_row in role_rows.items():
        assert isinstance(raw_row, dict)
        row = [
            name,
            str(raw_row['family']),
            _format_number(float(raw_row['size'])),
            f'{raw_row["cjk_chars_per_100px"]:.1f}',
            f'{raw_row["latin_chars_per_100px"]:.1f}',
            f'{raw_row["caps_chars_per_100px"]:.1f}',
            f'{raw_row["digits_chars_per_100px"]:.1f}',
            f'{raw_row.get("citation_chars_per_100px", 0.0):.1f}',
        ]
        script_rates = raw_row.get('script_clusters_per_100px') or {}
        row.extend(f'{script_rates[label]:.1f}' if label in script_rates else '-' for label in script_labels)
        if include_outline:
            planned = raw_row['longest_planned_line']
            row.append(
                '-'
                if planned is None
                else f'{planned["px"]:.1f}px, {planned["slide"]}, {planned["text"]}'
            )
        lines.append(' | '.join(row))
    lines.extend(_format_font_diagnostic(info) for info in payload.get('font_diagnostics', []))
    for note in payload.get('notes') or []:
        lines.append(f'[NOTE] {note}')
    lines.append(
        '[NOTE] mixed line width ≈ (CJK chars ÷ CJK rate + other chars ÷ Latin '
        'rate) × 100; spaces and punctuation count as Latin, digits use the '
        'DIGITS rate.'
    )
    if script_labels:
        lines.append(
            '[NOTE] a script column (' + ', '.join(script_labels) + ') counts '
            'grapheme clusters of that script measured from the planned text; '
            'use it instead of the Latin rate for runs in that script.'
        )
    if include_outline:
        lines.append(
            '[NOTE] the longest planned line is the §IX wording; a line rewritten '
            'while authoring (an expanded title, a longer label) is re-estimated '
            'with the rates — the outline column does not cover it.'
        )
    lines.append(
        '[NOTE] rates ignore letter-spacing and average a mixed-case sample: '
        'a tracked role (a kicker with letter-spacing) or a display-size line '
        '(a cover title) is sized per string with measure --letter-spacing, '
        'not from the table.'
    )
    lines.append(
        '[NOTE] measure and wrap take one --weight for the whole string: a line '
        'with a bold run (an inline emphasis lead) is measured piecewise per '
        'weight and summed, or the bold clause takes its own line.'
    )
    lines.append(
        '[NOTE] rates are sample averages measured with the checker\'s '
        'estimator (headroom included); the checker measures each real line '
        'glyph by glyph, so capital-heavy words (WebGPU, GDP), digits (1935, '
        '83.2%) and wide letters run wider than the Latin rate — use the CAPS '
        'rate for acronyms and uppercase, the DIGITS rate for numbers, the CITE '
        'rate for source lines (dataset ids, years, brackets), and keep '
        'about 5% below any bounds width.'
    )
    return '\n'.join(lines) + '\n'


def _run_calibrate(args: argparse.Namespace) -> int:
    project_path = args.project_path.resolve()
    if not project_path.is_dir():
        print(
            f'Calibration failed: project path is not a directory: {project_path}',
            file=sys.stderr,
        )
        return 2
    lock_path = project_path / 'spec_lock.md'
    if not lock_path.is_file() and not args.role:
        print(
            f'Calibration requires spec_lock.md or at least one --role {_ROLE_METAVAR} entry.',
            file=sys.stderr,
        )
        return 2
    try:
        output_path = project_path / 'validation' / 'text_calibration.json'
        previous_roles = {}
        previous_samples = {}
        if args.role and output_path.is_file():
            try:
                previous = json.loads(output_path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                previous = {}
            if isinstance(previous, dict):
                if isinstance(previous.get('roles'), dict):
                    previous_roles = previous['roles']
                if isinstance(previous.get('script_samples'), dict):
                    previous_samples = previous['script_samples']
        fallbacks: dict[str, str] = {}
        weights: dict[str, str] = {}
        roles = (
            _roles_from_spec_lock(lock_path, fallbacks, weights)
            if lock_path.is_file()
            else {}
        )
        for name, family, size, weight in args.role:
            roles[name] = (family, size)
            weights[name] = weight
            fallbacks.pop(name, None)
        # Lock roles seed the first run; incremental calls only remeasure
        # named roles and roles that have no saved calibration yet.
        named_roles = {name for name, _family, _size, _weight in args.role}
        ordered_roles = [
            row for row in _ordered_roles(roles)
            if row[0] in named_roles or row[0] not in previous_roles
        ]
        source = 'spec_lock.md' if lock_path.is_file() else '--role'
        payload = _calibration_payload(
            ordered_roles,
            project_path=project_path,
            source=source,
            include_outline=args.outline,
            weights=weights,
            samples=list(args.sample or []),
            previous_samples=previous_samples,
        )
        merged_roles = dict(previous_roles)
        merged_roles.update(payload['roles'])
        payload['roles'] = merged_roles
        payload['font_diagnostics'] = _font_diagnostics(merged_roles, args.sample)
        payload['notes'] = _fallback_notes(
            {name: (row['family'], row['size']) for name, row in merged_roles.items()},
            {
                name: fallback for name, fallback in fallbacks.items()
                if merged_roles[name]['family'] == roles[name][0]
            },
        )
        if args.outline and not (project_path / 'design_spec.md').is_file():
            payload['notes'].append(
                'no design_spec.md in this project (Quick Mode writes none), so the '
                '--outline column has no §IX source and stays empty'
            )
        bold_roles = sorted(
            name for name, row in merged_roles.items() if row.get('weight') in _BOLD_WEIGHTS
        )
        payload['notes'].append(
            'rates for ' + ', '.join(bold_roles) + ' are measured at bold weight'
            if bold_roles else
            'every role is measured at normal weight; recalibrate a role '
            'realized as bold deck-wide with --role NAME:FAMILY:SIZE:bold: '
            'bold widens Latin and digits about 7%, while the bundled advance '
            'table gives CJK one width for both weights'
            if merged_roles else
            'no typography roles with both family and size; supply --role NAME:FAMILY:SIZE to calibrate'
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        rendered_json = json.dumps(payload, ensure_ascii=False, indent=2)
        output_path.write_text(rendered_json + '\n', encoding='utf-8')
    except (OSError, ValueError) as exc:
        message = ' '.join(str(exc).splitlines())
        print(f'Calibration failed: {message}', file=sys.stderr)
        return 2
    if args.json:
        print(rendered_json)
    else:
        sys.stdout.write(_render_calibration_table(payload, include_outline=args.outline))
    return 0


def _add_style_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--size', '--font-size', type=_positive_float, required=True)
    parser.add_argument('--family', '--font-family', default='Calibri')
    parser.add_argument(
        '--weight', '--font-weight', choices=_WEIGHTS, default='normal', metavar='WEIGHT',
        help=f'Choose from {", ".join(_WEIGHTS)}.',
    )
    parser.add_argument('--letter-spacing', type=_bounded_float, default=0.0)
    parser.add_argument(
        '--no-headroom',
        action='store_true',
        help='Use the raw estimator instead of DrawingML wrapping headroom.',
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Measure, wrap, and calibrate SVG authoring text.'
    )
    subparsers = parser.add_subparsers(dest='command', required=True)
    measurement_help = (
        'A positional "-" is literal text. Use measure --stdin for piped lines. '
        'measure --json always returns a JSON array [{"text": ..., "width": ...}], even for one line.'
    )

    measure = subparsers.add_parser('measure', help='Measure single-line text.', epilog=measurement_help)
    measure.add_argument('text', metavar='TEXT', nargs='*')
    measure.add_argument('--stdin', action='store_true', help='Measure each UTF-8 input line instead of TEXT.')
    measure.add_argument('--json', action='store_true', help='Return an array of text and width pairs.')

    wrap = subparsers.add_parser('wrap', help='Wrap one paragraph.', epilog=measurement_help)
    wrap.add_argument('text', metavar='TEXT', nargs='?')
    wrap.add_argument('--stdin', action='store_true', help='Read one UTF-8 paragraph instead of TEXT.')
    wrap.add_argument(
        '--json', action='store_true', help='Return an object with lines, widths, max_width and height.',
    )
    wrap.add_argument('--max-width', type=_positive_float, required=True)
    wrap.add_argument('--x', type=_bounded_float, required=True)
    wrap.add_argument('--dy', type=_positive_float, required=True)
    wrap.add_argument('--y', type=_bounded_float)

    box = subparsers.add_parser('box', help='Calculate text-block bounds.', epilog=measurement_help)
    box.add_argument(
        'text', metavar='TEXT', nargs='*', help='One TEXT per line or use --width. No --stdin for box.',
    )
    box.add_argument(
        '--json', action='store_true', help='Return a bounds object with x, y, width, height, top and bottom.',
    )
    box.add_argument('--x', type=_bounded_float, required=True)
    box.add_argument('--y', type=_bounded_float, required=True)
    box.add_argument('--lines', type=_positive_int, required=True)
    box.add_argument('--dy', type=_positive_float)
    box.add_argument('--width', type=_nonnegative_float)
    box.add_argument('--anchor', choices=('start', 'middle', 'end'), default='start')

    calibrate = subparsers.add_parser('calibrate', help='Calibrate project typography roles.')
    calibrate.add_argument('project_path', type=Path)
    calibrate.add_argument('--outline', action='store_true')
    calibrate.add_argument(
        '--sample',
        action='append',
        default=[],
        metavar='TEXT',
        help='Check sample glyph coverage with fc-match. Non-Latin, non-CJK scripts '
             'such as Thai or Arabic get their own rate column. Repeatable. The '
             'design_spec.md outline is scanned for such scripts automatically.',
    )
    calibrate.add_argument(
        '--role',
        action='append',
        type=_role_argument,
        default=[],
        metavar=_ROLE_METAVAR,
        help='Typography role to calibrate, e.g. body:"Microsoft YaHei":20:700. '
             f'WEIGHT accepts {", ".join(_WEIGHTS)}. '
             'Repeatable. Adds or overrides that role whether or not '
             'spec_lock.md exists (FAMILY replaces the role\'s font stack).',
    )
    calibrate.add_argument('--json', action='store_true')
    for command in (measure, wrap, box):
        _add_style_arguments(command)
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == 'calibrate':
        return _run_calibrate(args)
    style = dict(
        size=args.size,
        family=args.family,
        weight=args.weight,
        letter_spacing=args.letter_spacing,
        include_headroom=not args.no_headroom,
    )

    if args.command == 'measure':
        if args.stdin and args.text:
            parser.error('measure accepts positional TEXT or --stdin, not both')
        if not args.stdin and not args.text:
            parser.error('measure requires positional TEXT or --stdin')
        if args.stdin:
            try:
                texts = read_utf8_stdin().splitlines()
            except UnicodeDecodeError as exc:
                print(f'Error: --stdin expects UTF-8: {exc}', file=sys.stderr)
                return 1
            except OSError as exc:
                print(f'Error: cannot read --stdin: {exc}', file=sys.stderr)
                return 1
        else:
            texts = args.text
        results = [{'text': text, 'width': measure_text(text, **style)} for text in texts]
        if args.json:
            print(json.dumps(results, ensure_ascii=False))
        else:
            sys.stdout.write(''.join(f'{item["width"]:.1f}\t{item["text"]}\n' for item in results))
        return 0

    if args.command == 'wrap':
        if args.stdin and args.text is not None:
            parser.error('wrap accepts positional TEXT or --stdin, not both')
        if not args.stdin and args.text is None:
            parser.error('wrap requires positional TEXT or --stdin')
        if args.stdin:
            try:
                text = read_utf8_stdin().rstrip('\r\n')
            except UnicodeDecodeError as exc:
                print(f'Error: --stdin expects UTF-8: {exc}', file=sys.stderr)
                return 1
            except OSError as exc:
                print(f'Error: cannot read --stdin: {exc}', file=sys.stderr)
                return 1
        else:
            text = args.text
        lines, widths, oversized, joins = wrap_text_with_joins(text, max_width=args.max_width, **style)
        for token, width in oversized:
            warning = f'Warning: token exceeds max width ({width:.1f} > {args.max_width:.1f}): {token}'
            print(warning, file=sys.stderr)
        if args.json:
            height = (len(lines) - 1) * args.dy + 1.2 * args.size
            payload = dict(lines=lines, widths=widths, max_width=args.max_width, height=height)
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print(_render_wrapped_svg(lines, x=args.x, dy=args.dy, y=args.y, joins=joins))
        return 0

    if args.lines > 1 and args.dy is None:
        parser.error('box requires --dy when --lines is greater than 1')
    if args.width is None and len(args.text) != args.lines:
        parser.error('box without --width requires one positional TEXT per line')
    if args.width is not None and args.text:
        parser.error('box accepts positional TEXT only when --width is omitted')
    width = args.width
    if width is None:
        width = max(measure_text(text, **style) for text in args.text)
    bounds = text_box(
        x=args.x, baseline_y=args.y, size=args.size, lines=args.lines, dy=args.dy or 0.0,
        width=width, anchor=args.anchor,
    )
    rounded = {key: round(value, 2) for key, value in bounds.items()}
    if args.json:
        print(json.dumps(rounded, ensure_ascii=False))
    else:
        values = ' '.join(_format_number(bounds[key]) for key in ('x', 'y', 'width', 'height'))
        top, bottom = _format_number(bounds['top']), _format_number(bounds['bottom'])
        print(f'data-pptx-bounds="{values}"\ttop={top}\tbottom={bottom}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
