#!/usr/bin/env python3
"""
PPT Master - Theme Fonts

Resolve and apply theme typography shared by SVG conversion and PPTX assembly.

Usage:
    Import resolve_theme_fonts and apply_theme_font_spec from this module.

Examples:
    spec = resolve_theme_fonts(project_path, "zh-Hans")

Dependencies:
    Standard library and PPT Master sibling modules.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from font_resolver import EAST_ASIAN_SCRIPTS, resolve_font_face
from language_tags import language_base, language_uses_rtl
from project_management.project_specs import parse_spec_lock
from slide_roster import discover_slide_svgs
from svg_xml import read_svg_root

from .text_properties import _resolve_font_sizes, iter_visible_text_styles
from .utils import (
    _explicit_language_script,
    _project_effective_presentation_value,
    east_asian_script,
    font_px_to_hpt,
    parse_font_family,
    split_project_text_clusters,
)


DML_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PML_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
_TITLE_PLACEHOLDER_TYPES = frozenset({"title", "subtitle"})
_BODY_PLACEHOLDER_TYPES = frozenset({
    "body",
    "date",
    "footer",
    "slide-number",
})
_DEFAULT_MASTER_TITLE_PX = 40.0
_DEFAULT_MASTER_BODY_PX = 24.0
_MIN_BODY_SAMPLE_PX = 14.0
_MIN_INFERRED_MASTER_BODY_PX = 16.0
# Keep short number-led headings such as "2026 AI" eligible as titles.
_UNIT_AMOUNT_RE = re.compile(
    r"\s*[+−-]?\d+(?:[,.]\d+)*\s*"
    r"(?:[KMGT]?(?:Wh?|Hz|B|bps|m[²³]?|g|s|J)|USD|CNY|RMB|[万亿]?[元人件台吨]|[年月日天倍万亿])\s*",
    re.IGNORECASE,
)


class ThemeFontError(RuntimeError):
    """Raised when a project theme-font contract cannot be loaded or applied."""


@dataclass(frozen=True)
class ThemeFontFace:
    """Concrete Latin, East Asian, and complex-script theme faces."""

    latin: str
    ea: str
    cs: str

    def matches(self, fonts: dict[str, str]) -> bool:
        """Return whether resolved SVG fonts represent this theme face."""
        return fonts.get("latin") == self.latin and fonts.get("ea") == self.ea


@dataclass(frozen=True)
class ThemeFontSpec:
    """Major/minor theme fonts derived from locked or observed typefaces."""

    major: ThemeFontFace
    minor: ThemeFontFace
    major_family: str
    minor_family: str
    # Supplemental theme scripts (``Arab``, ``Hebr``, ``Thai``, ``Deva``, ...)
    # the deck's primary language writes in; they take the locked
    # complex-script face instead of the Office factory default.
    cs_scripts: tuple[str, ...] = ()
    ea_script: str | None = None


@dataclass(frozen=True)
class MasterTextStyleSpec:
    """Title/body defaults written to one generated slide master's txStyles."""

    title_hpt: int
    body_hpt: int

    @property
    def body_levels_hpt(self) -> tuple[int, ...]:
        """Return a deterministic nine-level PowerPoint body-size hierarchy."""
        factors = (16, 15, 14, 13, 12, 11, 10, 9, 8)
        minimum = min(self.body_hpt, 800)
        sizes = []
        for factor in factors:
            scaled = round((self.body_hpt * factor / 16) / 50) * 50
            sizes.append(max(minimum, scaled))
        return tuple(sizes)


@dataclass
class _ThemeRun:
    role: str
    size: float
    style: dict[str, str]
    semantic: bool
    chars: int


def _node_has_word_char(node: ET.Element) -> bool:
    """Return whether a text node carries alphabetic or CJK characters."""
    for text in (node.text, *(child.tail for child in node)):
        if text and any(ch.isalpha() for ch in text):
            return True
    return False


def _iter_theme_runs(
    root: ET.Element, *, exclude_shifted: bool = False,
) -> Iterator[_ThemeRun]:
    """Classify painted text by placeholder or, for flat slides, relative size."""
    sizes, _ = _resolve_font_sizes(root)
    parents = {id(child): node for node in root.iter() for child in node}
    runs = list(iter_visible_text_styles(root))
    if exclude_shifted:
        # A small subscript in a headline must not become a body sample.
        runs = [run for run in runs if run[1].get("baseline-shift") not in {"sub", "super"}] or runs
    if not runs:
        return
    # A unit can be styled separately from its value in a nested tspan.
    frames = {frame for frame, _, _ in runs}
    amounts = {frame for frame in frames if _UNIT_AMOUNT_RE.fullmatch("".join(frame.itertext()))}
    word_runs = [run for run in runs if run[0] not in amounts and _node_has_word_char(run[1])]
    title_pool = word_runs or runs
    largest = max(sizes[id(node)] for _, node, _ in title_pool)
    has_smaller = any(sizes[id(node)] < largest for _, node, _ in runs)
    ordinary = []
    counted = set()
    for frame, node, style in runs:
        size = sizes[id(node)]
        parent = parents.get(id(frame))
        placeholder = parent.get("data-pptx-placeholder") if parent is not None else None
        # The style iterator repeats a node for each child tail. Count its
        # own text and tails once, leaving nested spans to their own styles.
        chars = 0
        if node not in counted:
            counted.add(node)
            for text in (node.text, *(child.tail for child in node)):
                if text:
                    chars += sum(not ch.isspace() for ch in split_project_text_clusters(text))
        if placeholder in {"title", "body"}:
            yield _ThemeRun(placeholder, size, style, True, chars)
        else:
            if size > largest:
                # An oversized KPI is evidence for neither majorFont nor minorFont.
                continue
            title = size == largest and (has_smaller or size >= _DEFAULT_MASTER_TITLE_PX)
            ordinary.append(_ThemeRun("title" if title else "body", size, style, False, chars))
    yield from ordinary


def iter_theme_text(
    root: ET.Element, *, exclude_shifted: bool = False,
) -> Iterator[tuple[str, float, dict[str, str]]]:
    """Yield the role, size and style of each painted text run."""
    for run in _iter_theme_runs(root, exclude_shifted=exclude_shifted):
        yield run.role, run.size, run.style


def infer_master_text_style_spec(
    svg_files: list[Path],
    *,
    include_visible_text: bool = False,
    exclude_shifted: bool = False,
) -> tuple[MasterTextStyleSpec, float, float]:
    """Infer Master defaults from structured carriers or visible text runs."""
    title_sizes: list[float] = []
    body_sizes: list[float] = []
    placeholder_types = _TITLE_PLACEHOLDER_TYPES | _BODY_PLACEHOLDER_TYPES
    for svg_path in svg_files:
        try:
            root = read_svg_root(svg_path)
        except (OSError, ET.ParseError) as exc:
            raise ThemeFontError(
                f"Cannot infer Master text defaults from {svg_path}: {exc}"
            ) from exc
        if include_visible_text:
            for role, size, _style in iter_theme_text(root, exclude_shifted=exclude_shifted):
                (title_sizes if role == "title" else body_sizes).append(size)
            continue
        parents = {id(child): node for node in root.iter() for child in node}
        sizes, _ = _resolve_font_sizes(root)
        for slot in root.iter():
            placeholder = slot.get("data-pptx-placeholder")
            if placeholder not in placeholder_types:
                continue
            target = (
                title_sizes
                if placeholder in _TITLE_PLACEHOLDER_TYPES
                else body_sizes
            )
            for carrier in slot.iter():
                if carrier.get("data-pptx-carrier") != "true":
                    continue
                if _project_effective_presentation_value(carrier, "font-size", parents):
                    target.append(sizes[id(carrier)])

    title_px = (
        float(statistics.median(title_sizes))
        if title_sizes
        else _DEFAULT_MASTER_TITLE_PX
    )
    body_px = (
        float(statistics.median(body_sizes))
        if body_sizes
        else _DEFAULT_MASTER_BODY_PX
    )
    if include_visible_text:
        body_px = max(body_px, _MIN_INFERRED_MASTER_BODY_PX)
    return (
        MasterTextStyleSpec(
            title_hpt=font_px_to_hpt(title_px),
            body_hpt=font_px_to_hpt(body_px),
        ),
        title_px,
        body_px,
    )


def _font_face(font_family: str, language: str | None = None) -> ThemeFontFace:
    fonts = parse_font_family(font_family, language)
    return ThemeFontFace(
        latin=fonts["latin"],
        ea=fonts["ea"],
        cs=fonts["latin"],
    )


def _typography_rows(lock_path: Path) -> dict[str, str]:
    try:
        rows = parse_spec_lock(lock_path).get("typography")
    except (OSError, ValueError) as exc:
        raise ThemeFontError(f"Cannot read {lock_path}: {exc}") from exc
    if rows is not None and not any(rows.values()):
        raise ThemeFontError("spec_lock.md typography is empty; supply a face or size, or omit the section")
    return rows or {}


def load_theme_font_spec(
    project_path: Path,
    language: str | None = None,
) -> ThemeFontSpec | None:
    """Load major/minor theme fonts from ``spec_lock.md`` typography rows."""
    lock_path = project_path / "spec_lock.md"
    if not lock_path.is_file():
        return None
    return _font_spec_from_rows(_typography_rows(lock_path), language)


def _font_spec_from_rows(
    rows: dict[str, str], language: str | None,
) -> ThemeFontSpec | None:
    default_family = rows.get("font_family")
    major_family = rows.get("title_family") or default_family
    minor_family = rows.get("body_family") or default_family
    if not major_family or not minor_family:
        return None
    return ThemeFontSpec(
        major=_font_face(major_family, language),
        minor=_font_face(minor_family, language),
        major_family=major_family,
        minor_family=minor_family,
        cs_scripts=_complex_theme_scripts(language),
        ea_script=east_asian_script(language),
    )


def _dominant_family(weights: Counter[str]) -> str | None:
    """Break equal character counts in paint order."""
    return max(weights, key=weights.get, default=None)


def load_theme_font_spec_from_pages(
    project_path: Path,
    language: str | None = None,
    *,
    exclude_shifted: bool = False,
    svg_files: list[Path] | None = None,
) -> ThemeFontSpec | None:
    """Derive theme families by visible character weight, preferring carriers.

    Pool ordinary body runs across content pages. A cover subtitle is a
    fallback when no body samples are available beyond the first page.
    """
    title_family = body_family = small_family = root_family = None
    first_body = None
    first_weight = 0
    deck_body: Counter[str] = Counter()
    default_family = parse_font_family("", language)["latin"]
    if svg_files is None:
        svg_files = discover_slide_svgs(project_path / "svg_output")
    for index, page in enumerate(svg_files):
        try:
            root = read_svg_root(page)
        except ET.ParseError:
            continue
        except OSError as exc:
            raise ThemeFontError(f"Cannot infer theme fonts from {page}: {exc}") from exc
        carriers = {"title": Counter(), "body": Counter()}
        titles, body, small = Counter(), Counter(), Counter()
        for run in _iter_theme_runs(root, exclude_shifted=exclude_shifted):
            family = run.style.get("font-family") or default_family
            if run.semantic:
                carriers[run.role][family] += run.chars
            elif run.role == "title":
                titles[family] += run.chars
            elif run.size >= _MIN_BODY_SAMPLE_PX:
                body[family] += run.chars
            else:
                small[family] += run.chars

        title_family = title_family or _dominant_family(carriers["title"] or titles)
        body_family = body_family or _dominant_family(carriers["body"])
        root_family = root_family or _project_effective_presentation_value(root, "font-family", {})
        if index == 0:
            first_body = _dominant_family(body)
            # Keep a first content page's inherited family when later pages
            # offer only equally sparse labels.
            if root.get("data-pptx-page-role") != "cover" and first_body == root_family:
                first_weight = max(body.values(), default=0)
        else:
            deck_body.update(body)
            if max(body.values(), default=0) > first_weight:
                first_body = None
        small_family = small_family or _dominant_family(small)
        if title_family and body_family:
            break
    body_family = (
        body_family or first_body or _dominant_family(deck_body) or small_family or root_family or title_family
    )
    if not body_family:
        return None
    return _font_spec_from_rows({
        "font_family": body_family,
        "title_family": title_family or body_family,
    }, language)


def _font_size_hpt(raw: str, field: str) -> int:
    try:
        px = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ThemeFontError(
            f"spec_lock.md typography {field} must be a numeric px value: {raw!r}"
        ) from exc
    try:
        size = font_px_to_hpt(px)
    except ValueError as exc:
        raise ThemeFontError(
            f"spec_lock.md typography {field} is outside the PowerPoint "
            f"font-size range: {raw!r}"
        ) from exc
    return size


def load_master_text_style_spec(project_path: Path) -> MasterTextStyleSpec:
    """Load required title/body defaults for generated Master text styles."""
    lock_path = project_path / "spec_lock.md"
    if not lock_path.is_file():
        raise ThemeFontError(
            "Master export requires spec_lock.md typography title and body rows"
        )
    rows = _typography_rows(lock_path)
    missing = [field for field in ("title", "body") if field not in rows]
    if missing:
        raise ThemeFontError(
            "Master export requires spec_lock.md typography rows: "
            + ", ".join(missing)
        )
    return MasterTextStyleSpec(
        title_hpt=_font_size_hpt(rows["title"], "title"),
        body_hpt=_font_size_hpt(rows["body"], "body"),
    )


def resolve_theme_fonts(
    project_path: Path,
    language: str | None = None,
    *,
    svg_files: list[Path] | None = None,
    template_families: dict[str, str] | None = None,
) -> ThemeFontSpec | None:
    """Resolve each face from the project lock, identity owner or exported SVGs."""
    lock = project_path / "spec_lock.md"
    rows = _typography_rows(lock) if lock.is_file() else {}
    if template_families and not rows.get("font_family"):
        rows = {**template_families, **rows}
    fonts = _font_spec_from_rows(rows, language)
    if fonts is None:
        inferred = load_theme_font_spec_from_pages(
            project_path, language, svg_files=svg_files, exclude_shifted=True,
        )
        if inferred is not None:
            fonts = _font_spec_from_rows({
                "title_family": inferred.major_family,
                "body_family": inferred.minor_family,
                **rows,
            }, language)
        else:
            family = rows.get("title_family") or rows.get("body_family")
            if not family and svg_files is not None:
                # An image-only template still needs usable faces for new placeholders.
                family = parse_font_family("", language)["latin"]
            if family:
                fonts = _font_spec_from_rows({"font_family": family, **rows}, language)
    return fonts


def resolve_master_text_style(project_path: Path) -> MasterTextStyleSpec:
    """Keep locked sizes and infer only missing title or body anchors."""
    lock = project_path / "spec_lock.md"
    rows = _typography_rows(lock) if lock.is_file() else {}
    if "title" in rows and "body" in rows:
        return load_master_text_style_spec(project_path)
    defaults, _, _ = infer_master_text_style_spec(
        discover_slide_svgs(project_path / "svg_output"),
        include_visible_text=True, exclude_shifted=True,
    )
    return MasterTextStyleSpec(
        title_hpt=_font_size_hpt(rows["title"], "title") if "title" in rows else defaults.title_hpt,
        body_hpt=_font_size_hpt(rows["body"], "body") if "body" in rows else defaults.body_hpt,
    )


def resolve_project_typography(
    project_path: Path,
    language: str | None = None,
) -> tuple[ThemeFontSpec | None, MasterTextStyleSpec]:
    """Resolve theme faces and Master text sizes independently."""
    return resolve_theme_fonts(project_path, language), resolve_master_text_style(project_path)


def theme_font_tokens(
    fonts: dict[str, str],
    spec: ThemeFontSpec | None,
) -> dict[str, str] | None:
    """Return DrawingML major/minor tokens for a locked SVG font face."""
    if spec is None:
        return None
    major_match = spec.major.matches(fonts)
    minor_match = spec.minor.matches(fonts)
    if major_match and not minor_match:
        prefix = "+mj"
    elif minor_match:
        # When title/body use the same family, minor is the least surprising
        # default for ordinary text boxes. Template assembly forces semantic
        # title placeholders to the major role after SVG conversion.
        prefix = "+mn"
    else:
        return None
    return {
        "latin": f"{prefix}-lt",
        "ea": f"{prefix}-ea",
        "cs": f"{prefix}-cs",
    }


# Theme ``<a:font script="...">`` codes by language base for scripts that
# PowerPoint renders through the complex-script slot.
_COMPLEX_SCRIPT_BY_LANGUAGE = {
    "he": "Hebr", "yi": "Hebr",
    "th": "Thai", "lo": "Laoo", "km": "Khmr", "my": "Mymr", "bo": "Tibt",
    "hi": "Deva", "mr": "Deva", "ne": "Deva", "sa": "Deva", "kok": "Deva",
    "bn": "Beng", "as": "Beng", "pa": "Guru", "gu": "Gujr", "or": "Orya",
    "ta": "Taml", "te": "Telu", "kn": "Knda", "ml": "Mlym", "si": "Sinh",
    "ka": "Geor", "hy": "Armn", "am": "Ethi", "ti": "Ethi",
}


def _complex_theme_scripts(language: str | None) -> tuple[str, ...]:
    """Return the theme supplemental script(s) the primary language writes in."""
    if not language:
        return ()
    script = _explicit_language_script(language)
    if script:
        return () if script in EAST_ASIAN_SCRIPTS else (script,)
    base = language_base(language)
    if base in _COMPLEX_SCRIPT_BY_LANGUAGE:
        return (_COMPLEX_SCRIPT_BY_LANGUAGE[base],)
    return ("Arab",) if language_uses_rtl(language) else ()


def _patch_font_collection(
    collection: ET.Element,
    face: ThemeFontFace,
    cs_scripts: tuple[str, ...] = (),
    ea_script: str | None = None,
) -> None:
    for tag, value in (("latin", face.latin), ("ea", face.ea), ("cs", face.cs)):
        elem = collection.find(f"{{{DML_NS}}}{tag}")
        if elem is None:
            elem = ET.SubElement(collection, f"{{{DML_NS}}}{tag}")
        elem.set("typeface", value)
    if ea_script is None:
        # Without an EA language, use only the face's primary CJK script.
        scripts = resolve_font_face(face.ea).scripts
        ea_script = next((s for s in scripts if s in EAST_ASIAN_SCRIPTS), None)
    for supplemental in collection.findall(f"{{{DML_NS}}}font"):
        script = supplemental.get("script")
        if script and script == ea_script:
            supplemental.set("typeface", face.ea)
        elif script not in EAST_ASIAN_SCRIPTS and script in cs_scripts:
            supplemental.set("typeface", face.cs)


def apply_theme_font_spec(extract_dir: Path, spec: ThemeFontSpec) -> None:
    """Install locked major/minor fonts into every existing PPTX theme part."""
    theme_dir = extract_dir / "ppt" / "theme"
    theme_paths = sorted(theme_dir.glob("theme*.xml"))
    if not theme_paths:
        raise ThemeFontError(f"PPTX package has no theme part under {theme_dir}")

    ET.register_namespace("a", DML_NS)
    for theme_path in theme_paths:
        try:
            tree = ET.parse(theme_path)
        except (OSError, ET.ParseError) as exc:
            raise ThemeFontError(f"Cannot parse {theme_path}: {exc}") from exc
        font_scheme = tree.getroot().find(f".//{{{DML_NS}}}fontScheme")
        if font_scheme is None:
            raise ThemeFontError(f"Theme has no fontScheme: {theme_path}")
        major = font_scheme.find(f"{{{DML_NS}}}majorFont")
        minor = font_scheme.find(f"{{{DML_NS}}}minorFont")
        if major is None or minor is None:
            raise ThemeFontError(f"Theme has no major/minor font collection: {theme_path}")
        font_scheme.set("name", "PPT Master")
        _patch_font_collection(major, spec.major, spec.cs_scripts, spec.ea_script)
        _patch_font_collection(minor, spec.minor, spec.cs_scripts, spec.ea_script)
        tree.write(theme_path, encoding="utf-8", xml_declaration=True)


def _style_run_properties(style: ET.Element, label: str) -> list[ET.Element]:
    run_properties = list(style.iter(f"{{{DML_NS}}}defRPr"))
    if not run_properties:
        raise ThemeFontError(f"slide master {label} has no a:defRPr entries")
    return run_properties


def _style_level_run_properties(
    style: ET.Element,
    label: str,
) -> tuple[ET.Element, ...]:
    """Return direct level 1-9 defaults from one Master text style."""
    levels: list[ET.Element] = []
    for level in range(1, 10):
        run_properties = style.find(
            f"{{{DML_NS}}}lvl{level}pPr/{{{DML_NS}}}defRPr"
        )
        if run_properties is None:
            raise ThemeFontError(
                f"slide master {label} has no level-{level} a:defRPr"
            )
        levels.append(run_properties)
    return tuple(levels)


def apply_master_text_style_spec(
    extract_dir: Path,
    spec: MasterTextStyleSpec,
) -> int:
    """Install declared title/body anchors into generated slide-master txStyles."""
    master_dir = extract_dir / "ppt" / "slideMasters"
    master_paths = sorted(master_dir.glob("slideMaster*.xml"))
    if not master_paths:
        raise ThemeFontError(f"PPTX package has no slide master under {master_dir}")

    ET.register_namespace("a", DML_NS)
    ET.register_namespace("p", PML_NS)
    for master_path in master_paths:
        try:
            tree = ET.parse(master_path)
        except (OSError, ET.ParseError) as exc:
            raise ThemeFontError(f"Cannot parse {master_path}: {exc}") from exc
        text_styles = tree.getroot().find(f"{{{PML_NS}}}txStyles")
        if text_styles is None:
            raise ThemeFontError(f"Slide master has no p:txStyles: {master_path}")

        title_style = text_styles.find(f"{{{PML_NS}}}titleStyle")
        if title_style is None:
            raise ThemeFontError(
                f"Slide master has no p:titleStyle: {master_path}"
            )
        for run_properties in _style_run_properties(
            title_style,
            "p:titleStyle",
        ):
            run_properties.set("sz", str(spec.title_hpt))

        body_levels = spec.body_levels_hpt
        for style_name in ("bodyStyle", "otherStyle"):
            style = text_styles.find(f"{{{PML_NS}}}{style_name}")
            if style is None:
                raise ThemeFontError(
                    f"Slide master has no p:{style_name}: {master_path}"
                )
            for run_properties, size in zip(
                _style_level_run_properties(
                    style,
                    f"p:{style_name}",
                ),
                body_levels,
            ):
                run_properties.set("sz", str(size))

        style_sizes = (
            ("titleStyle", (spec.title_hpt,)),
            ("bodyStyle", body_levels),
            ("otherStyle", body_levels),
        )

        tree.write(master_path, encoding="utf-8", xml_declaration=True)

        try:
            read_back = ET.parse(master_path).getroot()
        except (OSError, ET.ParseError) as exc:
            raise ThemeFontError(
                f"Cannot read back slide master {master_path}: {exc}"
            ) from exc
        read_back_styles = read_back.find(f"{{{PML_NS}}}txStyles")
        if read_back_styles is None:
            raise ThemeFontError(
                f"Slide master lost p:txStyles after update: {master_path}"
            )
        for style_name, expected_sizes in style_sizes:
            style = read_back_styles.find(f"{{{PML_NS}}}{style_name}")
            if style is None:
                actual_sizes: tuple[str | None, ...] = ()
            elif style_name == "titleStyle":
                actual_sizes = tuple(
                    item.get("sz")
                    for item in _style_run_properties(
                        style,
                        f"p:{style_name}",
                    )
                )
            else:
                actual_sizes = tuple(
                    item.get("sz")
                    for item in _style_level_run_properties(
                        style,
                        f"p:{style_name}",
                    )
                )
            if actual_sizes != tuple(str(size) for size in expected_sizes):
                raise ThemeFontError(
                    f"Slide master p:{style_name} size read-back failed: "
                    f"{master_path}"
                )
    return len(master_paths)
