"""Theme-color contracts shared by SVG conversion and PPTX package assembly."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from project_management.project_specs import parse_spec_lock
from slide_roster import discover_slide_svgs
from svg_xml import read_svg_root

from ..canvas_contract import parse_project_viewbox
from .theme_fonts import _iter_theme_runs
from .utils import (
    _extract_inheritable_styles,
    parse_hex_color,
    parse_inline_style,
    parse_opacity,
    parse_svg_color,
    parse_svg_length,
)


DML_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_SRGB_PAIR_RE = re.compile(
    r"<a:srgbClr\b(?P<attrs>[^>]*?)(?<!/)>(?P<body>.*?)</a:srgbClr>",
    re.DOTALL,
)
_SRGB_EMPTY_RE = re.compile(r"<a:srgbClr\b(?P<attrs>[^>]*)/>")
_VAL_RE = re.compile(r'\bval="(?P<color>[0-9A-Fa-f]{6})"')

_OFFICE_DEFAULTS = {
    "dk1": "000000",
    "lt1": "FFFFFF",
    "dk2": "1F497D",
    "lt2": "EEECE1",
    "accent1": "4F81BD",
    "accent2": "C0504D",
    "accent3": "9BBB59",
    "accent4": "8064A2",
    "accent5": "4BACC6",
    "accent6": "F79646",
    "hlink": "0000FF",
    "folHlink": "800080",
}
_SECONDARY_BG_ROLES = ("secondary_bg", "bg_secondary", "secondary_background")
_SECONDARY_TEXT_ROLES = ("text_secondary", "secondary_text")
_BORDER_ROLES = ("border", "divider")
_ROLE_SLOTS = {
    "bg": "lt1",
    "background": "lt1",
    "master_bg": "lt1",
    **dict.fromkeys(_SECONDARY_BG_ROLES, "lt2"),
    "text": "dk1",
    "body_text": "dk1",
    **dict.fromkeys(_SECONDARY_TEXT_ROLES, "dk2"),
    "primary": "accent1",
    "accent": "accent2",
    "secondary_accent": "accent3",
    **dict.fromkeys(_BORDER_ROLES, "accent4"),
}
_ACCENT_ROLES = ("primary", "accent", "secondary_accent", "border", "accent5", "accent6")
_SLOT_ROLES = {
    "lt1": "bg", "dk1": "text", "lt2": "secondary_bg", "dk2": "secondary_text",
    **{f"accent{i}": key for i, key in enumerate(_ACCENT_ROLES, 1)},
}
_TEMPLATE_ROLES = {
    "paper": "bg", "surface": "secondary_bg", "ink": "text", "primary_text": "text",
    "muted_text": "secondary_text", "rule": "border",
}
_USAGE_ROLE_ORDER = {
    "background": (
        "bg", "background", "master_bg", *_SECONDARY_BG_ROLES,
        "primary", "accent", "secondary_accent",
    ),
    "fill": (
        "primary", "accent", "secondary_accent", "bg", "background",
        "master_bg", *_SECONDARY_BG_ROLES, "text", "body_text",
        *_SECONDARY_TEXT_ROLES, *_BORDER_ROLES,
    ),
    "text": (
        "text", "body_text", *_SECONDARY_TEXT_ROLES, "primary", "accent",
        "secondary_accent",
    ),
    "stroke": (
        *_BORDER_ROLES, "primary", "accent", "secondary_accent", "text",
        "body_text", *_SECONDARY_TEXT_ROLES,
    ),
    "chart": ("primary", "accent", "secondary_accent"),
}
_BACKGROUND_ROLE_TOKENS = (
    "bg", "background", "surface", "paper", "card", "panel", "tint",
)
_TEXT_ROLE_TOKENS = ("text", "ink", "muted")
_STROKE_ROLE_TOKENS = ("border", "grid", "line", "stroke")
_BACKGROUND_USAGES = frozenset({"background", "fill"})
_TEXT_USAGES = frozenset({"text"})
_STROKE_USAGES = frozenset({"stroke", "fill"})
_SEMANTIC_USAGES = frozenset({"fill", "text", "stroke"})


class ThemeColorError(RuntimeError):
    """Raised when a project theme-color contract cannot be loaded or applied."""


@dataclass(frozen=True)
class ThemeColorSpec:
    """PowerPoint color scheme derived from locked or observed project colors."""

    slots: dict[str, str]
    roles: dict[str, str]
    role_slots: dict[str, str]
    extra_roles: tuple[str, ...] = ()

    def scheme_for(self, color: str, usage: str) -> str | None:
        """Resolve one concrete color to a safe scheme slot for its usage."""
        normalized = parse_hex_color(color)
        if normalized is None:
            return None
        for role in _USAGE_ROLE_ORDER.get(usage, ()):
            if self.roles.get(role) == normalized:
                slot = self.role_slots[role]
                if self.slots.get(slot) == normalized:
                    return slot
        for role in self.extra_roles:
            if usage in _extra_role_usages(role) and self.roles.get(role) == normalized:
                slot = self.role_slots[role]
                if self.slots.get(slot) == normalized:
                    return slot
        return None


def _extra_role_usages(role: str) -> frozenset[str]:
    """Limit extra theme slots to contexts implied by their lock role name."""
    normalized = role.lower()
    if any(token in normalized for token in _BACKGROUND_ROLE_TOKENS):
        return _BACKGROUND_USAGES
    if any(token in normalized for token in _TEXT_ROLE_TOKENS):
        return _TEXT_USAGES
    if any(token in normalized for token in _STROKE_ROLE_TOKENS):
        return _STROKE_USAGES
    return _SEMANTIC_USAGES


def _color_rows(lock_path: Path) -> dict[str, str]:
    rows: dict[str, str] = {}
    try:
        colors = parse_spec_lock(lock_path).get("colors")
    except (OSError, ValueError) as exc:
        raise ThemeColorError(f"Cannot read {lock_path}: {exc}") from exc
    if colors is None:
        return rows
    palette = {key: value for key, value in colors.items() if not key.startswith("image_rendering")}
    for key, raw_color in palette.items():
        if not raw_color:
            continue
        if (
            len(raw_color) >= 2
            and raw_color[0] == raw_color[-1]
            and raw_color[0] in {'"', "'"}
        ):
            raw_color = raw_color[1:-1].strip()
        color = parse_hex_color(raw_color)
        if color is not None:
            rows[key] = color
    if not rows and (palette or not colors.get("image_rendering")):
        raise ThemeColorError("spec_lock.md colors has no valid colors; supply #RRGGBB values or omit the section")
    return rows


def _first_color(roles: dict[str, str], *keys: str, default: str) -> str:
    return next((roles[key] for key in keys if key in roles), default)


def load_theme_color_spec(project_path: Path) -> ThemeColorSpec | None:
    """Load a PowerPoint color scheme from ``spec_lock.md`` color rows."""
    lock_path = project_path / "spec_lock.md"
    if not lock_path.is_file():
        return None
    roles = _color_rows(lock_path)
    if not roles:
        return None
    theme = _theme_from_roles(roles)
    _ensure_link_contrast(theme.slots)
    return theme


def _theme_from_roles(roles: dict[str, str]) -> ThemeColorSpec:
    extra_roles = tuple(
        key
        for key, color in roles.items()
        if key not in _ROLE_SLOTS and color not in {"000000", "FFFFFF"}
    )[:2]
    extra_slots = dict(zip(extra_roles, ("accent5", "accent6")))
    role_slots = {**_ROLE_SLOTS, **extra_slots}

    slots = dict(_OFFICE_DEFAULTS)
    slots.update({
        "lt1": _first_color(
            roles,
            "bg", "background", "master_bg",
            default=slots["lt1"],
        ),
        "dk1": _first_color(
            roles,
            "text", "body_text", "primary",
            default=slots["dk1"],
        ),
        "lt2": _first_color(
            roles,
            *_SECONDARY_BG_ROLES, "bg", "background", "master_bg",
            default=slots["lt2"],
        ),
        "dk2": _first_color(roles, *_SECONDARY_TEXT_ROLES, "text", default=slots["dk2"]),
        "accent1": _first_color(roles, "primary", "accent", default=slots["accent1"]),
        "accent2": _first_color(
            roles,
            "accent", "secondary_accent", "primary",
            default=slots["accent2"],
        ),
        "accent3": _first_color(roles, "secondary_accent", "accent", default=slots["accent3"]),
        "accent4": _first_color(roles, *_BORDER_ROLES, "primary", default=slots["accent4"]),
        "hlink": _first_color(roles, "accent", "primary", default=slots["hlink"]),
        "folHlink": _first_color(roles, "secondary_accent", "accent", default=slots["folHlink"]),
    })
    for role, slot in extra_slots.items():
        slots[slot] = roles[role]
    return ThemeColorSpec(
        slots=slots,
        roles=roles,
        role_slots=role_slots,
        extra_roles=extra_roles,
    )


def _observe_shape_colors(
    root: ET.Element,
    backgrounds: Counter[str],
    fills: Counter[str],
    strokes: Counter[str],
) -> None:
    """Count visible solid paints, separating full-canvas backgrounds."""
    width, height = parse_project_viewbox(root.get("viewBox")).pixel_dimensions

    def walk(node: ET.Element, inherited: dict[str, str]) -> None:
        tag = node.tag.rsplit("}", 1)[-1]
        inline = parse_inline_style(node.get("style"))
        if inline.get("display", node.get("display")) == "none":
            return
        if parse_opacity(inline.get("opacity", node.get("opacity")), allow_percentage=True) == 0:
            return
        style = {**inherited, **_extract_inheritable_styles(node)}
        style["visibility"] = inline.get("visibility", node.get("visibility", inherited.get("visibility", "")))
        if tag in {"g", "a", "svg", "switch"}:
            for child in node:
                walk(child, style)
            return
        if tag not in {"rect", "circle", "ellipse", "path", "polygon", "polyline", "line"}:
            return
        if style["visibility"] in {"hidden", "collapse"}:
            return
        background = (
            tag == "rect"
            and parse_svg_length(node.get("x"), percent_base=width) == 0
            and parse_svg_length(node.get("y"), percent_base=height) == 0
            and parse_svg_length(node.get("width"), percent_base=width) == width
            and parse_svg_length(node.get("height"), percent_base=height) == height
        )
        for key, counts in (("fill", backgrounds if background else fills), ("stroke", strokes)):
            if key == "fill" and tag == "line":
                continue
            color, alpha = parse_svg_color(style.get(key, ""))
            if color and alpha and parse_opacity(style.get(f"{key}-opacity"), allow_percentage=True):
                counts[color] += 1

    walk(root, {})


def _mix(color: str, target: str, fraction: float) -> str:
    """Interpolate an unobserved theme slot between two sampled RGB colors."""
    return "".join(
        f"{round(start + (end - start) * fraction):02X}"
        for start, end in zip(bytes.fromhex(color), bytes.fromhex(target))
    )


def _contrast_ratio(hex_a: str, hex_b: str) -> float:
    """Return the WCAG 2.1 contrast ratio of two sRGB colors."""
    # Native tables also consume theme colors. Defer the import to avoid a cycle.
    from ..native_objects.marker_common import _relative_luminance

    a = _relative_luminance(hex_a.lstrip("#")) + 0.05
    b = _relative_luminance(hex_b.lstrip("#")) + 0.05
    return max(a, b) / min(a, b)


def _readable_ink(paper: str, candidates: list[str]) -> str:
    """Prefer a sampled text color, then choose a contrasting neutral."""
    for minimum in (4.5, 3.0):
        for color in candidates:
            if _contrast_ratio(color, paper) >= minimum:
                return color
    return max(("1A1A1A", "FFFFFF"), key=lambda color: _contrast_ratio(color, paper))


def _readable_tint(base: str, target: str, percent: int, against: tuple[str, ...]) -> str:
    """Keep as much of the proposed tint as contrast on every surface allows."""
    for step in range(percent, 0, -1):
        color = _mix(base, target, step / 100)
        if all(_contrast_ratio(color, other) >= 4.5 for other in against):
            return color
    return base


def _ensure_link_contrast(slots: dict[str, str]) -> None:
    """Keep legible links, then try another accent or shade toward readable ink."""
    paper = slots["lt1"]
    accents = [slots[f"accent{index}"] for index in range(1, 7)]
    for key in ("hlink", "folHlink"):
        link = slots[key]
        if _contrast_ratio(link, paper) >= 3.0:
            continue
        # Even an explicitly declared text color can be too faint.
        ink = _readable_ink(paper, [slots["dk1"]])
        shades = [_mix(link, ink, step / 10) for step in range(1, 10)]
        slots[key] = next(
            (color for color in accents + shades if _contrast_ratio(color, paper) >= 3.0),
            ink,
        )


def _observed_roles(
    svg_files: list[Path], *, exclude_shifted: bool, paper: str | None = None,
) -> dict[str, str]:
    """Sample only the pages and Layout prototypes entering this export."""
    backgrounds: Counter[str] = Counter()
    body: Counter[str] = Counter()
    titles: Counter[str] = Counter()
    fills: Counter[str] = Counter()
    strokes: Counter[str] = Counter()
    for page in svg_files:
        try:
            root = read_svg_root(page)
            _observe_shape_colors(root, backgrounds, fills, strokes)
            for run in _iter_theme_runs(root, exclude_shifted=exclude_shifted):
                color = parse_hex_color(run.style.get("fill", "#000000"))
                if color:
                    (titles if run.role == "title" else body)[color] += run.chars
        except (OSError, ET.ParseError, ValueError) as exc:
            raise ThemeColorError(f"Cannot infer theme colors from {page}: {exc}") from exc

    if paper is None:
        paper = backgrounds.most_common(1)[0][0] if backgrounds else _OFFICE_DEFAULTS["lt1"]
    text = [color for color, _ in (body + titles).most_common()]
    roles = {"bg": paper, "text": _readable_ink(paper, text)}
    # Tie order is SVG paint order. Favor independent fills before title
    # colors, strokes and secondary text. Never promote a paper or ink twice.
    accents = dict.fromkeys(
        color for counts in (fills, titles, strokes, body)
        for color, _ in counts.most_common() if color not in roles.values()
    )
    distinct = [color for color in accents if _contrast_ratio(color, paper) >= 1.8]
    roles.update(zip(_ACCENT_ROLES, distinct or accents))
    return roles


def _complete_theme(roles: dict[str, str]) -> ThemeColorSpec:
    theme = _theme_from_roles(roles)
    if roles:
        # Complete sparse palettes with tints and shades of the sampled ink
        # and primary paint. Only exact observations may retheme a shape.
        slots = theme.slots
        paper, ink = slots["lt1"], slots["dk1"]
        primary = roles.get("primary", _mix(ink, paper, 0.2))
        if "secondary_bg" not in roles:
            # A 10% surface tint can make even the primary ink illegible.
            slots["lt2"] = _readable_tint(paper, ink, 10, (ink,))
        if "secondary_text" not in roles:
            slots["dk2"] = _readable_tint(ink, paper, 30, (paper, slots["lt2"]))
        for index, key in enumerate(_ACCENT_ROLES):
            target = ink if index % 2 else paper
            slots[f"accent{index + 1}"] = roles.get(key) or _mix(primary, target, index * 0.12)
        slots["hlink"] = slots["accent1"]
        slots["folHlink"] = slots["accent2"]
        _ensure_link_contrast(slots)
    return theme


def resolve_project_colors(project_path: Path, *, exclude_shifted: bool = False) -> ThemeColorSpec:
    """Keep each declared role and fill open slots from finished flat SVGs."""
    lock = project_path / "spec_lock.md"
    locked = _color_rows(lock) if lock.is_file() else {}
    pages = discover_slide_svgs(project_path / "svg_output")
    return _merge_theme_roles(locked, pages, exclude_shifted=exclude_shifted)


def resolve_structured_colors(
    project_path: Path, svg_files: list[Path], template_colors: dict[str, str],
) -> ThemeColorSpec:
    """Prefer locked roles, then named palette colors, then observed SVG paint."""
    lock = project_path / "spec_lock.md"
    locked = _color_rows(lock) if lock.is_file() else {}
    return _merge_theme_roles(locked or template_colors, svg_files, exclude_shifted=True)


def _merge_theme_roles(
    declared: dict[str, str], svg_files: list[Path], *, exclude_shifted: bool,
) -> ThemeColorSpec:
    """Reserve named slots before assigning unused paints to the remaining accents."""
    roles = {}
    named = []
    for role, color in declared.items():
        slot = _ROLE_SLOTS.get(role, role)
        key = _SLOT_ROLES.get(slot) or _TEMPLATE_ROLES.get(role)
        if key:
            roles.setdefault(key, color)
        else:
            named.append(color)

    observed = _observed_roles(svg_files, exclude_shifted=exclude_shifted, paper=roles.get("bg"))
    for key in ("bg", "text"):
        roles.setdefault(key, observed[key])
    # Free-form Deck palettes often name swatches instead of numbering accents.
    candidates = named + [observed[key] for key in _ACCENT_ROLES if key in observed]
    unused = [color for color in dict.fromkeys(candidates) if color not in roles.values()]
    free_roles = [key for key in _ACCENT_ROLES if key not in roles]
    roles.update(zip(free_roles, unused))
    return _complete_theme(roles)


def color_node_xml(
    color: str,
    spec: ThemeColorSpec | None,
    usage: str,
    inner_xml: str = "",
) -> str:
    """Build an srgbClr or schemeClr node while preserving child transforms."""
    normalized = parse_hex_color(color) or color.strip().lstrip("#").upper()
    scheme = spec.scheme_for(normalized, usage) if spec is not None else None
    if scheme:
        return f'<a:schemeClr val="{scheme}">{inner_xml}</a:schemeClr>'
    return f'<a:srgbClr val="{normalized}">{inner_xml}</a:srgbClr>'


def _set_scheme_color(parent: ET.Element, slot: str, color: str) -> None:
    target = parent.find(f"{{{DML_NS}}}{slot}")
    if target is None:
        target = ET.SubElement(parent, f"{{{DML_NS}}}{slot}")
    for child in list(target):
        target.remove(child)
    ET.SubElement(target, f"{{{DML_NS}}}srgbClr", {"val": color})


def apply_theme_color_spec(extract_dir: Path, spec: ThemeColorSpec) -> None:
    """Install the locked color scheme into every existing PPTX theme part."""
    theme_dir = extract_dir / "ppt" / "theme"
    theme_paths = sorted(theme_dir.glob("theme*.xml"))
    if not theme_paths:
        raise ThemeColorError(f"PPTX package has no theme part under {theme_dir}")

    ET.register_namespace("a", DML_NS)
    for theme_path in theme_paths:
        try:
            tree = ET.parse(theme_path)
        except (OSError, ET.ParseError) as exc:
            raise ThemeColorError(f"Cannot parse {theme_path}: {exc}") from exc
        color_scheme = tree.getroot().find(f".//{{{DML_NS}}}clrScheme")
        if color_scheme is None:
            raise ThemeColorError(f"Theme has no clrScheme: {theme_path}")
        color_scheme.set("name", "PPT Master")
        for slot, color in spec.slots.items():
            _set_scheme_color(color_scheme, slot, color)
        tree.write(theme_path, encoding="utf-8", xml_declaration=True)


def rewrite_chart_accent_colors(data: bytes, spec: ThemeColorSpec | None) -> bytes:
    """Promote exact locked accent colors inside native chart XML."""
    if spec is None or b"<a:srgbClr" not in data:
        return data
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data

    def replacement(match: re.Match[str], *, paired: bool) -> str:
        attrs = match.group("attrs")
        value_match = _VAL_RE.search(attrs)
        if value_match is None:
            return match.group(0)
        scheme = spec.scheme_for(value_match.group("color"), "chart")
        if scheme is None:
            return match.group(0)
        new_attrs = _VAL_RE.sub(f'val="{scheme}"', attrs, count=1)
        if paired:
            return f'<a:schemeClr{new_attrs}>{match.group("body")}</a:schemeClr>'
        return f'<a:schemeClr{new_attrs}/>'

    text = _SRGB_PAIR_RE.sub(lambda match: replacement(match, paired=True), text)
    text = _SRGB_EMPTY_RE.sub(lambda match: replacement(match, paired=False), text)
    return text.encode("utf-8")
