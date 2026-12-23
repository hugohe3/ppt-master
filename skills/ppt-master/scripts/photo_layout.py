#!/usr/bin/env python3
"""PPT Master - Photo Windows

Compose upright native pictures in an existing Slide s. Supply project image filenames.

Usage:
    python3 scripts/svg_slide.py describe photo

Examples:
    # Independent entrances. Use names as top-level animations.json group IDs.
    files = ["a.jpg", "b.jpg", "c.jpg", "d.jpg"]
    names = ["north", "east", "south", "west"]
    captions = ["North", "East", "South", "West"]
    targets = s.photo_groups(60, 90, 1160, 450, files, ids=names, layout="fan",
                             gap=14, border="#FFFFFF", border_width=3, backing="#FFFFFF",
                             filter=s.drop_shadow(), focals=[None, (.6, .5), None, None])
    for (group, box), caption in zip(targets, captions):
        group.text_box((box.x, 560, box.w, 80), caption, size=26)

    # Alternatives in one group g. Use one example per area.
    frames = g.photos(60, 90, 1160, 450, files, layout="slant", gap=14)
    frames = g.photos(60, 90, 1160, 450, "vista.jpg", layout="wave", count=4)
    g.photo(60, 90, 540, 380, "a.jpg", fit="cover", focal=(.6, .5), clip="arch")
    g.photo(640, 90, 540, 380, "b.jpg", fit="contain", anchor="top-left")

For g.photo, choose focal OR an aspect-matched crop=(u,v,w,h). Use
unclipped contain for intact pictures. Labels use g.text_box or g.text
with align="middle" and x at center. Text color takes #RRGGBB.
For an array, a list of files takes focals. One panorama takes count
(inferred from ids for s.photo_groups) and one focal. Optional backing
puts the shadow on a solid native shape cut to the same contour. Omit
backing for transparent artwork. Available layouts:
fan, bow, wave, fold, slant, strip, steps, focus, seam (two pictures),
mosaic (supply normalized centers). For printed margins, source_inset=.04
ignores 4% at each source edge before fitting. Check narrow ends in preview.
For a fan, bend sets arc rise / frame height. Optional inner_ratio sets
inner span / outer span independently (e.g. bend=.38, inner_ratio=.72).
Geometry only: from photo_layout import photo_windows
    cells = photo_windows((60, 90, 1160, 450), 4, layout="fan", gap=12)
    x, y, w, h = cells[0].frame  # also .x, .y, .w, .h
Standalone project: python3 scripts/photo_layout_demo.py --help.

Dependencies:
    Local SVG helpers and skia-pathops for closed contour bounds.
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from typing import Sequence

if __name__ == "__main__":
    from console_encoding import configure_utf8_stdio

    configure_utf8_stdio()
    if any(arg in {"-h", "--help", "help"} for arg in sys.argv[1:]):
        print(__doc__)
        raise SystemExit(0)
    print("Use Group.photos in your slide or run photo_layout_demo.py --help.", file=sys.stderr)
    raise SystemExit(2)

from svg_draft import Point, _num
from svg_to_pptx.drawingml.paths import (
    clip_contour_bounds,
    normalize_path_commands,
    parse_svg_path,
    svg_path_to_absolute,
)

Frame = tuple[float, float, float, float]


@dataclass(frozen=True)
class PhotoWindow:
    """Pair a tight cover frame with an optional single closed slide-space path."""

    frame: Frame
    clip: str | None = None

    @property
    def x(self) -> float:
        return self.frame[0]

    @property
    def y(self) -> float:
        return self.frame[1]

    @property
    def w(self) -> float:
        return self.frame[2]

    @property
    def h(self) -> float:
        return self.frame[3]

    def source_crop(self, parent: Frame, size: Point, focal: Point, *, inset: float = 0) -> Frame:
        """Map a window to its cover-fitted source, preserving gutters and optional margins."""
        if type(inset) not in (float, int) or not 0 <= inset < 0.5:
            raise ValueError("Use a source inset fraction in [0, 0.5)")
        px, py, pw, ph = parent
        x, y, w, h = self.frame
        iw, ih = size
        scale = max(pw / iw, ph / ih)
        cuts = []
        for start, length, total, image, focus in (
            (x - px, w, pw, iw * scale, focal[0]),
            (y - py, h, ph, ih * scale, focal[1]),
        ):
            offset = (image - total) * focus
            lo = max(0, (start + offset) / image)
            hi = min(1, (start + length + offset) / image)
            # Keep the same aspect ratio by shrinking both normalized axes equally.
            cuts.append((inset + lo * (1 - 2 * inset), (hi - lo) * (1 - 2 * inset)))
        return cuts[0][0], cuts[1][0], cuts[0][1], cuts[1][1]


def _point(x, y):
    return f"{_num(x)} {_num(y)}"


def _polygon(points):
    return "M " + " L ".join(_point(*point) for point in points) + " Z"


def _fan(x, y, w, h, n, gap, bend, inner_ratio):
    # Offset both sides of each radial cut by gap/2 along its physical normal.
    # In ellipse coordinates the intersection angle changes by asin(offset/r).
    # The outside corner is bend*h below the crown. Scale that radius so its
    # endpoint falls at the bottom of the frame. Keep the original default.
    ry = 1.7 * h if inner_ratio is None else h * (1 - inner_ratio * bend) / (1 - inner_ratio)
    sweep = math.acos(1 - bend * h / ry) if inner_ratio is None else 2 * math.asin(math.sqrt(bend * h / (2 * ry)))
    rx = w / (2 * math.sin(sweep))
    inner = (ry - h) / (ry * math.cos(sweep))
    cx, cy = x + w / 2, y + ry

    def edge(index, side, radius):
        angle = sweep * (2 * index / n - 1)
        if 0 < index < n:
            normal = math.hypot(math.cos(angle) / rx, math.sin(angle) / ry)
            shift = gap * normal / (2 * radius)
            if shift >= 1:
                raise ValueError("Reduce fan gap or use fewer photos")
            angle += side * math.asin(shift)
        return angle, _point(cx + radius * rx * math.sin(angle), cy - radius * ry * math.cos(angle))

    for i in range(n):
        a, start = edge(i, 1, 1)
        b, end = edge(i + 1, -1, 1)
        c, back = edge(i + 1, -1, inner)
        d, finish = edge(i, 1, inner)
        if a >= b or d >= c:
            raise ValueError("Reduce fan gap or use fewer photos")
        yield (f"M {start} A {_point(rx, ry)} 0 0 1 {end} L {back} "
               f"A {_point(inner * rx, inner * ry)} 0 0 0 {finish} Z")


def _ribbon(x, y, w, h, n, gap, bend, wave):
    # A single quadratic bow or cubic wave. Hermite subdivision keeps all
    # endpoints and tangents on the same curve, even across missing gutters.
    depth = h * bend
    band = h - depth

    def shape(t):
        if wave:
            k = 6 * math.sqrt(3)
            return .5 + k * t * (1 - t) * (t - .5), k * (3 * t * (1 - t) - .5)
        return 4 * t * (1 - t), 4 - 8 * t

    step = (w + gap) / n
    for i in range(n):
        left = i * step
        right = (i + 1) * step - gap
        a, da = shape(left / w)
        b, db = shape(right / w)
        dx = (right - left) / 3
        p = [(x + left, y + depth * a), (x + left + dx, y + depth * (a + da * dx / w)),
             (x + right - dx, y + depth * (b - db * dx / w)), (x + right, y + depth * b)]
        u, v, s, t = (_point(*pair) for pair in p)
        j, k, m, l = (_point(px, py + band) for px, py in reversed(p))
        yield f"M {u} C {v} {s} {t} L {j} C {k} {m} {l} Z"


def _panels(x, y, w, h, n, gap, bend, fold):
    step = w / n
    dx = step * bend
    inset = gap * math.hypot(1, dx / h) / 2

    def edge(i, side):
        if i in (0, n):
            return (x + i * step,) * 2
        mid = x + i * step + side * inset
        half = dx / 2 if not fold or i % 2 else -dx / 2
        return mid + half, mid - half

    for i in range(n):
        a, d = edge(i, 1)
        b, c = edge(i + 1, -1)
        if min(b - a, c - d) <= 0:
            raise ValueError("Reduce panel bend or gap to keep both ends open")
        yield _polygon([(a, y), (b, y), (c, y + h), (d, y + h)])


def _seam(x, y, w, h, gap, bend):
    # Reverse the shared cubic on the second photo.
    dx = (w - gap) * bend / 2
    mid = x + (w - gap) / 2
    curve = [(mid, y), (mid - dx, y + h / 3), (mid + dx, y + 2 * h / 3), (mid, y + h)]
    a, b, c, d = (_point(*p) for p in curve)
    yield f"M {_point(x, y)} L {a} C {b} {c} {d} L {_point(x, y+h)} Z"
    a, b, c, d = (_point(px + gap, py) for px, py in reversed(curve))
    yield f"M {_point(x+w, y+h)} L {a} C {b} {c} {d} L {_point(x+w, y)} Z"


def _mosaic(x, y, w, h, centers, gap):
    # Clip the field to the near half-plane of each perpendicular bisector.
    seeds = [(x + w * u, y + h * v) for u, v in centers]
    for i, (ax, ay) in enumerate(seeds):
        cell = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        for j, (bx, by) in enumerate(seeds):
            if i == j:
                continue
            dx, dy = bx - ax, by - ay
            distance = math.hypot(dx, dy)
            if distance <= gap:
                raise ValueError("Separate mosaic centers by more than the gap")
            limit = distance * (distance - gap) / 2
            scores = [(px - ax) * dx + (py - ay) * dy - limit for px, py in cell]
            clipped = []
            for k, (px, py) in enumerate(cell):
                prev, here = scores[k - 1], scores[k]
                if (here < 0 < prev) or (prev < 0 < here):
                    t = here / (here - prev)
                    qx, qy = cell[k - 1]
                    clipped.append((px + t * (qx - px), py + t * (qy - py)))
                if here <= 0:
                    clipped.append((px, py))
            cell = clipped
        yield _polygon(cell)


def _rectangles(x, y, w, h, n, gap, bend, layout):
    if layout == "focus":
        # Keep one hero and balance the remaining columns, including odd tails.
        main = (w - gap) * bend
        yield PhotoWindow((x, y, main, h))
        columns = math.ceil(math.sqrt((n - 1) * (w - main - gap) / h))
        columns = min(n - 1, columns)
        width = (w - main) / columns - gap
        base, extra = divmod(n - 1, columns)
        for col in range(columns):
            rows = base + int(col < extra)
            height = (h + gap) / rows - gap
            for row in range(rows):
                yield PhotoWindow((x + main + gap + col * (width + gap),
                                   y + row * (height + gap), width, height))
        return
    width = (w + gap) / n - gap
    for i in range(n):
        dy = h * bend * (1 - i / (n - 1)) if layout == "steps" else 0
        yield PhotoWindow((x + i * (width + gap), y + dy, width, h - dy))


def photo_windows(frame: Frame, count: int, *, layout: str, gap: float = 8,
                  bend: float | None = None, centers: Sequence[Point] | None = None,
                  inner_ratio: float | None = None) -> tuple[PhotoWindow, ...]:
    """Lay out pictures in source order. Mosaic centers are relative to the parent frame."""
    x, y, w, h = frame
    if (type(count) is not int or count < 2 or
            not all(type(v) in (float, int) and math.isfinite(v) for v in (*frame, gap)) or
            min(w, h) <= 0 or not 0 <= gap < w):
        raise ValueError("Use a finite positive frame, at least two windows and a gap in [0, width)")
    if layout != "mosaic" and centers is not None:
        raise ValueError("Use centers only with layout='mosaic'")
    if inner_ratio is not None and (layout != "fan" or type(inner_ratio) not in (int, float)
                                    or not 0 < inner_ratio < 1):
        raise ValueError("Use inner_ratio in (0, 1) only with layout='fan'")
    if bend is not None and layout in ("strip", "mosaic"):
        raise ValueError("Omit bend on strip and mosaic layouts")
    if bend is None:
        bend = .56 if layout == "focus" else .36
    if type(bend) not in (int, float) or not 0 < bend < 1:
        raise ValueError("Use a bend fraction between 0 and 1")
    args = (x, y, w, h, count, gap, bend)
    if layout in ("strip", "steps", "focus"):
        cells = tuple(_rectangles(*args, layout))
        if any(min(cell.frame[2:]) <= 0 for cell in cells):
            raise ValueError("Reduce gap or use fewer pictures in the frame")
        return cells
    if layout == "fan":
        paths = _fan(*args, inner_ratio)
    elif layout in ("wave", "bow"):
        if gap * (count - 1) >= w:
            raise ValueError("Reduce ribbon gap or use fewer pictures")
        paths = _ribbon(*args, wave=layout == "wave")
    elif layout in ("slant", "fold"):
        paths = _panels(*args, fold=layout == "fold")
    elif layout == "seam":
        if count != 2:
            raise ValueError("Use exactly two windows for a curved seam")
        paths = _seam(x, y, w, h, gap, bend)
    elif layout == "mosaic":
        if centers is None or len(centers) != count or any(
                len(p) != 2 or any(type(t) not in (int, float) or not 0 <= t <= 1 for t in p)
                for p in centers):
            raise ValueError("Supply one normalized (x, y) center per mosaic image")
        paths = _mosaic(x, y, w, h, centers, gap)
    else:
        raise ValueError(f"Unknown photo layout {layout!r}. Choose fan, wave, bow, slant, fold, "
                         "seam, mosaic, focus, steps or strip")
    cells = []
    for path in paths:
        commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(path)))
        x0, y0, x1, y1 = clip_contour_bounds(commands, label=layout, min_area=1e-3)
        # Float32 path bounds can travel fractions of a pixel beyond a canvas edge.
        left, top = max(x0, x), max(y0, y)
        cells.append(PhotoWindow((left, top, min(x1, x+w)-left, min(y1, y+h)-top), path))
    return tuple(cells)
