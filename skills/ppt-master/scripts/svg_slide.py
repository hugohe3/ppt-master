#!/usr/bin/env python3
"""
PPT Master - SVG Slide Composer

Compose individual flat pages in canvas coordinates. See shared-standards-core.md,
svg-effects.md, native-data-interface.md, native-formula.md and native-hyperlinks.md
under references.

Usage:
    python3 scripts/svg_slide.py describe
    python3 scripts/svg_slide.py describe text
    python3 scripts/svg_slide.py describe photo

Examples:
    slide = Slide()
    slide.group("title").text(72, 56, 900, "Annual report", size=48)
    slide.save("svg_output/01.svg")

Dependencies:
    Pillow, skia-pathops for Boolean geometry and path clips, local PPT Master modules.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from itertools import accumulate, groupby
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence
from urllib.parse import quote
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from composition_recall import CompositionStudy  # noqa: E402
from console_encoding import configure_utf8_stdio  # noqa: E402
from delivery_artifacts import file_sha256, write_atomic_json  # noqa: E402
from diagram_layout.colors import _luminance, contrast_text, readable, tint_toward  # noqa: E402
from hyperlink_contract import parse_hyperlink_target  # noqa: E402
from pptx_effects import TEXT_ARCH, arch_geometry, picture_effect_attributes  # noqa: E402
from pptx_patterns import OOXML_PATTERN_PRESETS, pattern_tile  # noqa: E402
from pptx_shapes import CONNECTOR_PRESET_TYPES  # noqa: E402
from pptx_to_svg.ln_to_svg import SIZE_BUCKET, _build_arrow_marker  # noqa: E402
from pptx_to_svg.preset_authoring import (  # noqa: E402
    _preset_rotation,
    _rotation_degrees,
    _validate_adjustments,
    authored_preset_layout,
    normalize_preset_adjustments,
    render_clip_path_fragment,
    render_preset_clip_path_fragment,
    render_preset_shape_fragment,
)
from semantic_table import SEMANTIC_TABLE_SCHEMA  # noqa: E402
from svg_authoring_contract import normalize_compact_authoring_tree  # noqa: E402
from svg_draft import (  # noqa: E402
    Dash,
    Paint,
    Point,
    _HEX_RE,
    _attrs,
    _num,
    _paint,
    polar,
)
from svg_to_pptx.drawingml.connectors import connection_sites  # noqa: E402
from svg_to_pptx.drawingml.elements import (  # noqa: E402
    _INLINE_FORMULA_KEY,
    _read_image_size,
    _text_line_vertical_extent,
    estimate_single_line_text_frame_width,
)
from svg_to_pptx.drawingml.hyperlinks import HYPERLINK_RID_KEY  # noqa: E402
from svg_to_pptx.drawingml.paths import parse_svg_path, transform_path_commands  # noqa: E402
from svg_to_pptx.drawingml.utils import (  # noqa: E402
    EMU_PER_PX,
    PROJECT_GRADIENT_TAGS,
    PROJECT_STROKE_ENUM_VALUES,
    PROJECT_TEXT_IMAGE_FILL_ATTR,
    PROJECT_TEXT_IMAGE_FILL_MODES,
    PRST_DASH_TO_ARRAY,
    SVG_NS,
    _rotate_matrix,
    accumulated_transform_matrix,
    format_project_stroke_miterlimit,
    matrix_multiply,
    parse_project_stroke_dasharray,
    parse_project_stroke_miterlimit,
    parse_transform_matrix,
    project_filter_errors,
    project_gradient_errors,
    project_paint_reference_errors,
    project_transform_errors,
    resolve_url_id,
    text_image_fill_pattern,
    transform_point,
)
from svg_to_pptx.native_objects import INLINE_FORMULA_ATTR, inline_formula_marker_errors  # noqa: E402
from svg_to_pptx.native_objects.marker_common import _apply_matrix_bbox, _fallback_bbox  # noqa: E402
from svg_to_pptx.semantic_markers import STRUCTURAL_ROLES  # noqa: E402
from svg_to_pptx.shape_boolean import boolean_path_data  # noqa: E402
from svg_write_guard import (  # noqa: E402
    _publish_staged,
    _stage_svg,
    read_slide_manifest,
    reject_svg_symlinks,
    slide_manifest_key,
    slide_manifest_path,
    slide_write_lock,
)
from text_measure import (  # noqa: E402
    FRAME_ASCENT_EM,
    FRAME_DESCENT_EM,
    VISUAL_DESCENT_EM,
    _protected_units,
    _validate_unbreakable_width,
    _wrap_units,
    measure_text,
    text_box,
)

Frame = tuple[float, float, float, float]
Adjustments = Mapping[str, str | int | float]
Target = tuple[str, int | str] | str | None
Clip = str | Sequence[Point]
Stops = Iterable[tuple[float, Paint] | tuple[float, str, float]]
_ID_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.:-]*")
_SIDES = {"top": (1, -1), "right": (0, 1), "bottom": (1, 1), "left": (0, -1)}
_CONNECTOR_STYLES = {
    "straight": "straightConnector1",
    "elbow": "bentConnector3",
    "curved": "curvedConnector3",
}
_DEVICE_KINDS = frozenset({"laptop", "browser", "phone", "tablet"})
_IMAGE_ANCHORS = {
    "top-left": "xMinYMin", "top": "xMidYMin", "top-right": "xMaxYMin",
    "left": "xMinYMid", "center": "xMidYMid", "right": "xMaxYMid",
    "bottom-left": "xMinYMax", "bottom": "xMidYMax", "bottom-right": "xMaxYMax",
}
_MARKER_TYPES = {
    "arrow": "triangle", "open_arrow": "arrow", "stealth": "stealth",
    "diamond": "diamond", "oval": "oval", "dot": "oval",
}


def _positive(*values):
    if any(isinstance(v, bool) or not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError("Expected positive finite dimensions or weights")


def _icon_size(name: str, size: float, project: Path | None) -> tuple[float, float]:
    """Mirror the icon expander's longest-side sizing when artwork is available."""
    from resource_paths import icon_dir_for_project
    from svg_finalize.embed_icons import resolve_icon_path
    from svg_to_pptx.use_expander import parse_use_viewbox

    roots = [_SCRIPTS_DIR.parent / "templates" / "icons"]
    if project is not None:
        roots.insert(0, icon_dir_for_project(project))
    for root in roots:
        try:
            path, _ = resolve_icon_path(name, root)
            _, _, width, height = parse_use_viewbox(ET.parse(path).getroot())
        except FileNotFoundError:
            continue
        except (OSError, ValueError, ET.ParseError):
            break
        scale = size / max(width, height)
        return width * scale, height * scale
    return size, size


def _count(n):
    if type(n) is not int or n < 1:
        raise ValueError("Expected a positive integer count")
    return n


def _numbers(values):
    return " ".join(map(_num, values))


def _target(value, *, allow_bare: bool = False, default_side: int | str = "auto"):
    if value is None:
        return None
    if isinstance(value, str):
        if ":" in value:
            name, _, site = value.rpartition(":")
            if site.isascii() and site.isdecimal():
                site = int(site)
        elif allow_bare:
            name, site = value, default_side
        else:
            name, site = "", ""
    elif isinstance(value, tuple) and len(value) == 2:
        name, site = value
    else:
        raise ValueError("Use 'ID:side' or (shape_id, site_index) for a connector target")
    if not isinstance(name, str) or not _ID_RE.fullmatch(name):
        raise ValueError(f"Invalid connector target {value!r}. Use 'ID:right' or 'ID:IDX'")
    if type(site) is int or (isinstance(site, str) and (site in _SIDES or site == "auto")):
        return name, site
    raise ValueError(f"Invalid connector site {site!r}. Use auto, top, right, bottom, left or a numeric site index")


def _resolve_connector_preset(style: str) -> str:
    if not isinstance(style, str) or not style.strip():
        raise ValueError("Supply a connector style ('straight', 'elbow', 'curved') or Office connector preset")
    key = style.strip()
    if key in _CONNECTOR_STYLES:
        return _CONNECTOR_STYLES[key]
    if key in CONNECTOR_PRESET_TYPES:
        return key
    raise ValueError(
        f"Unknown connector style {style!r}. Use 'straight', 'elbow', 'curved', or an Office connector preset"
    )


def _side_index(sites: list[Point], side: str) -> int:
    """Rank page-space sites by outward projection, then centrality, then Office order."""
    axis, sign = _SIDES[side]
    transverse = [point[1 - axis] for point in sites]
    middle = (min(transverse) + max(transverse)) / 2
    # Ignore floating-point noise at symmetric sites after rotation.
    return min(range(len(sites)), key=lambda i: (
        round(-sign * sites[i][axis], 6), round(abs(transverse[i] - middle), 6),
    ))


def _sites_box(sites: list[Point]) -> tuple[float, float, float, float, float, float]:
    xs = [p[0] for p in sites]
    ys = [p[1] for p in sites]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    return x0, y0, x1, y1, (x0 + x1) / 2, (y0 + y1) / 2


def _auto_facing_sides(sites_a: list[Point], sites_b: list[Point]) -> tuple[str, str]:
    """Pick natural facing cardinal sides between two shapes' connection-site envelopes."""
    ax0, ay0, ax1, ay1, acx, acy = _sites_box(sites_a)
    bx0, by0, bx1, by1, bcx, bcy = _sites_box(sites_b)
    if bx0 >= ax1 - 1.0:
        return "right", "left"
    if ax0 >= bx1 - 1.0:
        return "left", "right"
    if by0 >= ay1 - 1.0:
        return "bottom", "top"
    if ay0 >= by1 - 1.0:
        return "top", "bottom"
    dx, dy = bcx - acx, bcy - acy
    if abs(dx) >= abs(dy):
        return ("right", "left") if dx >= 0 else ("left", "right")
    return ("bottom", "top") if dy >= 0 else ("top", "bottom")


def _nearest_site_index(sites: list[Point], point: Point) -> int:
    px, py = point
    return min(range(len(sites)), key=lambda i: round(math.hypot(sites[i][0] - px, sites[i][1] - py), 6))


def _snap_connector(node, parents, by_id, preset, frame, options, *, slide=None, resolve_groups: bool = False):
    """Bind named/auto sides to the same projected sites the checker and exporter use."""
    x, y, w, h = frame
    rotate = _rotation_degrees(options["rotate"])
    rotation = _rotate_matrix(rotate, x + w / 2, y + h / 2)
    # Slide groups support rotation only. Its transpose maps page deltas back to local axes.
    a, b, c, d, tx, ty = accumulated_transform_matrix(parents[id(node)], parents)

    def lookup_sites(target):
        if target is None:
            return None, None, None
        name, site = target
        if name not in by_id:
            raise ValueError(f"Missing connector target {name!r}. Give a shape on this slide that id")
        el = by_id[name]
        sites = connection_sites(el, parents)
        if not sites and resolve_groups and el.tag == "g":
            best_el = None
            best_sites = None
            best_area = -1.0
            for desc in el.iter():
                if desc is el or desc.tag in ("defs", "metadata", "clipPath", "mask", "filter"):
                    continue
                cand_sites = connection_sites(desc, parents)
                if not cand_sites:
                    continue
                x0, y0, x1, y1, _, _ = _sites_box(cand_sites)
                area = max(x1 - x0, 1.0) * max(y1 - y0, 1.0)
                if area > best_area:
                    best_area = area
                    best_el = desc
                    best_sites = cand_sites
            if best_el is not None and best_sites is not None:
                if best_el.get("id"):
                    name = best_el.get("id")
                else:
                    if slide is None:
                        raise ValueError(f"Group {name!r} needs an explicit id on its target shape")
                    new_id = slide._id(None, f"{name}-shape")
                    best_el.set("id", new_id)
                    by_id[new_id] = best_el
                    name = new_id
                sites = best_sites
        if not sites:
            raise ValueError(f"Target {name!r} has no native connection sites. Bind a preset, rect or ellipse")
        return name, site, sites

    s_name, s_site, s_sites = lookup_sites(options["start_target"])
    e_name, e_site, e_sites = lookup_sites(options["end_target"])

    if s_site == "auto" and e_site == "auto":
        if s_sites is None or e_sites is None:
            raise ValueError("Site 'auto' requires both connector endpoints to target shapes")
        s_site, e_site = _auto_facing_sides(s_sites, e_sites)

    inverse = preset == "lineInv"
    fallback_start = transform_point(rotation, x, y + h if inverse else y)
    fallback_end = transform_point(rotation, x + w, y if inverse else y + h)

    def resolve_fixed(name, site, sites, fallback):
        if sites is None:
            return None, fallback
        index = _side_index(sites, site) if isinstance(site, str) else site
        if not 0 <= index < len(sites):
            raise ValueError(f"Target {name!r} has invalid site {index}, use 0..{len(sites) - 1}")
        return (name, index), sites[index]

    if s_site == "auto":
        end_bind, end_page = resolve_fixed(e_name, e_site, e_sites, fallback_end)
        idx = _nearest_site_index(s_sites, end_page)
        start_bind, start_page = (s_name, idx), s_sites[idx]
    elif e_site == "auto":
        start_bind, start_page = resolve_fixed(s_name, s_site, s_sites, fallback_start)
        idx = _nearest_site_index(e_sites, start_page)
        end_bind, end_page = (e_name, idx), e_sites[idx]
    else:
        start_bind, start_page = resolve_fixed(s_name, s_site, s_sites, fallback_start)
        end_bind, end_page = resolve_fixed(e_name, e_site, e_sites, fallback_end)

    x1, y1 = transform_point((a, c, b, d, 0, 0), start_page[0] - tx, start_page[1] - ty)
    x2, y2 = transform_point((a, c, b, d, 0, 0), end_page[0] - tx, end_page[1] - ty)
    start, end = start_bind, end_bind
    # Rebuild the preset in its local axes. Reflections preserve directed line ends.
    dx, dy = transform_point(_rotate_matrix(-rotate), x2 - x1, y2 - y1)
    dx, dy = (v if round(v * EMU_PER_PX) else 0 for v in (dx, dy))
    if dx == dy == 0:
        raise ValueError("Connector endpoints coincide. Choose distinct sites")
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    frame = (cx - abs(dx) / 2, cy - abs(dy) / 2, abs(dx), abs(dy))
    flip_x = dx < 0
    flip_y = dy > 0 if inverse else dy < 0
    bound = dict(options, start_target=start, end_target=end)
    rendered = ET.fromstring(render_preset_shape_fragment(preset, frame, **bound))
    if flip_x or flip_y:
        sx, sy = -1 if flip_x else 1, -1 if flip_y else 1
        flip = (sx, 0, 0, sy, cx * (1 - sx), cy * (1 - sy))
        matrix = matrix_multiply(_rotate_matrix(rotate, cx, cy), flip)
        rendered.set("transform", "matrix(" + _numbers(matrix) + ")")
    node.attrib = rendered.attrib
    node[:] = rendered


@dataclass(frozen=True)
class Rect:
    """An immutable positive frame in page coordinates, unpackable as x, y, w, h."""

    x: float
    y: float
    w: float
    h: float

    def __post_init__(self) -> None:
        _positive(self.w, self.h)
        if not all(map(math.isfinite, (self.x, self.y, self.right, self.bottom))):
            raise ValueError("Use finite frame coordinates")

    def __iter__(self) -> Iterator[float]:
        return iter((self.x, self.y, self.w, self.h))

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def size(self) -> Point:
        return self.w, self.h

    def inset(self, dx: float, dy: float | None = None) -> Rect:
        dy = dx if dy is None else dy
        return Rect(self.x + dx, self.y + dy, self.w - 2 * dx, self.h - 2 * dy)

    def _split(self, weights, gap, horizontal):
        if isinstance(weights, int):
            weights = [1] * _count(weights)
        if not weights or not math.isfinite(gap) or gap < 0:
            raise ValueError("Supply weights and a nonnegative gap")
        _positive(*weights)
        start, end = (self.x, self.right) if horizontal else (self.y, self.bottom)
        available = end - start - gap * (len(weights) - 1)
        _positive(available)
        unit = available / sum(weights)
        parts = []
        for i, weight in enumerate(weights):
            length = end - start if i == len(weights) - 1 else unit * weight
            parts.append(Rect(start, self.y, length, self.h) if horizontal
                         else Rect(self.x, start, self.w, length))
            start += length + gap
        return parts

    def split_h(self, weights: Sequence[float] | int, *, gap: float = 0) -> list[Rect]:
        return self._split(weights, gap, True)

    def split_v(self, weights: Sequence[float] | int, *, gap: float = 0) -> list[Rect]:
        return self._split(weights, gap, False)

    def cells(self, rows: int, cols: int, *, gap: float = 0,
              gap_x: float | None = None, gap_y: float | None = None) -> list[list[Rect]]:
        bands = self.split_v(_count(rows), gap=gap if gap_y is None else gap_y)
        return [row.split_h(_count(cols), gap=gap if gap_x is None else gap_x) for row in bands]

    def bleed(self, canvas: Frame | Rect | Grid | Slide,
              edges: Sequence[str] | str = ("left", "right")) -> Rect:
        """Extend this frame to the chosen canvas edges without painting a surface."""
        if isinstance(canvas, (Grid, Slide)):
            limit = Rect(0, 0, canvas.width, canvas.height)
        else:
            limit = Rect(*canvas)
        if isinstance(edges, str):
            raw = [part for part in re.split(r"[\s,]+", edges.strip()) if part]
        else:
            raw = list(edges)
        if not raw:
            raise ValueError("Specify at least one canvas edge to bleed to")
        chosen: set[str] = set()
        for edge in raw:
            name = edge.strip().lower()
            if name == "all":
                chosen.update(("left", "right", "top", "bottom"))
            elif name in ("left", "right", "top", "bottom"):
                chosen.add(name)
            else:
                raise ValueError(f"Unknown bleed edge: {edge!r}")
        left = limit.x if "left" in chosen else self.x
        right = limit.right if "right" in chosen else self.right
        top = limit.y if "top" in chosen else self.y
        bottom = limit.bottom if "bottom" in chosen else self.bottom
        return Rect(left, top, right - left, bottom - top)


@dataclass(frozen=True)
class TextStackResult:
    """Measured bounds of an open stacked text flow inside an invisible region."""

    bottom: float
    bounds: Rect
    tops: tuple[float, ...]
    bottoms: tuple[float, ...]


def _divider_segments(
    regions: Sequence[Frame | Rect],
    *,
    axis: str = "auto",
    inset: float = 0,
    top: float | None = None,
    bottom: float | None = None,
    left: float | None = None,
    right: float | None = None,
) -> list[tuple[float, float, float, float]]:
    boxes = [r if isinstance(r, Rect) else Rect(*r) for r in regions]
    if len(boxes) < 2:
        raise ValueError("Supply at least two regions for dividers()")
    if not isinstance(inset, (int, float)) or not math.isfinite(inset) or inset < 0:
        raise ValueError("Divider inset must be a finite nonnegative number")
    for name, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        if val is not None and (not isinstance(val, (int, float)) or not math.isfinite(val)):
            raise ValueError(f"Divider {name} must be finite")
    mode = axis.strip().lower()
    if mode == "auto":
        by_x = sorted(boxes, key=lambda b: (b.x, b.y))
        by_y = sorted(boxes, key=lambda b: (b.y, b.x))
        x_gaps = [b.x - a.right for a, b in zip(by_x, by_x[1:])]
        y_gaps = [b.y - a.bottom for a, b in zip(by_y, by_y[1:])]
        x_sep = all(g >= -1e-6 for g in x_gaps)
        y_sep = all(g >= -1e-6 for g in y_gaps)
        if x_sep and not y_sep:
            mode = "vertical"
        elif y_sep and not x_sep:
            mode = "horizontal"
        elif x_sep and y_sep:
            mode = "vertical" if min(x_gaps) >= min(y_gaps) else "horizontal"
        else:
            raise ValueError(
                "Regions overlap along both axes; pass axis='vertical' or axis='horizontal' explicitly"
            )
    elif mode in ("v", "vertical"):
        mode = "vertical"
    elif mode in ("h", "horizontal"):
        mode = "horizontal"
    else:
        raise ValueError("Use axis='auto', 'vertical', or 'horizontal'")
    segments: list[tuple[float, float, float, float]] = []
    if mode == "vertical":
        ordered = sorted(boxes, key=lambda b: (b.x, b.y))
        for a, b in zip(ordered, ordered[1:]):
            mx = (a.right + b.x) / 2
            y1 = (top if top is not None else min(a.y, b.y)) + inset
            y2 = (bottom if bottom is not None else max(a.bottom, b.bottom)) - inset
            if y2 <= y1:
                raise ValueError("Divider vertical span must remain positive after inset")
            segments.append((mx, y1, mx, y2))
    else:
        ordered = sorted(boxes, key=lambda b: (b.y, b.x))
        for a, b in zip(ordered, ordered[1:]):
            my = (a.bottom + b.y) / 2
            x1 = (left if left is not None else min(a.x, b.x)) + inset
            x2 = (right if right is not None else max(a.right, b.right)) - inset
            if x2 <= x1:
                raise ValueError("Divider horizontal span must remain positive after inset")
            segments.append((x1, my, x2, my))
    return segments


PhotoMark = tuple[Frame, Callable[["Group", Rect], None]]
PictureEffects = Mapping[str, float | str | Mapping[str, float | str | bool]]


def _source_region(region: Frame, units: Point) -> Frame:
    x, y, w, h = region
    iw, ih = units
    # A flush edge can land one float beyond the file after conversion to pixels.
    if x < 0 or y < 0 or x + w > iw + math.ulp(iw) or y + h > ih + math.ulp(ih):
        raise ValueError(f"Select a region within the {iw:g} by {ih:g} source coordinate system")
    u, v = x / iw, y / ih
    return u, v, min(w / iw, 1 - u), min(h / ih, 1 - v)


def _contained_frame(box: Rect, width: float, height: float, anchor: str = "center") -> Rect:
    scale = min(box.w / width, box.h / height)
    w, h = width * scale, height * scale
    x = box.x if "left" in anchor else box.right - w if "right" in anchor else box.cx - w / 2
    y = box.y if "top" in anchor else box.bottom - h if "bottom" in anchor else box.cy - h / 2
    return Rect(x, y, w, h)


def _edge_point(box: Rect, toward: Rect, circle: bool) -> Point:
    dx, dy = (toward.cx - box.cx) / box.w, (toward.cy - box.cy) / box.h
    length = math.hypot(dx, dy) if circle else max(abs(dx), abs(dy))
    return box.cx + dx * box.w / (2 * length), box.cy + dy * box.h / (2 * length)


@dataclass(frozen=True)
class PhotoView:
    """Project source coordinates onto an overview or a native close-up."""

    source: str
    frame: Rect
    crop: Frame
    marks: tuple[PhotoMark, ...]
    _units: Point
    _group: Group
    _size: Point
    _circle: bool = False

    def point(self, u: float, v: float) -> Point:
        """A source landmark in slide coordinates, including any letterbox offset."""
        return self._project(_unit(u / self._units[0]), _unit(v / self._units[1]))

    def _project(self, u, v):
        x, y, w, h = self.crop
        return self.frame.x + (u - x) * self.frame.w / w, self.frame.y + (v - y) * self.frame.h / h

    def box(self, region: Frame) -> Rect:
        """Map a source region in the units chosen when placing the overview."""
        x, y, w, h = _source_region(region, self._units)
        return Rect(*self._project(x, y), w * self.frame.w / self.crop[2], h * self.frame.h / self.crop[3])

    def _paint(self, *, backing=None, filter=None, alt=None, border=None, border_width=2, require_all=False):
        # A native mark cannot be clipped like bitmap content. Detect partial marks before drawing.
        visible = []
        f, circle = self.frame, self._circle
        for region, painter in self.marks:
            b = self.box(region)
            if b.right <= f.x or b.x >= f.right or b.bottom <= f.y or b.y >= f.bottom:
                continue
            if circle and math.hypot(max(0, abs(b.cx - f.cx) - b.w / 2),
                                     max(0, abs(b.cy - f.cy) - b.h / 2)) >= f.w / 2:
                continue
            if not _inside_view(b, f, circle):
                raise ValueError(f"Detail cuts through a native mark at {region}. Adjust the crop or padding.")
            visible.append((painter, b))
        if require_all and len(visible) != len(self.marks):
            raise ValueError("Keep replacement marks inside the shared crop")
        full = not circle and self.crop == (0, 0, 1, 1)
        node, contour = self._group._slide._photo(
            f, self.source, None, "contain" if full else "cover", "circle" if circle else None, None, 0,
            alt, filter if backing is None else None, crop=None if full else self.crop, opacity=None,
            resolved=(self.source, self._size),
        )
        self._group._add_photo(f, node, contour, border, border_width, backing=backing, filter=filter)
        for painter, box in visible:
            painter(self._group, box)

    def variant(self, group: Group, frame: Frame | Rect, *, marks: Sequence[PhotoMark] | None = None,
                border: str | None = None, border_width: float = 2, filter: str | None = None,
                backing: str | None = None, alt: str | None = None) -> PhotoView:
        """Repeat the exact view in a new box. Omit marks to keep them, pass an empty list to clear them."""
        target = _contained_frame(Rect(*frame), self.frame.w, self.frame.h)
        view = replace(self, frame=target, _group=group, marks=self.marks if marks is None else tuple(marks))
        view._paint(border=border, border_width=border_width, filter=filter, backing=backing,
                    alt=alt, require_all=marks is not None)
        return view

    @property
    def upscale_ratio(self) -> float:
        """Ratio of rendered slide dimensions to underlying source image pixels."""
        src_w = self.crop[2] * self._size[0]
        src_h = self.crop[3] * self._size[1]
        return max(self.frame.w / src_w, self.frame.h / src_h)

    def detail(self, group: Group, frame: Frame | Rect, region: Frame, *, padding: float = .15,
               circle: bool = False, guide: str | None = None, border: str | None = None,
               border_width: float = 2, filter: str | None = None, backing: str | None = None,
               alt: str | None = None, max_upscale: float | None = None) -> PhotoView:
        """Magnify a source region without stretching. Reapply the visible marks in the target group."""
        if self._circle:
            raise ValueError("Select each detail from a rectangular overview")
        if not math.isfinite(padding) or padding < 0:
            raise ValueError("Use a finite nonnegative padding fraction")
        if max_upscale is not None:
            _positive(max_upscale)
        if guide is not None:
            _color(guide)
            if (group._slide is not self._group._slide or group._rotated_text is not None
                    or self._group._rotated_text is not None):
                raise ValueError("A guide requires upright groups on the same slide")
        area = self.box(region)
        f = self.frame
        if (area.x < f.x - 1e-6 or area.y < f.y - 1e-6
                or area.right > f.right + 1e-6 or area.bottom > f.bottom + 1e-6):
            raise ValueError("Selected region extends outside the visible view")
        target = Rect(*frame)
        if circle:
            target = _contained_frame(target, 1, 1)
        scale = max(area.w / target.w, area.h / target.h)
        if circle:
            scale = math.hypot(area.w, area.h) / target.w
        scale *= 1 + 2 * padding
        w, h = min(f.w, scale * target.w), min(f.h, scale * target.h)
        if circle:
            w = h = min(w, h)
        x = min(max(area.cx - w / 2, f.x), f.right - w)
        y = min(max(area.cy - h / 2, f.y), f.bottom - h)
        selected = Rect(x, y, w, h)
        if not _inside_view(area, selected, circle):
            raise ValueError("The region reaches the circular edge. Use a rectangular detail or adjust the region.")
        # Map the selected sub-window back into source coordinates (supports cover-fitted views too).
        cx, cy, cw, ch = self.crop
        u, v = (w / f.w) * cw, (h / f.h) * ch
        crop = (
            max(0.0, min(cx + ((x - f.x) / f.w) * cw, 1.0 - u)),
            max(0.0, min(cy + ((y - f.y) / f.h) * ch, 1.0 - v)),
            u,
            v,
        )
        view = replace(self, frame=_contained_frame(target, w, h), crop=crop, _group=group, _circle=circle)
        if max_upscale is not None and view.upscale_ratio > max_upscale:
            raise ValueError(
                f"Detail crop upscales source {view.upscale_ratio:.2f}x (limit {max_upscale:.2f}x); "
                "use a higher-resolution source, widen the region, or shrink the detail frame."
            )
        view._paint(border=border or guide, border_width=border_width,
                    filter=filter, backing=backing, alt=alt)
        if guide is not None:
            paint = dict(stroke=guide, stroke_width=border_width, fill="none")
            if circle:
                group.circle(selected.cx, selected.cy, w / 2, **paint)
            else:
                group.rect(*selected, **paint)
            dest = view.frame
            if abs(dest.cx - selected.cx) > (dest.w + w) / 2 or abs(dest.cy - selected.cy) > (dest.h + h) / 2:
                group.line(*_edge_point(selected, dest, circle), *_edge_point(dest, selected, circle),
                           stroke=guide, stroke_width=border_width)
        return view


def _inside_view(area: Rect, frame: Rect, circle: bool) -> bool:
    dx = (abs(area.cx - frame.cx) * 2 + area.w) / frame.w
    dy = (abs(area.cy - frame.cy) * 2 + area.h) / frame.h
    return (math.hypot(dx, dy) if circle else max(dx, dy)) <= 1 + 1e-9


class Grid:
    """One-based editorial columns. Top and bottom are absolute page coordinates."""

    def __init__(self, width: float = 1280, height: float = 720, *, margin_x: float = 72,
                 margin_y: float = 56, cols: int = 12, gutter: float = 20) -> None:
        if min(margin_x, margin_y) < 0:
            raise ValueError("Grid margins must be nonnegative")
        self.width, self.height, self.cols = width, height, _count(cols)
        self.page = Rect(0, 0, width, height)
        self.content = self.page.inset(margin_x, margin_y)
        self._columns = self.content.split_h(cols, gap=gutter)

    def col(self, start: int, span: int = 1, *, top: float | None = None,
            bottom: float | None = None, height: float | None = None) -> Rect:
        end = _count(start) + _count(span) - 1
        if end > self.cols:
            raise ValueError(f"Column range must fit 1..{self.cols}")
        if top is None:
            top = bottom - height if bottom is not None and height is not None else self.content.y
        if bottom is None:
            bottom = self.content.bottom if height is None else top + height
        if height is not None and not math.isclose(bottom - top, height):
            raise ValueError("Conflicting top, bottom and height")
        if top < 0 or bottom > self.height:
            raise ValueError("Column exceeds the canvas")
        left = self._columns[start - 1].x
        return Rect(left, top, self._columns[end - 1].right - left, bottom - top)

    def span(self, c1: int, c2: int, *, top: float | None = None, bottom: float | None = None,
             height: float | None = None) -> Rect:
        return self.col(c1, _count(c2) - _count(c1) + 1, top=top, bottom=bottom, height=height)


def _color(value):
    if not isinstance(value, str) or not _HEX_RE.fullmatch(value):
        raise ValueError("Use a #RRGGBB color")
    return value.upper()


def _unit(value):
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise ValueError("Expected a value in [0, 1]")
    return value


def _frame(rect):
    return _attrs(x=rect.x, y=rect.y, width=rect.w, height=rect.h)


def _validate_crop(crop, focal):
    if focal is not None:
        raise ValueError(
            "crop and focal are mutually exclusive. Use crop for an exact window or focal for cover fitting."
        )
    if (not isinstance(crop, tuple) or len(crop) != 4
            or any(type(n) not in (int, float) or not 0 <= n <= 1 for n in crop)):
        raise ValueError("Use crop=(u, v, w, h) with four source fractions in [0, 1]")
    u, v, w, h = crop
    if not w or not h or u + w > 1 or v + h > 1:
        raise ValueError("Use a positive crop size inside the unit source rectangle")


def _source_window(u, v, w, h):
    """Reject empty DrawingML windows and omit redundant full-source viewports."""
    left, top, right, bottom = (round(n * 100000) for n in (u, v, 1 - u - w, 1 - v - h))
    if left + right >= 100000 or top + bottom >= 100000:
        raise ValueError("Use a crop large enough for a positive DrawingML srcRect")
    return Rect(u, v, w, h) if any((left, top, right, bottom)) else None


def _rotate_frame(node, frame, degrees, pivot=None):
    """Rotate about the supplied pivot or local center and enclose all four corners."""
    center = pivot or (frame.cx, frame.cy)
    transform = _preset_rotation(*center, 0, 0, degrees)
    if not transform:
        return frame
    node.set("transform", transform)
    return _transformed_frame(frame, parse_transform_matrix(transform))


def _transformed_frame(frame, matrix):
    x, y, right, bottom = _apply_matrix_bbox(
        (frame.x, frame.y, frame.right, frame.bottom), matrix,
    )
    return Rect(x, y, right - x, bottom - y)


def _frame_overflow(frame: Rect, limit: Rect) -> dict[str, float]:
    """Return the distance beyond each violated edge in page coordinates."""
    edges = {
        "left": (limit.x, frame.x), "right": (frame.right, limit.right),
        "top": (limit.y, frame.y), "bottom": (frame.bottom, limit.bottom),
    }
    return {side: a - b for side, (a, b) in edges.items() if a > b + 1e-6}


def _check_text_container(frame: Rect, container: Rect, group_id: str, lines: int, boundary="container") -> None:
    """Check the positioned frame before adding text to the group."""
    overflow = _frame_overflow(frame, container)
    if not overflow:
        return
    details = []
    for axis, required, start, end in (
        ("width", frame.w, "left", "right"), ("height", frame.h, "top", "bottom"),
    ):
        if start in overflow or end in overflow:
            available = max(0, required - overflow.get(start, 0) - overflow.get(end, 0))
            details.append(f"required {axis} {required:.2f}px, available {available:.2f}px")
    for side, px in overflow.items():
        amount = f"{px:.2f}" if round(px, 6) == round(px, 2) else f"{px:.6f}".rstrip("0")
        details.append(f"{side} overflow {amount}px")
    fixes = []
    if "top" in overflow:
        fixes.append("move text downward")
    if "bottom" in overflow:
        fixes.extend(("increase container height", "move text upward", "widen the text box"))
    if "left" in overflow or "right" in overflow:
        fixes.extend(("widen the container", "adjust the horizontal anchor"))
    actions = ", ".join(fixes) + " or reflow the content"
    line_count = "1 line" if lines == 1 else f"{lines} lines"
    hint = ""
    if "left" in overflow or "right" in overflow:
        hint = ' For centered text use x=box.cx, for end use x=box.right, or pass g.text_box((x,y,w,h), content).'
    raise ValueError(
        f"Text exceeds {boundary} in group {group_id!r} ({line_count}), "
        f"{', '.join(details)}. Try to {actions}.{hint}"
    )


def _text_align(align: str) -> str:
    anchors = {"start": "start", "middle": "middle", "end": "end",
               "left": "start", "center": "middle", "right": "end"}
    if align not in anchors:
        raise ValueError("Use start, middle, end (or left, center, right)")
    return anchors[align]


def _style(fill="none", stroke="none", stroke_width=1, opacity=None, dash=None, filter=None, *,
           fill_opacity=None, stroke_opacity=None, cap=None):
    attrs = _paint("fill", fill) | _paint("stroke", stroke)
    if cap is not None:
        attrs.update(_stroke_attrs(cap))
    if attrs["stroke"] != "none":
        _positive(stroke_width)
        attrs["stroke-width"] = _num(stroke_width)
        if dash is not None:
            value = PRST_DASH_TO_ARRAY.get(dash, dash) if isinstance(dash, str) else _numbers(dash)
            parsed = parse_project_stroke_dasharray(value)
            if parsed is None:
                attrs["stroke-dasharray"] = "none"
            else:
                # Preserve the numeric pair shorthand. An explicit SVG string
                # can carry any number of custom dash and gap values.
                preset, values = parsed
                if not preset and not isinstance(dash, str):
                    values = values[:2]
                attrs["stroke-dasharray"] = _numbers(values)
    for channel, alpha in (("fill", fill_opacity), ("stroke", stroke_opacity)):
        if alpha is not None:
            _unit(alpha)
        if attrs[channel] != "none" and (opacity is not None or alpha is not None):
            key = channel + "-opacity"
            multiplier = _unit(opacity) if opacity is not None else 1
            if alpha is not None:
                multiplier *= alpha
            attrs[key] = _num(multiplier * float(attrs.get(key, 1)))
    if filter is not None:
        attrs["filter"] = filter
    return attrs


def _line_width(stroke_width, width, *, default: float = 1):
    """Accept the rule spelling on strokes without silently resolving conflicting widths."""
    if width is None:
        return default if stroke_width is None else stroke_width
    if stroke_width is not None:
        raise ValueError("Use only one of stroke_width or width")
    return width


def _stroke_attrs(cap=None, join=None, miterlimit=None):
    attrs = {}
    for key, value in (("stroke-linecap", cap), ("stroke-linejoin", join)):
        if value is not None:
            choices = PROJECT_STROKE_ENUM_VALUES[key]
            if not isinstance(value, str) or value not in choices:
                raise ValueError(f"Use {', '.join(sorted(choices))} for {key}")
            attrs[key] = value
    if miterlimit is not None:
        limit = parse_project_stroke_miterlimit(str(miterlimit))
        attrs["stroke-miterlimit"] = format_project_stroke_miterlimit(limit)
    return attrs


def _arc_path(cx, cy, radius, start, sweep, *, move="M"):
    """Write a signed SVG arc. Coincident endpoints require two semicircles."""
    first = _numbers(polar(cx, cy, radius, start))
    radii = _numbers((radius, radius))
    direction = int(sweep > 0)
    if abs(sweep) >= 360:
        opposite = _numbers(polar(cx, cy, radius, start + 180))
        arc = f"A {radii} 0 0 {direction}"
        return f"{move} {first} {arc} {opposite} {arc} {first}"
    end = _numbers(polar(cx, cy, radius, start + sweep))
    return f"{move} {first} A {radii} 0 {int(abs(sweep) > 180)} {direction} {end}"


def _points(points):
    if len(points) < 3:
        raise ValueError("A polygon needs at least three points")
    return " ".join(f"{_num(x)},{_num(y)}" for x, y in points)


def _indent(node, depth=0):
    """Indent containers only. Whitespace in a text/tspan tree changes run advances."""
    if not len(node) or node.tag == "text":
        return
    prefix = "\n" + "  " * depth
    node.text = prefix + "  "
    for child in node:
        _indent(child, depth + 1)
        child.tail = node.text
    node[-1].tail = prefix


def _metadata(group, spec):
    if not isinstance(spec, dict):
        raise ValueError("Supply a JSON object")
    ET.SubElement(group, "metadata", type="application/json").text = json.dumps(
        spec, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
    )


def _chart_area(key, frame):
    from visualization_layout.geometry import plot_comment

    if not re.fullmatch(r"[a-z][a-z0-9]*(-[a-z0-9]+)*", key):
        raise ValueError("Supply a kebab-case chart key")
    area = ET.Element("g", id=key + "-chartArea")
    area.append(plot_comment(key, dict(zip(("x", "y", "width", "height"), frame))))
    return area


class Slide:
    """Compose a flat SVG page. Expand declarative objects before final validation."""

    def __init__(self, width: float = 1280, height: float = 720, *, lang: str = "zh-CN",
                 role: str = "content", bg: str | None = "#FFFFFF",
                 font: str = "Arial, Microsoft YaHei",
                 project_path: str | Path | None = None) -> None:
        if role not in ("cover", "toc", "section", "content", "closing", "ending"):
            raise ValueError("Use cover, toc, section, content, closing or ending")
        if not (lang and lang.strip() and font and font.strip()):
            raise ValueError("Supply a language and font family")
        self.width, self.height, self.font = width, height, font.strip()
        self.project_path = Path(project_path).absolute() if project_path is not None else None
        self._ids: set[str] = set()
        self._groups: list[Group] = []
        self._side_connectors: dict[ET.Element, tuple[str, Frame, dict]] = {}
        self._defs = ET.Element("defs")
        self._markers: dict[tuple, str] = {}
        self._root = ET.Element("svg", _attrs(
            xmlns=SVG_NS, viewBox=_numbers(Rect(0, 0, width, height)), lang=lang.strip(),
            data_pptx_page_role="ending" if role == "closing" else role, font_family=self.font,
        ))
        self._bg_rect = (
            ET.SubElement(self._root, "rect", _attrs(width=width, height=height, fill=_color(bg)))
            if bg is not None else None
        )

    def _id(self, value, prefix=None):
        if value is None and prefix:
            index = 1
            while f"{prefix}-{index}" in self._ids:
                index += 1
            value = f"{prefix}-{index}"
        if not isinstance(value, str) or not _ID_RE.fullmatch(value):
            raise ValueError(f"Invalid SVG id {value!r}")
        if value in self._ids:
            raise ValueError(f"Duplicate SVG id {value!r}")
        self._ids.add(value)
        return value

    def _append_group(self, parent, node, group_id, href):
        if href is not None:
            parse_hyperlink_target(href)
        node.set("id", self._id(group_id))
        if href is not None:
            parent = ET.SubElement(parent, "a", href=href)
        parent.append(node)

    def group(self, group_id: str, *, bounds: Frame | Rect | None = None,
              morph_staging: bool = False, href: str | None = None, role: str | None = None,
              alt: str | None = None) -> Group:
        if role is not None and (not isinstance(role, str) or role not in STRUCTURAL_ROLES):
            raise ValueError(f"Use a structural role from {', '.join(sorted(STRUCTURAL_ROLES))}")
        group = Group(self, group_id, Rect(*bounds) if bounds is not None else None,
                      morph_staging, href, alt=alt)
        if role is not None:
            group._node.set("data-pptx-role", role)
        self._groups.append(group)
        return group

    def _is_off_canvas(self, box: Rect) -> bool:
        return box.right <= 0 or box.x >= self.width or box.bottom <= 0 or box.y >= self.height

    def photo_groups(self, x: float, y: float, w: float, h: float,
                     sources: Sequence[str | Path] | str | Path, *, ids: Sequence[str],
                     hrefs: Sequence[str | None] | None = None,
                     morph_staging: bool = False,
                     layout: str, **options) -> tuple[tuple[Group, Rect], ...]:
        """Compose one playback group per window. Append captions to the returned groups."""
        if type(morph_staging) is not bool:
            raise ValueError("morph_staging must be a boolean")
        if isinstance(ids, str) or any(not isinstance(i, str) or not _ID_RE.fullmatch(i) for i in ids):
            raise ValueError("Supply a sequence of valid top-level group ids")
        if hrefs is not None:
            if isinstance(hrefs, str) or len(hrefs) != len(ids):
                raise ValueError("Supply one jump or None per photo group")
            for link in hrefs:
                if link is not None:
                    parse_hyperlink_target(link)
        if isinstance(sources, (str, Path)):
            options.setdefault("count", len(ids))
        windows = Group._photo_windows(self, x, y, w, h, sources, layout=layout, **options)
        if len(ids) != len(windows) or len(set(ids)) != len(ids) or self._ids.intersection(ids):
            raise ValueError("Supply one unique unused group id per picture window")
        results = []
        for i, (key, window) in enumerate(zip(ids, windows)):
            staged = morph_staging and self._is_off_canvas(window[0])
            group = self.group(key, morph_staging=staged, href=hrefs[i] if hrefs is not None else None)
            frame = group._add_window(*window)
            if staged and not self._is_off_canvas(group._extent()):
                group._staging = False
                group._node.attrib.pop("data-pptx-morph-staging", None)
            results.append((group, frame))
        return tuple(results)

    def study(self, catalog: str | Path, *, page: int | None = None,
              frame: Frame | Rect | None = None) -> CompositionStudy:
        """Fit a composition study handle ('studio:307', 'C077'), catalog+page, or local file to a frame."""
        return CompositionStudy(self, catalog, page=page, frame=frame)

    def _study_photos(self, layers, order, group, ids, *, morph_staging: bool = False):
        """Paint in original stacking order and return playback targets in source order."""
        if type(morph_staging) is not bool:
            raise ValueError("morph_staging must be a boolean")
        if ids is not None and (isinstance(ids, str) or len(ids) != len(layers)):
            raise ValueError("Supply one group id per selected picture")
        # A failed late crop or missing file must not leave partial groups or clip ids.
        children, defs, groups, used = len(self._root), len(self._defs), len(self._groups), self._ids.copy()
        try:
            if ids is None:
                targets = dict.fromkeys(order, self.group(group, morph_staging=morph_staging))
            else:
                targets = {
                    i: self.group(ids[i], morph_staging=morph_staging and self._is_off_canvas(layers[i][0]))
                    for i in order
                }
            results = [None] * len(layers)
            for i in order:
                box, source, settings = layers[i]
                target = targets[i]
                results[i] = target, target.photo(*box, source, **settings)
                if ids is not None and target._staging and not self._is_off_canvas(target._extent()):
                    target._staging = False
                    target._node.attrib.pop("data-pptx-morph-staging", None)
            return tuple(results)
        except (ValueError, TypeError, OSError, RuntimeError):
            del self._root[children:], self._defs[defs:], self._groups[groups:]
            self._ids = used
            raise

    @property
    def canvas(self) -> Rect:
        """Return the full slide canvas as an immutable Rect."""
        return Rect(0, 0, self.width, self.height)

    def background(self, fill: Paint) -> Slide:
        """Replace the full-canvas base paint promoted to the native slide background."""
        attrs = _paint("fill", fill)
        value = attrs["fill"]
        _local_fill(value, self._defs, text=False)
        if self._bg_rect is None:
            self._bg_rect = ET.Element("rect", _attrs(width=self.width, height=self.height))
            self._root.insert(0, self._bg_rect)
        base = self._bg_rect
        base.attrib.pop("fill-opacity", None)
        base.attrib.update(attrs)
        return self

    def measure_text(self, content: str = "", width: float = 0.0, *, size: float = 20,
                     font: str | None = None, weight: str = "normal", style: str = "normal",
                     leading: float | None = None, letter_spacing: float | None = None,
                     spans: Sequence[tuple[str, dict]] | None = None,
                     preserve_space: bool = False) -> dict[str, float | int]:
        """Measure wrapped text within a positive width without adding any SVG nodes."""
        _, metrics, _ = self._layout_text(
            content, width, size, font, weight, style, leading, letter_spacing, spans, preserve_space,
        )
        return metrics

    def _layout_text(self, content, width, size, font, weight, style, leading, letter_spacing,
                     spans, preserve_space, *, linked=False, native_preview=False, opacity=None):
        """Share line breaks and the full vertical envelope with Group.text."""
        if leading is None:
            leading = 1.25 if size >= 30 else 1.5
        _positive(size, width, leading)
        if not isinstance(preserve_space, bool):
            raise ValueError("Use True or False for preserve_space")
        styled = []
        if spans:
            for value, fields in spans:
                if "href" in fields and (linked or not value.strip()):
                    raise ValueError("Inline href requires visible text outside a linked group")
                if native_preview and ("href" in fields or "formula" in fields):
                    raise ValueError("Native object previews cannot contain inline links or formulas")
                run = _inline_style(fields, size, self._defs)
                if INLINE_FORMULA_ATTR in run and run.get("fill-opacity", opacity) in ("0", 0):
                    raise ValueError("Use a visible solid fill for inline formulas")
                styled.append((value, run))
            joined = "".join(value for value, _ in spans)
            if content and content != joined:
                raise ValueError("Spans must concatenate to content")
            content = joined
        family = self.font if font is None else font.strip()
        if not family or not content.strip():
            raise ValueError("Supply nonempty text and font")
        attrs = _inline_style(dict(weight=weight, style=style), size)
        rows, widest, ascent, descent = _wrap(
            content, styled, width, size, family, weight, style, letter_spacing or 0, preserve_space,
        )
        # Blank paragraphs move the next baseline but never extend the last visible line.
        while rows and not rows[-1].segments:
            rows.pop()
        dy = size * leading
        if ascent > FRAME_ASCENT_EM * size or descent > FRAME_DESCENT_EM * size:
            dy = max(dy, ascent + descent)
        metrics = {
            "width": widest, "height": ascent + (len(rows) - 1) * dy + descent,
            "lines": len(rows), "ascent": ascent, "descent": descent, "dy": dy,
        }
        return rows, metrics, attrs

    def _gradient(self, tag, stops, id, **coords):
        gradient = ET.Element(tag, _attrs(**coords))
        previous = 0
        for stop in stops:
            offset, paint, *alpha = stop
            if alpha:
                opacity, = alpha
                paint = (paint, opacity)
            if not previous <= offset <= 1:
                raise ValueError("Use non-decreasing stop offsets in [0, 1]")
            ET.SubElement(gradient, "stop", _attrs(offset=_num(offset * 100) + "%") | _paint("stop", paint))
            previous = offset
        if len(gradient) < 2:
            raise ValueError("Supply at least two gradient stops")
        gradient.set("id", self._id(id, "gradient"))
        self._defs.append(gradient)
        return f"url(#{gradient.get('id')})"

    def linear_gradient(self, stops: Stops, *, angle: float = 0, id: str | None = None) -> str:
        x, y = polar(0, 0, 0.5, angle)
        return self._gradient("linearGradient", stops, id, x1=0.5 - x, y1=0.5 - y, x2=0.5 + x, y2=0.5 + y)

    def radial_gradient(self, stops: Stops, *, cx: float = 0.5, cy: float = 0.5,
                        r: float = 0.5, fx: float | None = None, fy: float | None = None,
                        id: str | None = None) -> str:
        _positive(r)
        return self._gradient("radialGradient", stops, id, cx=cx, cy=cy, r=r, fx=fx, fy=fy)

    def drop_shadow(self, id: str | None = None, *, dx: float = 0, dy: float = 4,
                    blur: float = 6, color: str = "#000000", opacity: float = 0.2) -> str:
        _positive(blur)
        attrs = _attrs(dx=dx, dy=dy, stdDeviation=blur, flood_color=_color(color), flood_opacity=_unit(opacity))
        effect = ET.SubElement(self._defs, "filter", id=self._id(id, "shadow"))
        ET.SubElement(effect, "feDropShadow", attrs)
        return f"url(#{effect.get('id')})"

    def glow(self, blur: float = 8, color: str = "#FFFFFF", opacity: float = 0.45) -> str:
        return self.drop_shadow(dx=0, dy=0, blur=blur, color=color, opacity=opacity)

    def pattern(self, preset: str, fg: str = "#1E2A38", bg: str = "none", *,
                fg_opacity: float = 1.0, bg_opacity: float = 1.0) -> str:
        """Create a native DrawingML pattern with independent foreground and background alpha."""
        if not isinstance(preset, str):
            raise ValueError("Supply a DrawingML pattern name")
        if preset not in OOXML_PATTERN_PRESETS:
            raise ValueError(f"Invalid DrawingML pattern preset {preset!r}")
        fg = _color(fg)
        _unit(fg_opacity)
        _unit(bg_opacity)
        background = None if bg == "none" else _color(bg)
        key = self._id(None, "pattern")
        self._defs.append(pattern_tile(key, preset, fg, background, fg_opacity=fg_opacity, bg_opacity=bg_opacity))
        return f"url(#{key})"

    def scrim_fill(self, *, side: str = "bottom", color: str = "#141618",
                   max_opacity: float = 0.80, extent: float = 1) -> str:
        """Return a reusable fade from the chosen edge over a fraction of the shape."""
        angles = {"left": 0, "top": 90, "right": 180, "bottom": 270}
        if side not in angles:
            raise ValueError("Use left, top, right or bottom")
        _positive(_unit(extent))
        ramp = (
            (0.0, 1.0), (0.16, 0.90), (0.34, 0.72), (0.52, 0.48),
            (0.70, 0.25), (0.86, 0.08), (1.0, 0.0),
        )
        stops = [(offset * extent, color, _unit(max_opacity) * fraction) for offset, fraction in ramp]
        if extent < 1:
            stops.append((1.0, color, 0.0))
        return self.linear_gradient(stops, angle=angles[side])

    def scrim(self, x: float, y: float, w: float, h: float, *, side: str = "left",
              color: str = "#141618", max_opacity: float = 0.80, id: str | None = None) -> Slide:
        fill = self.scrim_fill(side=side, color=color, max_opacity=max_opacity)
        # The semantic marker vocabulary registers scrims as static decoration.
        attrs = _attrs(id=self._id(id, "scrim"), data_pptx_role="decoration", fill=fill)
        ET.SubElement(self._root, "rect", _frame(Rect(x, y, w, h)) | attrs)
        return self

    def _line_ends(self, attrs, start, end, size):
        if size not in SIZE_BUCKET:
            raise ValueError("Use sm, med or lg for marker_size")
        for attr, name in (("marker-start", start), ("marker-end", end)):
            if name is None:
                continue
            if name not in _MARKER_TYPES:
                raise ValueError(f"Unknown marker {name!r}")
            color = _color(attrs.get("stroke"))
            alpha = attrs.get("stroke-opacity", "1")
            kind = _MARKER_TYPES[name]
            key = (kind, size, color, alpha)
            if key not in self._markers:
                # Share the importer's native geometry and size buckets at both ends.
                _, fragment = _build_arrow_marker(
                    ET.Element("end", type=kind, w=size, len=size), color,
                    id_prefix="", seq=[0], reversed_=False,
                )
                marker = ET.fromstring(fragment)
                marker.set("id", self._id(None, "marker"))
                marker.set("orient", "auto-start-reverse")
                if alpha != "1":
                    marker[0].set("stroke-opacity" if kind == "arrow" else "fill-opacity", alpha)
                self._defs.append(marker)
                self._markers[key] = f"url(#{marker.get('id')})"
            attrs[attr] = self._markers[key]
        return attrs

    def _line(self, x1, y1, x2, y2, stroke, width, opacity, dash, cap, start, end, size, stroke_opacity):
        attrs = _attrs(x1=x1, y1=y1, x2=x2, y2=y2)
        attrs.update(_style("none", stroke, width, opacity, dash, cap=cap, stroke_opacity=stroke_opacity))
        return ET.Element("line", self._line_ends(attrs, start, end, size))

    def line(self, x1: float, y1: float, x2: float, y2: float, *, stroke: Paint = "#333333",
             stroke_width: float | None = None, width: float | None = None,
             opacity: float = 1, dash: Dash = None, cap: str | None = None,
             marker_start: str | None = None, marker_end: str | None = None,
             marker_size: str = "med", id: str | None = None, stroke_opacity: float | None = None) -> Slide:
        stroke_width = _line_width(stroke_width, width)
        return self.rule(x1, y1, x2, y2, stroke=stroke, width=stroke_width, opacity=opacity, dash=dash, cap=cap,
                         marker_start=marker_start, marker_end=marker_end, marker_size=marker_size, id=id,
                         stroke_opacity=stroke_opacity)

    def rule(self, x1: float, y1: float, x2: float, y2: float, *, stroke: Paint = "#D5CEC1",
             width: float | None = None, stroke_width: float | None = None, opacity: float = 1,
             dash: Dash = None, cap: str | None = None, marker_start: str | None = None,
             marker_end: str | None = None, marker_size: str = "med", id: str | None = None,
             stroke_opacity: float | None = None) -> Slide:
        resolved = _line_width(stroke_width, width, default=1)
        line = self._line(x1, y1, x2, y2, stroke, resolved, opacity, dash, cap, marker_start, marker_end,
                          marker_size, stroke_opacity)
        line.attrib.update(_attrs(id=self._id(id, "rule"), data_pptx_role="decoration"))
        self._root.append(line)
        return self

    def dividers(self, regions: Sequence[Frame | Rect], *, axis: str = "auto",
                 stroke: Paint = "#D5CEC1", width: float | None = None,
                 stroke_width: float | None = None, inset: float = 0,
                 top: float | None = None, bottom: float | None = None,
                 left: float | None = None, right: float | None = None,
                 opacity: float = 1, dash: Dash = None, cap: str | None = None,
                 stroke_opacity: float | None = None) -> Slide:
        """Draw N-1 shared hairline dividers between adjacent layout regions (no boxes)."""
        for x1, y1, x2, y2 in _divider_segments(
            regions, axis=axis, inset=inset, top=top, bottom=bottom, left=left, right=right
        ):
            self.rule(x1, y1, x2, y2, stroke=stroke, width=width, stroke_width=stroke_width,
                      opacity=opacity, dash=dash, cap=cap, stroke_opacity=stroke_opacity)
        return self

    @staticmethod
    def preset_layout(preset: str, x: float, y: float, w: float, h: float, *,
                      adjust: Adjustments | Sequence[str] | None = None, rotate: float = 0) -> dict:
        """Return axis-aligned text bounds, rotated text corners and sites in Office order."""
        if adjust is not None and not isinstance(adjust, Mapping):
            from preset_shape_svg import _parse_adjustments

            if (not isinstance(adjust, Sequence) or not adjust or isinstance(adjust, (str, bytes))
                    or not all(isinstance(v, str) for v in adjust)):
                raise ValueError("Supply an adjustment mapping or a sequence of NAME=FORMULA strings")
            adjust = _parse_adjustments(adjust)
        values = normalize_preset_adjustments(adjust)
        _validate_adjustments(preset, values)
        layout = authored_preset_layout(preset, (x, y, w, h), adjustments=values, rotate=rotate)
        return {
            "text_rect": Rect(*layout.text_rect_px) if layout.text_rect_px else None,
            "text_corners": list(layout.text_corners_px) or None,
            "sites": list(layout.connection_sites_px),
        }

    def _preset(self, preset, frame, fill, stroke, stroke_width, opacity, adjustments, rotate, id, filter,
                *, dash, cap, join, miterlimit, markers, name, connector=False, start=None, end=None,
                fill_opacity=None, stroke_opacity=None, resolve_groups: bool = False):
        if not connector and preset in CONNECTOR_PRESET_TYPES:
            raise ValueError(f"Use connector() for connector preset {preset!r}")
        filter_id = resolve_url_id(filter)
        if filter is not None and (not filter_id or filter != f"url(#{filter_id})"):
            raise ValueError("Pass the filter reference from drop_shadow() or glow()")
        start = _target(start, allow_bare=resolve_groups)
        end = _target(end, allow_bare=resolve_groups)
        style = (
            _style(fill, stroke, stroke_width, opacity, dash, fill_opacity=fill_opacity, stroke_opacity=stroke_opacity)
            | _stroke_attrs(cap, join, miterlimit)
        )
        self._line_ends(style, *markers)
        kind = "connector" if connector else "shape"
        options = dict(name=name, element_id=self._id(id, "connector" if connector else "preset"),
                       object_kind=kind, adjustments=adjustments, rotate=rotate, style=style, filter_id=filter_id,
                       start_target=start, end_target=end)
        if resolve_groups or any(target and isinstance(target[1], str) for target in (start, end)):
            # Keep z-order while waiting for later targets and automatic subgroup pivots.
            node = ET.Element("g", id=options["element_id"])
            self._side_connectors[node] = (preset, frame, options, resolve_groups)
            return node
        return ET.fromstring(render_preset_shape_fragment(preset, frame, **options))

    def preset(self, preset: str, x: float, y: float, w: float, h: float, *,
               fill: Paint = "none", stroke: Paint = "none", stroke_width: float = 1,
               opacity: float | None = None, fill_opacity: float | None = None,
               stroke_opacity: float | None = None, adjustments: Adjustments | None = None,
               adjust: Adjustments | None = None,
               rotate: float = 0, filter: str | None = None, id: str | None = None,
               dash: Dash = None, cap: str | None = None, join: str | None = None,
               miterlimit: float | None = None, marker_start: str | None = None,
               marker_end: str | None = None, marker_size: str = "med", name: str | None = None) -> Slide:
        if adjustments is not None and adjust is not None:
            raise ValueError("Use only one of adjust or adjustments on a preset")
        resolved_adj = adjust if adjust is not None else adjustments
        self._root.append(self._preset(
            preset, (x, y, w, h), fill, stroke, stroke_width, opacity, resolved_adj, rotate, id, filter,
            dash=dash, cap=cap, join=join, miterlimit=miterlimit, markers=(marker_start, marker_end, marker_size),
            name=name, fill_opacity=fill_opacity, stroke_opacity=stroke_opacity,
        ))
        return self

    def connector(self, preset: str, x: float = 0, y: float = 0, w: float = 0, h: float = 0, *,
                  start_target: Target = None, end_target: Target = None, stroke: Paint = "#333333",
                  stroke_width: float = 1, dash: Dash = None, marker_start: str | None = None,
                  marker_end: str | None = None, marker_size: str = "med", adjust: Adjustments | None = None,
                  rotate: float = 0, filter: str | None = None, id: str | None = None,
                  cap: str | None = None, join: str | None = None, miterlimit: float | None = None,
                  name: str | None = None) -> Slide:
        self._root.append(self._preset(
            preset, (x, y, w, h), "none", stroke, stroke_width, None, adjust, rotate, id, filter,
            dash=dash, cap=cap, join=join, miterlimit=miterlimit, markers=(marker_start, marker_end, marker_size),
            name=name, connector=True, start=start_target, end=end_target,
        ))
        return self

    def connect(self, start: Target, end: Target, *, style: str = "straight",
                start_side: int | str = "auto", end_side: int | str = "auto",
                stroke: Paint = "#333333", stroke_width: float = 1.5, dash: Dash = None,
                marker_start: str | None = None, marker_end: str | None = "arrow",
                marker_size: str = "med", adjust: Adjustments | None = None,
                filter: str | None = None, id: str | None = None,
                cap: str | None = None, join: str | None = None, miterlimit: float | None = None,
                name: str | None = None) -> Slide:
        """Bind two shapes or groups with a native DrawingML connector (auto-choosing facing sites)."""
        preset = _resolve_connector_preset(style)
        s_target = _target(start, allow_bare=True, default_side=start_side)
        e_target = _target(end, allow_bare=True, default_side=end_side)
        if s_target is None or e_target is None:
            raise ValueError("Supply both start and end ids for connect()")
        self._root.append(self._preset(
            preset, (0, 0, 0, 0), "none", stroke, stroke_width, None, adjust, 0, id, filter,
            dash=dash, cap=cap, join=join, miterlimit=miterlimit, markers=(marker_start, marker_end, marker_size),
            name=name, connector=True, start=s_target, end=e_target, resolve_groups=True,
        ))
        return self

    def _image(self, src):
        path = Path(src)
        if self.project_path and not path.is_absolute():
            for base in (self.project_path / "images", self.project_path, self.project_path / "svg_output"):
                candidate = base / path
                if candidate.is_file():
                    path = candidate
                    break
        size = _read_image_size(path.read_bytes())
        if None in size:
            raise ValueError(f"Cannot determine image dimensions: {path}. Supply an intrinsic size or SVG viewBox.")
        return path.resolve().as_posix(), size

    def picture_fill(self, image: str | Path, *, fit: str = "stretch") -> str:
        """Define a reusable native picture fill for text or an inline run."""
        if not isinstance(fit, str) or fit not in PROJECT_TEXT_IMAGE_FILL_MODES:
            raise ValueError("Use stretch or tile for picture text")
        href, _ = self._image(image)
        key = self._id(None, "texture")
        self._defs.append(text_image_fill_pattern(key, fit, href))
        return f"url(#{key})"

    def _photo(self, frame, src, focal, fit, clip, adjustments, rx, alt, filter, *,
               crop, opacity, anchor="center", background_id=None, resolved=None, effects=None,
               keep=None, avoid=None, inset=0):
        if fit not in ("cover", "contain"):
            raise ValueError("Use cover or contain")
        if not isinstance(anchor, str) or anchor not in _IMAGE_ANCHORS:
            raise ValueError("Use center or a contain anchor such as top-left or bottom")
        if fit == "cover" and anchor != "center":
            raise ValueError("Use anchor with fit='contain' or focal with cover")
        if fit == "contain" and (clip is not None or rx or adjustments or crop is not None):
            raise ValueError("Use cover for shaped photos or crop, or omit clipping for contain")
        if opacity is not None and (type(opacity) not in (int, float) or not 0 <= opacity <= 1):
            raise ValueError("Use photo opacity in [0, 1]")
        if crop is not None:
            _validate_crop(crop, focal)
        if avoid is not None and keep is None:
            raise ValueError("Supply a keep region to keep it clear of an avoid frame")
        if keep is not None and (crop is not None or focal is not None or fit != "cover"):
            raise ValueError("Use keep with cover instead of crop or focal")
        fx, fy = map(_unit, focal) if focal is not None else (0.5, 0.5)
        href, (iw, ih) = resolved if resolved is not None else self._image(src)
        contour = None
        if keep is not None:
            from photo_layout import protected_crop

            if clip is not None or rx or adjustments:
                contour = _contour(frame, "subject", clip, adjustments, rx)
            crop = protected_crop(tuple(frame), (iw, ih), keep, contour=contour,
                                  avoid=Rect(*avoid) if avoid is not None else None, inset=inset)
            _validate_crop(crop, None)
        attrs = _attrs(href=href, data_pptx_alt=alt.strip() if alt else None, opacity=opacity)
        window = _source_window(*crop) if crop is not None else None
        if fit == "cover" and (fx, fy) != (0.5, 0.5):
            ratio = frame.w * ih / (frame.h * iw)
            w, h = min(1, ratio), min(1, 1 / ratio)
            window = _source_window((1 - w) * fx, (1 - h) * fy, w, h)
        nested = window is not None and (crop is not None or (background_id is None and filter is None))
        if nested:
            node = ET.Element("svg", _frame(frame) | _attrs(
                viewBox=_numbers(window), preserveAspectRatio="none", overflow="hidden",
            ))
            image = ET.SubElement(node, "image", attrs | _frame(Rect(0, 0, 1, 1)), preserveAspectRatio="none")
        else:
            # Keep the established direct-image form for filtered focal crops and backgrounds.
            target = frame
            if window is not None:
                width, height = frame.w / window.w, frame.h / window.h
                target = Rect(frame.x - window.x * width, frame.y - window.y * height, width, height)
            mode = "xMidYMid slice" if fit == "cover" else _IMAGE_ANCHORS[anchor] + " meet"
            if crop is not None:
                mode = "none"
            image = node = ET.Element("image", attrs | _frame(target), preserveAspectRatio=mode)
        if effects is not None:
            image.attrib.update(picture_effect_attributes(effects, filter or ""))
        if clip is not None or rx or adjustments or (window is not None and not nested):
            clip_id = self._id(None, "clip")
            if contour is None:
                contour = _contour(frame, clip_id, clip, adjustments, rx)
            definition = ET.SubElement(self._defs, "clipPath", id=clip_id, clipPathUnits="userSpaceOnUse")
            definition.append(_project_contour(contour, frame, window) if nested else deepcopy(contour))
            image.set("clip-path", f"url(#{clip_id})")
            if nested:
                node.set("data-pptx-crop", "1")
        if (nested and (background_id or filter is not None)) or (contour is not None and filter is not None):
            wrapper = ET.Element("g", _attrs(filter=filter))
            wrapper.append(node)
            node = wrapper
        elif filter is not None:
            image.set("filter", filter)
        if background_id:
            node.attrib.update(_attrs(id=background_id, data_pptx_role="background"))
            if node.tag == "g":
                node.set("data-pptx-bounds", _numbers(frame))
        return node, contour

    def bg_photo(self, x: float, y: float, w: float, h: float, src: str | Path, *,
                 focal: Point | None = None, crop: Frame | None = None, opacity: float | None = None,
                 keep: Frame | None = None, avoid: Frame | Rect | None = None,
                 clip: Clip | None = None,
                 clip_adjustments: Adjustments | None = None, rx: float = 0,
                 id: str | None = None, alt: str | None = None, filter: str | None = None) -> Slide:
        node, _ = self._photo(Rect(x, y, w, h), src, focal, "cover", clip, clip_adjustments,
                              rx, alt, filter, crop=crop, opacity=opacity, keep=keep, avoid=avoid,
                              background_id=self._id(id, "background"))
        self._root.append(node)
        return self

    def _stub(self, obj_id, spec, marker, href=None):
        group = ET.Element("g", {marker: "1"})
        _metadata(group, spec)
        self._append_group(self._root, group, obj_id, href)
        return self

    def _theme_with_font(self, spec):
        """Inherit the slide font without changing the caller's reusable spec."""
        if not isinstance(spec, dict):
            raise ValueError("Supply a JSON object")
        supplied = spec.get("theme", {})
        if not isinstance(supplied, dict):
            raise ValueError("Supply a JSON object for the visual theme")
        theme = supplied.copy()
        theme.setdefault("font_family", self.font)
        return theme

    def _visual_stub(self, obj_id, spec, href):
        from visualization_layout.spec import THEME, VISUAL_KEY_PATTERN, native_enabled

        if not isinstance(obj_id, str) or not re.fullmatch(VISUAL_KEY_PATTERN, obj_id):
            raise ValueError(
                f"Visual object id {obj_id!r} must be kebab-case matching {VISUAL_KEY_PATTERN} "
                "(lowercase letters, digits, single hyphens)"
            )
        native_enabled(spec)
        theme = self._theme_with_font(spec)
        bg = theme.get("bg") or (self._bg_rect.get("fill", "") if self._bg_rect is not None else "")
        if isinstance(bg, str) and _HEX_RE.fullmatch(bg):
            theme["bg"] = bg
            # Chart labels sit directly on the canvas, table cells use the surface.
            if _luminance(bg) < 0.5:
                theme.setdefault("text", contrast_text(bg))
                theme.setdefault("secondary_text", readable(THEME["secondary_text"], bg))
                theme.setdefault("surface", bg)
                theme.setdefault("grid", tint_toward(contrast_text(bg), bg, 0.65))
                theme.setdefault("border", tint_toward(contrast_text(bg), bg, 0.55))
        return self._stub(obj_id, dict(spec, theme=theme), "data-pptx-visual-spec", href)

    def chart(self, obj_id: str, spec: dict, *, href: str | None = None) -> Slide:
        return self._visual_stub(obj_id, spec, href)

    def table(self, obj_id: str, spec: dict, *, href: str | None = None) -> Slide:
        return self._visual_stub(obj_id, spec, href)

    def native_object(self, obj_id: str, payload: dict, *, plot_area: Frame | Rect | None = None,
                      bounds: Frame | Rect | None = None, href: str | None = None) -> Group:
        """Draw a chart or semantic-table.v2 fallback and sign the final SVG at serialization."""
        from svg_to_pptx.native_objects.chart_data import _CHARTEX_CHART_TYPES, _chart_kind, _chart_plot_area

        if not isinstance(payload, dict) or payload.get("name", obj_id) != obj_id:
            raise ValueError("Supply a native payload with name omitted or equal to the object key")
        data = dict(payload, name=obj_id)
        fields = ("x", "y", "width", "height")
        if any(k in data for k in fields):
            if not all(k in data for k in fields):
                raise ValueError("Supply all four native frame coordinates or omit them")
            frame = Rect(*(data[k] for k in fields))
            if bounds is not None and Rect(*bounds) != frame:
                raise ValueError("Native bounds must match the payload frame")
            bounds = frame
        plot = Rect(*plot_area) if plot_area is not None else None
        if data.get("schema") == SEMANTIC_TABLE_SCHEMA:
            kind = "table"
        elif "type" in data:
            kind = "chart"
            try:
                chart_type = _chart_kind(data)[0]
                supplied = _chart_plot_area(data)
            except RuntimeError as exc:
                raise ValueError(str(exc)) from exc
            if supplied:
                declared = Rect(*(supplied[k] for k in fields))
                if plot and plot != declared:
                    raise ValueError("plot_area must match the chart payload")
                plot = declared
            if plot is not None and chart_type not in _CHARTEX_CHART_TYPES:
                data["plot_area"] = dict(zip(fields, plot))
            if plot is None and bounds is None:
                raise ValueError("Supply chart plot_area or bounds")
        else:
            raise ValueError(f"Supply a chart type or schema={SEMANTIC_TABLE_SCHEMA!r}")
        frame = Rect(*bounds) if bounds is not None else plot
        if frame is not None:
            data.update(zip(fields, frame))
        group = self.group(obj_id, bounds=frame, href=href)
        group._node.set("data-pptx-replace-with", kind)
        _metadata(group._node, data)
        if kind == "chart":
            group.plot_area(*(plot or frame))
        return group

    def word_cloud(self, obj_id: str, spec: dict) -> Slide:
        """Place a measured data word cloud with its original term weights."""
        return self.diagram(obj_id, {**spec, "kind": "wordcloud"})

    def mermaid(self, obj_id: str, spec: dict) -> Slide:
        theme = self._theme_with_font(spec)
        return self._stub(obj_id, dict(spec, theme=theme), "data-pptx-mermaid")

    def diagram(self, obj_id: str, spec: dict) -> Slide:
        """Render a measured native diagram fragment (diagram_fragment_svg.py) inline."""
        from diagram_fragment_svg import _preflight

        if not isinstance(obj_id, str) or not _ID_RE.fullmatch(obj_id):
            raise ValueError(f"Invalid SVG id {obj_id!r}")
        if obj_id in self._ids:
            raise ValueError(f"Duplicate SVG id {obj_id!r}")
        if not isinstance(spec, dict):
            raise ValueError("Supply a diagram specification dictionary")
        payload = deepcopy(spec)
        payload["id"] = obj_id
        theme = dict(payload.get("theme") or {})
        theme.setdefault("font_family", self.font)
        bg_fill = self._bg_rect.get("fill") if self._bg_rect is not None else None
        theme.setdefault("bg", bg_fill or "#FFFFFF")
        payload["theme"] = theme
        diagnostic: dict = {}
        parsed, _, fragment, issues = _preflight(payload, diagnostic)
        if issues:
            hint = f" (min_required={diagnostic['min_required']})" if "min_required" in diagnostic else ""
            raise ValueError(" | ".join(dict.fromkeys(i["message"] for i in issues)) + hint)
        group = ET.fromstring(fragment)
        if parsed.kind == "wordcloud":
            box = parsed.frame
            area = _chart_area(obj_id, (box.x, box.y, box.w, box.h))
            area.extend(group)
            group[:] = []
            _metadata(group, {"words": payload["words"]})
            group.append(area)
        nested_ids = [el.get("id") for el in group.iter() if el is not group and el.get("id")]
        for nid in nested_ids:
            if nid in self._ids or nid == obj_id:
                raise ValueError(f"Duplicate SVG id {nid!r}")
        self._ids.add(obj_id)
        self._ids.update(nested_ids)
        for child in list(group):
            if child.tag == "defs":
                for def_el in list(child):
                    self._defs.append(def_el)
                group.remove(child)
        self._root.append(group)
        return self

    def component(self, comp_name: str, x: float, y: float, *, width: float | None = None,
                  height: float | None = None, id: str | None = None,
                  params: dict[str, Any] | None = None) -> Slide:
        """Place an unscaled local fragment. Omitted bounds extend to the canvas edge."""
        from svg_components import component_params_json

        if not isinstance(comp_name, str) or not comp_name.strip():
            raise ValueError("Supply a component name")
        frame = Rect(x, y, self.width - x if width is None else width,
                     self.height - y if height is None else height)
        payload = component_params_json(comp_name, params, self.project_path)
        ET.SubElement(self._root, "g", _attrs(
            id=self._id(id, "component"), data_pptx_component=comp_name,
            data_pptx_component_params=payload,
            data_pptx_component_x=x, data_pptx_component_y=y, data_pptx_bounds=_numbers(frame),
        ))
        return self

    def formula(self, obj_id: str, latex: str, x: float, y: float, w: float, h: float, *,
                size: float = 28, color: str = "#1A1917", preview_text: str | None = None,
                align: str = "center", href: str | None = None) -> Slide:
        """Compile delimiter-free block math and derive a readable preview from its OMML."""
        from pptx_to_svg.formula_import import _preview_root
        from svg_to_pptx.native_objects.formula import formula_font_size_hpt
        from svg_to_pptx.native_objects.formula_compiler import compile_latex_to_omml

        _positive(size)
        formula_font_size_hpt(size)
        frame = Rect(x, y, w, h)
        anchors = {"left": (x, "start"), "center": (frame.cx, "middle"), "right": (frame.right, "end")}
        if align not in anchors:
            raise ValueError("Use left, center or right for formula alignment")
        anchor_x, anchor = anchors[align]
        omml = compile_latex_to_omml(latex)
        preview = _preview_root(ET.fromstring(omml)) if preview_text is None else preview_text
        if not preview.strip() or "\n" in preview or "\\" in preview:
            raise ValueError("Supply one readable line of preview text without LaTeX commands")
        group = ET.Element("g", _attrs(
            data_pptx_replace_with="formula", data_pptx_bounds=_numbers(frame),
            data_pptx_x=x, data_pptx_y=y, data_pptx_width=w, data_pptx_height=h,
        ))
        _metadata(group, dict(latex=latex, display="block", font_size=size, color=_color(color), align=align))
        width = measure_text(preview, size=size, family=self.font)
        preview_size = size * min(1, w / width, h / (1.2 * size))
        ET.SubElement(group, "text", _attrs(
            x=anchor_x, y=frame.cy + 0.25 * preview_size, font_size=preview_size,
            text_anchor=anchor, fill=_color(color),
        )).text = preview
        self._append_group(self._root, group, obj_id, href)
        return self

    def _render(self, directory):
        omitted = set()
        if self._side_connectors:
            for group in self._groups:
                group._extent(anchors_only=True)
            parents = {id(child): node for node in self._root.iter() for child in node}
            by_id = {node.get("id"): node for node in self._root.iter() if node.get("id")}
            for node, (preset, frame, options, resolve_groups) in self._side_connectors.items():
                _snap_connector(node, parents, by_id, preset, frame, options, slide=self, resolve_groups=resolve_groups)
        for group in self._groups:
            if group._omitted_arc and not group._frames and not group._wires and not group._subgroups:
                # A separately animated gauge value may legitimately be zero.
                omitted.add(group._node.get("id"))
            else:
                group._finish()
        root = deepcopy(self._root)
        if omitted:
            root[:] = [node for node in root if (node[0] if node.tag == "a" else node).get("id") not in omitted]
        if len(self._defs):
            root.insert(0, deepcopy(self._defs))
        project = directory.parent if directory and directory.name == "svg_output" else directory
        for image in root.iter("image"):
            src = Path(image.get("href"))
            if project and src.is_relative_to(project.resolve()):
                href = quote(Path(os.path.relpath(src, directory)).as_posix())
            else:
                # External hrefs must stay within the project. Keep an explicitly
                # supplied outside image portable without writing an asset copy.
                from extract_svg_pictures import _data_uri

                href = _data_uri(src)
            image.set("href", href)
        normalize_compact_authoring_tree(root, compact_native_frames=False)
        _indent(root)
        xml = ET.tostring(root, encoding="unicode") + "\n"
        try:
            parsed = ET.fromstring(xml)
        except ET.ParseError as exc:
            raise ValueError(f"Invalid SVG content: {exc}") from exc
        errors = project_paint_reference_errors(parsed) + project_filter_errors(parsed)
        if 'transform="' in xml:
            errors.extend(project_transform_errors(parsed))
        if INLINE_FORMULA_ATTR in xml:
            errors.extend(inline_formula_marker_errors(parsed))
        if errors:
            raise ValueError("\n".join(errors))
        if any(node.get("data-pptx-replace-with") in ("chart", "table") for node in root.iter("g")):
            from stamp_native_fallbacks import NativeFallbackStampError, prepare_native_fallback_baselines

            try:
                stamped, *_ = prepare_native_fallback_baselines(
                    xml.encode("utf-8"), Path("slide.svg"), allow_pending_visuals=True,
                )
            except NativeFallbackStampError as exc:
                raise ValueError(str(exc)) from exc
            return stamped.decode("utf-8")
        return xml

    def render(self) -> str:
        """Serialize a page for svg_output without changing the in-memory composition."""
        return self._render(self.project_path / "svg_output" if self.project_path else None)

    to_xml = render

    def save(self, path: str | Path, *, force: bool = False) -> Path:
        """Track saves and trusted expansions. Overwriting outside edits requires force=True."""
        path = Path(path)
        target = path.absolute()
        if path.suffix.lower() != ".svg":
            raise ValueError("Save the page to an .svg file")
        manifest = slide_manifest_path(target, self.project_path)
        key = slide_manifest_key(target, manifest)
        payload = self._render(target.parent).encode("utf-8")
        target.parent.mkdir(parents=True, exist_ok=True)
        manifest.parent.mkdir(parents=True, exist_ok=True)
        with slide_write_lock(target.parent, manifest):
            reject_svg_symlinks(target)
            state = read_slide_manifest(manifest)
            hashes = state["hashes"]
            digest = None
            if target.exists():
                if not target.is_file():
                    raise ValueError(f"Expected a regular SVG file: {target}")
                digest = file_sha256(target)
                if not force and hashes.get(key) != digest:
                    raise FileExistsError(f"{path}: Modified outside svg_slide.py; pass force=True to overwrite")
            with _stage_svg(target, payload) as staged:
                if digest is not None:
                    _publish_staged(target, digest, staged)
                else:
                    staged.replace(target)
            hashes[key] = hashlib.sha256(payload).hexdigest()
            write_atomic_json(manifest, state, indent=2)
        return path


def _contour(frame, clip_id, clip, adjustments, rx):
    """Resolve and validate silhouettes at slide scale before projecting to source units."""
    x, y, w, h = frame
    if rx < 0 or rx and (clip not in (None, "roundRect") or adjustments):
        raise ValueError("Use rx alone or with roundRect, without other adjustments")
    if clip is None or rx:
        if adjustments:
            raise ValueError("Supply a preset for clip_adjustments")
        return ET.Element("rect", _frame(frame) | _attrs(rx=min(rx, w / 2, h / 2) or None))
    if clip == "ellipse":
        return ET.Element("ellipse", _attrs(cx=frame.cx, cy=frame.cy, rx=w / 2, ry=h / 2))
    if clip == "circle":
        return ET.Element("circle", _attrs(cx=frame.cx, cy=frame.cy, r=min(w, h) / 2))
    if not isinstance(clip, str):
        points = _points(clip)
        render_clip_path_fragment(clip_id, f"M {points} Z", frame=tuple(frame))
        return ET.Element("polygon", points=points)
    if clip == "stamp":
        from photo_layout import stamp_outline

        clip = stamp_outline(tuple(frame))
    if clip == "arch":
        # Office's registry has no arch preset. Use a half-ellipse over straight jambs.
        rise = min(w / 2, h)
        clip = (f"M {_numbers((x, frame.bottom))} V {_num(y + rise)} "
                f"A {_numbers((w / 2, rise, 0, 0, 1, frame.right, y + rise))} V {_num(frame.bottom)} Z")
    if re.match(r"^\s*[Mm](?=[\s\d.+-])", clip):
        xml = render_clip_path_fragment(clip_id, clip, frame=tuple(frame))
    else:
        xml = render_preset_clip_path_fragment(clip, tuple(frame), element_id=clip_id, adjustments=adjustments)
    return ET.fromstring(xml)[0]


def _picture_layers(slide, frame, contour, border, border_width, overlay, backing, filter):
    """Trace the mount and the caption fade in slide coordinates, independent of source cropping."""
    plate = surface = None
    if backing is not None:
        plate = deepcopy(contour) if contour is not None else ET.Element("rect", _frame(frame))
        plate.attrib.update(_style(_color(backing), filter=filter))
    if overlay is not None or border is not None:
        surface = contour if contour is not None else ET.Element("rect", _frame(frame))
        style = _style("none" if overlay is None else overlay, "none" if border is None else border, border_width)
        if overlay is not None:
            _local_fill(style["fill"], slide._defs, text=False)
        surface.attrib.update(style)
    return plate, surface


def _window_label(slide, cell, text, size, color, caption_h, overlay):
    """Plan the label before publishing any pictures, groups or animation targets."""
    if not isinstance(text, str) or not text.strip() or len(text.splitlines()) != 1:
        raise ValueError("Supply one short, nonempty label per window")
    metrics = slide.measure_text(text, cell.w, size=size, weight="bold")
    if metrics["lines"] != 1 or metrics["width"] > cell.w:
        raise ValueError(f"Shorten the label {text!r} to one line or widen the picture")
    if caption_h:
        if metrics["height"] > caption_h:
            raise ValueError("Increase caption_h to fit the picture labels")
        box = Rect(cell.x, cell.y + cell.h, cell.w, caption_h)
    else:
        box = Rect(*cell.caption_box(metrics["width"], metrics["height"], padding=.65 * size))
        if overlay is None:
            # Stay dark under the entire caption, even above a rising or slanted edge.
            edge = (cell.y + cell.h - box.y) / cell.h
            ink = "#0A1927"
            overlay = slide.linear_gradient([(0, ink, .88), (edge, ink, .68),
                                             (min(1, edge + .38), ink, 0), (1, ink, 0)], angle=270)
    if color is None:
        color = "#10393D" if caption_h else "#FFFFFF"
    return (box, text, size, _color(color)), overlay


def _project_contour(shape, frame, crop):
    """Apply the inverse viewport mapping without a transform on the clip child."""
    sx, sy = crop.w / frame.w, crop.h / frame.h
    dx, dy = crop.x - frame.x * sx, crop.y - frame.y * sy
    if shape.tag == "rect":
        r = float(shape.get("rx", 0))
        return ET.Element("rect", _frame(crop) | _attrs(rx=r * sx or None, ry=r * sy or None))
    if shape.tag == "circle" and frame.w != frame.h:
        # An inner primitive must cover the entire crop. An inscribed circle
        # on a non-square frame therefore needs the corresponding path.
        r = float(shape.get("r"))
        square = (frame.cx - r, frame.cy - r, 2 * r, 2 * r)
        shape = ET.fromstring(render_preset_clip_path_fragment("ellipse", square, element_id="circle"))[0]
    if shape.tag in ("ellipse", "circle"):
        return ET.Element("ellipse", _attrs(cx=crop.cx, cy=crop.cy, rx=crop.w / 2, ry=crop.h / 2))
    if shape.tag == "polygon":
        points = [map(float, p.split(",")) for p in shape.get("points").split()]
        return ET.Element("polygon", points=_points([(x * sx + dx, y * sy + dy) for x, y in points]))
    commands = transform_path_commands(parse_svg_path(shape.get("d")), (sx, 0, 0, sy, dx, dy))
    return ET.Element("path", d=" ".join(f"{cmd.cmd} {_numbers(cmd.args)}".strip() for cmd in commands))


def _local_fill(value, defs, *, text):
    if not isinstance(value, str) or not value.startswith("url("):
        return _color(value)
    for node in defs:
        if value != f"url(#{node.get('id')})":
            continue
        if node.tag in PROJECT_GRADIENT_TAGS:
            errors = project_gradient_errors(node)
            if errors:
                raise ValueError("\n".join(errors))
            return value
        if node.tag == "pattern":
            if text and node.get(PROJECT_TEXT_IMAGE_FILL_ATTR) in PROJECT_TEXT_IMAGE_FILL_MODES:
                return value
            if not text and node.get("data-pptx-pattern"):
                return value
    kind = "picture_fill" if text else "pattern"
    raise ValueError(f"Use a gradient or {kind} defined on this slide")


def _inline_style(properties, size, defs=()):
    attrs = {}
    if "dx" in properties and ("href" in properties or "formula" in properties):
        raise ValueError("Place dx outside hyperlink and formula runs")
    if "formula" in properties and (properties.get("sub") or properties.get("sup")):
        raise ValueError("Use LaTeX scripts within an inline formula")
    if properties.get("sub") and properties.get("sup"):
        raise ValueError("A run cannot be both superscript and subscript")
    decorations = [name for key, name in (("underline", "underline"), ("strike", "line-through"))
                   if properties.get(key)]
    if decorations:
        attrs["text-decoration"] = " ".join(decorations)
    for key, value in properties.items():
        if key == "href":
            attrs["href"] = parse_hyperlink_target(value).raw
        elif key == "formula":
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Supply nonempty LaTeX for an inline formula")
            attrs[INLINE_FORMULA_ATTR] = value
        elif key in ("size", "dx", "stroke_width", "stroke-width"):
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"Use a finite scalar for inline {key}")
            if key != "dx":
                _positive(value)
            attrs["font-size" if key == "size" else key.replace("_", "-")] = _num(value)
        elif key == "stroke":
            attrs["stroke"] = "none" if value == "none" else _color(value)
        elif key == "fill" and "formula" not in properties:
            attrs["fill"] = _local_fill(value, defs, text=True)
        elif key in ("color", "fill"):
            attrs["fill"] = _color(value)
        elif key in ("font", "font-family"):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Supply a nonempty inline font family")
            attrs["font-family"] = value.strip()
        elif key in ("weight", "font-weight"):
            if not re.fullmatch(r"bold|normal|[1-9]00", str(value)):
                raise ValueError("Use normal, bold or an integer hundred for font weight")
            attrs["font-weight"] = str(value)
        elif key in ("style", "font-style") and value in ("normal", "italic"):
            attrs["font-style"] = value
        elif key in ("sub", "sup", "underline", "strike", "italic") and isinstance(value, bool):
            if key in ("sub", "sup") and value:
                attrs["baseline-shift"] = "super" if key == "sup" else "sub"
                if "size" not in properties:
                    attrs["font-size"] = _num(size * 0.68)
            elif key == "italic":
                attrs["font-style"] = "italic" if value else "normal"
        elif key in ("letter_spacing", "letter-spacing"):
            attrs["letter-spacing"] = _num(value)
        elif key in ("opacity", "fill-opacity", "fill_opacity"):
            attrs["fill-opacity"] = _num(_unit(value))
        elif key in ("stroke-opacity", "stroke_opacity"):
            attrs["stroke-opacity"] = _num(_unit(value))
        else:
            raise ValueError(f"Unsupported inline style {key}={value!r}")
    return attrs


@dataclass
class _TextRow:
    segments: list[tuple[str, dict[str, str]]]
    # None starts a paragraph. A soft wrap records the count of consumed ordinary spaces.
    join_space: int | None


def _wrap(content, spans, width, size, family, weight, style, tracking, preserve_space):
    """Measure candidate lines with the same run sizes, spacing and bullets as export."""
    # An em dash is a standalone break unit. Keep each formula's actual preview
    # and style at that position, so no break can duplicate a formula marker.
    source, tags = [], []
    for value, attrs in spans or [(content, {})]:
        if INLINE_FORMULA_ATTR in attrs:
            if not value or value.strip() != value or "\n" in value:
                raise ValueError("Use one nonempty inline formula preview without surrounding whitespace")
            source.append("—")
            tags.append((value, attrs))
        else:
            source.append(value)
            tags.extend((char, attrs) for char in value)
    source = "".join(source)

    def segments(start, line):
        offset = offsets[start]
        if start:
            offset += len(units[start]) - len(units[start].lstrip(" "))
        indices = positions[offset:offset + len(line)]
        for _, group in groupby(zip(line, indices), key=lambda pair: id(tags[pair[1]][1])):
            chars = list(group)
            first = chars[0][1]
            preview, attrs = tags[first]
            if "dx" in attrs and first and tags[first - 1][1] is attrs:
                attrs = {k: v for k, v in attrs.items() if k != "dx"}
            yield preview if INLINE_FORMULA_ATTR in attrs else "".join(c for c, _ in chars), attrs

    def runs(row):
        for value, fields in row:
            if fields.get("dx"):
                yield {"text": "", "_inline_dx": float(fields["dx"])}
            run = dict(text=value, font_family=fields.get("font-family", family),
                       font_size=float(fields.get("font-size", size)),
                       font_weight=fields.get("font-weight", str(weight)),
                       font_style=fields.get("font-style", style),
                       letter_spacing=float(fields.get("letter-spacing", tracking)))
            # Native bullet promotion excludes linked and mathematical prefixes.
            run[_INLINE_FORMULA_KEY] = fields.get(INLINE_FORMULA_ATTR)
            run[HYPERLINK_RID_KEY] = fields.get("href")
            yield run

    def measure(start, line):
        return estimate_single_line_text_frame_width(list(runs(segments(start, line))))

    rows = []
    widest = 0
    ascent, descent = FRAME_ASCENT_EM * size, FRAME_DESCENT_EM * size
    cursor = 0
    for paragraph in source.split("\n"):
        units = _protected_units(paragraph, preserve_space=preserve_space)
        offsets = list(accumulate(map(len, units), initial=0))
        if preserve_space:
            positions = range(cursor, cursor + len(paragraph))
            cursor += len(paragraph) + 1
        else:
            positions = []
            for char in "".join(units):
                if char != " ":
                    cursor = source.index(char, cursor)
                positions.append(cursor)
                cursor += 1
        for start, line, measured in _wrap_units(units, width, measure, uniform_style=not spans):
            row = list(segments(start, line)) if line else []
            # _joined_units drops leading spaces only at an automatic break.
            consumed = len(units[start]) - len(units[start].lstrip(" ")) if start else None
            rows.append(_TextRow(segments=row, join_space=consumed))
            if not row:
                continue
            line_runs = list(runs(row))
            if measured > width:
                if any(INLINE_FORMULA_ATTR in fields for _, fields in row):
                    raise ValueError("Widen the line for the inline formula or use a block formula")
                _validate_unbreakable_width(line, line_runs, width)
            largest = max(size, *(r.get("font_size", size) for r in line_runs))
            up, down, _ = _text_line_vertical_extent(line_runs, largest)
            ascent, descent = max(ascent, up), max(descent, down)
            widest = max(widest, measured)
    return rows, widest, ascent, descent


class Group:
    """A playback unit or an editable subgroup in absolute slide coordinates."""

    def __init__(self, slide: Slide, group_id: str, bounds: Rect | None, morph_staging: bool,
                 href: str | None = None, *, parent: Group | None = None, alt: str | None = None,
                 rotate: float = 0, pivot: Point | None = None) -> None:
        self._slide = slide
        self._root = parent._root if parent is not None else self
        self._subgroups: list[Group] = []
        self._linked = href is not None or (parent is not None and parent._linked)
        self._rotate, self._pivot = rotate, pivot
        # A rotating group only knows its default pivot after all children exist.
        self._rotated_text = parent._rotated_text if parent is not None else None
        if rotate:
            self._rotated_text = []
        self._node = ET.Element("g")
        if alt is not None:
            if not isinstance(alt, str) or not alt.strip():
                raise ValueError("Supply nonempty alternative text")
            self._node.set("data-pptx-alt", alt.strip())
        slide._append_group(slide._root if parent is None else parent._content, self._node, group_id, href)
        self._content = self._node
        self._bounds = bounds
        self._frames: list[Rect] = []
        self._accent_spans: list[tuple[float, float]] | None = None
        self._wires: list[ET.Element] = []
        self._omitted_arc = False
        self._staging = morph_staging
        if morph_staging:
            self._node.set("data-pptx-morph-staging", "true")

    def __enter__(self) -> Group:
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if exc_type is None and self is not self._root:
            self._extent(anchors_only=bool(self._slide._side_connectors))

    def subgroup(self, group_id: str, *, rotate: float = 0, pivot: Point | None = None,
                 href: str | None = None, alt: str | None = None) -> Group:
        """Nest an editable group without creating another playback target."""
        if href is not None and self._linked:
            raise ValueError("Nested href links are not supported")
        if (href is not None or rotate) and self._root._node.get("data-pptx-replace-with"):
            raise ValueError("Native object previews cannot contain linked or rotated subgroups")
        degrees = _rotation_degrees(rotate)
        if degrees and self._rotated_text is not None:
            raise ValueError("Use a single rotating subgroup, without nested group rotations")
        if pivot is not None and (not isinstance(pivot, tuple) or len(pivot) != 2
                                  or any(type(v) not in (int, float) or not math.isfinite(v) for v in pivot)):
            raise ValueError("Use pivot=(cx, cy) with finite coordinates")
        child = Group(self._slide, group_id, None, False, href, parent=self, alt=alt, rotate=degrees, pivot=pivot)
        self._subgroups.append(child)
        return child

    def plot_area(self, x: float, y: float, w: float, h: float) -> Group:
        """Scope subsequent hand-drawn marks to one chart plot in slide coordinates."""
        if (self is not self._root or self._content is not self._node
                or self._node.get("data-pptx-replace-with") == "table"):
            raise ValueError("Declare one plot area on the chart's root group")
        area = _chart_area(self._node.get("id"), Rect(x, y, w, h))
        self._slide._id(area.get("id"))
        self._node.append(area)
        self._content = area
        return self

    def _extent(self, *, anchors_only: bool = False) -> Rect | None:
        """Recompute bottom-up so chained edits and repeated renders use the same geometry."""
        children = (child._extent(anchors_only=anchors_only) for child in self._subgroups)
        frames = self._frames + [frame for frame in children if frame is not None]
        if not anchors_only:
            frames.extend(self._node_frame(node) for node in self._wires)
        if not frames:
            if anchors_only and (self._wires or self._subgroups or self._omitted_arc):
                if self._rotate:
                    self._node.set("transform", _preset_rotation(*(self._pivot or (0, 0)), 0, 0, self._rotate))
                return None
            raise ValueError(f"Empty group {self._node.get('id')!r}")
        if self is not self._root:
            # The exporter otherwise flattens a single shape into its parent.
            if len(self._node) == 1:
                self._node.set("data-pptx-object", "group")
            else:
                self._node.attrib.pop("data-pptx-object", None)
        x, y = min(r.x for r in frames), min(r.y for r in frames)
        right, bottom = max(r.right for r in frames), max(r.bottom for r in frames)
        frame = Rect(x, y, right - x, bottom - y)
        if self._rotate:
            # Snapped connectors contribute to the bounds, never to their own rotation pivot.
            if anchors_only or not self._slide._side_connectors:
                pivot = self._pivot or (frame.cx, frame.cy)
                self._node.set("transform", _preset_rotation(*pivot, 0, 0, self._rotate))
            matrix = parse_transform_matrix(self._node.get("transform"))
            frame = _transformed_frame(frame, matrix)
            for text_frame, container, group_id, lines in self._rotated_text:
                self._check_text_frame(_transformed_frame(text_frame, matrix), container, group_id, lines)
        return frame

    def _finish(self):
        extent = self._extent()
        width, height = self._slide.width, self._slide.height
        frame = self._bounds
        if frame is None:
            x, y, right, bottom = extent.x, extent.y, extent.right, extent.bottom
            # Canonical bounds have two decimal places. Round outwards so
            # compaction cannot shave the last fraction off a measured line.
            x, y = (math.floor(round(v * 100, 6)) / 100 for v in (x, y))
            right, bottom = (math.ceil(round(v * 100, 6)) / 100 for v in (right, bottom))
            if not self._staging:
                x, y = max(0, x), max(0, y)
                right, bottom = min(width, right), min(height, bottom)
            frame = Rect(x, y, right - x, bottom - y)
        if self._staging:
            if frame.right > 0 and frame.bottom > 0 and frame.x < width and frame.y < height:
                raise ValueError("Morph staging requires a wholly off-canvas group")
        elif frame.x < 0 or frame.y < 0 or frame.right > width or frame.bottom > height:
            raise ValueError("Group bounds must fit the canvas")
        self._node.set("data-pptx-bounds", _numbers(frame))

    @staticmethod
    def _node_frame(node) -> Rect:
        bounds = _fallback_bbox(node)
        if bounds is None:
            raise ValueError(f"Empty {node.tag} geometry")
        x, y, right, bottom = bounds
        pad = float(node.get("stroke-width", 0)) / 2
        return Rect(x - pad, y - pad, right - x + 2 * pad, bottom - y + 2 * pad)

    def _add(self, node, frame=None, *, rotate=0):
        if node in self._slide._side_connectors:
            self._wires.append(node)
            self._content.append(node)
            return self
        if frame is None:
            frame = self._node_frame(node)
        if rotate:
            frame = _rotate_frame(node, frame, rotate)
        self._frames.append(frame)
        self._content.append(node)
        return self

    def _check_text_frame(self, frame, container, group_id, lines):
        if container is not None:
            _check_text_container(frame, container, group_id, lines)
        limit = self._root._bounds
        if limit is None and not self._root._staging:
            limit = Rect(0, 0, self._slide.width, self._slide.height)
        if limit:
            _check_text_container(frame, limit, group_id, lines, "group or canvas bounds")

    def _reflow_width(self, x, width, align, container):
        """Clip the wrapping width to explicit limits without expanding measured group bounds."""
        left, right = (-math.inf, math.inf) if self._root._staging else (0, self._slide.width)
        for limit in (container, self._root._bounds):
            if limit is not None:
                left = max(left, limit.x)
                right = min(right, limit.right)
        if align == "middle":
            return 2 * min(width / 2, x - left, right - x)
        return min(width, x - left if align == "end" else right - x)

    @contextmanager
    def accent_bar(self, x: float, *, fill: Paint, width: float = 3) -> Iterator[None]:
        """Fit a vertical stripe to the visible span of this group's enclosed text calls."""
        if self._accent_spans is not None:
            raise ValueError("Finish the current accent bar before starting another")
        _positive(width)
        self._accent_spans = []
        try:
            yield
            if not self._accent_spans:
                raise ValueError("Place text directly in this group inside the accent bar scope")
            tops, bottoms = zip(*self._accent_spans)
            top = min(tops)
            self.rect(x, top, width, max(bottoms) - top, fill=fill)
        finally:
            self._accent_spans = None

    def text_box(self, frame: Frame | Rect, content: str = "", *, align: str = "center",
                 valign: str = "middle", **style) -> float:
        """Place a measured label inside a left/top/width/height box. Keep text() anchor semantics."""
        box = Rect(*frame)
        anchor = _text_align(align)
        x = {"start": box.x, "middle": box.cx, "end": box.right}[anchor]
        return self.text(x, box.y, box.w, content, align=anchor, valign=valign,
                         box_h=box.h, container=box, **style)

    def text_stack(
        self,
        region: Frame | Rect,
        items: Sequence[str | tuple[str | Sequence[tuple[str, dict]], Mapping[str, Any]] | Mapping[str, Any]],
        *,
        gap: float = 10,
        gaps: Sequence[float] | None = None,
        align: str = "left",
        valign: str = "top",
        container: bool = False,
    ) -> TextStackResult:
        """Stack measured text vertically in an invisible region.

        With container=True the region bounds every item and rejects item-level containers.
        """
        box = region if isinstance(region, Rect) else Rect(*region)
        if not items:
            raise ValueError("Supply at least one item to text_stack()")
        if valign not in ("top", "middle", "center", "bottom"):
            raise ValueError("Use top, middle (or center), or bottom for valign")
        if gaps is not None:
            step_gaps = list(gaps)
            if len(step_gaps) != len(items) - 1:
                raise ValueError(f"Expected {len(items) - 1} gaps for {len(items)} items")
        else:
            step_gaps = [gap] * (len(items) - 1)
        for gval in step_gaps:
            if not isinstance(gval, (int, float)) or not math.isfinite(gval) or gval < 0:
                raise ValueError("Stack gaps must be finite nonnegative numbers")

        parsed: list[tuple[str, Sequence[tuple[str, dict]] | None, dict[str, Any]]] = []
        heights: list[float] = []
        for entry in items:
            if isinstance(entry, str):
                content, spans, style = entry, None, {}
            elif isinstance(entry, Mapping):
                style = dict(entry)
                content = style.pop("content", style.pop("text", ""))
                spans = style.pop("spans", None)
            elif isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[1], Mapping):
                raw_content, raw_style = entry
                style = dict(raw_style or {})
                if isinstance(raw_content, str):
                    content, spans = raw_content, style.pop("spans", None)
                else:
                    content, spans = "", raw_content
            elif isinstance(entry, Sequence) and all(
                isinstance(seg, tuple) and len(seg) == 2 and isinstance(seg[0], str) and isinstance(seg[1], Mapping)
                for seg in entry
            ):
                content, spans, style = "", entry, {}
            else:
                raise ValueError("Each text_stack item must be str, (content, style), spans list, or dict")
            if style.get("rotate"):
                raise ValueError("text_stack() does not support rotated items; place rotated text with g.text()")
            if container:
                if "container" in style:
                    raise ValueError("Omit item containers when using text_stack(container=True)")
                style["container"] = box
            raw_italic = style.get("italic", False)
            if not isinstance(raw_italic, bool):
                raise ValueError("italic must be a boolean")
            raw_style = style.get("style", "normal")
            if raw_italic:
                if raw_style not in ("normal", "italic"):
                    raise ValueError("Pass either italic=True or style=..., not conflicting values")
                raw_style = "italic"
            measure_kwargs = {
                k: style[k]
                for k in ("size", "font", "weight", "leading", "letter_spacing", "preserve_space")
                if k in style
            }
            if raw_style != "normal" or "style" in style:
                measure_kwargs["style"] = raw_style
            metrics = self._slide.measure_text(content, box.w, spans=spans, **measure_kwargs)
            heights.append(float(metrics["height"]))
            parsed.append((content, spans, style))

        total_h = sum(heights) + sum(step_gaps)
        if valign == "top":
            cur_y = box.y
        elif valign in ("middle", "center"):
            cur_y = box.y + (box.h - total_h) / 2
        else:
            cur_y = box.bottom - total_h

        tops: list[float] = []
        bottoms: list[float] = []
        saved_children = len(self._content)
        saved_frames = len(self._frames)
        saved_accents = len(self._accent_spans) if self._accent_spans is not None else None
        saved_rotated = len(self._rotated_text) if self._rotated_text is not None else None
        try:
            for idx, (content, spans, style) in enumerate(parsed):
                item_style = dict(style)
                item_align = _text_align(item_style.pop("align", align))
                item_style.pop("valign", None)
                item_style.pop("box_h", None)
                x = {"start": box.x, "middle": box.cx, "end": box.right}[item_align]
                tops.append(cur_y)
                bottom_y = self.text(x, cur_y, box.w, content, spans=spans, align=item_align, **item_style)
                bottoms.append(bottom_y)
                if idx < len(step_gaps):
                    cur_y = bottom_y + step_gaps[idx]
        except Exception:
            del self._content[saved_children:]
            del self._frames[saved_frames:]
            if saved_accents is not None and self._accent_spans is not None:
                del self._accent_spans[saved_accents:]
            if saved_rotated is not None and self._rotated_text is not None:
                del self._rotated_text[saved_rotated:]
            raise

        stack_bounds = Rect(box.x, tops[0], box.w, max(bottoms[-1] - tops[0], 1e-6))
        return TextStackResult(
            bottom=bottoms[-1],
            bounds=stack_bounds,
            tops=tuple(tops),
            bottoms=tuple(bottoms),
        )

    def text(self, x: float, y: float, w: float, content: str = "", *, size: float = 20,
             font: str | None = None, color: str = "#1A1917", weight: str = "normal",
             style: str = "normal", italic: bool = False, leading: float | None = None, align: str = "start",
             valign: str = "top", box_h: float | None = None,
             letter_spacing: float | None = None, opacity: float | None = None,
             spans: Sequence[tuple[str, dict]] | None = None, preserve_space: bool = False,
             fill: Paint | None = None, fill_opacity: float | None = None,
             stroke: str = "none", stroke_width: float = 1, stroke_opacity: float = 1.0,
             filter: str | None = None, rotate: float = 0, container: Frame | Rect | None = None,
             warp: str | None = None) -> float:
        """Place text at top-of-box y and SVG anchor x, wrapping within w.

        Leading is a size multiplier. Large runs and math expand the line envelope.
        Middle (or center) aligns visible ink, bottom aligns the full frame.
        Both use the band from y through y + box_h, or the container's height and origin.
        Return the bottom including descent, ready for stacking the next box.
        Spans supply the same content in styled runs, or replace empty content.
        Arched text requires one line with one run and a top-aligned box_h.
        Fill overrides color. Legacy opacity scales only the fill channel.
        Rotation uses the measured box center.
        An optional container must enclose the rotated frame in slide coordinates.
        """
        if not isinstance(italic, bool):
            raise ValueError("italic must be a boolean")
        if italic:
            if style not in ("normal", "italic"):
                raise ValueError("Pass either italic=True or style=..., not conflicting values")
            style = "italic"
        if self._accent_spans is not None and (warp or rotate):
            raise ValueError("Use unrotated, unwarped text inside an accent bar")
        align = _text_align(align)
        if valign not in ("top", "middle", "center", "bottom"):
            raise ValueError("Use top, middle (or center), or bottom for valign")
        if box_h is not None:
            _positive(box_h)
        paint = _paint("fill", color if fill is None else fill)
        if paint["fill"].startswith("url("):
            _local_fill(paint["fill"], self._slide._defs, text=True)
        for alpha in (opacity, fill_opacity):
            if alpha is not None:
                paint["fill-opacity"] = _num(_unit(alpha) * float(paint.get("fill-opacity", 1)))
        if _unit(stroke_opacity) != 1:
            paint["stroke-opacity"] = _num(stroke_opacity)
        rows, metrics, text_style = self._slide._layout_text(
            content, w, size, font, weight, style, leading, letter_spacing, spans, preserve_space,
            linked=self._linked, native_preview=self._root._node.get("data-pptx-replace-with"),
            opacity=paint.get("fill-opacity"),
        )
        container = Rect(*container) if container is not None else None
        ink_h = metrics["height"] - metrics["descent"] + VISUAL_DESCENT_EM * size
        if valign != "top":
            if box_h is None:
                if container is None:
                    raise ValueError("valign='middle'/'bottom' requires box_h or container")
                y, box_h = container.y, container.h
            # Keep the full descent inside a tight band, even when centering visible ink.
            offset = max(0, box_h - metrics["height"])
            if valign != "bottom":
                offset = min(offset, max(0, (box_h - ink_h) / 2))
            y += offset
        baseline, dy = y + metrics["ascent"], metrics["dy"]
        attrs = _attrs(x=x, y=baseline, font_size=size, font_family=font, text_anchor=align,
                       letter_spacing=letter_spacing)
        attrs.update(text_style)
        if preserve_space:
            attrs["xml:space"] = "preserve"
        if stroke != "none":
            _positive(stroke_width)
            attrs.update(_attrs(stroke=_color(stroke), stroke_width=stroke_width))
        if filter is not None:
            attrs["filter"] = filter
        node = ET.Element("text", attrs | paint)
        if warp is not None:
            if metrics["lines"] != 1 or box_h is None or box_h < metrics["height"] or valign != "top":
                raise ValueError("Use one line, top alignment and a sufficient box_h for arched text")
            if len(rows[0].segments) != 1 or INLINE_FORMULA_ATTR in rows[0].segments[0][1]:
                raise ValueError("Use one run of ordinary text for warp so the PDF outline can be verified")
            node.set(TEXT_ARCH, warp)
            arch_geometry(node)
            left = x - w * {"start": 0, "middle": .5, "end": 1}[align]
            node.set("data-pptx-frame", _numbers((left, y, w, box_h)))
        # Rotations use the measured center as their pivot. Horizontal limits
        # in slide coordinates cannot safely expand a rotated local frame.
        elif not rotate and self._rotated_text is None and any(r.join_space is not None for r in rows):
            available = self._reflow_width(x, w, align, container)
            if math.isfinite(available) and available > 0 and available >= metrics["width"]:
                node.set("data-pptx-reflow-width", _num(available))
        last = 0
        for index, line in enumerate(rows):
            segments = line.segments
            if not segments or not segments[0][0]:
                continue
            if index == 0 and not spans:
                node.text = segments[0][0]
            else:
                # Positioned rows are split into text boxes and lose the parent warp.
                row = node if warp else ET.SubElement(node, "tspan", _attrs(x=x, dy=(index - last) * dy))
                if line.join_space is not None:
                    row.set("data-paragraph-join-space", str(line.join_space))
                elif index:
                    row.set("data-paragraph-soft-break", "0")
                    row.set("data-paragraph-line-break", "1")
                if spans:
                    for value, fields in segments:
                        run = fields.copy()
                        href = run.pop("href", None)
                        parent = ET.SubElement(row, "a", href=href) if href and value.strip() else row
                        ET.SubElement(parent, "tspan", run).text = value
                else:
                    row.text = segments[0][0]
            last = index
        box = text_box(x=x, baseline_y=baseline, size=size, lines=metrics["lines"], dy=dy,
                       width=metrics["width"], anchor=align)
        bounds = Rect(left, y, w, box_h) if warp else Rect(box["x"], y, metrics["width"], metrics["height"])
        frame = _rotate_frame(node, bounds, rotate)
        check = (frame, container, self._node.get("id"), metrics["lines"])
        if self._rotated_text is None:
            self._check_text_frame(*check)
        else:
            self._rotated_text.append(check)
        self._add(node, frame)
        if self._accent_spans is not None:
            self._accent_spans.append((y, y + ink_h))
        return y + bounds.h

    def photo_view(self, frame: Frame | Rect, src: str | Path, *, pixels: bool = False, crop: Frame | None = None,
                   marks: Sequence[PhotoMark] = (), alt: str | None = None, filter: str | None = None) -> PhotoView:
        """Fit an original or a selected region, with optional marks in the same source coordinates."""
        path, (iw, ih) = self._slide._image(src)
        units = (iw, ih) if pixels else (1, 1)
        window = _source_region(crop, units) if crop is not None else (0, 0, 1, 1)
        _validate_crop(window, None)
        fitted = _contained_frame(Rect(*frame), iw * window[2], ih * window[3])
        view = PhotoView(path, fitted, window, tuple(marks), units, self, (iw, ih))
        view._paint(alt=alt, filter=filter, require_all=True)
        return view

    def device_frame(self, x: float, y: float, w: float, h: float, src: str | Path, *,
                     kind: str = "laptop", fit: str = "cover", focal: Point | None = None,
                     crop: Frame | None = None, bezel: str = "#1E293B", chrome: str = "#F1F5F9",
                     screen_bg: str = "#FFFFFF", border: str = "#CBD5E1", title: str | None = None,
                     alt: str | None = None, filter: str | None = None, pixels: bool = False,
                     marks: Sequence[PhotoMark] = ()) -> PhotoView:
        """Place an editable vector device mockup with exact screen registration (returns a PhotoView)."""
        if kind not in _DEVICE_KINDS:
            raise ValueError(f"Unknown device kind {kind!r}. Use one of: {', '.join(sorted(_DEVICE_KINDS))}")
        if fit not in ("cover", "contain"):
            raise ValueError("Use fit='cover' or fit='contain' for device_frame()")
        frame = Rect(x, y, w, h)
        bezel_c, chrome_c, bg_c, border_c = _color(bezel), _color(chrome), _color(screen_bg), _color(border)
        path, (iw, ih) = self._slide._image(src)
        units = (iw, ih) if pixels else (1, 1)

        inner_rx = 0.0
        housing_prefix = f"{self._node.get('id')}-housing"
        housing_idx = 1
        while f"{housing_prefix}-{housing_idx}" in self._slide._ids:
            housing_idx += 1
        with self.subgroup(f"{housing_prefix}-{housing_idx}") as housing:
            if kind == "browser":
                bar_h = max(30.0, min(38.0, h * 0.09))
                if bar_h >= h - 12:
                    raise ValueError("Browser device_frame height is too small for its top bar and viewport")
                rx = max(6.0, min(12.0, min(w, h) * 0.025))
                housing.rect(x, y, w, h, rx=rx, fill=chrome_c, stroke=border_c, stroke_width=1, filter=filter)
                screen_rect = Rect(x + 1.0, y + bar_h, w - 2.0, h - bar_h - 1.0)
                housing.rect(*screen_rect, fill=bg_c)
                housing.rule(x + 1.0, y + bar_h, x + w - 1.0, y + bar_h, stroke=border_c, width=1)
                dot_r = max(3.5, min(4.5, bar_h * 0.13))
                dot_y = y + bar_h / 2
                for idx, dot_c in enumerate(("#E57373", "#FFB74D", "#81C784")):
                    housing.circle(x + 18.0 + idx * (dot_r * 3.4), dot_y, dot_r, fill=dot_c)
                pill_x = x + 68.0
                pill_w = min(w * 0.54, max(0.0, w - 92.0))
                if pill_w >= 64.0:
                    pill_h = max(22.0, bar_h * 0.68)
                    pill_y = y + (bar_h - pill_h) / 2
                    housing.rect(pill_x, pill_y, pill_w, pill_h, rx=pill_h / 2,
                                 fill="#FFFFFF", stroke=border_c, stroke_width=0.75)
                    if title and title.strip() and pill_h >= 21.0:
                        label_size = 15.0  # >= 11 pt readability floor
                        label_box = Rect(pill_x + 10.0, pill_y, pill_w - 20.0, pill_h)
                        text_val = title.strip()
                        while len(text_val) > 1 and self._slide.measure_text(text_val, label_box.w, size=label_size)["lines"] > 1:
                            text_val = text_val[:-2].rstrip() + "…"
                        housing.text_box(
                            label_box, text_val, align="left", valign="middle",
                            size=label_size, color="#475569",
                        )
            elif kind == "laptop":
                base_h = max(10.0, min(18.0, h * 0.045))
                lid_inset = max(12.0, min(36.0, w * 0.045))
                lid = Rect(x + lid_inset, y, w - 2.0 * lid_inset, h - base_h)
                pad = max(8.0, min(14.0, min(lid.w, lid.h) * 0.032))
                chin = max(10.0, min(18.0, lid.h * 0.042))
                if lid.w <= 2 * pad + 12 or lid.h <= pad + chin + 12:
                    raise ValueError("Laptop device_frame is too small for its bezel and viewport")
                lid_rx = max(8.0, min(14.0, min(lid.w, lid.h) * 0.03))
                housing.rect(*lid, rx=lid_rx, fill=bezel_c, stroke=border_c, stroke_width=0.75, filter=filter)
                housing.circle(lid.cx, lid.y + pad * 0.5, max(1.8, min(2.8, pad * 0.22)), fill="#475569")
                housing.rect(x, y + h - base_h, w, base_h, rx=min(base_h * 0.45, 6.0),
                             fill=chrome_c, stroke=border_c, stroke_width=0.75)
                notch_w = w * 0.14
                housing.rect(x + (w - notch_w) / 2, y + h - base_h, notch_w, max(3.0, base_h * 0.3),
                             rx=2.0, fill="#94A3B8")
                screen_rect = Rect(lid.x + pad, lid.y + pad, lid.w - 2.0 * pad, lid.h - pad - chin)
                housing.rect(*screen_rect, fill=bg_c)
            elif kind == "phone":
                pad_x = max(7.0, min(14.0, w * 0.055))
                pad_top = max(18.0, min(32.0, h * 0.068))
                pad_bot = max(14.0, min(24.0, h * 0.052))
                if w <= 2 * pad_x + 12 or h <= pad_top + pad_bot + 12:
                    raise ValueError("Phone device_frame is too small for its bezel and viewport")
                outer_rx = max(14.0, min(32.0, min(w, h) * 0.11))
                inner_rx = max(6.0, outer_rx - pad_x * 0.7)
                housing.rect(x, y, w, h, rx=outer_rx, fill=bezel_c, stroke=border_c, stroke_width=1, filter=filter)
                pill_w = w * 0.28
                pill_h = max(3.5, pad_top * 0.22)
                housing.rect(x + (w - pill_w) / 2, y + pad_top * 0.38, pill_w, pill_h,
                             rx=pill_h / 2, fill="#334155")
                ind_w = w * 0.32
                ind_h = max(2.5, pad_bot * 0.18)
                housing.rect(x + (w - ind_w) / 2, y + h - pad_bot * 0.56, ind_w, ind_h,
                             rx=ind_h / 2, fill="#64748B")
                screen_rect = Rect(x + pad_x, y + pad_top, w - 2.0 * pad_x, h - pad_top - pad_bot)
                housing.rect(*screen_rect, rx=inner_rx, fill=bg_c)
            else:  # tablet
                pad = max(10.0, min(20.0, min(w, h) * 0.045))
                if w <= 2 * pad + 12 or h <= 2 * pad + 12:
                    raise ValueError("Tablet device_frame is too small for its bezel and viewport")
                outer_rx = max(12.0, min(24.0, min(w, h) * 0.06))
                inner_rx = max(4.0, outer_rx - pad * 0.65)
                housing.rect(x, y, w, h, rx=outer_rx, fill=bezel_c, stroke=border_c, stroke_width=1, filter=filter)
                housing.circle(x + w / 2, y + pad * 0.5, max(2.0, min(3.2, pad * 0.2)), fill="#475569")
                screen_rect = Rect(x + pad, y + pad, w - 2.0 * pad, h - 2.0 * pad)
                housing.rect(*screen_rect, rx=inner_rx, fill=bg_c)

        if crop is not None:
            window = _source_region(crop, units)
            _validate_crop(window, focal)
            placed = _contained_frame(screen_rect, iw * window[2], ih * window[3]) if fit == "contain" else screen_rect
        elif fit == "contain":
            window = (0.0, 0.0, 1.0, 1.0)
            placed = _contained_frame(screen_rect, iw, ih)
        else:
            fx, fy = map(_unit, focal) if focal is not None else ((0.5, 0.0) if kind == "browser" else (0.5, 0.5))
            ratio = screen_rect.w * ih / (screen_rect.h * iw)
            cw, ch = min(1.0, ratio), min(1.0, 1.0 / ratio)
            window = ((1.0 - cw) * fx, (1.0 - ch) * fy, cw, ch)
            placed = screen_rect

        view = PhotoView(path, placed, window, tuple(marks), units, self, (iw, ih))
        full = window == (0.0, 0.0, 1.0, 1.0)
        node, contour = self._slide._photo(
            placed, path, None, "contain" if full and not inner_rx else "cover",
            None, None, inner_rx, alt, None, crop=None if full else window,
            opacity=None, resolved=(path, (iw, ih)),
        )
        self._add_photo(placed, node, contour, border=border_c if kind == "browser" else None, border_width=0.5)
        for region, painter in view.marks:
            b = view.box(region)
            if not _inside_view(b, placed, False):
                raise ValueError(f"Device screen cuts through a native mark at {region}. Adjust crop or marks.")
            painter(self, b)
        return view

    def photos(self, x: float, y: float, w: float, h: float,
               sources: Sequence[str | Path] | str | Path, *, layout: str,
               count: int | None = None, gap: float = 8, bend: float | None = None,
               clip: Clip | None = None,
               reorder: bool = False, caption_h: float = 0,
               labels: Sequence[str] | None = None, label_size: float = 24, label_color: str | None = None,
               centers: Sequence[Point] | None = None, focal: Point | None = None,
               focals: Sequence[Point | None] | None = None,
               keeps: Sequence[Frame | None] | None = None,
               source_inset: float = 0, backing: str | None = None, mount: str | None = None,
               overlay: Paint | None = None,
               inner_ratio: float | None = None,
               alts: Sequence[str] | None = None,
               border: str | None = None, border_width: float = 1, filter: str | None = None,
               effects: Sequence[PictureEffects | None] | None = None) -> tuple[Rect, ...]:
        """Cover-fit independent photos or register one panorama across count windows."""
        windows = self._photo_windows(
            self._slide, x, y, w, h, sources, layout=layout, count=count, gap=gap, bend=bend, clip=clip,
            centers=centers, focal=focal, focals=focals, keeps=keeps, alts=alts, source_inset=source_inset,
            border=border, border_width=border_width, filter=filter, effects=effects, backing=backing,
            inner_ratio=inner_ratio, reorder=reorder, caption_h=caption_h, overlay=overlay,
            labels=labels, label_size=label_size, label_color=label_color, mount=mount,
        )
        return tuple(self._add_window(*window) for window in windows)

    def _add_window(self, frame, node, surface, backplate, label):
        if backplate is not None:
            self._add(backplate)
        picture = node[0] if node.tag == "g" else node
        picture.set("id", self._slide._id(None, self._node.get("id") + "-photo"))
        self._add(node, frame)
        if surface is not None:
            self._add(surface)
        if label is not None:
            box, text, size, color = label
            self.text_box(box, text, size=size, weight="bold", color=color)
        return frame

    @staticmethod
    def _photo_windows(slide, x, y, w, h, sources, *, layout, count=None, gap=8, bend=None, clip=None,
                       centers=None, focal=None, focals=None, keeps=None, alts=None, source_inset=0,
                       border=None, border_width=1, filter=None, effects=None, backing=None, mount=None,
                       inner_ratio=None, reorder=False, caption_h=0, overlay=None, labels=None,
                       label_size=24, label_color=None):
        from photo_layout import clip_windows, photo_windows, stamp_outline

        parent = Rect(x, y, w, h)
        panorama = isinstance(sources, (str, Path))
        intact = layout in ("album", "gallery")
        if clip is not None and (intact or mount is not None):
            raise ValueError("Choose a cropped layout without a mount for a shared clip")
        if panorama and layout == "poster":
            raise ValueError("Poster needs independent photos. For a panorama use strip or wave.")
        if intact and (panorama or focal is not None or focals is not None or source_inset != 0):
            raise ValueError("Albums and galleries need independent photos without focal offsets or source insets")
        if panorama:
            if count is None or focals is not None:
                raise ValueError("Supply count and optionally one focal for a panorama")
            if focal is not None:
                fx, fy = focal
                focal = (_unit(fx), _unit(fy))
        else:
            if count is not None or focal is not None:
                raise ValueError("For a photo sequence omit count and use focals per picture")
            count = len(sources)
        if keeps is not None and (intact or panorama):
            raise ValueError("Use keeps only for independently cover-fitted photos")
        for items in (focals, keeps, alts, effects):
            if items is not None and (isinstance(items, str) or len(items) != count):
                raise ValueError("Match focals, keeps, alts and effects to the number of windows")
        if labels is not None:
            if isinstance(labels, str) or len(labels) != count:
                raise ValueError("Supply one short label per window")
            _positive(label_size)
            if (intact or mount is not None) and not caption_h:
                caption_h = label_size * 1.9
        if alts is not None and any(not isinstance(alt, str) or not alt.strip() for alt in alts):
            raise ValueError("Use nonempty descriptions for photo alts")
        if focals is not None:
            for point in focals:
                if point is not None:
                    fx, fy = point
                    _unit(fx)
                    _unit(fy)
        images = {path: slide._image(path) for path in ((sources,) if panorama else dict.fromkeys(sources))}
        aspects = None
        if intact or layout == "poster":
            aspects = [w / h for _, (w, h) in (images[path] for path in sources)]
        windows = photo_windows(tuple(parent), count, layout=layout, gap=gap, bend=bend, centers=centers,
                                inner_ratio=inner_ratio, aspects=aspects, reorder=reorder, caption_h=caption_h,
                                mount=mount)
        if clip is not None:
            windows = clip_windows(windows, _contour(parent, "sheet", clip, None, 0))
        frames = tuple(Rect(*cell.frame) for cell in windows)
        paths = (sources,) * count if panorama else tuple(sources)
        # Prepare the full set before touching the group. A bad last source must
        # never strand a partially visible composition.
        nodes = []
        for i, (cell, frame, path) in enumerate(zip(windows, frames, paths)):
            image = images[path]
            focus = focal if panorama else focals[i] if focals else None
            keep = keeps[i] if keeps else None
            crop = None
            if panorama or (source_inset != 0 and keep is None):
                bounds = tuple(parent) if panorama else cell.frame
                crop = cell.source_crop(bounds, image[1], focus or (.5, .5), inset=source_inset)
                focus = None
            label, fill = None, overlay
            if labels is not None:
                label, fill = _window_label(slide, cell, labels[i], label_size, label_color, caption_h, overlay)
            node, contour = slide._photo(
                frame, path, focus, "contain" if intact else "cover", cell.clip, None, 0,
                alts[i] if alts else None, filter if backing is None and mount is None else None,
                crop=crop, opacity=None, resolved=image,
                effects=effects[i] if effects else None, keep=keep, inset=source_inset,
                avoid=label[0] if keep is not None and label is not None else None,
            )
            plate, surface = _picture_layers(slide, frame, contour, border, border_width, fill,
                                             backing if mount is None else None, filter)
            if cell.paper is not None:
                paper_style = _style("#FFFFFF" if backing is None else _color(backing), filter=filter)
                if mount == "stamp":
                    plate = ET.Element("path", paper_style | {"d": stamp_outline(cell.paper)})
                else:
                    plate = ET.Element("rect", paper_style | _frame(Rect(*cell.paper)))
            nodes.append((frame, node, surface, plate, label))
        return nodes

    def photo(self, x: float, y: float, w: float, h: float, src: str | Path, *,
              focal: Point | None = None, crop: Frame | None = None, opacity: float | None = None,
              keep: Frame | None = None, avoid: Frame | Rect | None = None,
              fit: str = "cover", anchor: str = "center", clip: Clip | None = None,
              clip_adjustments: Adjustments | None = None, rx: float = 0,
              border: str | None = None, border_width: float = 1, alt: str | None = None,
              overlay: Paint | None = None, backing: str | None = None,
              filter: str | None = None, rotate: float = 0,
              effects: PictureEffects | None = None) -> Rect:
        """Fit an image. Polygon points and path coordinates are in slide space."""
        frame = Rect(x, y, w, h)
        fitted = fit == "contain" and (overlay is not None or backing is not None)
        resolved = self._slide._image(src) if fitted else None
        node, contour = self._slide._photo(
            frame, src, focal, fit, clip, clip_adjustments, rx, alt, filter if backing is None else None,
            crop=crop, opacity=opacity, anchor=anchor, effects=effects, resolved=resolved, keep=keep, avoid=avoid,
        )
        if fitted:
            # Keep the matte and fade off the empty space around an intact print.
            contour = ET.Element("rect", _frame(_contained_frame(frame, *resolved[1], anchor)))
        return self._add_photo(frame, node, contour, border, border_width, rotate,
                               overlay=overlay, backing=backing, filter=filter)

    def _add_photo(self, frame, node, contour, border, border_width, rotate=0, *,
                   overlay=None, backing=None, filter=None):
        plate, surface = _picture_layers(self._slide, frame, contour, border, border_width,
                                         overlay, backing, filter)
        picture = node[0] if node.tag == "g" else node
        bounds = _rotate_frame(picture, frame, rotate)
        for layer in (plate, surface):
            if layer is not None and picture.get("transform"):
                layer.set("transform", picture.get("transform"))
        if plate is not None:
            self._add(plate, bounds)
        self._add(node, bounds)
        if surface is not None:
            self._add(surface)
        return frame

    def picture_text(self, x: float, y: float, content: str, *, size: float = 84,
                     image: str | Path, font: str | None = None, weight: str = "bold",
                     align: str = "start", opacity: float = 1, fit: str = "stretch",
                     w: float | None = None, **text_style: Any) -> float:
        """Use a native picture fill and forward the remaining styling options to text()."""
        return self.text(x, y, self._slide.width if w is None else w, content, size=size,
                         font=font, weight=weight, align=align, opacity=opacity,
                         fill=self._slide.picture_fill(image, fit=fit), **text_style)

    def preset(self, preset: str, x: float, y: float, w: float, h: float, *,
               fill: Paint = "none", stroke: Paint = "none", stroke_width: float = 1,
               opacity: float | None = None, fill_opacity: float | None = None,
               stroke_opacity: float | None = None, adjustments: Adjustments | None = None,
               adjust: Adjustments | None = None,
               rotate: float = 0, filter: str | None = None, id: str | None = None,
               dash: Dash = None, cap: str | None = None, join: str | None = None,
               miterlimit: float | None = None, marker_start: str | None = None,
               marker_end: str | None = None, marker_size: str = "med", name: str | None = None) -> Group:
        if adjustments is not None and adjust is not None:
            raise ValueError("Use only one of adjust or adjustments on a preset")
        resolved_adj = adjust if adjust is not None else adjustments
        return self._add(self._slide._preset(
            preset, (x, y, w, h), fill, stroke, stroke_width, opacity, resolved_adj, rotate, id, filter,
            dash=dash, cap=cap, join=join, miterlimit=miterlimit, markers=(marker_start, marker_end, marker_size),
            name=name, fill_opacity=fill_opacity, stroke_opacity=stroke_opacity,
        ))

    def connector(self, preset: str, x: float = 0, y: float = 0, w: float = 0, h: float = 0, *,
                  start_target: Target = None, end_target: Target = None, stroke: Paint = "#333333",
                  stroke_width: float = 1, dash: Dash = None, marker_start: str | None = None,
                  marker_end: str | None = None, marker_size: str = "med", adjust: Adjustments | None = None,
                  rotate: float = 0, filter: str | None = None, id: str | None = None,
                  cap: str | None = None, join: str | None = None, miterlimit: float | None = None,
                  name: str | None = None) -> Group:
        return self._add(self._slide._preset(
            preset, (x, y, w, h), "none", stroke, stroke_width, None, adjust, rotate, id, filter,
            dash=dash, cap=cap, join=join, miterlimit=miterlimit, markers=(marker_start, marker_end, marker_size),
            name=name, connector=True, start=start_target, end=end_target,
        ))

    def connect(self, start: Target, end: Target, *, style: str = "straight",
                start_side: int | str = "auto", end_side: int | str = "auto",
                stroke: Paint = "#333333", stroke_width: float = 1.5, dash: Dash = None,
                marker_start: str | None = None, marker_end: str | None = "arrow",
                marker_size: str = "med", adjust: Adjustments | None = None,
                filter: str | None = None, id: str | None = None,
                cap: str | None = None, join: str | None = None, miterlimit: float | None = None,
                name: str | None = None) -> Group:
        """Bind two shapes or groups with a native DrawingML connector (auto-choosing facing sites)."""
        preset = _resolve_connector_preset(style)
        s_target = _target(start, allow_bare=True, default_side=start_side)
        e_target = _target(end, allow_bare=True, default_side=end_side)
        if s_target is None or e_target is None:
            raise ValueError("Supply both start and end ids for connect()")
        return self._add(self._slide._preset(
            preset, (0, 0, 0, 0), "none", stroke, stroke_width, None, adjust, 0, id, filter,
            dash=dash, cap=cap, join=join, miterlimit=miterlimit, markers=(marker_start, marker_end, marker_size),
            name=name, connector=True, start=s_target, end=e_target, resolve_groups=True,
        ))

    def boolean(self, operation: str, operands: Sequence[dict], *, fill: Paint = "none",
                stroke: Paint = "none", stroke_width: float = 1, opacity: float | None = None,
                filter: str | None = None,
                piece_fills: Sequence[Paint] | None = None, exclude_cutters: bool = False) -> Group:
        """Cycle fills over sorted pieces, optionally cutting gaps out of a partition."""
        if piece_fills is not None:
            if not isinstance(piece_fills, Sequence) or isinstance(piece_fills, (str, bytes)) or not piece_fills:
                raise ValueError("Supply a nonempty sequence of piece_fills")
            if not isinstance(operation, str) or operation.strip().lower() not in ("partition", "fragment"):
                raise ValueError("Use piece_fills with fragment or partition")
        # Resolve the entire palette before adding paths, including each piece's own alpha.
        styles = [_style(p, stroke, stroke_width, opacity, filter=filter) for p in (piece_fills or (fill,))]
        if piece_fills is not None:
            for style in styles:
                if style["fill"] != "none":
                    _local_fill(style["fill"], self._slide._defs, text=False)
                if all(style[k] == "none" or float(style.get(k + "-opacity", 1)) == 0 for k in ("fill", "stroke")):
                    raise ValueError("Use a visible fill or stroke for every Boolean piece")
        paths = boolean_path_data(operation, operands, exclude_cutters=exclude_cutters)
        for index, d in enumerate(paths):
            self._add(ET.Element("path", styles[index % len(styles)], d=d))
        return self

    def icon(self, lib_name: str, x: float, y: float, size: float = 24, *, fill: str = "#333333",
             stroke_width: float = 2, preserve_color: bool = False,
             w: float | None = None, h: float | None = None) -> Group:
        _positive(stroke_width)
        attrs = _attrs(data_icon=lib_name, x=x, y=y)
        if (w is None) != (h is None):
            raise ValueError("icon() requires both w and h together, or omit both to scale by size")
        if w is not None and h is not None:
            _positive(w, h)
            attrs.update(_attrs(width=w, height=h))
        else:
            _positive(size)
            attrs.update(_attrs(size=size))
            w, h = _icon_size(lib_name, size, self._slide.project_path)
        if preserve_color:
            attrs["data-icon-style"] = "preserve-color"
        else:
            attrs.update(_attrs(fill=_color(fill), stroke_width=stroke_width))
        return self._add(ET.Element("use", attrs), Rect(x, y, w, h))

    def _shape(self, tag, attrs, paint, rotate, id):
        attrs.update(_style(**paint))
        if id is not None:
            attrs["id"] = self._slide._id(id)
        return self._add(ET.Element(tag, attrs), rotate=rotate)

    def rect(self, x: float, y: float, w: float, h: float, *, rx: float = 0, rotate: float = 0,
             id: str | None = None, **paint: Paint | Dash | float) -> Group:
        if rx < 0:
            raise ValueError("Radius must be nonnegative")
        attrs = _frame(Rect(x, y, w, h)) | _attrs(rx=rx or None)
        return self._shape("rect", attrs, paint, rotate, id)

    def circle(self, cx: float, cy: float, r: float, *, rotate: float = 0,
               id: str | None = None, **paint: Paint | Dash | float) -> Group:
        _positive(r)
        return self._shape("circle", _attrs(cx=cx, cy=cy, r=r), paint, rotate, id)

    def ellipse(self, cx: float, cy: float, rx: float, ry: float, *, rotate: float = 0,
                id: str | None = None, **paint: Paint | Dash | float) -> Group:
        _positive(rx, ry)
        return self._shape("ellipse", _attrs(cx=cx, cy=cy, rx=rx, ry=ry), paint, rotate, id)

    def polygon(self, points: Sequence[Point], *, rotate: float = 0, join: str | None = None,
                miterlimit: float | None = None, **paint: Paint | Dash | float) -> Group:
        attrs = _style(**paint) | _stroke_attrs(join=join, miterlimit=miterlimit)
        return self._add(ET.Element("polygon", attrs, points=_points(points)), rotate=rotate)

    def path(self, d: str, *, dash: Dash = None, marker_start: str | None = None,
             marker_end: str | None = None, marker_size: str = "med", cap: str | None = None,
             join: str | None = None, miterlimit: float | None = None, rotate: float = 0,
             **paint: Paint | Dash | float) -> Group:
        attrs = _style(dash=dash, **paint) | _stroke_attrs(cap, join, miterlimit)
        self._slide._line_ends(attrs, marker_start, marker_end, marker_size)
        return self._add(ET.Element("path", attrs, d=d), rotate=rotate)

    def line(self, x1: float, y1: float, x2: float, y2: float, *, stroke: Paint = "#333333",
             stroke_width: float | None = None, width: float | None = None,
             opacity: float = 1, dash: Dash = None, cap: str | None = None,
             marker_start: str | None = None, marker_end: str | None = None,
             marker_size: str = "med", stroke_opacity: float | None = None) -> Group:
        stroke_width = _line_width(stroke_width, width)
        return self._add(self._slide._line(x1, y1, x2, y2, stroke, stroke_width, opacity, dash, cap,
                                           marker_start, marker_end, marker_size, stroke_opacity))

    def rule(self, x1: float, y1: float, x2: float, y2: float, *, stroke: Paint = "#D5CEC1",
             width: float | None = None, stroke_width: float | None = None, opacity: float = 1,
             dash: Dash = None, cap: str | None = None, marker_start: str | None = None,
             marker_end: str | None = None, marker_size: str = "med",
             stroke_opacity: float | None = None) -> Group:
        resolved = _line_width(stroke_width, width, default=1)
        return self.line(x1, y1, x2, y2, stroke=stroke, stroke_width=resolved, opacity=opacity, dash=dash, cap=cap,
                         marker_start=marker_start, marker_end=marker_end, marker_size=marker_size,
                         stroke_opacity=stroke_opacity)

    def dividers(self, regions: Sequence[Frame | Rect], *, axis: str = "auto",
                 stroke: Paint = "#D5CEC1", width: float | None = None,
                 stroke_width: float | None = None, inset: float = 0,
                 top: float | None = None, bottom: float | None = None,
                 left: float | None = None, right: float | None = None,
                 opacity: float = 1, dash: Dash = None, cap: str | None = None,
                 stroke_opacity: float | None = None) -> Group:
        """Draw N-1 shared hairline dividers between adjacent layout regions (no boxes)."""
        for x1, y1, x2, y2 in _divider_segments(
            regions, axis=axis, inset=inset, top=top, bottom=bottom, left=left, right=right
        ):
            self.rule(x1, y1, x2, y2, stroke=stroke, width=width, stroke_width=stroke_width,
                      opacity=opacity, dash=dash, cap=cap, stroke_opacity=stroke_opacity)
        return self

    def ring(self, cx: float, cy: float, r_outer: float, r_inner: float,
             start_deg: float = -90, sweep_deg: float = 360, *, fill: Paint = "#1E2A38",
             stroke: Paint = "none", stroke_width: float = 0, opacity: float = 1.0,
             filter: str | None = None) -> Group | None:
        """Draw one clockwise annular sector or a seamless nonzero-winding ring."""
        if sweep_deg <= 0:
            self._omitted_arc = True
            return None
        _positive(r_outer, r_inner, sweep_deg)
        if r_inner >= r_outer:
            raise ValueError("Use 0 < r_inner < r_outer")
        outer = _arc_path(cx, cy, r_outer, start_deg, sweep_deg)
        if sweep_deg >= 360:
            # Separate, oppositely wound circles avoid a stroked radial seam.
            inner = _arc_path(cx, cy, r_inner, start_deg, -360)
            d = f"{outer} Z {inner} Z"
        else:
            inner = _arc_path(cx, cy, r_inner, start_deg + sweep_deg, -sweep_deg, move="L")
            d = f"{outer} {inner} Z"
        return self.path(d, fill=fill, stroke=stroke, stroke_width=stroke_width, opacity=opacity, filter=filter)

    def arc(self, cx: float, cy: float, r: float, start_deg: float = -90, sweep_deg: float = 180, *,
            stroke: Paint = "#1E2A38", width: float | None = None, stroke_width: float | None = None,
            cap: str = "round", dash: Dash = None, marker_end: str | None = None,
            opacity: float = 1.0) -> Group | None:
        """Draw an open circular arc (positive = clockwise, negative = counter-clockwise)."""
        _num(start_deg)
        _num(sweep_deg)
        resolved = _line_width(stroke_width, width, default=4)
        if sweep_deg == 0:
            self._omitted_arc = True
            return None
        _positive(r)
        return self.path(_arc_path(cx, cy, r, start_deg, sweep_deg), fill="none", stroke=stroke,
                         stroke_width=resolved, cap=cap, dash=dash, marker_end=marker_end, opacity=opacity)


_CARD = r"""import sys  # scripts/{build_slides,deck_common,slide_NN}.py | px, one Slide/page
from pathlib import Path
SKILL_DIR = Path(__SKILL_PATH__)
sys.path.insert(0, str(SKILL_DIR / "scripts"))
from svg_slide import Grid, Rect, Slide
project = Path(__file__).resolve().parents[1]
grid = Grid(1280,720,margin_x=72,margin_y=56,cols=12,gutter=20)
x,y,w,_ = grid.col(1,9,top=92)  # 1-based, span
FONT = "Arial, Microsoft YaHei"
s = Slide(1280,720,project_path=project,role="cover",lang="zh-CN",bg="#FFFFFF",font=FONT)  # cover/toc/section/closing
s.bg_photo(0,0,1280,720,"lake.jpg")  # project/images
s.scrim(0,0,900,720,side="left",max_opacity=0.8)
with s.group("shore") as g:  # g.circle, ellipse, polygon, rule, picture_text(x,y,text,image=...,w=...)
    g.path("M72 580 Q200 480 320 560 L560 520",stroke="#FFFFFF",stroke_width=6,join="round")
s.rule(72,620,1208,620,width=2,dash="lgDash",cap="round")  # x1,y1,x2,y2
grad = s.linear_gradient([(0,"#FFFFFF"),(1,"#99CCFF")],angle=30)  # s.background(grad)
halo = s.radial_gradient([(0,"#FFFFFF"),(1,"#55AAFF",0.3)],fx=0.4,fy=0.6)
shadow, glow = s.drop_shadow(dx=0,dy=4,blur=6,opacity=0.2), s.glow(blur=8)
tile = s.pattern("smGrid",fg="#22778A",bg="none",fg_opacity=0.3)
s.preset("hexagon",1080,50,80,70,fill="#22778A",rotate=15,filter=shadow)
# grid.content/page: Rect, right/bottom/cx/cy/size, inset, split_h([2,1],gap=20), split_v, cells, bleed(grid.page,"right")
# Group: g.text(x,y,w,"text"|spans=)->bottom_y; x=anchor, y=top-of-box, valign="middle" box_h=/container=
with s.group("hero-copy") as g:  # bounds=Rect(...), morph_staging. role="footer" skips auto motion.
    h = s.measure_text("Lake survey",w,size=48)["height"]
    box = Rect(x,y,w,h+32)  # preserve_space=True, signed dx, fill=s.picture_fill("lake.jpg")
    with g.accent_bar(x-12,fill="#FFFFFF"):
        bottom_y = g.text_box(box,"Lake survey",align="left",size=48,color="#FFFFFF",filter=glow)
    g.text(72,bottom_y+20,480,size=32,rotate=-5,stroke="#22778A",stroke_width=1,
           spans=[("H",{"font":"Cambria","fill":grad}),("2",{"sub":True}),("S ",{"weight":"bold","italic":True}),
                  ("ratio ",{"href":"https://example.com","size":24}),("a/b",{"formula":r"\frac{a}{b}"})])
    inset = grid.span(10,12,top=420,bottom=584)
    g.photo(*inset,"lake.jpg",focal=(0.8,0.2),clip="snip1Rect",filter=shadow)  # crop=(u,v,w,h), fit="contain"
    with g.subgroup("gauge",rotate=10,pivot=(180,340),href="#slide-2",alt="Details") as dial:
        dial.ring(180,340,60,48,sweep_deg=240,fill=grad); dial.arc(180,340,72,marker_end="arrow")
    g.line(280,340,560,340,stroke_width=3,dash=(6,3),marker_end="stealth")
    g.icon("chunk-filled/route",72,450,size=32,fill="#22778A")
    g.rect(340,420,80,40,rx=8,id="src",fill=(tile,0.8),filter=shadow)
    g.preset("snip2DiagRect",520,440,40,80,rotate=90,id="dst",fill=grad)
    g.connect("src","dst",style="elbow")  # auto-binds facing sites -> native p:cxnSp; or g.connector("bentConnector3",...)
    parts = [dict(type="rect",frame=f) for f in ([240,450,80,36],[275,440,8,60])]
    g.boolean("partition",parts,piece_fills=[grad,halo],exclude_cutters=True)  # union|subtract|intersect|combine|fragment
# s.study("studio:307").photos(...) | s.photo_groups(*box,files,ids=ids,layout="fan") | g.photo_view: detail(max_upscale=), variant() | g.device_frame(...,kind="laptop|browser|phone|tablet") | s.preset_layout(...)
s.save(project/"svg_output"/"01.svg")
s = Slide(project_path=project, font=FONT)  # Open columns: Rect=alignment + g.text_stack + g.dividers (no boxes)
cols = Rect(60,40,560,60).split_h(2,gap=24)
with s.group("cols") as g:
    res = [g.text_stack(c,[("01",{"size":22,"weight":"bold"}),("Note",{"size":18})],gaps=[4]) for c in cols]
    g.dividers(cols,stroke="#D5CEC1",width=0.8,bottom=max(r.bottom for r in res))
s.chart("n",dict(type="column_chart",frame=[60,110,560,340],categories=list("AB"),series=[dict(name="N",values=[3,7])]))
s.table("totals",{"type":"record_table","frame":[680,120,520,300],"headers":["Team","N"],"rows":[["A",3],["B",7]]})
# data_visual_svg.py describe TYPE | s.native_object(key,payload,plot_area=)/(bounds=) -> --native-charts-and-tables | g.plot_area(
s.component("map",60,510,width=140,height=140,params={"label":"Lake"})
s.mermaid("flow",{"frame":[230,500,420,160],"code":"flowchart LR\nA --> B"})
s.diagram("steps",dict(kind="sequence",item_style="underline",connector="arrow",frame=[680,425,520,140],  # or s.word_cloud
    nodes=[dict(id=x,title=x) for x in "ABC"],
    theme=dict(border="#22778A",text="#123456",secondary_text="#445566",accent="#22778A",title_size=24,body_size=18)))
s.formula("ratio",r"\frac{a}{b}",700,575,360,120,size=28,align="center",preview_text="a / b")
s.save(project/"svg_output"/"02.svg")  # force=True overwrites outside edits; expand components/mermaid/data_visual."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compose editable SVG slides from Python.")
    commands = parser.add_subparsers(required=True)
    describe = commands.add_parser("describe", help="Print the Python API card")
    describe.add_argument("topic", nargs="?", metavar="{text,photo}", help="Show text or picture placement")
    describe.add_argument("--compact", action="store_true", help="Print the compact API card (the default)")
    args = parser.parse_args(argv)
    if args.topic == "text":
        from inspect import signature

        for method in (Slide.measure_text, Group.text, Group.text_box, Group.text_stack,
                       Group.accent_bar, Group.rule, Group.dividers, Rect.bleed):
            print(f"{method.__qualname__}{signature(method)}")
            if method.__doc__:
                print(method.__doc__.strip())
        return 0
    if args.topic == "photo":
        import photo_layout

        print(photo_layout.__doc__)
        return 0
    if args.topic is not None:
        describe.error("Use 'describe text' or 'describe photo'. For chart/table schemas, "
                       "run data_visual_svg.py describe TYPE.")
    print(_CARD.replace("__SKILL_PATH__", repr(str(_SCRIPTS_DIR.parent))))
    return 0


if __name__ == "__main__":
    configure_utf8_stdio()
    raise SystemExit(main())
