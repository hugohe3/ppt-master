#!/usr/bin/env python3
"""PPT Master - Procedural Vector Drafting

Draw one editable illustration in local coordinates. See docs/svg-pipeline.md.

Usage:
    python3 scripts/svg_draft.py describe
    python3 scripts/svg_draft.py preview <fragment.svg> -o <out.png> [--bg '#RRGGBB'] [--scale 2.0]

Examples:
    from svg_draft import Draft
    drawing = Draft("assembly", 320, 240)

Dependencies: Standard library. Boolean operations use skia-pathops and local
PPT Master modules. Preview uses rsvg-convert or CairoSVG.
"""

from __future__ import annotations

import argparse
import inspect
import json
import math
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from contextlib import contextmanager, nullcontext
from itertools import chain, pairwise
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Sequence
from xml.etree import ElementTree as ET

Point = tuple[float, float]
Paint = str | tuple[str, float]
Dash = str | Sequence[float] | None
Stops = Iterable[tuple[float, Paint]]
_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")


def _num(value):
    if isinstance(value, bool) or not math.isfinite(value):
        raise ValueError("Use finite SVG coordinates")
    text = f"{value:.8f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _attrs(**values):
    return {key.replace("_", "-"): val if isinstance(val, str) else _num(val)
            for key, val in values.items() if val is not None}


def _paint(channel, value):
    color, alpha = value if isinstance(value, tuple) else (value, None)
    if not isinstance(color, str):
        raise ValueError("Use #RRGGBB, none or url(#id)")
    if _HEX_RE.fullmatch(color):
        color = color.upper()
    elif channel == "stop":
        raise ValueError("Use a #RRGGBB color for a gradient stop")
    elif value != "none" and not re.fullmatch(r"url\(#[\w.:-]+\)", color):
        raise ValueError("Use none, #RRGGBB or url(#id), optionally pairing a paint with opacity")
    if isinstance(value, tuple) and (type(alpha) not in (int, float) or not 0 <= alpha <= 1):
        raise ValueError("Opacity must be in [0, 1]")
    return _attrs(**{"stop-color" if channel == "stop" else channel: color, channel + "-opacity": alpha})


def polar(cx: float, cy: float, r: float, deg: float) -> Point:
    angle = math.radians(deg)
    return cx + r * math.cos(angle), cy + r * math.sin(angle)


def ellipse_pts(cx: float, cy: float, rx: float, ry: float, a0: float = 0, a1: float = 360,
                steps: int = 48) -> list[Point]:
    """Sample both endpoints, clockwise in SVG coordinates for increasing angles."""
    if steps < 1:
        raise ValueError("Use at least one ellipse step")
    angles = (math.radians(a0 + (a1 - a0) * i / steps) for i in range(steps + 1))
    return [(cx + rx * math.cos(a), cy + ry * math.sin(a)) for a in angles]


def arc_commands(cx: float, cy: float, r: float, a0: float, a1: float, *, ry: float | None = None,
                 start: bool = True) -> list[tuple]:
    """Approximate a signed arc with tangent-matched cubics spanning at most 90 degrees."""
    ry = r if ry is None else ry
    count = math.ceil(abs(a1 - a0) / 90)
    step = math.radians(a1 - a0) / max(1, count)
    a, k = math.radians(a0), 4 / 3 * math.tan(step / 4)
    x, y = cx + r * math.cos(a), cy + ry * math.sin(a)
    commands = [("M", x, y)] if start else []
    for _ in range(count):
        x1, y1 = x - k * r * math.sin(a), y + k * ry * math.cos(a)
        a += step
        x, y = cx + r * math.cos(a), cy + ry * math.sin(a)
        commands.append(("C", x1, y1, x + k * r * math.sin(a), y - k * ry * math.cos(a), x, y))
    return commands


def cut_rect_pts(x: float, y: float, w: float, h: float, chamfer: float) -> list[Point]:
    c = min(max(0, chamfer), w / 2, h / 2)
    return [(x + c, y), (x + w - c, y), (x + w, y + c), (x + w, y + h - c),
            (x + w - c, y + h), (x + c, y + h), (x, y + h - c), (x, y + c)]


def iso_project(ix: float, iy: float, iz: float = 0.0, *, ox: float = 0.0, oy: float = 0.0,
                scale: float = 1.0, angle_deg: float = 30.0, z_scale: float = 1.0) -> Point:
    """Project +x down-right, +y down-left and +z up."""
    a = math.radians(angle_deg)
    return ox + scale * (ix - iy) * math.cos(a), oy + scale * ((ix + iy) * math.sin(a) - iz * z_scale)


def _rounded_rect_pts(x: float, y: float, w: float, h: float, rx: float, steps: int = 5) -> list[Point]:
    r = min(max(0.0, rx), w / 2, h / 2)
    if r <= 0:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    corners = [
        (x + w - r, y + r, -90, 0),
        (x + w - r, y + h - r, 0, 90),
        (x + r, y + h - r, 90, 180),
        (x + r, y + r, 180, 270),
    ]
    pts: list[Point] = []
    for cx, cy, a0, a1 in corners:
        pts.extend(ellipse_pts(cx, cy, r, r, a0, a1, steps=steps))
    return pts


def _rough_segment(p1: Point, p2: Point, roughness: float, rng: random.Random, *, passes: int = 2) -> list[tuple]:
    (x1, y1), (x2, y2) = p1, p2
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return []
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    max_off = min(roughness * 1.4, length * 0.08)
    max_bow = min(roughness * 1.05, length * 0.032)
    cmds: list[tuple] = []
    for idx in range(passes):
        gain = 1.0 if idx == 0 else 1.3
        over = rng.uniform(0, min(roughness * 0.85, length * 0.04)) * gain
        sx = x1 - ux * over * 0.4 + rng.uniform(-max_off, max_off) * 0.65 * gain
        sy = y1 - uy * over * 0.4 + rng.uniform(-max_off, max_off) * 0.65 * gain
        ex = x2 + ux * over * 0.6 + rng.uniform(-max_off, max_off) * 0.65 * gain
        ey = y2 + uy * over * 0.6 + rng.uniform(-max_off, max_off) * 0.65 * gain
        bow = rng.uniform(-max_bow, max_bow) * gain
        t1, t2 = 0.34 + rng.uniform(-0.07, 0.07), 0.70 + rng.uniform(-0.07, 0.07)
        c1x = sx + (ex - sx) * t1 + px * bow + rng.uniform(-max_off, max_off) * 0.4
        c1y = sy + (ey - sy) * t1 + py * bow + rng.uniform(-max_off, max_off) * 0.4
        c2x = sx + (ex - sx) * t2 + px * bow * 0.85 + rng.uniform(-max_off, max_off) * 0.4
        c2y = sy + (ey - sy) * t2 + py * bow * 0.85 + rng.uniform(-max_off, max_off) * 0.4
        cmds.extend([("M", sx, sy), ("C", c1x, c1y, c2x, c2y, ex, ey)])
    return cmds


def _hachure_cmds(pts: Sequence[Point], gap: float, angle_deg: float, roughness: float,
                  rng: random.Random, *, cross_hatch: bool = False) -> list[tuple]:
    if len(pts) < 3 or gap <= 0:
        return []
    angles = (angle_deg, angle_deg + 90.0) if cross_hatch else (angle_deg,)
    cmds: list[tuple] = []
    for deg in angles:
        rad = math.radians(deg)
        ca, sa = math.cos(rad), math.sin(rad)
        rot = [(x * ca + y * sa, -x * sa + y * ca) for x, y in pts]
        ys = [p[1] for p in rot]
        y_min, y_max = min(ys), max(ys)
        y = y_min + gap * 0.5
        edges = list(pairwise(chain(rot, rot[:1])))
        while y < y_max - gap * 0.25:
            xs: list[float] = []
            for (x1, y1), (x2, y2) in edges:
                if (y1 <= y < y2) or (y2 <= y < y1):
                    xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                a_rx, b_rx = xs[i], xs[i + 1]
                if b_rx - a_rx < 1.0:
                    continue
                p1 = (a_rx * ca - y * sa, a_rx * sa + y * ca)
                p2 = (b_rx * ca - y * sa, b_rx * sa + y * ca)
                cmds.extend(_rough_segment(p1, p2, roughness * 0.75, rng, passes=1))
            y += gap
    return cmds


def _rough_oval_cmds(cx: float, cy: float, rx: float, ry: float, roughness: float,
                     rng: random.Random, *, passes: int = 2) -> list[tuple]:
    cmds: list[tuple] = []
    amp = min(roughness * 1.35, min(rx, ry) * 0.08)
    for idx in range(passes):
        gain = 1.0 if idx == 0 else 1.25
        steps = 16
        start_deg = rng.uniform(0, 360)
        span_deg = 360.0 + rng.uniform(8.0, 22.0) * gain
        samples: list[Point] = []
        for i in range(steps + 1):
            a = math.radians(start_deg + span_deg * i / steps)
            rx_j = rx + rng.uniform(-amp, amp) * gain
            ry_j = ry + rng.uniform(-amp, amp) * gain
            samples.append((cx + rx_j * math.cos(a), cy + ry_j * math.sin(a)))
        cmds.append(("M", *samples[0]))
        for i in range(steps):
            p0 = samples[max(0, i - 1)]
            p1 = samples[i]
            p2 = samples[i + 1]
            p3 = samples[min(steps, i + 2)]
            c1 = (p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0)
            c2 = (p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0)
            cmds.append(("C", c1[0], c1[1], c2[0], c2[1], p2[0], p2[1]))
    return cmds


class Draft:
    """Build a single SVG fragment with one visible root group."""

    polar = staticmethod(polar)
    ellipse_pts = staticmethod(ellipse_pts)
    arc_commands = staticmethod(arc_commands)
    cut_rect_pts = staticmethod(cut_rect_pts)
    iso_project = staticmethod(iso_project)

    def __init__(self, root_id: str, width: float, height: float, *, font_family: str = "Arial") -> None:
        if not root_id.strip() or width <= 0 or height <= 0:
            raise ValueError("Supply a root id and positive fragment dimensions")
        self.root_id, self.width, self.height, self.font_family = root_id, width, height, font_family
        self._defs, self._root = ET.Element("defs"), ET.Element("g", id=root_id)
        self._parent = self._root
        self._preset_seq = 0

    @contextmanager
    def group(self, name_id: str, *, tx: float = 0, ty: float = 0) -> Iterator[None]:
        shift = f"translate({_num(tx)} {_num(ty)})" if tx or ty else None
        parent = self._parent
        self._parent = ET.SubElement(parent, "g", _attrs(id=name_id, transform=shift))
        try:
            yield
        finally:
            self._parent = parent

    def _shape(self, tag, fill, stroke, stroke_width, dash, elem_id, **geometry):
        if "points" in geometry:
            geometry["points"] = " ".join(f"{_num(x)},{_num(y)}" for x, y in geometry["points"])
        if dash is not None and not isinstance(dash, str):
            dash = " ".join(map(_num, dash))
        attrs = _attrs(id=elem_id, **geometry) | _paint("fill", fill) | _paint("stroke", stroke)
        if stroke != "none":
            attrs.update(_attrs(stroke_width=stroke_width, stroke_dasharray=dash))
        ET.SubElement(self._parent, tag, attrs)

    def rect(self, x: float, y: float, w: float, h: float, *, fill: Paint = "none", stroke: Paint = "none",
             stroke_width: float = 1, rx: float = 0, dash: Dash = None, elem_id: str | None = None) -> None:
        self._shape("rect", fill, stroke, stroke_width, dash, elem_id, x=x, y=y, width=w, height=h, rx=rx or None)

    def oval(self, cx: float, cy: float, rx: float, ry: float | None = None, *, fill: Paint = "none",
             stroke: Paint = "none", stroke_width: float = 1, dash: Dash = None, elem_id: str | None = None) -> None:
        tag, radii = ("circle", dict(r=rx)) if ry is None else ("ellipse", dict(rx=rx, ry=ry))
        self._shape(tag, fill, stroke, stroke_width, dash, elem_id, cx=cx, cy=cy, **radii)

    def poly(self, pts: Iterable[Point], *, fill: Paint = "none", stroke: Paint = "none", stroke_width: float = 1,
             closed: bool = True, dash: Dash = None, elem_id: str | None = None) -> None:
        self._shape("polygon" if closed else "polyline", fill, stroke, stroke_width, dash, elem_id, points=pts)

    def path(self, commands_or_d: str | Iterable[tuple], *, fill: Paint = "none", stroke: Paint = "none",
             stroke_width: float = 1, dash: Dash = None, linecap: str = "round", linejoin: str = "round",
             fill_rule: str | None = None, elem_id: str | None = None) -> None:
        d = commands_or_d
        if not isinstance(d, str):
            d = " ".join(" ".join([op, *map(_num, args)]) for op, *args in d)
        if d:
            self._shape("path", fill, stroke, stroke_width, dash, elem_id, d=d, fill_rule=fill_rule,
                        stroke_linecap=linecap, stroke_linejoin=linejoin)

    def boolean(self, operation: str, operands: Sequence[dict], *, fill: Paint = "none", stroke: Paint = "none",
                stroke_width: float = 1, dash: Dash = None, fill_rule: str | None = None,
                piece_fills: Sequence[Paint] | None = None, exclude_cutters: bool = False,
                elem_id: str | None = None) -> None:
        """Draw Boolean contours in local coordinates, cycling paints over sorted pieces."""
        from svg_to_pptx.shape_boolean import boolean_path_data

        if fill_rule not in (None, "nonzero", "evenodd"):
            raise ValueError("Use nonzero or evenodd for fill_rule")
        if piece_fills is not None:
            if not piece_fills or isinstance(piece_fills, (str, bytes)):
                raise ValueError("Supply a nonempty sequence of piece_fills")
            if not isinstance(operation, str) or operation.strip().lower() not in ("fragment", "partition"):
                raise ValueError("Use piece_fills with fragment or partition")
            # A bad later paint must not leave a partial assembly in the draft.
            for paint in piece_fills:
                _paint("fill", paint)
        paths = boolean_path_data(operation, operands, exclude_cutters=exclude_cutters)
        paints = piece_fills or (fill,)
        with self.group(elem_id) if elem_id and len(paths) > 1 else nullcontext():
            for index, data in enumerate(paths):
                self.path(data, fill=paints[index % len(paints)], stroke=stroke, stroke_width=stroke_width,
                          dash=dash, fill_rule=fill_rule, elem_id=elem_id if len(paths) == 1 else None)

    def preset(self, name: str, x: float, y: float, w: float, h: float, *,
               adjustments: Mapping[str, str | int | float] | None = None,
               fill: Paint = "none", stroke: Paint = "none", stroke_width: float = 1,
               dash: Dash = None, rotate: float | None = None,
               elem_id: str | None = None) -> tuple[float, float, float, float] | None:
        """Draw a preset and return its DrawingML text layout bounds (x, y, w, h) or None.

        Bounds are axis-aligned in the current parent after rotation about the frame
        center. Check the actual label against the rotated outline, notches and holes.
        """
        from pptx_to_svg.preset_authoring import (
            authored_preset_layout,
            normalize_preset_adjustments,
            render_preset_shape_fragment,
        )

        if not all(math.isfinite(v) for v in (x, y, w, h)) or w <= 0 or h <= 0:
            raise ValueError("Supply finite preset frame coordinates with positive width and height")
        fill_attrs = _paint("fill", fill)
        stroke_attrs = _paint("stroke", stroke)
        style: dict[str, str] = {
            "fill": fill_attrs.get("fill", "none"),
            "stroke": stroke_attrs.get("stroke", "none"),
        }
        if "fill-opacity" in fill_attrs:
            style["fill-opacity"] = fill_attrs["fill-opacity"]
        if "stroke-opacity" in stroke_attrs:
            style["stroke-opacity"] = stroke_attrs["stroke-opacity"]
        if style["stroke"] != "none":
            style["stroke-width"] = _num(stroke_width)
            if dash is not None:
                style["stroke-dasharray"] = dash if isinstance(dash, str) else " ".join(map(_num, dash))
        if elem_id is None:
            self._preset_seq += 1
            resolved_id = f"{self.root_id}-preset-{self._preset_seq}"
        else:
            resolved_id = elem_id
        frame = (float(x), float(y), float(w), float(h))
        fragment = render_preset_shape_fragment(
            name,
            frame,
            adjustments=adjustments,
            element_id=resolved_id,
            style=style,
            rotate=rotate,
        )
        layout = authored_preset_layout(
            name, frame, adjustments=normalize_preset_adjustments(adjustments or {}), rotate=rotate,
        )
        self._parent.append(ET.fromstring(fragment))
        return layout.text_rect_px

    def line(self, pts: Iterable[Point], *, stroke: Paint = "#333333", stroke_width: float = 1,
             dash: Dash = None, linecap: str = "round", elem_id: str | None = None) -> None:
        self._shape("polyline", "none", stroke, stroke_width, dash, elem_id, points=pts,
                    stroke_linecap=linecap, stroke_linejoin="round")

    def lines(self, segments: Iterable[tuple], *, stroke: Paint = "#333333", stroke_width: float = 1,
              dash: Dash = None, elem_id: str | None = None) -> None:
        commands = []
        for segment in segments:
            p, q = segment if len(segment) == 2 else (segment[:2], segment[2:])
            commands.extend([("M", *p), ("L", *q)])
        self.path(commands, stroke=stroke, stroke_width=stroke_width, dash=dash, elem_id=elem_id)

    def dots(self, points: Iterable[Point], r: float, *, fill: Paint = "#333333", stroke: Paint = "none",
             stroke_width: float = 1, ry: float | None = None, elem_id: str | None = None) -> None:
        rings = (arc_commands(x, y, r, 0, 360, ry=ry) + [("Z",)] for x, y in points)
        self.path(chain.from_iterable(rings), fill=fill, stroke=stroke, stroke_width=stroke_width, elem_id=elem_id)

    def arc(self, cx: float, cy: float, r: float, a0: float, a1: float, *, ry: float | None = None,
            stroke: Paint = "#333333", stroke_width: float = 1.5, fill: Paint = "none",
            dash: Dash = None, elem_id: str | None = None) -> None:
        self.path(arc_commands(cx, cy, r, a0, a1, ry=ry), stroke=stroke, stroke_width=stroke_width,
                  fill=fill, dash=dash, elem_id=elem_id)

    def band(self, p1: Point, p2: Point, thickness: float, *, fill: Paint = "#111111", stroke: Paint = "none",
             stroke_width: float = 0, elem_id: str | None = None) -> None:
        (x, y), (u, v) = p1, p2
        angle = math.atan2(v - y, u - x)
        a, b = -math.sin(angle) * thickness / 2, math.cos(angle) * thickness / 2
        self.poly([(x + a, y + b), (u + a, v + b), (u - a, v - b), (x - a, y - b)], fill=fill, stroke=stroke,
                  stroke_width=stroke_width, elem_id=elem_id)

    def arrow(self, pts: Sequence[Point], *, stroke: Paint = "#111111", stroke_width: float = 1.5,
              tip: float = 10, both: bool = False, dash: Dash = None, elem_id: str | None = None) -> None:
        shaft, heads = list(pts), []
        for i, j in [(-1, -2), (0, 1)] if both else [(-1, -2)]:
            (x, y), (u, v) = pts[i], pts[j]
            length = min(tip, math.dist(pts[i], pts[j]) / (2 if both and len(pts) == 2 else 1))
            angle = math.atan2(v - y, u - x)
            dx, dy = length * math.cos(angle), length * math.sin(angle)
            shaft[i] = a, b = x + dx, y + dy
            heads.append([(x, y), (a - dy * 0.42, b + dx * 0.42), (a + dy * 0.42, b - dx * 0.42)])
        with self.group(elem_id) if elem_id else nullcontext():
            self.line(shaft, stroke=stroke, stroke_width=stroke_width, dash=dash, linecap="butt")
            for head in heads:
                self.poly(head, fill=stroke)

    def cross(self, x: float, y: float, r: float = 6, *, stroke: Paint = "#666666", stroke_width: float = 1) -> None:
        self.lines([(x - r, y, x + r, y), (x, y - r, x, y + r)], stroke=stroke, stroke_width=stroke_width)

    def target(self, x: float, y: float, r: float = 5, *, fill: Paint = "#111111",
               stroke: Paint = "#333333", stroke_width: float = 1.5) -> None:
        self.oval(x, y, r, stroke=stroke, stroke_width=stroke_width)
        self.oval(x, y, r / 2, fill=fill)

    def bracket(self, x: float, y: float, w: float, h: float, *, arm: float = 14,
                stroke: Paint = "#666666", stroke_width: float = 1.2) -> None:
        for a, b in [(x, x + arm), (x + w, x + w - arm)]:
            self.line([(b, y), (a, y), (a, y + h), (b, y + h)], stroke=stroke, stroke_width=stroke_width)

    def grid(self, x: float, y: float, nx: int, ny: int, step: float, *, stroke: Paint = "#CCCCCC",
             stroke_width: float = 0.7, outline: bool = True) -> None:
        inset = 0 if outline else 1
        cols = [(x + i*step, y, x + i*step, y + ny*step) for i in range(inset, nx + 1 - inset)]
        rows = [(x, y + i*step, x + nx*step, y + i*step) for i in range(inset, ny + 1 - inset)]
        self.lines(cols + rows, stroke=stroke, stroke_width=stroke_width)

    def iso_box(self, ix: float, iy: float, iz: float, dx: float, dy: float, dz: float, *,
                ox: float = 0, oy: float = 0, scale: float = 1.0, angle_deg: float = 30.0,
                z_scale: float = 1.0, top_fill: Paint = "#E2E8F0", left_fill: Paint = "#94A3B8",
                right_fill: Paint = "#CBD5E1", stroke: Paint = "none", stroke_width: float = 0.8,
                group_id: str | None = None) -> None:
        """Draw the two near walls first, then cap them with the top face."""
        def face(z: float) -> list[Point]:
            return [
                iso_project(x, y, z, ox=ox, oy=oy, scale=scale, angle_deg=angle_deg, z_scale=z_scale)
                for x, y in ((ix, iy), (ix + dx, iy), (ix + dx, iy + dy), (ix, iy + dy))
            ]

        top, base = face(iz + dz), face(iz)
        with self.group(group_id) if group_id else nullcontext():
            for i, color in [(3, left_fill), (1, right_fill)]:
                self.poly([top[i], top[2], base[2], base[i]], fill=color, stroke=stroke, stroke_width=stroke_width)
            self.poly(top, fill=top_fill, stroke=stroke, stroke_width=stroke_width)

    def iso_cylinder(self, cx: float, cy: float, rx: float, ry: float, height: float, *,
                     top_fill: Paint = "#E2E8F0", side_fill: Paint = "#94A3B8", stroke: Paint = "none",
                     stroke_width: float = 0.8, group_id: str | None = None) -> None:
        body = [("M", cx - rx, cy), ("L", cx - rx, cy + height),
                *arc_commands(cx, cy + height, rx, 180, 0, ry=ry, start=False), ("L", cx + rx, cy),
                *arc_commands(cx, cy, rx, 0, 180, ry=ry, start=False), ("Z",)]
        with self.group(group_id) if group_id else nullcontext():
            self.path(body, fill=side_fill, stroke=stroke, stroke_width=stroke_width)
            self.oval(cx, cy, rx, ry, fill=top_fill, stroke=stroke, stroke_width=stroke_width)

    def iso_slab(self, cx: float, cy: float, dx: float, dy: float, thickness: float, *, top_fill: Paint,
                 left_fill: Paint, right_fill: Paint, scale: float = 1.0, angle_deg: float = 30.0,
                 z_scale: float = 1.0, stroke: Paint = "none", stroke_width: float = 0.8,
                 group_id: str | None = None) -> None:
        """Center the top face at (cx, cy), with thickness extending down."""
        self.iso_box(-dx / 2, -dy / 2, -thickness, dx, dy, thickness, ox=cx, oy=cy,
                     scale=scale, angle_deg=angle_deg, z_scale=z_scale, top_fill=top_fill,
                     left_fill=left_fill, right_fill=right_fill, stroke=stroke,
                     stroke_width=stroke_width, group_id=group_id)

    def organic_poly(self, pts: Sequence[Point], *, jitter: float = 1.2, subdivisions: int = 4, seed: int = 42,
                     closed: bool = True, fill: Paint = "none", stroke: Paint = "none", stroke_width: float = 1,
                     elem_id: str | None = None) -> None:
        if subdivisions < 1 or len(pts) < 2:
            raise ValueError("Use two or more points and positive subdivisions")
        rng, points = random.Random(seed), []
        for (x, y), (u, v) in pairwise(chain(pts, pts[:1]) if closed else pts):
            points.append((x, y))
            angle = math.atan2(v - y, u - x)
            for i in range(1, subdivisions):
                t, offset = i / subdivisions, rng.uniform(-jitter, jitter)
                points.append((x + (u - x)*t - math.sin(angle)*offset, y + (v - y)*t + math.cos(angle)*offset))
        if not closed:
            points.append(pts[-1])
        self.poly(points, closed=closed, fill=fill, stroke=stroke, stroke_width=stroke_width, elem_id=elem_id)

    def _emit_sketch(self, fill_pts: Sequence[Point] | None, stroke_cmds: list[tuple], *,
                     fill: Paint, stroke: Paint, stroke_width: float, dash: Dash,
                     hachure: Paint | None, hachure_gap: float, hachure_angle: float,
                     hachure_width: float, cross_hatch: bool, roughness: float,
                     rng: random.Random, elem_id: str | None) -> None:
        has_fill = fill != "none" and fill_pts is not None
        has_hachure = hachure is not None and hachure != "none" and fill_pts is not None
        has_stroke = stroke != "none" and bool(stroke_cmds)
        parts = int(has_fill) + int(has_hachure) + int(has_stroke)
        with self.group(elem_id) if elem_id and parts > 1 else nullcontext():
            only_id = elem_id if parts == 1 else None
            if has_fill and fill_pts is not None:
                self.poly(fill_pts, closed=True, fill=fill, stroke="none", elem_id=only_id)
            if has_hachure and fill_pts is not None:
                h_cmds = _hachure_cmds(fill_pts, hachure_gap, hachure_angle, roughness, rng, cross_hatch=cross_hatch)
                if h_cmds:
                    self.path(h_cmds, stroke=hachure, stroke_width=hachure_width, elem_id=only_id)
            if has_stroke:
                self.path(stroke_cmds, stroke=stroke, stroke_width=stroke_width, dash=dash, elem_id=only_id)

    def sketch_line(self, pts: Sequence[Point], *, stroke: Paint = "#1E293B", stroke_width: float = 1.6,
                    roughness: float = 1.2, double_stroke: bool = True, dash: Dash = None,
                    seed: int = 42, elem_id: str | None = None) -> None:
        """Draw a hand-sketched polyline with deterministic bowed cubic strokes."""
        if len(pts) < 2 or roughness < 0:
            raise ValueError("Supply 2+ points and non-negative roughness")
        rng, passes = random.Random(seed), 2 if double_stroke else 1
        cmds: list[tuple] = []
        for p1, p2 in pairwise(pts):
            cmds.extend(_rough_segment(p1, p2, roughness, rng, passes=passes))
        self.path(cmds, stroke=stroke, stroke_width=stroke_width, dash=dash, elem_id=elem_id)

    def sketch_arrow(self, pts: Sequence[Point], *, stroke: Paint = "#1E293B", stroke_width: float = 1.6,
                     tip: float = 11, both: bool = False, roughness: float = 1.2,
                     double_stroke: bool = True, dash: Dash = None, seed: int = 42,
                     elem_id: str | None = None) -> None:
        """Draw a hand-sketched arrow with an open-V sketchy arrowhead."""
        if len(pts) < 2 or roughness < 0:
            raise ValueError("Supply 2+ points and non-negative roughness")
        rng, passes = random.Random(seed), 2 if double_stroke else 1
        cmds: list[tuple] = []
        for p1, p2 in pairwise(pts):
            cmds.extend(_rough_segment(p1, p2, roughness, rng, passes=passes))
        for i, j in [(-1, -2), (0, 1)] if both else [(-1, -2)]:
            (x, y), (u, v) = pts[i], pts[j]
            length = min(tip, math.dist(pts[i], pts[j]) * 0.6)
            base_ang = math.atan2(v - y, u - x)
            for delta in (-0.48, 0.48):
                wx = x + length * math.cos(base_ang + delta)
                wy = y + length * math.sin(base_ang + delta)
                cmds.extend(_rough_segment((wx, wy), (x, y), roughness * 0.8, rng, passes=passes))
        self.path(cmds, stroke=stroke, stroke_width=stroke_width, dash=dash, elem_id=elem_id)

    def sketch_poly(self, pts: Sequence[Point], *, fill: Paint = "none", stroke: Paint = "#1E293B",
                    stroke_width: float = 1.6, closed: bool = True, roughness: float = 1.2,
                    hachure: Paint | None = None, hachure_gap: float = 6.5, hachure_angle: float = -41,
                    hachure_width: float = 1.1, cross_hatch: bool = False, double_stroke: bool = True,
                    dash: Dash = None, seed: int = 42, elem_id: str | None = None) -> None:
        """Draw a hand-sketched polygon with optional solid fill and hachure/cross-hatch strokes."""
        if len(pts) < 2 or roughness < 0:
            raise ValueError("Supply 2+ points and non-negative roughness")
        rng, passes = random.Random(seed), 2 if double_stroke else 1
        edges = pairwise(chain(pts, pts[:1]) if closed else pts)
        cmds: list[tuple] = []
        for p1, p2 in edges:
            cmds.extend(_rough_segment(p1, p2, roughness, rng, passes=passes))
        self._emit_sketch(
            list(pts) if closed else None, cmds, fill=fill, stroke=stroke, stroke_width=stroke_width,
            dash=dash, hachure=hachure, hachure_gap=hachure_gap, hachure_angle=hachure_angle,
            hachure_width=hachure_width, cross_hatch=cross_hatch, roughness=roughness, rng=rng, elem_id=elem_id,
        )

    def sketch_rect(self, x: float, y: float, w: float, h: float, *, fill: Paint = "none",
                    stroke: Paint = "#1E293B", stroke_width: float = 1.6, rx: float = 0,
                    roughness: float = 1.2, hachure: Paint | None = None, hachure_gap: float = 6.5,
                    hachure_angle: float = -41, hachure_width: float = 1.1, cross_hatch: bool = False,
                    double_stroke: bool = True, dash: Dash = None, seed: int = 42,
                    elem_id: str | None = None) -> None:
        """Draw an Excalidraw-style hand-sketched rectangle (optionally rounded and hachure-filled)."""
        if w <= 0 or h <= 0 or roughness < 0:
            raise ValueError("Supply positive width/height and non-negative roughness")
        pts = _rounded_rect_pts(x, y, w, h, rx)
        self.sketch_poly(
            pts, fill=fill, stroke=stroke, stroke_width=stroke_width, closed=True, roughness=roughness,
            hachure=hachure, hachure_gap=hachure_gap, hachure_angle=hachure_angle, hachure_width=hachure_width,
            cross_hatch=cross_hatch, double_stroke=double_stroke, dash=dash, seed=seed, elem_id=elem_id,
        )

    def sketch_oval(self, cx: float, cy: float, rx: float, ry: float | None = None, *, fill: Paint = "none",
                    stroke: Paint = "#1E293B", stroke_width: float = 1.6, roughness: float = 1.2,
                    hachure: Paint | None = None, hachure_gap: float = 6.5, hachure_angle: float = -41,
                    hachure_width: float = 1.1, cross_hatch: bool = False, double_stroke: bool = True,
                    dash: Dash = None, seed: int = 42, elem_id: str | None = None) -> None:
        """Draw an Excalidraw-style hand-sketched circle or ellipse with optional hachure fill."""
        ry_val = rx if ry is None else ry
        if rx <= 0 or ry_val <= 0 or roughness < 0:
            raise ValueError("Supply positive radii and non-negative roughness")
        rng, passes = random.Random(seed), 2 if double_stroke else 1
        fill_pts = ellipse_pts(cx, cy, rx, ry_val, 0, 360, steps=36)[:-1]
        cmds = _rough_oval_cmds(cx, cy, rx, ry_val, roughness, rng, passes=passes)
        self._emit_sketch(
            fill_pts, cmds, fill=fill, stroke=stroke, stroke_width=stroke_width, dash=dash,
            hachure=hachure, hachure_gap=hachure_gap, hachure_angle=hachure_angle, hachure_width=hachure_width,
            cross_hatch=cross_hatch, roughness=roughness, rng=rng, elem_id=elem_id,
        )

    def _gradient(self, tag, grad_id, stops, **coords):
        gradient = ET.Element(tag, _attrs(id=grad_id, **coords))
        previous = 0
        for offset, color in stops:
            if not previous <= offset <= 1:
                raise ValueError("Use non-decreasing stop offsets in [0, 1]")
            ET.SubElement(gradient, "stop", _attrs(offset=offset) | _paint("stop", color))
            previous = offset
        if len(gradient) < 2:
            raise ValueError("Supply at least two gradient stops")
        self._defs.append(gradient)
        return f"url(#{grad_id})"

    def linear_gradient(self, grad_id: str, stops: Stops, *, angle: float = 0.0) -> str:
        x, y = polar(0, 0, 0.5, angle)
        return self._gradient("linearGradient", grad_id, stops, x1=0.5 - x, y1=0.5 - y, x2=0.5 + x, y2=0.5 + y)

    def radial_gradient(self, grad_id: str, stops: Stops, *, cx: float = 0.5, cy: float = 0.5, r: float = 0.5) -> str:
        return self._gradient("radialGradient", grad_id, stops, cx=cx, cy=cy, r=r)

    def text(self, content: str, x: float, y: float, *, size: float = 12, fill: Paint = "#111111",
             anchor: str = "start", bold: bool = False, font: str | None = None, elem_id: str | None = None) -> None:
        attrs = _attrs(id=elem_id, x=x, y=y, font_family=font or self.font_family, font_size=size,
                       text_anchor=anchor, font_weight="bold" if bold else "normal")
        node = ET.SubElement(self._parent, "text", attrs | _paint("fill", fill))
        node.text, *rest = content.split("\n")
        for line in rest:
            ET.SubElement(node, "tspan", _attrs(x=x, dy=size * 1.4)).text = line

    def to_xml(self) -> str:
        box = f"0 0 {_num(self.width)} {_num(self.height)}"
        svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox=box)
        if len(self._defs):
            svg.append(self._defs)
        svg.append(self._root)
        return ET.tostring(svg, encoding="unicode")

    def save(self, path: Path | str) -> dict:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_xml() + "\n", encoding="utf-8")
        groups = sum(1 for _ in self._root.iter("g"))
        return dict(path=str(path), root_id=self.root_id, width=self.width, height=self.height, groups=groups,
                    elements=sum(e.tag not in {"g", "tspan"} for e in self._root.iter()), defs=len(self._defs))


def describe() -> dict:
    """Expose call signatures without duplicating defaults."""
    def signature(fn):
        params = [p.replace(annotation=inspect.Parameter.empty) for p in inspect.signature(fn).parameters.values()
                  if p.name != "self"]
        return str(inspect.Signature(params))

    return {
        "Draft": "Draft" + signature(Draft),
        "primitives": {key: signature(getattr(Draft, key)) for key in vars(Draft) if not key.startswith("_")},
        "paint": "#RRGGBB, (#RRGGBB, opacity), none or url(#id). Stops: [(offset 0..1, solid paint), ...].",
        "geometry": "Clockwise degrees, +y down. SVG d or M/L/C/Q/Z tuples. Lines use point pairs. "
                    "Each lines()/dots() batch emits one compound <path> (one native PowerPoint shape).",
        "boolean": "Use rect/circle/ellipse/polygon/path/preset/text operands from shape_boolean_svg.py describe.",
        "preset": 'd.preset("homePlate",10,20,200,80,fill="#2563EB") returns text_rect '
                  '(x,y,w,h) or None. Parent-local axis-aligned bounds include frame-center rotation. '
                  'Check label fit against notches and holes.',
        "sketch": "Deterministic sketch_* strokes with optional hachure/cross_hatch fill.",
        "handoff": {"svg_components.json": {"components": {"part": {"file": "fragments/part.svg"}}},
                    "stub": '<g id="part" data-pptx-bounds="40 0 320 240" data-pptx-component="part" '
                            'data-pptx-component-x="40"/>',
                    "preview": "svg_draft.py preview <fragment.svg> -o <out.png> [--bg #HEX]",
                    "command": "svg_components.py expand <project>"},
    }


def _preview_svg(src: Path, bg: str | None) -> tuple[bytes, tuple[float, float]]:
    """Validate a standalone fragment and paint only the in-memory copy."""
    from svg_xml import SVG_NS, parse_expansion_svg, reject_boolean_stubs

    if src.suffix.lower() != ".svg" or not src.is_file():
        raise ValueError(f"Expected an existing regular .svg file: {src}")
    source = src.read_bytes()
    if b"<!DOCTYPE" in source or b"<!ENTITY" in source:
        raise ValueError("Use UTF-8 SVG without DTD or entity declarations")
    root = parse_expansion_svg(source)
    reject_boolean_stubs(root, source=src.name)
    x = y = 0.0
    view_box = root.get("viewBox")
    if view_box is not None:
        try:
            x, y, width, height = map(float, re.split(r"\s*,\s*|\s+", view_box.strip()))
        except ValueError as exc:
            raise ValueError("Supply four SVG viewBox numbers") from exc
        if not all(map(math.isfinite, (x, y, width, height))) or width <= 0 or height <= 0:
            raise ValueError("Use finite viewBox coordinates and positive width and height")
    # Explicit pixel dimensions set the viewport even for a small local viewBox.
    if view_box is None or ("width" in root.attrib and "height" in root.attrib):
        try:
            width, height = (float(root.get(key, "").strip().removesuffix("px")) for key in ("width", "height"))
        except ValueError as exc:
            if view_box is None:
                raise ValueError("Supply a viewBox or numeric SVG width and height") from exc
        if not all(math.isfinite(n) and n > 0 for n in (width, height)):
            raise ValueError("Use positive finite SVG dimensions")
    if bg is not None:
        if not _HEX_RE.fullmatch(bg):
            raise ValueError("Use --bg '#RRGGBB' for a solid background")
        tag = "rect" if root.tag == "svg" else f"{{{SVG_NS}}}rect"
        root.insert(0, ET.Element(tag, _attrs(x=x or None, y=y or None, width="100%", height="100%", fill=bg)))
        source = ET.tostring(root, encoding="utf-8")
    return source, (width, height)


def _render_png(source: bytes, out: Path, size: tuple[float, float], scale: float, bg: str | None) -> str:
    executable = shutil.which("rsvg-convert")
    if executable:
        # Also fill the raster surface where fractional edges only partly cover a pixel.
        command = [executable, "--zoom", str(scale)]
        if bg:
            command.extend(["--background-color", bg])
        try:
            result = subprocess.run([*command, "-o", str(out)], input=source, capture_output=True)
        except FileNotFoundError:
            pass  # The executable disappeared after lookup. Try CairoSVG.
        else:
            if result.returncode:
                detail = result.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"rsvg-convert failed: {detail or result.returncode}")
            return "rsvg-convert"

    try:
        import cairosvg
    except (ImportError, OSError) as exc:
        raise RuntimeError("Install rsvg-convert or cairosvg with Cairo to preview SVG fragments") from exc
    options = {"background_color": bg} if bg else {}
    if min(size) * scale <= 0.5:  # CairoSVG rounds a half pixel down to zero.
        options["output_width"], options["output_height"] = (max(1, round(n * scale)) for n in size)
    cairosvg.svg2png(bytestring=source, write_to=str(out), scale=scale, **options)
    return "cairosvg"


def _preview(src: Path, out: Path, bg: str | None, scale: float) -> dict:
    from svg_write_guard import reject_svg_symlinks

    if not 0.25 <= scale <= 8.0:
        raise ValueError("Use a finite --scale between 0.25 and 8.0")
    reject_svg_symlinks(src)
    reject_svg_symlinks(out)
    source, size = _preview_svg(src, bg)
    if out.suffix.lower() != ".png" or (out.exists() and out.samefile(src)):
        raise ValueError("Choose a separate .png output file")
    out.parent.mkdir(parents=True, exist_ok=True)
    # Publish only a fresh render and report the renderer's actual pixel dimensions.
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        png = Path(tmp) / "preview.png"
        renderer = _render_png(source, png, size, scale, bg)
        with png.open("rb") as stream:
            header = stream.read(24)
        if len(header) != 24 or not header.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
            raise ValueError(f"{renderer} produced an empty or invalid PNG")
        width, height = struct.unpack(">II", header[16:])
        png.replace(out)
    return dict(path=str(out), source=str(src), width=width, height=height, renderer=renderer)


def main(argv: list[str] | None = None) -> int:
    from console_encoding import configure_utf8_stdio

    configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Draft editable project-local SVG illustrations.")
    commands = parser.add_subparsers(dest="command", required=True)
    schema = commands.add_parser("describe", help="Print the Draft API and component handoff")
    schema.add_argument("--compact", action="store_true", help="Print compact JSON (the default)")
    preview = commands.add_parser("preview", help="Render a local SVG fragment to PNG")
    preview.add_argument("fragment", type=Path, help="Standalone UTF-8 .svg fragment")
    preview.add_argument("-o", "--output", required=True, type=Path, help="Output .png file")
    preview.add_argument("--bg", help="Solid #RRGGBB background (default: transparent)")
    preview.add_argument("--scale", type=float, default=2.0, help="Zoom from 0.25 to 8.0 (default: 2.0)")
    args = parser.parse_args(argv)
    try:
        if args.command == "preview":
            result = _preview(args.fragment, args.output, args.bg, args.scale)
        else:
            result = describe()
    except (OSError, ValueError, RuntimeError, ET.ParseError) as exc:
        print(f"svg_draft.py: {' '.join(str(exc).splitlines())}", file=sys.stderr)
        return 1
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
