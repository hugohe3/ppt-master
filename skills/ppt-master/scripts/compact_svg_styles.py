#!/usr/bin/env python3
"""
PPT Master - Legacy SVG Inherited Style Migration

Diagnose or migrate older SVG authoring files to root/group defaults plus local
overrides. New authoring code calls the tree-level implementation before its
first write. The checker's opt-in mechanical pass uses a conservative subset
on existing pages (see scripts/docs/svg-pipeline.md).

Usage:
    python3 scripts/compact_svg_styles.py <svg-file-or-directory> [--inplace]

Examples:
    python3 scripts/compact_svg_styles.py projects/example/svg_output --inplace
    python3 scripts/compact_svg_styles.py imported/authoring-svg-flat

Dependencies:
    None (standard library only).
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

from console_encoding import configure_utf8_stdio
from pptx_to_svg.preset_authoring import authored_preset_encoding
from svg_to_pptx.drawingml.text_properties import project_text_property_errors, resolve_project_font_sizes
from svg_to_pptx.drawingml.utils import INHERITABLE_ATTRS, PROJECT_TEXT_IMAGE_FILL_ATTR, project_definition_index
from svg_write_guard import guarded_svg_replace
from svg_xml import is_svg_element, svg_element_spans

configure_utf8_stdio()

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
INHERITABLE_ATTRIBUTES = tuple(INHERITABLE_ATTRS)
_DEFINITION_SUBTREES = frozenset({
    "clipPath",
    "defs",
    "filter",
    "linearGradient",
    "marker",
    "mask",
    "pattern",
    "radialGradient",
    "symbol",
})
_UNSAFE_PRESENTATION_VALUE_TOKENS = (
    "!important",
    "var(",
)
_CSS_WIDE_VALUES = frozenset({
    "inherit",
    "initial",
    "revert",
    "revert-layer",
    "unset",
})
_CONTEXT_DEPENDENT_VALUES = frozenset({
    "context-fill",
    "context-stroke",
    "currentcolor",
})
_URL_FUNCTION_RE = re.compile(r"url\([^)]*\)", re.IGNORECASE)

ET.register_namespace("", SVG_NS)


@dataclass
class StyleCompactionStats:
    """Count semantics-preserving authoring-style reductions."""

    root_font_defaults: int = 0
    root_style_declarations_normalized: int = 0
    container_style_declarations_normalized: int = 0
    group_defaults_promoted: int = 0
    shadowed_attributes_removed: int = 0
    redundant_attributes_removed: int = 0
    redundant_style_declarations_removed: int = 0

    @property
    def changed_declarations(self) -> int:
        return (
            self.root_font_defaults
            + self.root_style_declarations_normalized
            + self.container_style_declarations_normalized
            + self.group_defaults_promoted
            + self.shadowed_attributes_removed
            + self.redundant_attributes_removed
            + self.redundant_style_declarations_removed
        )

    def merge(self, other: "StyleCompactionStats") -> None:
        self.root_font_defaults += other.root_font_defaults
        self.root_style_declarations_normalized += (
            other.root_style_declarations_normalized
        )
        self.container_style_declarations_normalized += (
            other.container_style_declarations_normalized
        )
        self.group_defaults_promoted += other.group_defaults_promoted
        self.shadowed_attributes_removed += other.shadowed_attributes_removed
        self.redundant_attributes_removed += other.redundant_attributes_removed
        self.redundant_style_declarations_removed += (
            other.redundant_style_declarations_removed
        )

    def as_dict(self) -> dict[str, int]:
        return {
            "root_font_defaults": self.root_font_defaults,
            "root_style_declarations_normalized": (
                self.root_style_declarations_normalized
            ),
            "container_style_declarations_normalized": (
                self.container_style_declarations_normalized
            ),
            "group_defaults_promoted": self.group_defaults_promoted,
            "shadowed_attributes_removed": self.shadowed_attributes_removed,
            "redundant_attributes_removed": self.redundant_attributes_removed,
            "redundant_style_declarations_removed": (
                self.redundant_style_declarations_removed
            ),
            "changed_declarations": self.changed_declarations,
        }


@dataclass(frozen=True)
class _StyleDeclaration:
    raw: str
    name: str
    value: str


def _local_name(name: object) -> str:
    return name.rsplit("}", 1)[-1] if isinstance(name, str) else ""


def _is_preset_atom(element: ET.Element) -> bool:
    """Return whether an element is a helper-owned authored preset group."""
    return isinstance(element.tag, str) and authored_preset_encoding(element) is not None


def _keeps_local_paint(element: ET.Element) -> bool:
    """Preset atoms and icon references resolve paint from their own attributes."""
    return _is_preset_atom(element) or (
        _local_name(element.tag) == "use" and element.get("data-icon") is not None
    )


def is_canonical_presentation_value(
    value: str,
    *,
    property_name: str | None = None,
) -> bool:
    """Return whether a value can move to a presentation attribute safely."""
    normalized = value.strip().lower()
    context_dependent = False
    if property_name in {"fill", "stroke"}:
        outside_urls = _URL_FUNCTION_RE.sub(" ", normalized)
        tokens = {
            token for token in re.split(r"[\s,]+", outside_urls)
            if token
        }
        context_dependent = bool(tokens & _CONTEXT_DEPENDENT_VALUES)
    return (
        bool(normalized)
        and normalized not in _CSS_WIDE_VALUES
        and not context_dependent
        and not any(
            token in normalized
            for token in _UNSAFE_PRESENTATION_VALUE_TOKENS
        )
    )


def _style_declarations(value: str | None) -> list[_StyleDeclaration] | None:
    if value is None:
        return []
    declarations: list[_StyleDeclaration] = []
    for raw in value.split(";"):
        stripped = raw.strip()
        if not stripped:
            continue
        if ":" not in stripped:
            return None
        raw_name, raw_value = stripped.split(":", 1)
        name = raw_name.strip().lower()
        normalized_value = raw_value.strip()
        if not name or not normalized_value:
            return None
        declarations.append(
            _StyleDeclaration(
                raw=stripped,
                name=name,
                value=normalized_value,
            )
        )
    return declarations


def _style_values(
    declarations: list[_StyleDeclaration],
) -> dict[str, str]:
    return {
        declaration.name: declaration.value
        for declaration in declarations
    }


def _write_style(
    element: ET.Element,
    declarations: list[_StyleDeclaration],
) -> None:
    if declarations:
        element.set("style", ";".join(item.raw for item in declarations))
    else:
        element.attrib.pop("style", None)


def _effective_value(
    element: ET.Element,
    name: str,
    parents: dict[ET.Element, ET.Element],
    cache: dict[tuple[int, str], str | None],
) -> str | None:
    key = (id(element), name)
    if key in cache:
        return cache[key]
    declarations = _style_declarations(element.get("style"))
    if declarations is None:
        cache[key] = None
        return None
    style_value = _style_values(declarations).get(name)
    if style_value is not None:
        cache[key] = style_value
        return style_value
    attribute_value = element.get(name)
    if attribute_value is not None:
        cache[key] = attribute_value
        return attribute_value
    parent = parents.get(element)
    resolved = (
        _effective_value(parent, name, parents, cache)
        if parent is not None
        else None
    )
    cache[key] = resolved
    return resolved


def _normalize_root_font_family(
    root: ET.Element,
    stats: StyleCompactionStats,
) -> None:
    declarations = _style_declarations(root.get("style"))
    if declarations is None:
        return
    style_values = _style_values(declarations)
    style_family = style_values.get("font-family")
    if style_family is not None:
        if not is_canonical_presentation_value(
            style_family,
            property_name="font-family",
        ):
            return
        root.set("font-family", style_family)
        retained = [
            item for item in declarations
            if item.name != "font-family"
        ]
        _write_style(root, retained)
        stats.root_style_declarations_normalized += 1
        return
    if root.get("font-family") is not None:
        return

    parents = {
        child: parent
        for parent in root.iter()
        for child in parent
    }

    # Include definition text conservatively. A local <use> can make it
    # visible, and promoting a font while ignoring that text could change its
    # inherited rendering. Unused definitions are pruned by import projection;
    # legacy migration prefers no promotion over a visual change.
    text_elements = [
        element
        for element in root.iter()
        if _local_name(element.tag) == "text"
        and "".join(element.itertext()).strip()
    ]
    if not text_elements:
        return
    cache: dict[tuple[int, str], str | None] = {}
    families = [
        _effective_value(
            element,
            "font-family",
            parents,
            cache,
        )
        for element in text_elements
    ]
    if any(family is None or not family.strip() for family in families):
        return
    counts = Counter(str(family) for family in families)
    common = min(
        counts,
        key=lambda family: (-counts[family], len(family), family),
    )
    root.set("font-family", common)
    stats.root_font_defaults += 1


def _normalize_container_inherited_styles(
    root: ET.Element,
    stats: StyleCompactionStats,
) -> None:
    """Spell inherited root/group defaults as presentation attributes."""
    for element in root.iter():
        if _local_name(element.tag) not in {"svg", "g"}:
            continue
        declarations = _style_declarations(element.get("style"))
        if declarations is None:
            continue
        retained: list[_StyleDeclaration] = []
        for declaration in declarations:
            if (
                declaration.name not in INHERITABLE_ATTRIBUTES
                or not is_canonical_presentation_value(
                    declaration.value,
                    property_name=declaration.name,
                )
            ):
                retained.append(declaration)
                continue
            element.set(declaration.name, declaration.value)
            stats.container_style_declarations_normalized += 1
        _write_style(element, retained)


def _promote_common_group_defaults(
    element: ET.Element,
    stats: StyleCompactionStats,
    picture_fills: set[str],
) -> None:
    """Factor proven direct-child repetition into an existing SVG group."""
    if (
        _local_name(element.tag) in _DEFINITION_SUBTREES
        or _is_preset_atom(element)
    ):
        return
    for child in element:
        _promote_common_group_defaults(child, stats, picture_fills)
    if _local_name(element.tag) != "g":
        return

    children = [
        child for child in element
        if isinstance(child.tag, str)
        and _local_name(child.tag) not in {
            "desc",
            "metadata",
            "title",
        }
    ]
    if len(children) < 2:
        return
    # Helper-owned preset atoms and icon references keep their paint local;
    # both contracts reject paint that only arrives from an ancestor group.
    if any(_keeps_local_paint(child) for child in children):
        return

    element_styles = _style_declarations(element.get("style"))
    if element_styles is None:
        return
    element_style_values = _style_values(element_styles)
    for name in INHERITABLE_ATTRIBUTES:
        if element.get(name) is not None or name in element_style_values:
            continue
        declarations_by_child: list[list[_StyleDeclaration]] = []
        values: list[str] = []
        for child in children:
            declarations = _style_declarations(child.get("style"))
            if declarations is None:
                break
            declarations_by_child.append(declarations)
            value = _style_values(declarations).get(name)
            if value is None:
                value = child.get(name)
            if value is None or not is_canonical_presentation_value(
                value,
                property_name=name,
            ):
                break
            values.append(value)
        if len(values) != len(children) or len(set(values)) != 1:
            continue
        if name == "fill" and values[0].strip() in picture_fills:
            continue

        element.set(name, values[0])
        stats.group_defaults_promoted += 1
        for child, declarations in zip(children, declarations_by_child):
            removed_style = sum(item.name == name for item in declarations)
            if removed_style:
                _write_style(
                    child,
                    [item for item in declarations if item.name != name],
                )
                stats.redundant_style_declarations_removed += removed_style
            if child.get(name) is not None:
                child.attrib.pop(name, None)
                stats.redundant_attributes_removed += 1


def _remove_redundant_inherited_styles(
    element: ET.Element,
    inherited: dict[str, str],
    stats: StyleCompactionStats,
) -> None:
    if (
        _local_name(element.tag) in _DEFINITION_SUBTREES
        or _keeps_local_paint(element)
    ):
        return
    declarations = _style_declarations(element.get("style"))
    if declarations is None:
        return
    style_values = _style_values(declarations)
    remove_style_names: set[str] = set()
    effective = dict(inherited)

    for name in INHERITABLE_ATTRIBUTES:
        style_value = style_values.get(name)
        attribute_value = element.get(name)
        if style_value is not None:
            if attribute_value is not None:
                element.attrib.pop(name, None)
                stats.shadowed_attributes_removed += 1
            if (
                style_value == inherited.get(name)
                and is_canonical_presentation_value(
                    style_value,
                    property_name=name,
                )
            ):
                remove_style_names.add(name)
                stats.redundant_style_declarations_removed += sum(
                    item.name == name for item in declarations
                )
            else:
                effective[name] = style_value
            continue
        if attribute_value is None:
            continue
        if (
            attribute_value == inherited.get(name)
            and is_canonical_presentation_value(
                attribute_value,
                property_name=name,
            )
        ):
            element.attrib.pop(name, None)
            stats.redundant_attributes_removed += 1
        else:
            effective[name] = attribute_value

    if remove_style_names:
        _write_style(
            element,
            [
                item for item in declarations
                if item.name not in remove_style_names
            ],
        )
    for child in element:
        _remove_redundant_inherited_styles(child, effective, stats)


def compact_svg_style_tree(
    root: ET.Element, *, promote_root_font: bool = True,
) -> StyleCompactionStats:
    """Compact inherited declarations without changing effective SVG styles."""
    if _local_name(root.tag) != "svg":
        raise ValueError("Style compaction requires an SVG root element")
    stats = StyleCompactionStats()
    _normalize_container_inherited_styles(root, stats)
    if promote_root_font:
        _normalize_root_font_family(root, stats)
    # Picture fills must stay on text/tspan even when all siblings share one texture.
    definitions, _ = project_definition_index(root)
    picture_fills = {f"url(#{key})" for key, definition in definitions.items()
                     if definition.get(PROJECT_TEXT_IMAGE_FILL_ATTR) is not None}
    _promote_common_group_defaults(root, stats, picture_fills)
    _remove_redundant_inherited_styles(root, {}, stats)
    return stats


def _svg_files(input_path: Path) -> list[Path]:
    if input_path.is_file():
        return [input_path] if input_path.suffix.lower() == ".svg" else []
    return sorted(
        path for path in input_path.rglob("*.svg")
        if path.is_file()
    )


def _compact_svg_bytes(
    path: Path,
) -> tuple[bytes, StyleCompactionStats]:
    original = path.read_bytes()
    parser = ET.XMLParser(
        target=ET.TreeBuilder(insert_comments=True, insert_pis=True),
    )
    root = ET.fromstring(original, parser=parser)
    stats = compact_svg_style_tree(root)
    if stats.changed_declarations == 0:
        return original, stats
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    payload = ET.tostring(
        root,
        encoding="utf-8",
        xml_declaration=original.lstrip().startswith(b"<?xml"),
    )
    if b"<![CDATA[" in original:
        payload = _restore_json_cdata(payload)
    if not payload.endswith(b"\n"):
        payload += b"\n"
    return payload, stats


_JSON_METADATA_RE = re.compile(
    rb'(<metadata\b[^>]*\btype="application/json"[^>]*>)(.*?)(</metadata>)',
    re.DOTALL,
)
_XML_ENTITY_UNESCAPES = (
    (b"&lt;", b"<"),
    (b"&gt;", b">"),
    (b"&quot;", b'"'),
    (b"&apos;", b"'"),
    (b"&amp;", b"&"),
)


def _restore_json_cdata(payload: bytes) -> bytes:
    """Re-wrap serialized JSON metadata in CDATA.

    ElementTree drops CDATA sections on parse and escapes ``<``/``&`` on
    write; the native payload examples are authored as CDATA, so a compacted
    file keeps that form for grep-style readers.
    """

    def _wrap(match: re.Match[bytes]) -> bytes:
        body = match.group(2)
        if body.lstrip().startswith(b"<![CDATA["):
            return match.group(0)
        text = body
        for entity, literal in _XML_ENTITY_UNESCAPES:
            text = text.replace(entity, literal)
        if b"]]>" in text:
            return match.group(0)
        return match.group(1) + b"<![CDATA[" + text + b"]]>" + match.group(3)

    return _JSON_METADATA_RE.sub(_wrap, payload)


def _write_atomic(path: Path, payload: bytes) -> None:
    mode = stat.S_IMODE(path.stat().st_mode)
    with tempfile.NamedTemporaryFile(
        mode="wb",
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
        delete=False,
    ) as handle:
        temporary_path = Path(handle.name)
        handle.write(payload)
    try:
        temporary_path.chmod(mode)
        os.replace(temporary_path, path)
    except OSError:
        temporary_path.unlink(missing_ok=True)
        raise


def _static_styles(element: ET.Element) -> bool:
    """Exclude cascading overrides and values whose meaning depends on placement."""
    declarations = _style_declarations(element.get("style"))
    if declarations is None:
        return False
    values = _style_values(declarations)
    if len(values) != len(declarations) or any(
        name not in INHERITABLE_ATTRIBUTES or element.get(name, value) != value
        for name, value in values.items()
    ):
        return False
    for name in INHERITABLE_ATTRIBUTES:
        value = values.get(name, element.get(name))
        if value is None:
            continue
        if not is_canonical_presentation_value(value, property_name=name):
            return False
        # Equal relative sizes can compound down the tree. SVG decorations
        # propagate to runs differently from ordinary inherited properties.
        if name == "text-decoration" or not re.fullmatch(r"""[\w #.,'"+-]+""", value):
            return False
        if name in {"font-size", "letter-spacing", "stroke-width", "stroke-dasharray"} and not re.fullmatch(
            r"[-+.\d, ]+(?:px)?", value
        ):
            return False
        if name == "font-weight" and value.strip().lower() in {"bolder", "lighter"}:
            return False
    return True


def _mechanical_page(root: ET.Element) -> bool:
    """Compact independent static branches, preserving shared and native subtrees."""
    if (
        not is_svg_element(root, "svg")
        or not _static_styles(root)
        or {"data-pptx-replace-with", "data-pptx-native", "data-pptx-fallback-sha256"} & root.attrib.keys()
    ):
        return False
    referenced_ids = set()
    for node in root.iter():
        tag = _local_name(node.tag)
        if (
            tag in {"style", "script", "link", "set", "foreignObject"}
            or tag.startswith("animate")
            or (tag == "use" and node.get("data-icon") is None)
            or {"class", "data-pptx-master", "data-pptx-layout", "data-pptx-layer"} & node.attrib.keys()
        ):
            return False
        for name, value in node.attrib.items():
            if name.lower().startswith("on"):
                return False
            if _local_name(name) == "href" and value.startswith("#"):
                referenced_ids.add(value[1:])
            for url in _URL_FUNCTION_RE.findall(value):
                referenced_ids.add(url[4:-1].strip(" \t\r\n'\"#"))

    def eligible(node: ET.Element) -> bool:
        return (
            is_svg_element(node, root=root)
            and _local_name(node.tag) not in _DEFINITION_SUBTREES | {"metadata", "svg"}
            and node.get("id") not in referenced_ids
            and not any(
                key.startswith("data-pptx-") and key not in {"data-pptx-role", "data-pptx-bounds", "data-pptx-alt"}
                for key in node.attrib
            )
            and _static_styles(node)
        )

    # Share only eligible children with the working root. A missing root
    # typeface may be inferred only if the pass sees the entire page.
    working = ET.Element(root.tag, root.attrib)
    working.extend(child for child in root if all(eligible(node) for node in child.iter()))
    complete = len(working) == len(root)
    stats = compact_svg_style_tree(working, promote_root_font=complete)
    if complete:
        root.attrib = working.attrib
    return bool(stats.changed_declarations)


_TAG_NAME_RE = re.compile(rb"<[^\s/>]+")
_ATTRIBUTE_RE = re.compile(rb"""\s+([^\s=/>]+)\s*=\s*(?:"[^"]*"|'[^']*')""")


def _patched_styles(source: bytes, root: ET.Element, candidate: ET.Element) -> bytes:
    """Patch changed style attributes at XML byte offsets, leaving all other bytes intact."""
    changes = {
        node: {
            name: updated.get(name)
            for name in (*INHERITABLE_ATTRIBUTES, "style")
            if node.get(name) != updated.get(name)
        }
        for node, updated in zip(root.iter(), candidate.iter())
        if node.attrib != updated.attrib
    }
    spans = svg_element_spans(source, root, list(changes), "Style changes")
    chunks = []
    cursor = 0
    for node, values in changes.items():
        index = _TAG_NAME_RE.match(source, spans[node].start).end()
        while attr := _ATTRIBUTE_RE.match(source, index):
            if attr[1].decode("utf-8") in values:
                chunks.append(source[cursor:index])
                cursor = attr.end()
            index = attr.end()
        chunks.append(source[cursor:index])
        cursor = index
        for name, value in values.items():
            if value is not None:
                chunks.append(f" {name}={quoteattr(value)}".encode("utf-8"))
    chunks.append(source[cursor:])
    return b"".join(chunks)


def _text_sizes(root: ET.Element) -> list[float]:
    sizes = resolve_project_font_sizes(root)
    return [sizes[id(node)] for node in root.iter() if _local_name(node.tag) in {"text", "tspan"}]


def mechanical_style_patch(original: bytes, root: ET.Element) -> bytes | None:
    """Return only a verified style patch for this exact source tree."""
    if b"<!DOCTYPE" in original or re.search(rb"<\?(?!xml\s)", original):
        return None
    try:
        candidate = copy.deepcopy(root)
        if not _mechanical_page(candidate):
            return None
        # A declaration can be redundant yet illegal on its original carrier.
        if project_text_property_errors(root) != project_text_property_errors(candidate):
            return None
        if _text_sizes(root) != _text_sizes(candidate):
            return None
        payload = _patched_styles(original, root, candidate)
        if payload == original:
            return None
        actual = ET.fromstring(payload.decode("utf-8"))
        if any(
            (a.tag, a.attrib, a.text, a.tail) != (b.tag, b.attrib, b.text, b.tail)
            for a, b in zip(candidate.iter(), actual.iter(), strict=True)
        ):
            return None
    except (ET.ParseError, ValueError):
        return None
    return payload


def compact_mechanical(path: Path, *, write: bool = False) -> bool:
    """Detect or atomically apply safe style reductions. Leave malformed SVG for validation."""
    if path.is_symlink() or path.suffix.lower() != ".svg":
        return False
    original = path.read_bytes()
    try:
        root = ET.fromstring(original.decode("utf-8"))
    except (ET.ParseError, ValueError):
        return False
    payload = mechanical_style_patch(original, root)
    if payload is None:
        return False
    if write:
        guarded_svg_replace(path, hashlib.sha256(original).hexdigest(), payload)
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Diagnose or migrate older SVG by promoting a common page font "
            "and removing redundant inherited presentation declarations."
        ),
    )
    parser.add_argument("input", type=Path, help="SVG file or directory")
    parser.add_argument(
        "--inplace",
        action="store_true",
        help="Atomically replace changed SVG files",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    input_path = args.input.resolve()
    svg_files = _svg_files(input_path)
    if not svg_files:
        print(f"[ERROR] No SVG files found: {input_path}", file=sys.stderr)
        return 1

    prepared: list[tuple[Path, bytes, StyleCompactionStats]] = []
    total = StyleCompactionStats()
    try:
        for path in svg_files:
            payload, stats = _compact_svg_bytes(path)
            prepared.append((path, payload, stats))
            total.merge(stats)
    except (OSError, ET.ParseError, ValueError) as exc:
        print(f"[ERROR] SVG style compaction failed: {exc}", file=sys.stderr)
        return 1

    changed_files = 0
    if args.inplace:
        for path, payload, _stats in prepared:
            if payload == path.read_bytes():
                continue
            _write_atomic(path, payload)
            changed_files += 1
    else:
        changed_files = sum(
            payload != path.read_bytes()
            for path, payload, _stats in prepared
        )

    print(json.dumps({
        "input": str(input_path),
        "inplace": bool(args.inplace),
        "file_count": len(prepared),
        "changed_files": changed_files,
        "styles": total.as_dict(),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
