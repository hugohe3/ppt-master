#!/usr/bin/env python3
"""
PPT Master - Recall Text Matching

Normalize natural-language tags for diagram and visualization recall.

Usage:
    Import normalize_tag and contains_phrase.

Examples:
    contains_phrase(normalize_tag("Q1 time-series"), "time series")

Dependencies:
    Standard library only.
"""

import re
import unicodedata

_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")


def normalize_tag(value: str) -> str:
    """Keep Latin words, numbers and contiguous CJK phrases."""
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(_TOKEN_RE.findall(value))


def contains_phrase(tag: str, phrase: str) -> bool:
    """Match normalized text at Latin word boundaries or within CJK phrases."""
    if not phrase:
        return False
    left = " " if phrase[0].isascii() else ""
    right = " " if phrase[-1].isascii() else ""
    return f"{left}{phrase}{right}" in f" {tag} "
