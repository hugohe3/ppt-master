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
    dagre_flow,
    filter_mesh,
    funnel,
    interaction,
    mindmap,
    mountain,
    primitives_3d,
    relation,
    ribbon_overlap,
    snake,
    stairs,
    waterfall,
    wordcloud,
    zigzag_vertical,
)


INPUT_PARSERS = {
    "relation": relation.parse,
    "wordcloud": wordcloud.parse,
    "interaction": interaction.parse,
    "filter-mesh": filter_mesh.parse,
}

VARIANT_ENGINES = {
    "network": relation,
    "dagre-flow": dagre_flow,
    "wordcloud": wordcloud,
    "interaction": interaction,
    "filter-mesh": filter_mesh,
    "ribbon-overlap": ribbon_overlap,
    "cylinders-3d": primitives_3d,
    "ascending-stairs-3d": primitives_3d,
    "zigzag-pucks-3d": primitives_3d,
    "mountain": mountain,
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
