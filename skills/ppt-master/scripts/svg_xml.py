#!/usr/bin/env python3
"""
PPT Master - SVG XML Source Locations

Match namespace-aware elements to UTF-8 byte spans so inline replacements
preserve unrelated markup, comments and formatting.

Usage:
    Import is_svg_element and svg_element_spans from svg_xml.

Examples:
    spans = svg_element_spans(source, root, placeholders, "Icon placeholders")

Dependencies:
    None (only uses the standard library)
"""

from __future__ import annotations

from dataclasses import dataclass
from xml.etree import ElementTree as ET
from xml.parsers import expat


SVG_NS = "http://www.w3.org/2000/svg"


def is_svg_element(
    elem: ET.Element,
    local_name: str | None = None,
    *,
    root: ET.Element | None = None,
) -> bool:
    """Match an SVG tag, accepting bare names only for legacy documents or fragments."""
    tag = elem.tag
    if not isinstance(tag, str):
        return False
    if tag.startswith("{"):
        return tag.startswith(f"{{{SVG_NS}}}") if local_name is None else tag == f"{{{SVG_NS}}}{local_name}"
    if root is not None and root.tag.startswith("{"):
        return False
    return local_name is None or tag == local_name


@dataclass
class SvgElementSpan:
    """Locate an element and any default namespace needed by an unprefixed replacement."""

    start: int
    namespace: str | None
    end: int = 0


def svg_element_spans(
    source: bytes,
    root: ET.Element,
    selected: list[ET.Element],
    label: str,
) -> dict[ET.Element, SvgElementSpan]:
    """Pair Expat's UTF-8 byte offsets with selected elements in document order."""
    if not selected:
        return {}
    targets = set(selected)
    elements = iter(elem for elem in root.iter() if isinstance(elem.tag, str))
    parser = expat.ParserCreate("UTF-8", "}")
    spans: dict[ET.Element, SvgElementSpan] = {}
    stack: list[ET.Element] = []
    defaults = [""]
    declared_default: str | None = None

    def declare(prefix: str | None, uri: str | None) -> None:
        nonlocal declared_default
        if prefix is None:
            declared_default = uri or ""

    def start(name: str, attrs: dict[str, str]) -> None:
        nonlocal declared_default
        elem = next(elements, None)
        tag = "{" + name if "}" in name else name
        if elem is None or elem.tag != tag:
            raise ValueError("SVG element order differs between XML parsers")
        if elem in targets:
            offset = parser.CurrentByteIndex
            if not source.startswith(b"<", offset):
                raise ValueError(f"{label} must be literal SVG elements, not XML entities")
            if elem.attrib != {("{" + k if "}" in k else k): v for k, v in attrs.items()}:
                raise ValueError("SVG element attributes differ between XML parsers")
            # Generated fragments are unprefixed. Restore a namespace binding
            # if the replaced tag used a prefix or supplied its own default.
            namespace = SVG_NS if tag.startswith("{") else ""
            spans[elem] = SvgElementSpan(offset, namespace if namespace != defaults[-1] else None)
        stack.append(elem)
        defaults.append(declared_default if declared_default is not None else defaults[-1])
        declared_default = None

    def end(_name: str) -> None:
        defaults.pop()
        elem = stack.pop()
        span = spans.get(elem)
        if span is None:
            return
        offset = parser.CurrentByteIndex
        # For an empty tag Expat points just past '/>', otherwise at '</'.
        if len(elem) or elem.text or source[offset - 2:offset] != b"/>":
            if not source.startswith(b"</", offset):
                raise ValueError(f"Invalid SVG closing tag at byte {offset}")
            offset = source.index(b">", offset) + 1
        span.end = offset

    parser.StartNamespaceDeclHandler = declare
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(source, True)
    except expat.ExpatError as exc:
        raise ValueError(f"Invalid SVG XML: {exc}") from exc
    if next(elements, None) is not None or stack or list(spans) != selected:
        raise ValueError(f"{label} do not match parsed SVG byte offsets")
    return spans
