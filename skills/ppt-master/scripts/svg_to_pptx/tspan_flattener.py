"""Lower positional SVG tspans in memory using the exporter's text flow.

For compatible blocks in ``svg_output/``, Preserve (the export default)
keeps visual lines in one frame with DrawingML breaks. Reflow joins soft
wraps within each paragraph. Split emits independent frames per line.
Incompatible positioning still requires separate text elements.

The shared ``svg_finalize.flatten_tspan`` implementation also serves the
on-disk preview, where flattening defaults to Split. Once split, those
paragraph relationships cannot be recovered from ``svg_final/``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from xml.etree import ElementTree as ET


def _flatten_module():
    """Load the shared on-disk flattener after exposing the scripts root."""
    scripts_dir = Path(__file__).resolve().parent.parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from svg_finalize import flatten_tspan  # type: ignore
    return flatten_tspan


def flatten_positional_tspans(
    tree: ET.ElementTree,
    merge_paragraphs: bool = False,
    preserve_line_breaks: bool = False,
) -> bool:
    """Lower positioned lines to paragraph blocks or independent text elements.

    Delegates to ``svg_finalize.flatten_tspan.flatten_text_with_tspans`` so
    the in-memory transform exactly matches the on-disk one. When
    ``merge_paragraphs`` is True, mergeable paragraph blocks are preserved
    as a single <text>. ``preserve_line_breaks`` marks visual rows for hard
    DrawingML line breaks instead of reflow.

    Returns True if any tspan was rewritten.
    """
    return _flatten_module().flatten_text_with_tspans(
        tree,
        merge_paragraphs=merge_paragraphs,
        preserve_line_breaks=preserve_line_breaks,
    )


def classify_paragraph_block(
    text_el: ET.Element,
    preserve_line_breaks: bool = False,
) -> tuple[
    float,
    list[float],
    list[str],
    list[list[ET.Element]],
    ET.Element | None,
] | None:
    """Return shared positioned-paragraph classification without mutation."""
    return _flatten_module().classify_paragraph_block(
        text_el,
        preserve_line_breaks=preserve_line_breaks,
    )


def nested_positional_tspan_errors(root: ET.Element) -> list[str]:
    """Return shared diagnostics for unsupported nested baseline jumps."""
    return _flatten_module().nested_positional_tspan_errors(root)


def has_mergeable_leading_text(text_el: ET.Element) -> bool:
    """Return whether direct text under <text> opens a mergeable first visual line."""
    return _flatten_module().has_mergeable_leading_text(text_el)
