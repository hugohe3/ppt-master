#!/usr/bin/env python3
"""
PPT Master - SVG Slide Composer

Compose individual flat pages in canvas coordinates. See shared-standards-core.md,
svg-effects.md, native-data-interface.md and native-formula.md under references.

Usage:
    python3 scripts/svg_slide.py describe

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
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Sequence
from urllib.parse import quote
from xml.etree import ElementTree as ET

from PIL import Image, ImageOps

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from delivery_artifacts import file_sha256, write_atomic_json  # noqa: E402
from pptx_to_svg.ln_to_svg import SIZE_BUCKET, _build_arrow_marker  # noqa: E402
from pptx_to_svg.preset_authoring import (  # noqa: E402
    _preset_rotation,
    render_clip_path_fragment,
    render_preset_clip_path_fragment,
    render_preset_shape_fragment,
)
from svg_authoring_contract import normalize_compact_authoring_tree  # noqa: E402
from svg_draft import (  # noqa: E402
    Dash,
    Paint,
    Point,
    _attrs,
    _num,
    _paint,
    polar,
)
from svg_to_pptx.drawingml.elements import estimate_single_line_text_frame_width  # noqa: E402
from svg_to_pptx.drawingml.paths import parse_svg_path, transform_path_commands  # noqa: E402
from svg_to_pptx.drawingml.utils import (  # noqa: E402
    PRST_DASH_TO_ARRAY,
    SVG_NS,
    parse_project_stroke_dasharray,
    parse_transform_matrix,
    project_filter_errors,
    project_paint_reference_errors,
)
from svg_to_pptx.native_objects.marker_common import _apply_matrix_bbox, _fallback_bbox  # noqa: E402
from svg_to_pptx.shape_boolean import boolean_path_data  # noqa: E402
from svg_write_guard import (  # noqa: E402
    _publish_staged,
    _stage_svg,
    directory_write_lock,
    reject_svg_symlinks,
)
from text_measure import measure_text, text_box, wrap_text  # noqa: E402

Frame = tuple[float, float, float, float]
Adjustments = Mapping[str, str | int | float]
Clip = str | Sequence[Point]
Stops = Iterable[tuple[float, Paint] | tuple[float, str, float]]
_ID_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.:-]*")
_MARKER_TYPES = {
    "arrow": "triangle", "open_arrow": "arrow", "stealth": "stealth",
    "diamond": "diamond", "oval": "oval", "dot": "oval",
}


def _positive(*values):
    if any(isinstance(v, bool) or not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError("Expected positive finite dimensions or weights")


def _count(n):
    if type(n) is not int or n < 1:
        raise ValueError("Expected a positive integer count")
    return n


def _numbers(values):
    return " ".join(map(_num, values))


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


class Grid:
    """One-based editorial columns. Top and bottom are absolute page coordinates."""

    def __init__(self, width: float = 1280, height: float = 720, *, margin_x: float = 72,
                 margin_y: float = 56, cols: int = 12, gutter: float = 20) -> None:
        if min(margin_x, margin_y) < 0:
            raise ValueError("Grid margins must be nonnegative")
        self.width, self.height, self.cols = width, height, _count(cols)
        self.content = Rect(0, 0, width, height).inset(margin_x, margin_y)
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
    if not isinstance(value, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", value):
        raise ValueError("Use a #RRGGBB color")
    return value.upper()


def _unit(value):
    if not 0 <= value <= 1:
        raise ValueError("Expected a value in [0, 1]")
    return value


def _frame(rect):
    return _attrs(x=rect.x, y=rect.y, width=rect.w, height=rect.h)


def _rotate_frame(node, frame, degrees):
    """Rotate about the local center and return the enclosing page-space frame."""
    transform = _preset_rotation(*frame, degrees)
    if not transform:
        return frame
    node.set("transform", transform)
    x, y, right, bottom = _apply_matrix_bbox(
        (frame.x, frame.y, frame.right, frame.bottom), parse_transform_matrix(transform),
    )
    return Rect(x, y, right - x, bottom - y)


def _style(fill="none", stroke="none", stroke_width=1, opacity=None, dash=None, filter=None):
    attrs = _paint("fill", fill) | _paint("stroke", stroke)
    if attrs["stroke"] != "none":
        _positive(stroke_width)
        attrs["stroke-width"] = _num(stroke_width)
        if dash is not None:
            value = PRST_DASH_TO_ARRAY.get(dash, dash) if isinstance(dash, str) else _numbers(dash)
            parsed = parse_project_stroke_dasharray(value)
            if parsed is None:
                attrs["stroke-dasharray"] = "none"
            else:
                # The native exporter keeps just the first pair of a custom array.
                preset, values = parsed
                attrs["stroke-dasharray"] = _numbers(values if preset else values[:2])
    if opacity is not None:
        for channel in ("fill", "stroke"):
            if attrs[channel] != "none":
                key = channel + "-opacity"
                attrs[key] = _num(_unit(opacity) * float(attrs.get(key, 1)))
    if filter is not None:
        attrs["filter"] = filter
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


# Fixed 12px SVG previews. PowerPoint uses the preset name and the two paints.
_PATTERN_PATHS = {
    "smGrid": "M3 0V12 M9 0V12 M0 3H12 M0 9H12",
    "lgGrid": "M6 0V12 M0 6H12",
    "cross": "M3 0V12 M9 0V12 M0 3H12 M0 9H12",
    "diagCross": "M0 0L12 12 M0 12L12 0",
    "smCheck": "M0 0H3V3H0Z M6 0H9V3H6Z M3 3H6V6H3Z M9 3H12V6H9Z "
               "M0 6H3V9H0Z M6 6H9V9H6Z M3 9H6V12H3Z M9 9H12V12H9Z",
    "lgCheck": "M0 0H6V6H0Z M6 6H12V12H6Z",
    "smConfetti": "M1 2H3V4H1Z M8 1H9V3H8Z M5 7H7V9H5Z M10 10H12V11H10Z",
    "lgConfetti": "M1 1H6V4H1Z M7 6H11V11H7Z",
    "horzBrick": "M0 3H12 M0 9H12 M3 3V9 M9 0V3 M9 9V12",
    "diagBrick": "M0 0L12 12 M6 0L12 6 M0 6L6 12 M3 3L6 0 M6 12L9 9",
    "weave": "M0 3H8 M0 5H8 M4 9H12 M4 11H12 M2 6V12 M10 0V8",
    "plaid": "M0 2H12 M0 4H12 M2 0V12 M4 0V12 M0 9H12 M9 0V12",
    "trellis": "M0 0L12 12 M0 12L12 0 M0 2L10 12 M2 12L12 2",
    "zigZag": "M0 8L6 2L12 8",
    "wave": "M0 6Q3 0 6 6T12 6",
    "sphere": "M1 6A5 5 0 1 0 11 6A5 5 0 1 0 1 6 M3 6Q3 3 6 3",
    "divot": "M1 3L3 5L5 3 M7 9L9 7L11 9",
    "shingle": "M0 3H4Q6 3 6 6Q6 9 8 9H12",
    "solidDmnd": "M6 0L12 6L6 12L0 6Z",
    "openDmnd": "M6 0L12 6L6 12L0 6L6 0",
}
_PATTERN_LINES = {"horz": "M0 6H12", "vert": "M6 0V12", "upDiag": "M0 12L12 0", "dnDiag": "M0 0L12 12"}
_PATTERN_PATHS.update(_PATTERN_LINES)
_PATTERN_PATHS.update({
    prefix + axis[0].upper() + axis[1:]: path
    for axis, path in _PATTERN_LINES.items() for prefix in ("lt", "dk", "dash")
})
_PATTERN_PATHS.update({
    "narHorz": "M0 3H12 M0 9H12", "narVert": "M3 0V12 M9 0V12",
    "wdUpDiag": "M0 12L12 0", "wdDnDiag": "M0 0L12 12",
})
_PATTERN_PERCENT = {f"pct{n}": n for n in (5, 10, 20, 25, 30, 40, 50, 60, 70, 75, 80, 90)}


def _pattern_foreground(preset, color, alpha):
    fill = _attrs(fill=color, fill_opacity=alpha)
    if preset in _PATTERN_PERCENT:
        side = 12 * math.sqrt(_PATTERN_PERCENT[preset] / 100)
        return [ET.Element("rect", _frame(Rect(6 - side / 2, 6 - side / 2, side, side)) | fill)]
    if preset in ("dotGrid", "dotDmnd"):
        centers = (6,) if preset == "dotGrid" else (3, 9)
        return [ET.Element("circle", _attrs(cx=n, cy=n, r=1) | fill) for n in centers]
    path = _PATTERN_PATHS.get(preset)
    if path is None:
        raise ValueError(f"Invalid DrawingML pattern preset {preset!r}")
    width = {"lt": 0.5, "dk": 2, "sm": 0.5, "lg": 0.5, "wd": 3}.get(preset[:2], 1)
    dash = "3 3" if preset.startswith("dash") else None
    paint = fill if path.endswith("Z") else _attrs(
        fill="none", stroke=color, stroke_width=width, stroke_opacity=alpha, stroke_dasharray=dash,
    )
    return [ET.Element("path", paint, d=path)]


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


class Slide:
    """Compose a flat SVG page. Expand declarative objects before final validation."""

    def __init__(self, width: float = 1280, height: float = 720, *, lang: str = "zh-CN",
                 role: str = "content", bg: str = "#FFFFFF",
                 font: str = "Microsoft YaHei, Segoe UI, sans-serif",
                 project_path: str | Path | None = None) -> None:
        if role not in ("cover", "toc", "section", "content", "closing"):
            raise ValueError("Use cover, toc, section, content or closing")
        if not (lang and lang.strip() and font and font.strip()):
            raise ValueError("Supply a language and font family")
        self.width, self.height, self.font = width, height, font.strip()
        self.project_path = Path(project_path).absolute() if project_path is not None else None
        self._ids: set[str] = set()
        self._groups: list[Group] = []
        self._defs = ET.Element("defs")
        self._markers: dict[tuple, str] = {}
        self._root = ET.Element("svg", _attrs(
            xmlns=SVG_NS, viewBox=_numbers(Rect(0, 0, width, height)), lang=lang.strip(),
            data_pptx_page_role="ending" if role == "closing" else role, font_family=self.font,
        ))
        ET.SubElement(self._root, "rect", _attrs(width=width, height=height, fill=_color(bg)))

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

    def group(self, group_id: str, *, bounds: Frame | Rect | None = None,
              morph_staging: bool = False) -> Group:
        group = Group(self, self._id(group_id), Rect(*bounds) if bounds is not None else None,
                      morph_staging)
        self._groups.append(group)
        self._root.append(group._node)
        return group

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
                        r: float = 0.5, id: str | None = None) -> str:
        _positive(r)
        return self._gradient("radialGradient", stops, id, cx=cx, cy=cy, r=r)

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
        foreground = _pattern_foreground(preset, _color(fg), _unit(fg_opacity))
        _unit(bg_opacity)
        # Missing or 'none' paints fall back to opaque white during import.
        if bg == "none":
            bg, bg_opacity = "#FFFFFF", 0
        background = _attrs(width=12, height=12, fill=_color(bg), fill_opacity=bg_opacity)
        key = self._id(None, "pattern")
        tile = ET.SubElement(self._defs, "pattern", _attrs(
            id=key, data_pptx_pattern=preset, patternUnits="userSpaceOnUse", width=12, height=12,
        ))
        ET.SubElement(tile, "rect", background)
        tile.extend(foreground)
        return f"url(#{key})"

    def scrim(self, x: float, y: float, w: float, h: float, *, side: str = "left",
              color: str = "#141618", max_opacity: float = 0.80, id: str | None = None) -> Slide:
        angles = {"left": 0, "top": 90, "right": 180, "bottom": 270}
        if side not in angles:
            raise ValueError("Use left, top, right or bottom")
        ramp = (
            (0.0, 1.0), (0.16, 0.90), (0.34, 0.72), (0.52, 0.48),
            (0.70, 0.25), (0.86, 0.08), (1.0, 0.0),
        )
        stops = [(offset, color, _unit(max_opacity) * fraction) for offset, fraction in ramp]
        # The semantic marker vocabulary registers scrims as static decoration.
        attrs = _attrs(id=self._id(id, "scrim"), data_pptx_role="decoration",
                       fill=self.linear_gradient(stops, angle=angles[side]))
        ET.SubElement(self._root, "rect", _frame(Rect(x, y, w, h)) | attrs)
        return self

    def _line_ends(self, node, start, end, size):
        if size not in SIZE_BUCKET:
            raise ValueError("Use sm, med or lg for marker_size")
        for attr, name in (("marker-start", start), ("marker-end", end)):
            if name is None:
                continue
            if name not in _MARKER_TYPES:
                raise ValueError(f"Unknown marker {name!r}")
            color = _color(node.get("stroke"))
            alpha = node.get("stroke-opacity", "1")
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
            node.set(attr, self._markers[key])
        return node

    def _line(self, x1, y1, x2, y2, stroke, width, opacity, dash, start, end, size):
        line = ET.Element("line", _attrs(x1=x1, y1=y1, x2=x2, y2=y2)
                          | _style("none", stroke, width, opacity, dash))
        return self._line_ends(line, start, end, size)

    def line(self, x1: float, y1: float, x2: float, y2: float, *, stroke: str = "#333333",
             stroke_width: float = 1, opacity: float = 1, dash: Dash = None,
             marker_start: str | None = None, marker_end: str | None = None,
             marker_size: str = "med", id: str | None = None) -> Slide:
        return self.rule(x1, y1, x2, y2, stroke=stroke, width=stroke_width, opacity=opacity, dash=dash,
                         marker_start=marker_start, marker_end=marker_end, marker_size=marker_size, id=id)

    def rule(self, x1: float, y1: float, x2: float, y2: float, *, stroke: str = "#D5CEC1",
             width: float = 1, opacity: float = 1, dash: Dash = None,
             marker_start: str | None = None, marker_end: str | None = None,
             marker_size: str = "med", id: str | None = None) -> Slide:
        line = self._line(x1, y1, x2, y2, stroke, width, opacity, dash, marker_start, marker_end, marker_size)
        line.attrib.update(_attrs(id=self._id(id, "rule"), data_pptx_role="decoration"))
        self._root.append(line)
        return self

    def _preset(self, name, frame, fill, stroke, stroke_width, opacity, adjustments, rotate, id):
        return ET.fromstring(render_preset_shape_fragment(
            name, frame, element_id=self._id(id, "preset"), adjustments=adjustments, rotate=rotate,
            style=_style(fill, stroke, stroke_width, opacity),
        ))

    def preset(self, name: str, x: float, y: float, w: float, h: float, *,
               fill: Paint = "none", stroke: Paint = "none", stroke_width: float = 1,
               opacity: float | None = None, adjustments: Adjustments | None = None,
               rotate: float = 0, id: str | None = None) -> Slide:
        self._root.append(self._preset(name, (x, y, w, h), fill, stroke, stroke_width,
                                      opacity, adjustments, rotate, id))
        return self

    def _image(self, src):
        path = Path(src)
        if self.project_path and not path.is_absolute():
            for base in (self.project_path / "images", self.project_path, self.project_path / "svg_output"):
                candidate = base / path
                if candidate.is_file():
                    path = candidate
                    break
        with Image.open(path) as image:
            size = ImageOps.exif_transpose(image).size
        return path.resolve().as_posix(), size

    def _photo(self, frame, src, focal, fit, clip, adjustments, rx, alt, filter, *, background_id=None):
        if fit not in ("cover", "contain"):
            raise ValueError("Use cover or contain")
        if fit == "contain" and (clip is not None or rx or adjustments):
            raise ValueError("Use cover for shaped photos or omit clipping for contain")
        fx, fy = map(_unit, focal)
        href, (iw, ih) = self._image(src)
        attrs = _attrs(href=href, data_pptx_alt=alt.strip() if alt else None)
        ratio = frame.w * ih / (frame.h * iw)
        uw, uh = min(1, ratio), min(1, 1 / ratio)
        # Match image_treat's focal convention, retaining fractional source pixels.
        crop = Rect((1 - uw) * fx, (1 - uh) * fy, uw, uh)
        # PowerPoint stores each side independently in 1/1000 percent.
        sides = (crop.x, crop.y, 1 - crop.right, 1 - crop.bottom)
        cropped = fit == "cover" and (fx, fy) != (0.5, 0.5) and any(round(n * 100000) for n in sides)
        nested = cropped and background_id is None and filter is None
        if nested:
            node = ET.Element("svg", _frame(frame) | _attrs(
                viewBox=_numbers(crop), preserveAspectRatio="none", overflow="hidden",
            ))
            image = ET.SubElement(node, "image", attrs | _frame(Rect(0, 0, 1, 1)), preserveAspectRatio="none")
        else:
            # Static backgrounds and filtered crops need a direct image. Keep
            # the same focal window by positioning it behind a page-space clip.
            target = frame
            if cropped:
                width, height = frame.w / uw, frame.h / uh
                target = Rect(frame.x - crop.x * width, frame.y - crop.y * height, width, height)
            mode = "xMidYMid slice" if fit == "cover" else "xMidYMid meet"
            image = node = ET.Element("image", attrs | _frame(target), preserveAspectRatio=mode)
        contour = None
        if clip is not None or rx or adjustments or (cropped and not nested):
            clip_id = self._id(None, "clip")
            contour = _contour(frame, clip_id, clip, adjustments, rx)
            definition = ET.SubElement(self._defs, "clipPath", id=clip_id, clipPathUnits="userSpaceOnUse")
            definition.append(_project_contour(contour, frame, crop) if nested else deepcopy(contour))
            image.set("clip-path", f"url(#{clip_id})")
            if nested:
                node.set("data-pptx-crop", "1")
        if filter is not None:
            if contour is None:
                image.set("filter", filter)
            else:
                node = ET.Element("g", filter=filter)
                node.append(image)
        if background_id:
            node.attrib.update(_attrs(id=background_id, data_pptx_role="background"))
            if node.tag == "g":
                node.set("data-pptx-bounds", _numbers(frame))
        return node, contour

    def bg_photo(self, x: float, y: float, w: float, h: float, src: str | Path, *,
                 focal: Point = (0.5, 0.5), clip: Clip | None = None,
                 clip_adjustments: Adjustments | None = None, rx: float = 0,
                 id: str | None = None, alt: str | None = None, filter: str | None = None) -> Slide:
        node, _ = self._photo(Rect(x, y, w, h), src, focal, "cover", clip, clip_adjustments,
                              rx, alt, filter, background_id=self._id(id, "background"))
        self._root.append(node)
        return self

    def _stub(self, obj_id, spec, marker):
        group = ET.Element("g", {"id": self._id(obj_id), marker: "1"})
        _metadata(group, spec)
        self._root.append(group)
        return self

    def chart(self, obj_id: str, spec: dict) -> Slide:
        return self._stub(obj_id, spec, "data-pptx-visual-spec")

    def table(self, obj_id: str, spec: dict) -> Slide:
        return self._stub(obj_id, spec, "data-pptx-visual-spec")

    def mermaid(self, obj_id: str, spec: dict) -> Slide:
        return self._stub(obj_id, spec, "data-pptx-mermaid")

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
        theme.setdefault("bg", self._root[0].get("fill"))
        payload["theme"] = theme
        diagnostic: dict = {}
        _, _, fragment, issues = _preflight(payload, diagnostic)
        if issues:
            hint = f" (min_required={diagnostic['min_required']})" if "min_required" in diagnostic else ""
            raise ValueError(" | ".join(dict.fromkeys(i["message"] for i in issues)) + hint)
        group = ET.fromstring(fragment)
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
                  height: float | None = None, id: str | None = None) -> Slide:
        """Place an unscaled local fragment. Omitted bounds extend to the canvas edge."""
        if not comp_name.strip():
            raise ValueError("Supply a component name")
        frame = Rect(x, y, self.width - x if width is None else width,
                     self.height - y if height is None else height)
        ET.SubElement(self._root, "g", _attrs(
            id=self._id(id, "component"), data_pptx_component=comp_name,
            data_pptx_component_x=x, data_pptx_component_y=y, data_pptx_bounds=_numbers(frame),
        ))
        return self

    def formula(self, obj_id: str, latex: str, x: float, y: float, w: float, h: float, *,
                size: float = 28, color: str = "#1A1917", preview_text: str | None = None) -> Slide:
        """Compile delimiter-free block math and derive a readable preview from its OMML."""
        from pptx_to_svg.formula_import import _preview_root
        from svg_to_pptx.native_objects.formula_compiler import compile_latex_to_omml

        _positive(size)
        frame = Rect(x, y, w, h)
        omml = compile_latex_to_omml(latex)
        preview = _preview_root(ET.fromstring(omml)) if preview_text is None else preview_text
        if not preview.strip() or "\n" in preview or "\\" in preview:
            raise ValueError("Supply one readable line of preview text without LaTeX commands")
        group = ET.Element("g", _attrs(
            id=self._id(obj_id), data_pptx_replace_with="formula", data_pptx_bounds=_numbers(frame),
            data_pptx_x=x, data_pptx_y=y, data_pptx_width=w, data_pptx_height=h,
        ))
        _metadata(group, dict(latex=latex, display="block", font_size=size, color=_color(color), align="center"))
        width = measure_text(preview, size=size, family=self.font)
        preview_size = size * min(1, w / width, h / (1.2 * size))
        ET.SubElement(group, "text", _attrs(
            x=frame.cx, y=frame.cy + 0.25 * preview_size, font_size=preview_size,
            text_anchor="middle", fill=_color(color),
        )).text = preview
        self._root.append(group)
        return self

    def _render(self, directory):
        omitted = set()
        for group in self._groups:
            if group._omitted_arc and not group._frames:
                # A separately animated gauge value may legitimately be zero.
                omitted.add(group._node.get("id"))
            else:
                group._finish()
        root = deepcopy(self._root)
        if omitted:
            root[:] = [node for node in root if node.get("id") not in omitted]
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
        if errors:
            raise ValueError("\n".join(errors))
        return xml

    def render(self) -> str:
        """Serialize a page for svg_output without changing the in-memory composition."""
        return self._render(self.project_path / "svg_output" if self.project_path else None)

    to_xml = render

    def save(self, path: str | Path, *, force: bool = False) -> Path:
        """Atomically publish and track this source. Expansion also counts as an outside edit."""
        path = Path(path)
        target = path.absolute()
        if path.suffix.lower() != ".svg":
            raise ValueError("Save the page to an .svg file")
        project = self.project_path or (target.parent.parent if target.parent.name == "svg_output"
                                        else target.parent)
        reject_svg_symlinks(target)
        reject_svg_symlinks(project)
        key = target.resolve().relative_to(project.resolve()).as_posix()
        manifest = project / "validation" / "svg_slide_hashes.json"
        reject_svg_symlinks(manifest)
        payload = self._render(target.parent).encode("utf-8")
        target.parent.mkdir(parents=True, exist_ok=True)
        manifest.parent.mkdir(parents=True, exist_ok=True)
        with ExitStack() as stack:
            # Share the SVG lock with Live Preview and serialize manifest updates
            # even when separate source directories belong to the same project.
            for directory in sorted({target.parent.resolve(), manifest.parent.resolve()}):
                stack.enter_context(directory_write_lock(directory))
            reject_svg_symlinks(manifest)
            reject_svg_symlinks(target)
            state = {"schema_version": 1, "hashes": {}}
            if manifest.exists():
                state = json.loads(manifest.read_text(encoding="utf-8"))
                if (not isinstance(state, dict) or state.get("schema_version") != 1
                        or not isinstance(state.get("hashes"), dict)):
                    raise ValueError(f"Invalid slide hash manifest: {manifest}")
            hashes = state["hashes"]
            digest = None
            if target.exists():
                if not target.is_file():
                    raise ValueError(f"Expected a regular SVG file: {target}")
                digest = file_sha256(target)
                if not force and hashes.get(key) != digest:
                    raise FileExistsError(f"{path}: Modified outside svg_slide.py; pass force=True to overwrite")
            staged = stack.enter_context(_stage_svg(target, payload))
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


def _inline_style(properties, size):
    attrs = {}
    if properties.get("sub") and properties.get("sup"):
        raise ValueError("A run cannot be both superscript and subscript")
    decorations = [name for key, name in (("underline", "underline"), ("strike", "line-through"))
                   if properties.get(key)]
    if decorations:
        attrs["text-decoration"] = " ".join(decorations)
    for key, value in properties.items():
        if key in ("color", "fill"):
            attrs["fill"] = _color(value)
        elif key in ("weight", "font-weight"):
            if not re.fullmatch(r"bold|normal|[1-9]00", str(value)):
                raise ValueError("Use normal, bold or an integer hundred for font weight")
            attrs["font-weight"] = str(value)
        elif key in ("style", "font-style") and value in ("normal", "italic"):
            attrs["font-style"] = value
        elif key in ("sub", "sup", "underline", "strike", "italic") and isinstance(value, bool):
            if key in ("sub", "sup") and value:
                attrs["baseline-shift"] = "super" if key == "sup" else "sub"
                attrs["font-size"] = _num(size * 0.68)
            elif key == "italic":
                attrs["font-style"] = "italic" if value else "normal"
        elif key in ("letter_spacing", "letter-spacing"):
            attrs["letter-spacing"] = _num(value)
        elif key in ("opacity", "fill-opacity"):
            attrs["fill-opacity"] = _num(_unit(value))
        else:
            raise ValueError(f"Unsupported inline style {key}={value!r}")
    return attrs


def _rich_lines(lines, content, spans, size):
    """Map wrapped characters back to their runs, allowing collapsed whitespace."""
    styles = []
    for value, fields in spans:
        styles.extend([_inline_style(fields, size)] * len(value))
    cursor = 0
    for line in lines:
        tagged = []
        for char in line:
            if char != " ":
                cursor = content.index(char, cursor)
            tagged.append((char, styles[cursor]))
            cursor += 1
        yield [("".join(c for c, _ in run), attrs) for attrs, run in groupby(tagged, key=lambda pair: pair[1])]


def _wrap(content, spans, width, size, family, weight, style, tracking):
    """Keep the shared line-break rules, rechecking styled runs with the exporter."""
    settings = dict(size=size, family=family, weight=str(weight), letter_spacing=tracking)
    limit = width
    while True:
        lines = []
        for paragraph in content.split("\n"):
            lines.extend(wrap_text(paragraph, max_width=limit, **settings)[0])
        rows = list(_rich_lines(lines, content, spans, size)) if spans else [[(line, {})] for line in lines]
        widest, next_limit = 0, limit
        for line, row in zip(lines, rows):
            if not line:
                continue
            plain = measured = measure_text(line, **settings)
            if spans or style == "italic":
                runs = [dict(text=value, font_family=family, font_size=float(fields.get("font-size", size)),
                             font_weight=fields.get("font-weight", str(weight)),
                             font_style=fields.get("font-style", style),
                             letter_spacing=float(fields.get("letter-spacing", tracking)))
                        for value, fields in row]
                measured = estimate_single_line_text_frame_width(runs)
                # Tighten only when this line was allowed by the normal-style
                # wrapper. An indivisible oversized word cannot be split further.
                if measured > width and plain <= limit:
                    next_limit = min(next_limit, math.nextafter(plain * width / measured, 0))
            widest = max(widest, measured)
        if next_limit == limit:
            return rows, widest
        limit = next_limit


class Group:
    """One root playback unit. Methods use absolute slide coordinates."""

    def __init__(self, slide: Slide, group_id: str, bounds: Rect | None, morph_staging: bool) -> None:
        self._slide = slide
        self._node = ET.Element("g", id=group_id)
        self._bounds = bounds
        self._frames: list[Rect] = []
        self._omitted_arc = False
        self._staging = morph_staging
        if morph_staging:
            self._node.set("data-pptx-morph-staging", "true")

    def __enter__(self) -> Group:
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        return None

    def _finish(self):
        if not self._frames:
            raise ValueError(f"Empty group {self._node.get('id')!r}")
        width, height = self._slide.width, self._slide.height
        frame = self._bounds
        if frame is None:
            x, y = min(r.x for r in self._frames), min(r.y for r in self._frames)
            right, bottom = max(r.right for r in self._frames), max(r.bottom for r in self._frames)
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

    def _add(self, node, frame=None, *, rotate=0):
        if frame is None:
            bounds = _fallback_bbox(node)
            if bounds is None:
                raise ValueError(f"Empty {node.tag} geometry")
            x, y, right, bottom = bounds
            pad = float(node.get("stroke-width", 0)) / 2
            frame = Rect(x - pad, y - pad, right - x + 2 * pad, bottom - y + 2 * pad)
        if rotate:
            frame = _rotate_frame(node, frame, rotate)
        self._frames.append(frame)
        self._node.append(node)
        return self

    def text(self, x: float, y: float, w: float, content: str, *, size: float = 20,
             font: str | None = None, color: str = "#1A1917", weight: str = "normal",
             style: str = "normal", leading: float | None = None, align: str = "start",
             letter_spacing: float | None = None, opacity: float | None = None,
             spans: Sequence[tuple[str, dict]] | None = None, fill: str | None = None,
             stroke: str = "none", stroke_width: float = 1, filter: str | None = None,
             rotate: float = 0) -> float:
        """Place text at top-of-box y and SVG anchor x, wrapping within w.

        The first baseline is y + 0.85 * size. Leading is a size multiplier.
        Return the last baseline + 0.35 * size, ready for stacking the next box.
        Spans supply the same content in styled runs, or replace empty content.
        Fill overrides color. Rotation uses the measured box center.
        """
        if leading is None:
            leading = 1.25 if size >= 30 else 1.5
        _positive(size, w, leading)
        align_map = {"start": "start", "middle": "middle", "end": "end",
                     "left": "start", "center": "middle", "right": "end"}
        if align not in align_map:
            raise ValueError("Use start, middle, end (or left, center, right)")
        align = align_map[align]
        if spans:
            joined = "".join(value for value, _ in spans)
            if content and content != joined:
                raise ValueError("Spans must concatenate to content")
            content = joined
        family = self._slide.font if font is None else font.strip()
        if not family or not content.strip():
            raise ValueError("Supply nonempty text and font")
        baseline, dy = y + 0.85 * size, size * leading
        attrs = _attrs(x=x, y=baseline, font_size=size, font_family=font, text_anchor=align,
                       letter_spacing=letter_spacing, fill_opacity=None if opacity is None else _unit(opacity))
        attrs.update(_inline_style(dict(weight=weight, style=style), size))
        if stroke != "none":
            _positive(stroke_width)
            attrs.update(_attrs(stroke=_color(stroke), stroke_width=stroke_width))
        if filter is not None:
            attrs["filter"] = filter
        node = ET.Element("text", attrs | _paint("fill", color if fill is None else fill))
        rows, width = _wrap(content, spans, w, size, family, weight, style, letter_spacing or 0)
        last = 0
        for index, segments in enumerate(rows):
            if not segments or not segments[0][0]:
                continue
            if index == 0 and not spans:
                node.text = segments[0][0]
            else:
                row = ET.SubElement(node, "tspan", _attrs(x=x, dy=(index - last) * dy))
                if spans:
                    for value, fields in segments:
                        ET.SubElement(row, "tspan", fields).text = value
                else:
                    row.text = segments[0][0]
            last = index
        box = text_box(x=x, baseline_y=baseline, size=size, lines=last + 1, dy=dy,
                       width=width, anchor=align)
        frame = _rotate_frame(node, Rect(box["x"], y, width, box["bottom"] - y), rotate)
        limit = self._bounds or (None if self._staging else Rect(0, 0, self._slide.width, self._slide.height))
        if limit and (frame.x < limit.x - 1e-6 or frame.right > limit.right + 1e-6 or
                      frame.y < limit.y - 1e-6 or frame.bottom > limit.bottom + 1e-6):
            raise ValueError("Text exceeds group or canvas bounds. Reflow or reposition it.")
        self._add(node, frame)
        return box["bottom"]

    def photo(self, x: float, y: float, w: float, h: float, src: str | Path, *,
              focal: Point = (0.5, 0.5), fit: str = "cover", clip: Clip | None = None,
              clip_adjustments: Adjustments | None = None, rx: float = 0,
              border: str | None = None, border_width: float = 1, alt: str | None = None,
              filter: str | None = None, rotate: float = 0) -> Rect:
        """Fit an image. Polygon points and path coordinates are in slide space."""
        frame = Rect(x, y, w, h)
        node, contour = self._slide._photo(frame, src, focal, fit, clip, clip_adjustments, rx, alt, filter)
        picture = node[0] if node.tag == "g" else node
        self._add(node, _rotate_frame(picture, frame, rotate))
        if border is not None:
            outline = contour if contour is not None else ET.Element("rect", _frame(frame))
            outline.attrib.update(_style("none", border, border_width))
            if rotate:
                outline.set("transform", picture.get("transform"))
            self._add(outline)
        return frame

    def picture_text(self, x: float, y: float, content: str, *, size: float = 84,
                     image: str | Path, font: str | None = None, weight: str = "bold",
                     align: str = "start", opacity: float = 1, fit: str = "stretch") -> float:
        """Use a native picture fill with the same top y and bottom return as text()."""
        if fit not in ("stretch", "tile"):
            raise ValueError("Use stretch or tile for picture text")
        href, _ = self._slide._image(image)
        key = self._slide._id(None, "texture")
        pattern = ET.SubElement(self._slide._defs, "pattern", _attrs(
            id=key, data_pptx_text_image_fill=fit, patternUnits="objectBoundingBox",
            patternContentUnits="objectBoundingBox", width=1, height=1,
        ))
        ET.SubElement(pattern, "image", _frame(Rect(0, 0, 1, 1)), href=href, preserveAspectRatio="none")
        return self.text(x, y, self._slide.width, content, size=size, font=font, weight=weight,
                         align=align, opacity=opacity, color=f"url(#{key})")

    def preset(self, name: str, x: float, y: float, w: float, h: float, *,
               fill: Paint = "none", stroke: Paint = "none", stroke_width: float = 1,
               opacity: float | None = None, adjustments: Adjustments | None = None,
               rotate: float = 0, id: str | None = None) -> Group:
        return self._add(self._slide._preset(name, (x, y, w, h), fill, stroke, stroke_width,
                                             opacity, adjustments, rotate, id))

    def boolean(self, operation: str, operands: Sequence[dict], *, fill: Paint = "none",
                stroke: Paint = "none", stroke_width: float = 1, opacity: float | None = None) -> Group:
        """Use the same operand solver as shape_boolean_svg and Draft.boolean."""
        for d in boolean_path_data(operation, operands):
            self.path(d, fill=fill, stroke=stroke, stroke_width=stroke_width, opacity=opacity)
        return self

    def icon(self, lib_name: str, x: float, y: float, size: float = 24, *, fill: str = "#333333",
             stroke_width: float = 2, preserve_color: bool = False) -> Group:
        _positive(size, stroke_width)
        attrs = _attrs(data_icon=lib_name, x=x, y=y, width=size, height=size)
        if preserve_color:
            attrs["data-icon-style"] = "preserve-color"
        else:
            attrs.update(_attrs(fill=_color(fill), stroke_width=stroke_width))
        return self._add(ET.Element("use", attrs), Rect(x, y, size, size))

    def rect(self, x: float, y: float, w: float, h: float, *, rx: float = 0, rotate: float = 0,
             **paint: Paint | Dash | float) -> Group:
        if rx < 0:
            raise ValueError("Radius must be nonnegative")
        attrs = _frame(Rect(x, y, w, h)) | _attrs(rx=rx or None)
        return self._add(ET.Element("rect", attrs | _style(**paint)), rotate=rotate)

    def circle(self, cx: float, cy: float, r: float, *, rotate: float = 0,
               **paint: Paint | Dash | float) -> Group:
        _positive(r)
        return self._add(ET.Element("circle", _attrs(cx=cx, cy=cy, r=r) | _style(**paint)), rotate=rotate)

    def ellipse(self, cx: float, cy: float, rx: float, ry: float, *, rotate: float = 0,
                **paint: Paint | Dash | float) -> Group:
        _positive(rx, ry)
        attrs = _attrs(cx=cx, cy=cy, rx=rx, ry=ry) | _style(**paint)
        return self._add(ET.Element("ellipse", attrs), rotate=rotate)

    def polygon(self, points: Sequence[Point], *, rotate: float = 0, **paint: Paint | Dash | float) -> Group:
        return self._add(ET.Element("polygon", _style(**paint), points=_points(points)), rotate=rotate)

    def path(self, d: str, *, dash: Dash = None, marker_start: str | None = None,
             marker_end: str | None = None, marker_size: str = "med", cap: str | None = None,
             **paint: Paint | Dash | float) -> Group:
        node = ET.Element("path", _style(dash=dash, **paint), d=d)
        if cap is not None:
            if cap not in ("round", "butt", "square"):
                raise ValueError("Use round, butt or square for cap")
            node.set("stroke-linecap", cap)
        return self._add(self._slide._line_ends(node, marker_start, marker_end, marker_size))

    def line(self, x1: float, y1: float, x2: float, y2: float, *, stroke: str = "#333333",
             stroke_width: float = 1, opacity: float = 1, dash: Dash = None,
             marker_start: str | None = None, marker_end: str | None = None,
             marker_size: str = "med") -> Group:
        return self._add(self._slide._line(x1, y1, x2, y2, stroke, stroke_width, opacity, dash,
                                           marker_start, marker_end, marker_size))

    def rule(self, x1: float, y1: float, x2: float, y2: float, *, stroke: str = "#D5CEC1",
             width: float = 1, opacity: float = 1, dash: Dash = None,
             marker_start: str | None = None, marker_end: str | None = None,
             marker_size: str = "med") -> Group:
        return self.line(x1, y1, x2, y2, stroke=stroke, stroke_width=width, opacity=opacity, dash=dash,
                         marker_start=marker_start, marker_end=marker_end, marker_size=marker_size)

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
            stroke: Paint = "#1E2A38", width: float = 4, cap: str = "round", dash: Dash = None,
            marker_end: str | None = None, opacity: float = 1.0) -> Group | None:
        """Draw an open circular arc in clockwise screen degrees."""
        if sweep_deg <= 0:
            self._omitted_arc = True
            return None
        _positive(r, sweep_deg)
        return self.path(_arc_path(cx, cy, r, start_deg, sweep_deg), fill="none", stroke=stroke,
                         stroke_width=width, cap=cap, dash=dash, marker_end=marker_end, opacity=opacity)


_CARD = r"""# SVG slide composer | Python, canvas pixels, one Slide per page

from pathlib import Path
from svg_slide import Grid, Rect, Slide
project = Path("projects/report")
s = Slide(project_path=project, role="cover", lang="zh-CN", bg="#FFFFFF")
grid = Grid(1280, 720, margin_x=72, margin_y=56, cols=12, gutter=20)
area = grid.content                       # Rect(x, y, w, h)
left = grid.col(1, 6, top=100, height=500)
right = grid.span(7, 12, top=100, bottom=600)  # inclusive, 1-based
a, b = area.inset(12, 8).split_h([2, 1], gap=20)
rows = area.split_v(3, gap=16)           # count or weights on either axis
cells = area.cells(2, 3, gap_x=16, gap_y=12)
# Rect also exposes right, bottom, cx, cy, size and unpacks as x,y,w,h.
# Slide defaults to 1280x720, content. Other roles are cover, toc, section, closing.

s.bg_photo(0, 0, 1280, 720, "lake.jpg")
s.scrim(0, 0, 900, 720, side="left", max_opacity=0.80)
s.rule(72, 620, 1208, 620, width=2, dash="lgDash")
s.preset("hexagon", 1080, 50, 80, 70, fill="#22778A", rotate=15)
grad = s.linear_gradient([(0, "#FFFFFF"), (1, "#99CCFF")], angle=30)
halo = s.radial_gradient([(0, "#FFFFFF"), (1, "#55AAFF", 0.3)])
shadow = s.drop_shadow(dx=0, dy=4, blur=6, opacity=0.2)
glow = s.glow(blur=8, color="#FFFFFF", opacity=0.45)
grid_fill = s.pattern("smGrid", "#FFFFFF", "#22778A", fg_opacity=0.4)

# Group is a playback unit. Bounds are automatic or pass bounds=Rect(...).
# x is the anchor (start/middle/end or left/center/right). y is top-of-box.
# Pass multi-line prose as one \n-joined string; never loop g.text() per line.
# Leading defaults to 1.5 below 30px, 1.25 otherwise. bottom_y includes descent.
with s.group("hero-copy") as g:
    bottom_y = g.text(left.x, left.y, left.w, "Lake survey", size=48, color="#FFFFFF", filter=glow)
    g.text(72, bottom_y+24, 480, "H2S", size=32, fill=grad, rotate=-5, stroke="#22778A", stroke_width=1,
           spans=[("H", {}), ("2", {"sub": True}), ("S", {"weight":"bold", "italic":True})])
    g.photo(*right, "lake.jpg", focal=(0.8, 0.2), clip="snip1Rect", filter=shadow)
    g.ring(180, 340, 60, 48, sweep_deg=240, fill=grad)
    g.arc(180, 340, 72, stroke="#FFFFFF", marker_end="arrow")
    g.line(280, 340, 560, 340, stroke="#FFFFFF", stroke_width=3, dash="dashDot", marker_end="stealth")
    g.icon("chunk-filled/route", 72, 450, size=32)
    g.rect(140, 450, 80, 36, fill=grid_fill, rotate=10, filter=shadow)
    bar = {"type":"rect","frame":[240,450,80,36]}
    g.boolean("subtract", [bar, {"type":"circle","cx":280,"cy":468,"r":8}], fill=halo)
# Also g.circle, ellipse, polygon, path, rule, preset and g.picture_text(x, y, text, image=..., size=...).
# s/g.line, s/g.rule and g.path take dash=(6,3) or a preset, marker_start/end and marker_size="sm|med|lg".
# Use project/images or a path. Focal anchors excess (0..1). fit="contain" keeps the whole photo.
s.save(project / "svg_output" / "01.svg")

s = Slide(project_path=project)
series = [{"name":"N","values":[3,7]}]
s.chart("sales", {"type":"column_chart","frame":[60,120,560,360],"categories":["A","B"],"series":series})
s.table("totals", {"type":"record_table","frame":[680,120,520,300],"headers":["Team","N"],"rows":[["A",3],["B",7]]})
s.component("map", 60, 510, width=140, height=140)
s.mermaid("flow", {"frame":[230,500,420,160],"code":"flowchart LR\nA --> B"})
# Also s.diagram(id, spec) for diagram_fragment_svg.py (11 structural/flow kinds; recall/describe first).
s.formula("ratio", r"\frac{a}{b}", 700, 480, 360, 120, preview_text="a / b")
s.save(project / "svg_output" / "02.svg")
# Sync icons, register svg_components.json and expand svg_components, mermaid_to_svg and data_visual_svg.
# Expansion changes the file. Use force=True only to discard outside edits."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compose editable SVG slides from Python.")
    commands = parser.add_subparsers(required=True)
    commands.add_parser("describe", help="Print the Python API card")
    parser.parse_args(argv)
    print(_CARD)
    return 0


if __name__ == "__main__":
    configure_utf8_stdio()
    raise SystemExit(main())
