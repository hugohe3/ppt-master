#!/usr/bin/env python3
"""
PPT Master - Office Math (OMML) to LaTeX

Convert one OMML subtree to a LaTeX string for the source converters, so Word
and PowerPoint equations reach the Markdown as `$...$` / `$$...$$`.

Usage:
    Imported by scripts/source_to_md/doc_to_md.py and ppt_to_md.py

Examples:
    _omml_to_latex(o_math_element)

Dependencies:
    None (only uses standard library; function names from formula_functions.py)
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Iterable
from pathlib import Path
from xml.etree import ElementTree as ET

try:
    from formula_functions import LIMIT_FUNCTIONS, STANDARD_FUNCTIONS
except ImportError:
    _FUNCTIONS_SPEC = importlib.util.spec_from_file_location(
        "formula_functions",
        Path(__file__).resolve().parents[1] / "formula_functions.py",
    )
    if _FUNCTIONS_SPEC is None or _FUNCTIONS_SPEC.loader is None:
        raise
    _FUNCTIONS_MODULE = importlib.util.module_from_spec(_FUNCTIONS_SPEC)
    _FUNCTIONS_SPEC.loader.exec_module(_FUNCTIONS_MODULE)
    LIMIT_FUNCTIONS = _FUNCTIONS_MODULE.LIMIT_FUNCTIONS
    STANDARD_FUNCTIONS = _FUNCTIONS_MODULE.STANDARD_FUNCTIONS

MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
STRICT_MATH_NS = "http://purl.oclc.org/ooxml/officeDocument/math"
_VAL_ATTRIBUTES = (f"{{{MATH_NS}}}val", f"{{{STRICT_MATH_NS}}}val", "val")

# OMML n-ary operator chars (m:nary/m:naryPr/m:chr) → LaTeX command.
NARY_OPS = {
    "∑": r"\sum", "∏": r"\prod", "∐": r"\coprod",
    "∫": r"\int", "∬": r"\iint", "∭": r"\iiint", "∮": r"\oint",
    "⋃": r"\bigcup", "⋂": r"\bigcap", "⋁": r"\bigvee", "⋀": r"\bigwedge",
}
# Function names with a LaTeX command (m:func/m:fName → \name): the native
# formula compiler's vocabulary plus `mod` (emitted by `\bmod`).
LATEX_FUNCTIONS = STANDARD_FUNCTIONS | LIMIT_FUNCTIONS | frozenset({"mod"})
# Script parts and their marks, also used inside m:fName (log_2, lim_{x→0}).
_SCRIPT_PARTS = {
    "sSub": (("sub", "_"),),
    "sSup": (("sup", "^"),),
    "sSubSup": (("sub", "_"), ("sup", "^")),
    "limLow": (("lim", "_"),),
    "limUpp": (("lim", "^"),),
}
_LIMIT_SCRIPT_NODES = frozenset({"limLow", "limUpp"})
_SIDE_SCRIPT_NODES = frozenset({"sSub", "sSup", "sSubSup"})
_PRIME_CHARS = "'′″‴"
_WHITESPACE_RE = re.compile(r"\s+")
# OMML accent chars (m:acc/m:accPr/m:chr) → LaTeX command.
ACCENT_CMDS = {
    "̂": r"\hat", "̃": r"\tilde", "̄": r"\bar", "→": r"\vec", "⃗": r"\vec",
    "̇": r"\dot", "̈": r"\ddot", "̌": r"\check", "́": r"\acute", "̀": r"\grave",
}
# OMML delimiter chars (m:d/m:dPr/{begChr,endChr,sepChr}) → LaTeX delimiter.
_DELIMITER_CMDS = {
    "{": r"\{",
    "}": r"\}",
    "⟨": r"\langle",
    "⟩": r"\rangle",
    "〈": r"\langle",
    "〉": r"\rangle",
    "⌊": r"\lfloor",
    "⌋": r"\rfloor",
    "⌈": r"\lceil",
    "⌉": r"\rceil",
    "‖": r"\Vert",
}
_MIDDLE_DELIMITERS = frozenset(_DELIMITER_CMDS) | {"", "|", "(", ")", "[", "]", "⟦", "⟧"}


def _local_name(elem: ET.Element) -> str:
    """Return an element's local name; lxml comments and PIs have none."""
    tag = elem.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _m_child(elem: ET.Element, name: str) -> ET.Element | None:
    """Return the first OMML child with the given local name."""
    for child in elem:
        if _local_name(child) == name:
            return child
    return None


def _m_pr_val(elem: ET.Element, prop: str, *, bare: str | None = None) -> str | None:
    """Read a *Pr value, using bare only for a present property without val."""
    for child in elem:
        if not _local_name(child).endswith("Pr"):
            continue
        sub = _m_child(child, prop)
        if sub is not None:
            for key in _VAL_ATTRIBUTES:
                value = sub.get(key)
                if value is not None:
                    return value
            return bare
    return None


def _m_pr_on(elem: ET.Element, prop: str) -> bool:
    """Return True when an OMML ST_OnOff property inside *Pr is enabled."""
    val = _m_pr_val(elem, prop, bare="on")
    return val is not None and val.strip().lower() in {"1", "on", "true"}


def _ends_with_command_word(latex: str) -> bool:
    """True when latex ends with an ASCII LaTeX control word like \\int or \\langle."""
    idx = len(latex) - 1
    if idx < 1 or not (latex[idx].isascii() and latex[idx].isalpha()):
        return False
    while idx >= 0 and latex[idx].isascii() and latex[idx].isalpha():
        idx -= 1
    if idx < 0 or latex[idx] != "\\":
        return False
    backslashes = 0
    while idx >= 0 and latex[idx] == "\\":
        backslashes += 1
        idx -= 1
    return backslashes % 2 == 1


def _join_command_token(prefix: str, suffix: str) -> str:
    """Join prefix and suffix, inserting a space if a control word would fuse."""
    if (
        prefix
        and suffix
        and suffix[0].isascii()
        and suffix[0].isalpha()
        and _ends_with_command_word(prefix)
    ):
        return f"{prefix} {suffix}"
    return prefix + suffix


def _join_command_tokens(parts: Iterable[str]) -> str:
    """Keep control words distinct across adjacent OMML nodes."""
    result = ""
    for part in parts:
        if part:
            result = _join_command_token(result, part)
    return result


def _brace(latex: str) -> str:
    """Wrap multi-char LaTeX in braces so it binds as one super/subscript arg."""
    return latex if len(latex) <= 1 else "{" + latex + "}"


def _omml_part(elem: ET.Element, name: str, *, _display: bool = False) -> str:
    """Convert a named OMML child (e/num/den/sup/sub/...) to LaTeX."""
    child = _m_child(elem, name)
    return _omml_to_latex(child, _display=_display) if child is not None else ""


def _omml_run(elem: ET.Element) -> str:
    """Concatenate text from an OMML run, skipping property children."""
    return "".join(
        c.text or "" for c in elem if _local_name(c) == "t"
    )


def _omml_children(elem: ET.Element, *, _display: bool = False) -> str:
    """Convert all non-property children in order (default/passthrough rule)."""
    return _join_command_tokens(
        _omml_to_latex(c, _display=_display)
        for c in elem
        if not _local_name(c).endswith("Pr")
    )


def _script_marks(elem: ET.Element, *, _display: bool, function_name: bool = False) -> str:
    """Emit only populated scripts, keeping function primes next to the name."""
    kind = _local_name(elem)
    parts = _SCRIPT_PARTS["sSubSup" if kind in ("sPre", "nary") else kind]
    marks = ""
    for part, mark in parts:
        if kind == "nary" and _m_pr_on(elem, part + "Hide"):
            continue
        value = _omml_part(elem, part, _display=_display)
        if not value.strip():
            continue
        if function_name and mark == "^" and all(ch in _PRIME_CHARS for ch in value):
            marks += value
        else:
            marks += mark + _brace(value)
    return marks


def _format_function_text(raw: str) -> tuple[str, str]:
    """Convert plain text from m:fName into (latex, operator_kind)."""
    text = raw.strip()
    if not text:
        return "", "other"
    base = text.rstrip(_PRIME_CHARS)
    primes = text[len(base):]
    base = base.strip()
    if not base:
        return _latex_literal(text), "other"
    if base in LATEX_FUNCTIONS:
        kind = "other" if primes else ("limit" if base in LIMIT_FUNCTIONS else "operator")
        return "\\" + base + primes, kind
    if any(ch.isascii() and ch.isalpha() for ch in base):
        escaped = r"\,".join(_latex_literal(part) for part in _WHITESPACE_RE.split(base))
        return rf"\operatorname{{{escaped}}}{primes}", ("other" if primes else "operator")
    return _latex_literal(base) + primes, "other"


def _function_head(
    container: ET.Element | None,
    *,
    _display: bool = False,
) -> tuple[str, str, bool]:
    """Convert m:fName nodes into (latex, operator_kind, has_script)."""
    if container is None:
        return "", "other", False
    parts = [c for c in container if not _local_name(c).endswith("Pr")]
    if not parts:
        return "", "other", False
    if len(parts) == 1 and _local_name(parts[0]) in _SCRIPT_PARTS:
        scripted = parts[0]
        kind = _local_name(scripted)
        head, op_kind, has_script = _function_head(
            _m_child(scripted, "e"),
            _display=_display,
        )
        marks = _script_marks(scripted, _display=_display, function_name=True)
        if not marks:
            return head, op_kind, has_script
        if _display and not has_script and head:
            if op_kind == "limit" and kind in _SIDE_SCRIPT_NODES:
                head += r"\nolimits"
            elif op_kind == "operator" and kind in _LIMIT_SCRIPT_NODES:
                head += r"\limits"
        return (head or "{}") + marks, op_kind, True
    if all(_local_name(c) in ("r", "t") for c in parts):
        raw = "".join(
            _omml_run(c) if _local_name(c) == "r" else (c.text or "")
            for c in parts
        )
        head, op_kind = _format_function_text(raw)
        return head, op_kind, False
    chunks: list[str] = []
    for child in parts:
        child_local = _local_name(child)
        if child_local == "r":
            chunks.append(_latex_literal(_omml_run(child)))
        elif child_local == "t":
            chunks.append(_latex_literal(child.text or ""))
        else:
            chunks.append(_omml_to_latex(child, _display=_display))
    return _join_command_tokens(chunks).strip(), "other", False


def _function_argument(
    arg_elem: ET.Element | None,
    *,
    _display: bool = False,
) -> tuple[str, str]:
    """Split leading derivative primes off m:e and convert the argument body."""
    if arg_elem is None:
        return "", ""
    parts = [c for c in arg_elem if not _local_name(c).endswith("Pr")]
    if not parts:
        return "", ""
    prime_chunks: list[str] = []
    idx = 0
    remainder = ""
    while idx < len(parts):
        part_local = _local_name(parts[idx])
        if part_local not in ("r", "t"):
            break
        text = _omml_run(parts[idx]) if part_local == "r" else (parts[idx].text or "")
        if not text:
            idx += 1
            continue
        stripped = text.lstrip(_PRIME_CHARS)
        taken = text[:len(text) - len(stripped)]
        if not taken:
            break
        prime_chunks.append(taken)
        if stripped:
            remainder = stripped
            idx += 1
            break
        idx += 1
    body = remainder
    for child in parts[idx:]:
        body = _join_command_token(body, _omml_to_latex(child, _display=_display))
    return "".join(prime_chunks), _brace(body)


def _omml_matrix(
    elem: ET.Element,
    *,
    environment: str,
    _display: bool = False,
) -> str:
    """Convert a matrix (m:m) or equation array (m:eqArr) to a LaTeX env."""
    rows: list[str] = []
    for row in elem:
        if _local_name(row) not in ("mr", "e"):
            continue
        if _local_name(row) == "e":  # eqArr stores rows as bare <m:e>
            rows.append(_omml_to_latex(row, _display=_display))
            continue
        cells = [
            _omml_to_latex(cell, _display=_display)
            for cell in row
            if _local_name(cell) == "e"
        ]
        rows.append(" & ".join(cells))
    body = r" \\ ".join(rows)
    return rf"\begin{{{environment}}} {body} \end{{{environment}}}"


def _omml_to_latex(elem: ET.Element, *, _display: bool = False) -> str:
    """Recursively convert one OMML element subtree to a LaTeX string.

    Unknown elements degrade to a concatenation of their children rather than
    being dropped, so rare constructs lose markup but never lose content.
    """
    local = _local_name(elem)

    if local == "t":
        return elem.text or ""
    if local == "r":
        return _omml_run(elem)
    if local == "oMathPara":
        return _omml_children(elem, _display=True)
    if local in ("oMath", "e", "num", "den", "sup", "sub",
                 "deg", "fName", "lim", "box", "borderBox"):
        return _omml_children(elem, _display=_display)
    if local in _SCRIPT_PARTS or local == "sPre":
        base = _omml_part(elem, "e", _display=_display)
        marks = _script_marks(elem, _display=_display)
        if not marks:
            return base
        base = _brace(base) if base.strip() else "{}"
        if local == "sPre":
            # A leading script in its own group binds forward even after another atom.
            return "{" + marks + base + "}"
        return base + marks
    if local == "f":
        # m:type noBar is a stacked pair without a line (Word's binomial).
        cmd = r"\genfrac{}{}{0pt}{}" if _m_pr_val(elem, "type") == "noBar" else r"\frac"
        return (
            cmd
            + "{"
            + _omml_part(elem, "num", _display=_display)
            + "}{"
            + _omml_part(elem, "den", _display=_display)
            + "}"
        )
    if local == "rad":
        deg = _m_child(elem, "deg")
        body = _omml_part(elem, "e", _display=_display)
        deg_latex = (
            _omml_to_latex(deg, _display=_display)
            if not _m_pr_on(elem, "degHide") and deg is not None and len(deg)
            else ""
        )
        return rf"\sqrt[{deg_latex}]{{{body}}}" if deg_latex else rf"\sqrt{{{body}}}"
    if local == "d":
        beg = _m_pr_val(elem, "begChr")
        end = _m_pr_val(elem, "endChr")
        segments = [
            _omml_to_latex(c, _display=_display)
            for c in elem
            if _local_name(c) == "e"
        ]
        separator = _m_pr_val(elem, "sepChr")
        separator = "|" if separator is None else separator
        # Keep Word's implicit (x|y) compact. Explicit fences and repeated bars
        # need \middle to distinguish separators from paired delimiters.
        compact = beg is None and end is None and len(segments) == 2 and separator == "|"
        if not compact and separator in _MIDDLE_DELIMITERS:
            separator = r"\middle" + _DELIMITER_CMDS.get(separator, separator or ".")
        else:
            # Punctuation such as commas and semicolons cannot follow \middle.
            separator = _latex_literal(separator)
        beg = "(" if beg is None else (beg or ".")
        end = ")" if end is None else (end or ".")
        out = r"\left" + _DELIMITER_CMDS.get(beg, beg)
        for idx, segment in enumerate(segments):
            if idx:
                out = _join_command_token(out, separator)
            out = _join_command_token(out, segment)
        return out + r"\right" + _DELIMITER_CMDS.get(end, end)
    if local == "nary":
        chr_ = _m_pr_val(elem, "chr") or "∫"
        out = NARY_OPS.get(chr_, chr_) + _script_marks(elem, _display=_display)
        body = _brace(_omml_part(elem, "e", _display=_display))
        return _join_command_token(out, body)
    if local == "func":
        head, _, has_script = _function_head(_m_child(elem, "fName"), _display=_display)
        leading_primes, argument = _function_argument(
            _m_child(elem, "e"),
            _display=_display,
        )
        head += leading_primes
        if (
            has_script
            and head[-1:].isascii()
            and head[-1:].isalnum()
            and len(argument) == 1
            and argument.isascii()
            and argument.isalpha()
        ):
            return head + " " + argument
        return _join_command_token(head, argument)
    if local == "bar":
        # m:pos defaults to "bot": Word writes its underbar without it.
        cmd = r"\overline" if _m_pr_val(elem, "pos") == "top" else r"\underline"
        return cmd + "{" + _omml_part(elem, "e", _display=_display) + "}"
    if local == "acc":
        cmd = ACCENT_CMDS.get(_m_pr_val(elem, "chr") or "̂", r"\hat")
        return cmd + "{" + _omml_part(elem, "e", _display=_display) + "}"
    if local == "groupChr":
        char = _m_pr_val(elem, "chr")
        char = "⏟" if char is None else char
        pos = _m_pr_val(elem, "pos") or "bot"
        body = _omml_part(elem, "e", _display=_display)
        if (char, pos) in {("⏞", "top"), ("⏟", "bot")}:
            cmd = r"\overbrace" if pos == "top" else r"\underbrace"
            return cmd + "{" + body + "}"
        cmd = r"\overset" if pos == "top" else r"\underset"
        return cmd + r"{\text{" + _latex_literal(char) + "}}{" + body + "}"
    if local == "m":
        return _omml_matrix(elem, environment="matrix", _display=_display)
    if local == "eqArr":
        return _omml_matrix(elem, environment="aligned", _display=_display)

    return _omml_children(elem, _display=_display)


def _latex_literal(text: str) -> str:
    """Escape literal characters that would otherwise change LaTeX syntax."""
    escapes = {"\\": r"\backslash{}", "{": r"\{", "}": r"\}", "%": r"\%",
               "&": r"\&", "#": r"\#", "_": r"\_", "$": r"\$"}
    return "".join(escapes.get(char, char) for char in text)
