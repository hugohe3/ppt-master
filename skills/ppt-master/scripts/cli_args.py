#!/usr/bin/env python3
"""
PPT Master - Shared CLI Arguments

Expand packed rectangle arguments for argparse options with nargs=4.

Usage:
    parser.parse_args(expand_rect_args(argv, "--frame"))

Examples:
    expand_rect_args(["--frame", "0, 0, 1280, 720"], "--frame")

Dependencies:
    Standard library only.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence


def expand_rect_args(argv: Sequence[str] | None, option: str) -> list[str]:
    """Unpack a single CSV or whitespace quartet without consuming trailing positionals."""
    tokens = list(sys.argv[1:] if argv is None else argv)
    for i, token in enumerate(tokens):
        if token == "--":
            break
        flag, equals, value = token.partition("=")
        if flag != option:
            continue
        end = i + (1 if equals else 2)
        if end > len(tokens):
            break
        raw = value if equals else tokens[i + 1]
        parts = raw.split(",") if "," in raw else raw.split()
        if len(parts) == 4:
            # Keep signed exponents such as -1e-3 from being parsed as flags.
            tokens[i:end] = [option, *(" " + part for part in parts)]
    return tokens
