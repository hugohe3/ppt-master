#!/usr/bin/env python3
"""
PPT Master - Shared LaTeX Function Name Vocabulary

Hold the zero-dependency LaTeX/amsmath function-name tables shared by the
native formula compiler and the OMML-to-LaTeX source converters.

Usage:
    Import ``STANDARD_FUNCTIONS`` or ``LIMIT_FUNCTIONS`` from another script.

Examples:
    from formula_functions import LIMIT_FUNCTIONS, STANDARD_FUNCTIONS

Dependencies:
    None (only uses standard library)
"""

from __future__ import annotations


STANDARD_FUNCTIONS = frozenset({
    "arccos",
    "arcsin",
    "arctan",
    "arg",
    "cos",
    "cosh",
    "cot",
    "coth",
    "csc",
    "deg",
    "det",
    "dim",
    "exp",
    "gcd",
    "hom",
    "ker",
    "lg",
    "ln",
    "log",
    "Pr",
    "sec",
    "sin",
    "sinh",
    "tan",
    "tanh",
})

LIMIT_FUNCTIONS = frozenset({
    "lim",
    "liminf",
    "limsup",
    "sup",
    "inf",
    "min",
    "max",
    "injlim",
    "projlim",
    "varinjlim",
    "varprojlim",
    "varliminf",
    "varlimsup",
})

__all__ = [
    "LIMIT_FUNCTIONS",
    "STANDARD_FUNCTIONS",
]
