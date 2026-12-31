#!/usr/bin/env python3
"""
PPT Master - Execution Lock Compiler

Project declared design constraints into a validated spec-lock/v1 document.

Usage:
    Import compile_lock() or render_lock().

Examples:
    python3 scripts/project_manager.py compile-lock projects/demo --json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path

from project_utils import CANVAS_FORMATS, normalize_canvas_format
from slide_roster import discover_slide_svgs
from svg_to_pptx.canvas_contract import parse_project_viewbox

from .image_policy import design_image_sources, image_source_allowed
from .paths import SCHEMA_DIR
from .project_specs import (
    IMAGE_TERMINAL_STATUSES,
    current_spec_lock_forbidden,
    validate_markdown_text,
)
from .spec_blocks import (
    REFERENCE_ALLOWED_SECTIONS,
    field_rows,
    heading_title,
    image_resource_rows,
    is_reference_heading,
    markdown_headings,
    markdown_lines,
    outline_mode,
    project_information,
    split_spec_blocks,
    strip_reference_subsections,
    table_rows,
)


_OPTIONAL = (
    "mode", "visual_style", "colors", "typography", "icons", "images",
    "page_rhythm", "page_visualizations",
)
_STRUCTURE_MAPS = ("pptx_masters", "pptx_layouts", "page_pptx_layouts", "page_layouts")
_COLOR_KEYS = {"background": "bg", "secondary_background": "secondary_bg", "body_text": "text"}


def _key(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.casefold()).strip("_")


def _fixed(value: str) -> str:
    return "" if value.casefold() == "unrestricted" else value


def _fields(body: str) -> dict[str, str]:
    return {_key(k): v for k, v in field_rows(body) if _fixed(v)}


def _table_rows(body: str) -> Iterator[dict[str, str]]:
    for row in table_rows(body):
        yield {_key(key): _fixed(value) for key, value in row.items()}


def _add(rows: dict[str, str], key: str, value: str) -> None:
    if not key or key in rows:
        raise ValueError(f"design_spec.md: missing or duplicate key {key!r}")
    rows[key] = value


def _communication(info: dict[str, str]) -> dict[str, str]:
    language = info.get("Primary Language", "")
    if not _fixed(language):
        raise ValueError("design_spec.md §I requires Primary Language (BCP-47)")
    objective = (info.get("Communication Intent", ""), info.get("Desired Audience Outcome", ""))
    rows = {
        "primary_language": language,
        "audience": info.get("Target Audience", ""),
        "objective": " / ".join(filter(None, objective)),
        "core_message": info.get("Core Message / Ask / Action", ""),
    }
    if reading := _fixed(info.get("Reading Mode", "")):
        rows["consumption_mode"] = reading
    return rows


def color_role(label: str) -> str:
    """Map a Design Spec role label to the corresponding lock key."""
    role = _key(label)
    return _COLOR_KEYS.get(role, role)


def _theme(body: str) -> dict[str, dict[str, str]]:
    fields = _fields(body)
    result = {"mode": {}, "visual_style": {}, "colors": {}}
    for row in _table_rows(body):
        if color := row.get("hex"):
            _add(result["colors"], color_role(row.get("role", "")), color)
    headings = list(markdown_headings(body))
    for index, (offset, level, heading) in enumerate(headings):
        if level != 3 or heading_title(heading).casefold() != "color scheme":
            continue
        end = headings[index + 1][0] if index + 1 < len(headings) else len(body)
        bullets = "\n".join(line for _, line in markdown_lines(body[offset:end]) if line.strip().startswith("- "))
        for label, value in field_rows(bullets):
            if _fixed(value):
                _add(result["colors"], color_role(label), value)
    for selector in ("mode", "visual_style", "image_rendering"):
        target = result["colors" if selector == "image_rendering" else selector]
        for key in (selector, selector + "_behavior", selector + "_references"):
            if key in fields:
                if selector not in fields:
                    raise ValueError(f"design_spec.md §III: {key} requires {selector}")
                _add(target, key, fields[key])
    return result


def _typography(body: str) -> dict[str, str]:
    rows = {}
    for key, value in _fields(body).items():
        if key.endswith("_stack"):
            _add(rows, key.removesuffix("_stack") + "_family", value)
        elif key.endswith("_family"):
            _add(rows, key, value)
    for row in _table_rows(body):
        role = _key(row.get("purpose") or row.get("role", ""))
        if role == "page_title":
            role = "title"
        for column in ("size", "size_px", "anchor_size", "anchor_size_px"):
            if size := row.get(column):
                _add(rows, role, size.removesuffix("px").strip())
        if family := row.get("font") or row.get("stack") or row.get("font_family"):
            _add(rows, role + "_family", family)
    # The legacy default also binds titles. Never extend a body-only choice.
    if "body_family" in rows and "title_family" in rows:
        rows.setdefault("font_family", rows["body_family"])
    return rows


def _icons(body: str) -> dict[str, str]:
    fields = _fields(body)
    rows = {}
    if library := fields.get("primary_bundled_library") or fields.get("library"):
        # System emoji do not select a bundled SVG library.
        if library.casefold() == "emoji":
            library = "none"
        rows["library"] = library
    paths = [row["icon_path"] for row in _table_rows(body) if row.get("icon_path")]
    if paths:
        rows["inventory"] = ", ".join(paths)
    elif library == "none":
        rows["inventory"] = "none"
    if "stroke_width" in fields:
        rows["stroke_width"] = fields["stroke_width"]
    return rows


def _images(body: str, sources: list[str]) -> dict[str, str]:
    result = {}
    seen = set()
    for row in image_resource_rows(body):
        name = row.get("Filename", "").removeprefix("images/")
        if not name or name in seen or re.search(r"[/\\:]", name):
            raise ValueError(f"design_spec.md §VIII: invalid or repeated Filename {name!r}")
        seen.add(name)
        source = row.get("Acquire Via", "").casefold()
        crop = row.get("Crop Policy", "").casefold()
        status = row.get("Status", "").casefold()
        if not image_source_allowed(source, sources):
            raise ValueError(
                f"design_spec.md §VIII: Acquire Via {source!r} for {name!r} conflicts with "
                f"§I Image Usage {', '.join(sources)}"
            )
        if source not in IMAGE_TERMINAL_STATUSES or status not in (
            "pending", "failed", *IMAGE_TERMINAL_STATUSES[source]
        ):
            raise ValueError(f"design_spec.md §VIII: invalid Acquire Via or Status for {name!r}")
        if row.get("Type", "").casefold() not in {"illustration sheet", "source"}:
            result[f"image_{len(result) + 1:02d}"] = f"images/{name} | source={source} | crop={crop}"
    return result


def _visualizations(body: str) -> dict[str, str]:
    result = {}
    for row in _table_rows(body):
        page = row.get("page", "")
        match = re.fullmatch(r"(?:P|Slide\s+)?0*([1-9][0-9]*)", page, re.I)
        if not match:
            raise ValueError(f"design_spec.md §VII: invalid Page {page!r}")
        family = row.get("family", "").casefold()
        template = row.get("template", "").removesuffix(".svg").removeprefix(family + "/")
        _add(result, f"P{int(match[1]):02d}", f"{family}/{template}")
    return result


def _structure(
    sections: dict[str, str], slides: dict[str, dict[str, str]], project: Path
) -> dict[str, dict[str, str]]:
    """Keep explicit mappings, or derive their identities from selected prototypes."""
    controls = _fields(sections.get("pptx_structure", ""))
    info = _fields(sections.get("I", ""))
    if mode := info.get("pptx_structure_mode") or info.get("pptx_structure") or info.get("native_structure_mode"):
        _add(controls, "mode", mode)
    for key in ("template_reuse_scope", "template_adherence"):
        if key in info:
            _add(controls, key, info[key])
    if controls.get("template_reuse_scope") == "visual-only" or info.get("template_application") == "visual-only":
        if controls.get("template_reuse_scope") not in (None, "style", "visual-only"):
            raise ValueError("visual-only conflicts with the structured Template Reuse Scope")
        controls["template_reuse_scope"] = "style"
    maps = {}
    for name in _STRUCTURE_MAPS:
        rows = {}
        for key, value in field_rows(sections.get(name, "")):
            _add(rows, key, value)
        maps[name] = rows
    pages = maps["page_layouts"]
    for page, prototype in pages.items():
        pages[page] = prototype.removeprefix("templates/").removesuffix(".svg")
    for page, slide in slides.items():
        if prototype := slide.get("prototype") or slide.get("template_prototype"):
            _add(pages, page, prototype.removeprefix("templates/").removesuffix(".svg"))
        if layout := slide.get("output_layout") or slide.get("pptx_layout"):
            _add(maps["page_pptx_layouts"], page, layout)

    from svg_to_pptx.pptx_package.template_structure import (
        TemplateStructureError,
        parse_template_slide,
        template_replication_mode,
    )

    directory = project / "templates"
    installed = discover_slide_svgs(directory)
    mirror = template_replication_mode(directory) == "mirror"
    scope = controls.get("template_reuse_scope")
    if scope == "style" or controls.get("mode") == "flat" or not (
        mirror or installed or any(maps.values()) or controls.get("mode") or scope
        or any(directory.glob("design_spec.layout.*.md")) or any(directory.glob("design_spec.deck.*.md"))
    ):
        controls.setdefault("mode", "flat")
        return {"pptx_structure": controls, **maps}
    if not slides:
        kind = "Mirror" if mirror else "Structured"
        raise ValueError(f"{kind} templates require Outline Mode: planned")
    controls.setdefault("mode", "structured")
    controls.setdefault("template_reuse_scope", "mirror" if mirror else "layout")
    controls.setdefault("template_adherence", "strict")
    # Only a complete numbered 1:1 roster is unambiguous without an explicit plan.
    if not pages and len(installed) == len(slides):
        for page, svg in zip(slides, installed):
            if re.match(r"^0*" + str(int(page[1:])) + r"(?!\d)", svg.stem):
                pages[page] = svg.stem
    if set(pages) != set(slides):
        raise ValueError("Declare one Prototype per Slide in §IX or provide ## page_layouts")
    # Use only installed filenames. Never read paths from an unchecked plan.
    files = {svg.stem: svg for svg in installed if svg.resolve().parent == directory.resolve()}
    for page, basename in pages.items():
        if basename not in files:
            raise ValueError(f"Unknown template prototype {basename!r} for {page}")
        try:
            spec = parse_template_slide(files[basename], int(page[1:]))
        except TemplateStructureError as exc:
            raise ValueError(str(exc)) from exc
        maps["pptx_masters"].setdefault(spec.master_key, spec.master_name)
        key = maps["page_pptx_layouts"].setdefault(page, spec.layout_key)
        if key == spec.layout_key:
            definition = f"{spec.master_key} | {spec.layout_name} | template:{basename}"
            maps["pptx_layouts"].setdefault(key, definition)
    return {"pptx_structure": controls, **maps}


def _validate_lock(text: str, project: Path, structured: bool) -> None:
    errors = validate_markdown_text(
        text, SCHEMA_DIR / "spec_lock.schema.json", markdown_path=project / "spec_lock.md"
    )
    if not errors and structured:
        from svg_to_pptx.pptx_package.template_structure import (
            TemplateStructureError,
            load_pptx_structure_lock,
            template_prototype_lock_errors,
        )

        try:
            lock = load_pptx_structure_lock(project, text=text)
            errors.extend(template_prototype_lock_errors(lock))
        except TemplateStructureError as exc:
            errors.append(str(exc))
    if errors:
        raise ValueError("\n".join(errors))


def render_lock(design: str, project: Path) -> str:
    """Render a validated design into memory, independent of any existing lock."""
    info = project_information(design)
    sections = {}
    slides = {}
    seen_sections: set[str] = set()
    current_outline_is_reference = False
    mode = outline_mode(design)
    for block in split_spec_blocks(design).blocks:
        body = design[block.start:block.end]
        if block.kind == "slide":
            if not current_outline_is_reference and mode != "unrestricted":
                slides["P" + block.key.removeprefix("slide:")] = _fields(body)
        elif block.kind in ("section", "outline"):
            key_norm = block.section.casefold()
            if key_norm in seen_sections:
                raise ValueError(f"design_spec.md: duplicate H2 section {block.section!r}")
            seen_sections.add(key_norm)
            is_ref = is_reference_heading(block.title)
            if is_ref and block.section not in REFERENCE_ALLOWED_SECTIONS:
                raise ValueError(
                    f"design_spec.md: section {block.title!r} cannot use (Reference)"
                )
            if block.kind == "outline":
                current_outline_is_reference = is_ref
            if not is_ref:
                sections[block.section] = body

    canvas = _fields(sections.get("II", ""))
    if not canvas.get("format"):
        raise ValueError("design_spec.md §II requires Format")
    format_key = normalize_canvas_format(canvas["format"])
    if format_key in CANVAS_FORMATS:
        canvas["format"] = format_key
    viewbox = parse_project_viewbox(canvas.get("viewbox"), context="design_spec.md §II viewBox")
    rhythm = {
        page: value for page, slide in slides.items()
        if (value := slide.get("rhythm") or slide.get("page_rhythm"))
    }
    for page, value in field_rows(sections.get("page_rhythm", "")):
        _add(rhythm, page, value)
    data = {
        "canvas": {"viewBox": viewbox.canonical, "format": canvas["format"]},
        "communication": _communication(info),
        "project": {"outline_mode": outline_mode(design), "page_count": info.get("Page Count", "")},
        **_theme(strip_reference_subsections(sections.get("III", ""))),
        "typography": _typography(strip_reference_subsections(sections.get("IV", ""))),
        "icons": _icons(strip_reference_subsections(sections.get("VI", ""))),
        "images": _images(sections.get("VIII", ""), design_image_sources(info)),
        "page_rhythm": rhythm,
        "page_visualizations": _visualizations(strip_reference_subsections(sections.get("VII", ""))),
        **_structure(sections, slides, project),
    }
    lines = ["<!-- ppt-master-schema: spec-lock/v1 -->", "# Execution Lock"]
    for section, rows in data.items():
        if rows:
            lines.extend(("", f"## {section}"))
            lines.extend(f"- {key}: {value}".rstrip() for key, value in rows.items())
    lines.extend(("", "## forbidden"))
    lines.extend(f"- {row}" for row in current_spec_lock_forbidden())
    for section in ("Forbidden", "XI"):
        for offset, line in markdown_lines(sections.get(section, "")):
            row = line.strip()
            if offset == 0 or not row:
                continue
            if not re.fullmatch(r"- \S.*\s+\(user\)", row):
                raise ValueError(f"design_spec.md Forbidden: expected '- <rule> (user)', found {row!r}")
            lines.append(row)
    text = "\n".join(lines) + "\n"
    _validate_lock(text, project, data["pptx_structure"]["mode"] == "structured")
    return text


def compile_design(design: str, project: Path) -> str:
    """Validate a candidate source before rendering its in-memory projection."""
    errors = validate_markdown_text(
        design, SCHEMA_DIR / "design_spec.schema.json", markdown_path=project / "design_spec.md",
        check_projection=False,
    )
    if errors:
        raise ValueError("\n".join(errors))
    return render_lock(design, project)


def compile_lock(project: Path) -> dict[str, object]:
    """Validate before writing and atomically publish the complete lock."""
    project = Path(project).resolve()
    target = project / "spec_lock.md"
    design = (project / "design_spec.md").read_text(encoding="utf-8-sig")
    text = compile_design(design, project)
    tmp = tempfile.NamedTemporaryFile(dir=project, mode="w", encoding="utf-8", newline="\n", delete=False)
    try:
        with tmp:
            tmp.write(text)
        os.replace(tmp.name, target)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    info = project_information(design)
    locked = re.findall(r"^## (\w+)$", text, re.M)
    images_excluded = design_image_sources(info) == ["none"]
    return {
        "path": str(target),
        "outline_mode": outline_mode(design),
        "page_count": info["Page Count"],
        "locked": locked,
        "unrestricted": [
            name for name in _OPTIONAL
            if name not in locked and not (name == "images" and images_excluded)
        ],
    }
