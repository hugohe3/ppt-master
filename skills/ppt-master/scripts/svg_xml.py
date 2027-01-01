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

import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat


SVG_NS = "http://www.w3.org/2000/svg"
COMPONENT_ATTR = "data-pptx-component"
COMPONENT_FIX = "Run svg_components.py expand <project> before processing the slide."
MERMAID_ATTR = "data-pptx-mermaid"
MERMAID_FIX = "Run mermaid_to_svg.py expand <project> before processing the slide."
DIAGRAM_ATTR = "data-pptx-diagram"
DIAGRAM_FIX = "Run diagram_fragment_svg.py expand <project> before processing the slide."
BOOLEAN_ATTR = "data-pptx-boolean"
BOOLEAN_FIX = "Run shape_boolean_svg.py expand <project> before processing the slide."
VISUAL_SPEC_ATTR = "data-pptx-visual-spec"
VISUAL_SPEC_FIX = "Run data_visual_svg.py expand <project> before processing the slide."
_OPEN_RE = re.compile(rb"""<([^\s/>]+)(?:[^<>"']|"[^"]*"|'[^']*')*>""")
_XML_ENCODING_RE = re.compile(r"""<\?xml\s+[^?]*?encoding\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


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


def parse_svg_source(source: bytes, *, preserve_markup: bool = False) -> tuple[ET.Element, str]:
    """Parse project SVG bytes and return the same UTF-8 text for source checks."""
    try:
        text = source.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Save the SVG as UTF-8") from exc
    declared = _XML_ENCODING_RE.match(text)
    if "\x00" in text or (declared and declared.group(1).lower() != "utf-8"):
        raise ValueError("Save the SVG and its XML declaration as UTF-8")
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True)) if preserve_markup else None
    return ET.fromstring(source, parser=parser), text


def read_svg_root(path: str | Path) -> ET.Element:
    """Expose invalid project encodings through the XML parse error path."""
    source = Path(path).read_bytes()
    try:
        return parse_svg_source(source)[0]
    except (LookupError, ValueError) as exc:
        raise ET.ParseError(str(exc)) from exc


def parse_expansion_svg(source: bytes, *, preserve_markup: bool = False) -> ET.Element:
    """Check the host document before splicing UTF-8 fragments into the original bytes."""
    root, _ = parse_svg_source(source, preserve_markup=preserve_markup)
    if not is_svg_element(root, "svg"):
        raise ValueError("Expected an SVG document")
    return root


def component_stubs(root: ET.Element) -> list[ET.Element]:
    """Include misplaced and empty markers, excluding materialized provenance."""
    return [elem for elem in root.iter() if COMPONENT_ATTR in elem.attrib]


def reject_component_stubs(root: ET.Element, *, source: str) -> None:
    """Keep consumers independent of project-local component definitions."""
    if component_stubs(root):
        raise ValueError(f"{source}: Unexpanded {COMPONENT_ATTR}. {COMPONENT_FIX}")


def boolean_stubs(root: ET.Element) -> list[ET.Element]:
    """Include empty and misplaced declarations, ignoring expanded groups."""
    return [elem for elem in root.iter() if BOOLEAN_ATTR in elem.attrib]


def reject_boolean_stubs(root: ET.Element, *, source: str) -> None:
    """Reject missing Boolean geometry without loading its optional engine."""
    if boolean_stubs(root):
        raise ValueError(f"{source}: Unexpanded {BOOLEAN_ATTR}. {BOOLEAN_FIX}")


def mermaid_stubs(root: ET.Element) -> list[ET.Element]:
    """Include misplaced declarations while ignoring expansion provenance."""
    return [elem for elem in root.iter() if MERMAID_ATTR in elem.attrib]


def reject_mermaid_stubs(root: ET.Element, *, source: str) -> None:
    """Keep consumers independent of the Mermaid compiler."""
    if mermaid_stubs(root):
        raise ValueError(f"{source}: Unexpanded {MERMAID_ATTR}. {MERMAID_FIX}")


def diagram_stubs(root: ET.Element) -> list[ET.Element]:
    """Include misplaced declarations while ignoring expansion provenance."""
    return [elem for elem in root.iter() if DIAGRAM_ATTR in elem.attrib]


def reject_diagram_stubs(root: ET.Element, *, source: str) -> None:
    """Keep consumers independent of the diagram solver."""
    if diagram_stubs(root):
        raise ValueError(f"{source}: Unexpanded {DIAGRAM_ATTR}. {DIAGRAM_FIX}")


def visual_spec_stubs(root: ET.Element) -> list[ET.Element]:
    """Include misplaced declarations while ignoring expanded groups."""
    return [elem for elem in root.iter() if VISUAL_SPEC_ATTR in elem.attrib]


def reject_visual_spec_stubs(root: ET.Element, *, source: str) -> None:
    """Keep consumers independent of declarative chart/table specs."""
    if visual_spec_stubs(root):
        raise ValueError(f"{source}: Unexpanded {VISUAL_SPEC_ATTR}. {VISUAL_SPEC_FIX}")


def reject_fragment_stubs(root: ET.Element, *, source: str) -> None:
    """Require materialized fragments before preview, finalization or export."""
    reject_component_stubs(root, source=source)
    reject_boolean_stubs(root, source=source)
    reject_mermaid_stubs(root, source=source)
    reject_diagram_stubs(root, source=source)
    reject_visual_spec_stubs(root, source=source)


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


def svg_defs_edit(
    source: bytes, span: SvgElementSpan, parent: ET.Element, definitions: list[ET.Element],
) -> tuple[int, int, bytes]:
    """Splice only at the literal opening tag, including prefixed or self-closing defs."""
    opening = _OPEN_RE.match(source, span.start)
    if not opening:
        raise ValueError("Cannot locate the opening SVG or defs tag")
    tag, end = opening[1], opening.end()
    if is_svg_element(parent, "svg"):
        wrapper = ET.Element("defs")
        wrapper.extend(definitions)
        definitions = [wrapper]
    if b":" in tag:
        for node in definitions:
            node.set("xmlns", SVG_NS)
    payload = b"".join(ET.tostring(node, encoding="utf-8") for node in definitions)
    if opening[0].endswith(b"/>"):
        return end - 2, end, b">" + payload + b"</" + tag + b">"
    return end, end, payload
