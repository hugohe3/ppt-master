#!/usr/bin/env python3
"""
PPT Master - As-built Design Spec

Archive observations from a finished SVG roster and its local project records.

Usage:
    python3 scripts/project_manager.py reconstruct-spec <project_path> [--output-dir DIR] [--json]

Examples:
    python3 scripts/project_manager.py reconstruct-spec projects/demo --json

Dependencies:
    Standard library and local PPT Master SVG and project readers.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

from config import CANVAS_FORMATS
from hyperlink_contract import SHAPE_HYPERLINK_ATTR, svg_hyperlink_href
from resource_paths import external_image_reference_path
from slide_roster import discover_slide_svgs
from svg_quality.image_references import (
    expanded_svg_tree,
    has_non_visual_ancestor,
    has_zero_opacity,
    is_hidden_element,
    read_image_sources_manifest,
    visible_image_references,
)
from svg_to_pptx.animation_config import load_animation_config
from svg_to_pptx.canvas_contract import ProjectViewBox, parse_project_svg_root
from svg_to_pptx.drawingml.text_properties import iter_visible_text_styles
from svg_to_pptx.drawingml.theme_fonts import load_theme_font_spec_from_pages
from svg_to_pptx.drawingml.utils import accumulated_transform_matrix, parse_inline_style, transform_point
from svg_to_pptx.native_objects.inline_formula import INLINE_FORMULA_ATTR
from svg_to_pptx.native_objects.marker_attributes import native_replacement_kind
from svg_to_pptx.native_objects.marker_common import _load_payload
from svg_to_pptx.native_objects.marker_status import visible_active_native_markers
from total_md_split import (
    HEADING_RE,
    build_match_maps,
    match_title,
    parse_total_md,
)

from .spec_blocks import SLIDE_HEADING_RE, field_rows, project_information, split_spec_blocks


_UNKNOWN = "Unknown"
_TITLE_ID_RE = re.compile(r"(?:^|[-_])(?:(?:slide|page)?title|headline|heading|h1)(?:[-_0-9]|$)", re.I)
_NOTE_PREFIX_RE = re.compile(
    r"^(?:(?:(?:slide|page|p)\s*[-_:]?\s*)?\d+|第\s*\d+\s*[页张])\s*[-_:：–—.]*\s*", re.I,
)
_PAGE_INTENT = ("Audience move", "Relationships", "Images (binding)", "Fact IDs")
_VISUAL_CHOICES = ("mode", "mode_behavior", "visual_style", "visual_style_behavior", "color",
                   "typography", "icons", "image_strategy")


@dataclass
class _Page:
    path: Path
    canvas: ProjectViewBox
    language: str
    role: str
    title: str = ""
    title_source: str = ""
    text: list[str] = field(default_factory=list)
    fonts: set[str] = field(default_factory=set)
    sizes: set[str] = field(default_factory=set)
    paints: set[str] = field(default_factory=set)
    icons: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    markers: list[str] = field(default_factory=list)
    formulas: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)


def _confirmed_result(project: Path) -> dict:
    path = project / "confirm_ui" / "result.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("stage") != "final" or data.get("status") != "confirmed":
        return {}
    free = data.get("unrestricted_fields", [])
    if not isinstance(free, list) or not all(isinstance(name, str) for name in free):
        raise ValueError("confirm_ui/result.json unrestricted_fields must be a list of field names")
    for name in _VISUAL_CHOICES:
        if name.removesuffix("_behavior") in free:
            data.pop(name, None)
    return data


def _recorded(value: object, *, allow_none: bool = False) -> str:
    """Discard empty cells and unfinished scaffold instructions."""
    text = value.strip() if isinstance(value, str) else ""
    if text.casefold() == "none" and not allow_none:
        return ""
    if text.casefold() == "unknown" or text.startswith(("[fill", "{{")):
        return ""
    return text


def _outline_titles(design: str) -> dict[int, str]:
    titles = {}
    for block in split_spec_blocks(design).blocks:
        if block.kind == "slide":
            match = SLIDE_HEADING_RE.fullmatch(block.title.strip())
            heading = block.title.strip()[match.end(1):].lstrip(" -:–—")
            rows = dict(field_rows(design[block.start:block.end]))
            titles[int(match[1])] = _recorded(rows.get("Title")) or _recorded(heading)
    return titles


def _notes(project: Path, paths: list[Path]) -> tuple[dict[str, str], dict[str, str]]:
    directory = project / "notes"
    total = directory / "total.md"
    notes, titles = {}, {}
    if total.is_file():
        stems = [path.stem for path in paths]
        maps = build_match_maps(stems)
        # parse_total_md returns the matched SVG stems, discarding the original headings.
        for line in total.read_text(encoding="utf-8-sig").splitlines():
            if match := HEADING_RE.match(line):
                heading = match[2].strip()
                stem = match_title(heading, *maps, stems)
                if stem and (heading != stem or not heading.isascii() or " " in heading):
                    title = _NOTE_PREFIX_RE.sub("", heading)
                    if title:
                        titles.setdefault(stem, title)
        with redirect_stdout(sys.stderr):
            notes = parse_total_md(total, stems, verbose=False)
    for path in paths:
        split = directory / f"{path.stem}.md"
        if split.is_file() and not notes.get(path.stem):
            notes[path.stem] = split.read_text(encoding="utf-8-sig").strip()
    return notes, titles


def _frame_text(frame: ET.Element, owners: dict[ET.Element, None]) -> str:
    # A visible frame may contain hidden spans. A tail belongs to its parent.
    def fragments(node):
        if node in owners and node.text:
            yield node.text
        for child in node:
            yield from fragments(child)
            if child.tail and (node in owners or child.tail.isspace()):
                yield child.tail

    return " ".join("".join(fragments(frame)).split())


def _observe_text(page: _Page, root: ET.Element, parents: dict, note_title: str, outline_title: str) -> None:
    frames = {}
    for frame, node, style in iter_visible_text_styles(root):
        if is_hidden_element(node, parents):
            continue
        frames.setdefault(frame, {})[node] = None
        if family := style.get("font-family"):
            page.fonts.add(family)
        if size := style.get("font-size"):
            page.sizes.add(size)

    placeholders, semantic, top = [], [], []
    for frame, owners in frames.items():
        text = _frame_text(frame, owners)
        if not text:
            continue
        page.text.append(text)
        first = next(iter(owners))
        lineage = [first]
        while id(lineage[-1]) in parents:
            lineage.append(parents[id(lineage[-1])])
        if any(node.get("data-pptx-placeholder") == "title" for node in lineage):
            placeholders.append(text)
        if not any(ch.isalpha() for ch in text):
            continue
        if any(_TITLE_ID_RE.search(node.get("id", "")) for node in lineage):
            semantic.append(text)
        if len(text) <= 100:
            try:
                x, y = (float(first.get(key, frame.get(key, "0")).removesuffix("px")) for key in ("x", "y"))
                _, y = transform_point(accumulated_transform_matrix(first, parents), x, y)
            except ValueError:
                continue
            if 0 <= y <= float(page.canvas.height) / 3:
                top.append((y, text))

    choices = (
        ("title placeholder", " ".join(placeholders)),
        ("notes heading", note_title),
        ("existing outline", outline_title),
        ("semantic ID", next(iter(semantic), "")),
        ("top text", min(top, key=lambda item: item[0])[1] if top else ""),
    )
    page.title_source, page.title = next(
        ((source, value) for source, value in choices if value), ("SVG filename", page.path.stem),
    )


def _observe_page(path: Path, note_title: str, outline_title: str) -> _Page:
    try:
        original = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ValueError(f"Cannot read {path.name}: {exc}") from exc
    canvas = parse_project_svg_root(original, context=path.name)
    root, parents = expanded_svg_tree(original)
    page = _Page(
        path, canvas, root.get("lang") or root.get("{http://www.w3.org/XML/1998/namespace}lang", ""),
        root.get("data-pptx-page-role", ""),
    )
    _observe_text(page, root, parents, note_title, outline_title)
    for node in root.iter():
        if (has_non_visual_ancestor(node, root, parents) or is_hidden_element(node, parents)
                or has_zero_opacity(node, parents)):
            continue
        tag = node.tag.rsplit("}", 1)[-1]
        style = parse_inline_style(node.get("style"))
        for key in ("fill", "stroke"):
            value = style.get(key, node.get(key, ""))
            if value and value != "none":
                page.paints.add(value)
        if tag == "use" and node.get("data-icon"):
            page.icons.append(node.get("data-icon"))
        if tag == "a":
            page.links.append(svg_hyperlink_href(node))
        if target := node.get(SHAPE_HYPERLINK_ATTR):
            page.links.append(target)
        if formula := node.get(INLINE_FORMULA_ATTR):
            page.formulas.append(formula)
        if tag == "g" and native_replacement_kind(node) == "formula":
            page.formulas.append(_load_payload(node, "formula").get("latex") or _UNKNOWN)

    for marker in visible_active_native_markers(root):
        names = dict.fromkeys(filter(None, (marker["id"], marker["name"])))
        page.markers.append(" ".join([marker["kind"], *names]))
    for ref in visible_image_references(original, path):
        if not ref.href:
            continue
        if ref.inline:
            page.images.append("Embedded image")
            continue
        local = ref.resolved or external_image_reference_path(path.parent, ref.href)
        page.images.append(local.relative_to(path.parent.parent).as_posix() if local else ref.href)
    return page


def _image_credits(project: Path) -> dict[str, str]:
    path = project / "images" / "image_sources.json"
    if not path.exists():
        return {}
    manifest, error = read_image_sources_manifest(path)
    if error:
        raise ValueError(error)
    keys = ("provider", "author", "license_name", "license_tier", "source_page_url", "license_url", "attribution_text")
    return {
        "images/" + item["filename"]: " · ".join(str(item[key]) for key in keys if item.get(key))
        for item in manifest["items"]
    }


def _cell(value: object) -> str:
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "enabled" if value else "disabled"
    return " ".join(str(value or "").splitlines()).strip().replace("|", r"\|") or _UNKNOWN


def _table(headers: tuple[str, ...], rows) -> list[str]:
    def row(values):
        return "| " + " | ".join(_cell(value) for value in values) + " |"

    return [row(headers), row(["---"] * len(headers)), *(row(values) for values in rows)]


def _project_fields(
    project: Path, pages: list[_Page], info: dict, confirmed: dict, format_name: str,
) -> dict[str, object]:
    languages = {page.language for page in pages if page.language}
    language = next(iter(languages)) if len(languages) == 1 else ""
    original_mode = info.get("Outline Mode") or confirmed.get("outline_mode")
    fields = {
        "Project Name": _recorded(info.get("Project Name")) or project.name,
        "Canvas Format": format_name,
        "Page Count": len(pages),
        "Outline Mode": "planned",
        "Original Outline Mode": original_mode or ("planned" if info or confirmed else ""),
        "Primary Language": _recorded(info.get("Primary Language")) or confirmed.get("primary_language") or language,
    }
    records = {
        "Target Audience": "audience",
        "Communication Intent": "communication_intent",
        "Desired Audience Outcome": "audience_outcome",
        "Core Message / Ask / Action": "core_message",
        "Delivery Context": "delivery_context",
        "Artifact Afterlife": "artifact_afterlife",
        "Reading Mode": "delivery_purpose",
        "Content Strategy": "content_divergence",
        "Design Style": "visual_style",
        "Image Usage": "image_usage",
        "AI Image Acquisition Path": "image_ai_path",
        "Spec Refinement": "refine_spec",
        "Speaker Notes": "proactive_speaker_notes",
        "Custom Animations": "proactive_custom_animations",
        "Narration Audio": "proactive_narration_audio",
        "Required Coverage": "required_coverage",
    }
    for label, key in records.items():
        image_choice = key in ("image_usage", "image_ai_path")
        fallback = confirmed.get(key)
        if isinstance(fallback, str):
            fallback = _recorded(fallback, allow_none=image_choice)
        fields[label] = _recorded(info.get(label), allow_none=image_choice) or fallback
    legacy_mode = _recorded(info.get("Generation Mode")) or _recorded(confirmed.get("generation_mode"))
    if legacy_mode:
        fields["Generation Mode"] = legacy_mode
    acquisition = "AI Image Acquisition Path"
    # A superseded UI receipt cannot resolve conflicting acquisition permissions.
    if ("image_ai_path" in confirmed and fields[acquisition] != "none"
            and confirmed["image_ai_path"] != fields[acquisition]):
        fields[acquisition] = _UNKNOWN
    if fields["Speaker Notes"] is False and confirmed.get("proactive_narration_audio") is True:
        fields["Speaker Notes"] = "enabled — Narration Audio dependency"
    return fields


def _slide_lines(number: int, page: _Page, notes: str, motion: dict) -> list[str]:
    lines = [
        "", f"#### Slide {number:02d} - {_cell(page.title)}", "",
        f"- **SVG**: {_cell(page.path.name)}",
        f"- **Title**: {_cell(page.title)}",
        f"- **Title source**: {page.title_source}",
        *(f"- **{key}**: {_UNKNOWN}" for key in _PAGE_INTENT),
        "- **Observed text**:",
        *(f"  - {text}" for text in page.text),
    ]
    for label, items in (
        ("Icons", page.icons), ("Observed images", sorted(page.images)), ("Native markers", page.markers),
        ("Mathematical content", page.formulas), ("Hyperlinks", page.links),
    ):
        if items:
            lines.append(f"- **{label}**: " + " · ".join(_cell(item) for item in items))
    if motion:
        lines.append(f"- **Animation**: {_cell(motion)}")
    if notes:
        lines += ["- **Speaker notes**:", "", *("> " + line for line in notes.splitlines())]
    return lines


def _render(
    project: Path, pages: list[_Page], info: dict, confirmed: dict, notes: dict, animations: dict,
) -> tuple[str, list[str]]:
    canvas = pages[0].canvas
    format_name = next((item["name"] for item in CANVAS_FORMATS.values()
                        if item["viewbox"] == canvas.canonical), "Custom")
    fields = _project_fields(project, pages, info, confirmed, format_name)
    unknown = [label for label, value in fields.items() if _cell(value) == _UNKNOWN]
    if "Content Strategy" in unknown:
        unknown.append("content_divergence")
    unknown.extend(_PAGE_INTENT)
    fonts = load_theme_font_spec_from_pages(project)
    credits = _image_credits(project)
    icons = sorted({icon for page in pages for icon in page.icons})
    images = sorted({image for page in pages for image in page.images})
    local = [name for name in images if Path(name).parent == Path("images") and not re.search(r"[\\:]", name)]
    unresolved = sorted(set(images) - set(local))
    if unresolved:
        unknown.append("Assets to import into images/ before promotion")
    if icons:
        unknown.append("Icon meanings")
    if any(not credits.get(image) for image in images):
        unknown.append("Image provenance")
    if not fonts:
        unknown.append("Theme fonts")

    def inventory(attribute: str) -> str:
        return ", ".join(sorted({item for page in pages for item in getattr(page, attribute)})) or "No observations"

    lines = [
        "<!-- ppt-master-schema: design-spec/v1 -->",
        f"# {_cell(fields['Project Name'])} - Design Spec (as-built)", "",
        "> Review draft. Section IX records the finished pages. Original Outline Mode describes planning.",
        "> Observed assets, text and styles carry no future binding or acquisition permission.", "",
        "## I. Project Information", "",
        *_table(("Item", "Value"), fields.items()), "",
        f"- **content_divergence**: {_cell(fields['Content Strategy'])}",
        f"- **Confirmed UI receipt**: {'confirm_ui/result.json' if confirmed else 'No confirmed receipt'}",
    ]
    for key in ("design_spec_depth", "design_direction_mode", "restricted_fields", "unrestricted_fields",
                "image_notes", "reference_doc", "custom_requirements"):
        if key in confirmed:
            lines.append(f"- **{key}**: {_cell(confirmed[key])}")
    lines += [
        "", "## II. Canvas Specification", "",
        *_table(("Property", "Value"), [
            ("Format", format_name), ("Dimensions", f"{canvas.width} × {canvas.height}"),
            ("viewBox", "`" + canvas.canonical + "`"),
        ]),
        "", "## III. Visual Theme", "",
        f"- **Observed fills and strokes**: {inventory('paints')}",
    ]
    for key in _VISUAL_CHOICES:
        if key in confirmed:
            lines.append(f"- **Confirmed {key}**: {_cell(confirmed[key])}")
    lines += [
        "", "## IV. Typography System", "",
        f"- **Observed font families**: {inventory('fonts')}",
        f"- **Observed font sizes**: {inventory('sizes')}",
        f"- **Inferred major theme font**: {fonts.major_family if fonts else _UNKNOWN}",
        f"- **Inferred minor theme font**: {fonts.minor_family if fonts else _UNKNOWN}",
        "", "## V. Layout Principles", "",
        f"- **Observed page roles**: {', '.join(p.role or _UNKNOWN for p in pages)}",
        "", "## VI. Icon Usage Specification", "",
        *_table(("Icon Path", "Meaning"), [(icon, _UNKNOWN) for icon in icons]),
        "", "## VII. Visualization Reference List", "",
    ]
    if any(not p.role for p in pages):
        unknown.append("Missing page roles")
    markers = [f"- P{i:02d} · {_cell(marker)}" for i, page in enumerate(pages, 1) for marker in page.markers]
    lines += markers or ["No active native chart or table markers observed."]
    lines += [
        "", "## VIII. Image Resource List", "",
        "Existing project files are supplied inputs for reuse. Content records original credits where available.",
        "",
        *_table(("Filename", "Content", "Crop Policy", "Acquire Via", "Status"), [
            (name, credits.get(name), "adaptive", "user", "Existing") for name in local
        ]),
        *(f"- Unresolved asset: {_cell(name)} (credit: {_UNKNOWN})" for name in unresolved),
        "", "## IX. Content Outline", "",
        "### Part 1 - Observed slides",
    ]
    if "defaults" in animations:
        lines.append(f"\n- **Animation defaults**: {_cell(animations['defaults'])}")
    slides = animations.get("slides", {})
    for number, page in enumerate(pages, 1):
        stem = page.path.stem
        lines.extend(_slide_lines(number, page, notes.get(stem, ""), slides.get(stem, {})))

    lines += [
        "", "## X. Speaker Notes Requirements", "",
        f"- **Generation**: {_cell(fields['Speaker Notes'])}",
        f"- **Observed notes**: {sum(bool(notes.get(page.path.stem)) for page in pages)} of {len(pages)} slides",
        "", "## Unknown / Unrecoverable Fields", "",
        *(f"- {name}" for name in unknown),
        "", "## Promotion to design_spec.md for spec_review", "",
        "1. Resolve every `Unknown` with the owner. Verify titles, source rights and delivery settings. "
        "Keep only confirmed constraints and remove unused optional fields and archive annotations.",
        "2. Save the cleaned design_spec.md, review it with the owner in spec_review when requested "
        "and obtain approval before compiling.",
        "3. Run `python3 scripts/project_manager.py compile-lock <project_path>`.",
        "4. Run `python3 scripts/project_manager.py validate <project_path>`.",
        "5. Run quick-verify for delivery. Never reuse an old quality report from svg_quality_checker.py.", "",
    ]
    return "\n".join(lines), unknown


def reconstruct_spec(project: Path, output_dir: Path | None = None) -> dict[str, object]:
    """Publish only the as-built Markdown file after reading all source artifacts."""
    project = project.resolve()
    paths = discover_slide_svgs(project / "svg_output")
    if not paths:
        raise ValueError(f"No slides found in {project / 'svg_output'}")
    directory = output_dir.resolve() if output_dir is not None else project / "analysis"
    if directory.is_symlink() or directory.is_relative_to((project / "svg_output").resolve()):
        raise ValueError("Choose a regular output directory outside svg_output")
    target = directory / "design_spec.as-built.md"
    if target.is_symlink():
        raise ValueError(f"Refusing to write through a symbolic link: {target}")
    source = project / "design_spec.md"
    design = source.read_text(encoding="utf-8-sig") if source.is_file() else ""
    titles = _outline_titles(design)
    notes, headings = _notes(project, paths)
    pages = [_observe_page(path, headings.get(path.stem, ""), titles.get(i, "")) for i, path in enumerate(paths, 1)]
    if any(page.canvas != pages[0].canvas for page in pages):
        raise ValueError("Slides in svg_output have inconsistent viewBoxes")
    animations = load_animation_config(project) or {}
    if not isinstance(animations.get("slides", {}), dict):
        raise ValueError("animations.json slides must be an object")
    text, unknown = _render(project, pages, project_information(design), _confirmed_result(project), notes, animations)
    directory.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=directory, mode="w", encoding="utf-8", newline="\n", delete=False)
    try:
        with tmp:
            tmp.write(text)
        os.replace(tmp.name, target)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return {"path": str(target), "page_count": len(pages), "unknown_fields": unknown}
