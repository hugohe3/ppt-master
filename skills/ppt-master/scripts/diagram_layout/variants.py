#!/usr/bin/env python3
"""
PPT Master - Specialized Diagram Layouts

Use the same solver, geometry checks and painter for each independent variant.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py describe

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from . import (
    architecture,
    branched_compare,
    circle_arrows,
    funnel,
    mindmap,
    snake,
    stairs,
    waterfall,
    zigzag_vertical,
)


VARIANT_ENGINES = {
    "mindmap": mindmap,
    "architecture": architecture,
    "hierarchy-left-right": branched_compare,
    "funnel": funnel,
    "circle-arrows": circle_arrows,
    "color-snake": snake,
    "stairs-front": stairs,
    "waterfall": waterfall,
    "zigzag-vertical": zigzag_vertical,
}
