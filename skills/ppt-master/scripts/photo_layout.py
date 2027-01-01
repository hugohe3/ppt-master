#!/usr/bin/env python3
"""PPT Master - Photo Windows

Compose upright native pictures in an existing Slide s. Supply project image filenames.

Usage:
    python3 scripts/svg_slide.py describe photo

Examples:
    # From a composition_recall.py --preview handle ("studio:307", "C077", "B485") or (catalog, page=N).
    study = s.study("studio:123")  # defaults to s.canvas; or s.study(catalog, page=page, frame=(64, 90, 1152, 544))
    targets = study.photos(files, ids=names, techniques=["shadow"])  # or group="views"; focals=[...], morph_staging=True
    # A study marked panorama takes one file for all its windows, with a shared focal.
    study = s.study("studio:380")
    views = study.photos("vista.jpg", group="vista", focal=(.55, .5))
    # Main pictures and texts follow reading order. Each has .key and .box.
    # Before placement, edit .box or .options on a picture. Use slots=[2, 1] for explicit numbers.
    # For --motion carousel, each dict has id, file or image, and optional focal or keep.
    state = s.study("studio:113").cycle(items, step=1, active_slot=6)  # five items, center is picture-6
    # Author copy from state.active. Match state.targets to state.ids and state.files in reading order.

    # Overview and independent details from one original. Use fractions by default.
    view = s.group("whole").photo_view((40, 80, 610, 540), "part.jpg")
    zoom = view.detail(s.group("inset"), (800, 120, 300, 300), (.2, .35, .12, .1),
                       circle=True, guide="#246288")

    # Optional native marks on a teaching illustration. State the geometry only once.
    def mark(g, box):
        g.line(box.x, box.cy, box.right, box.cy, stroke="#F64024", stroke_width=.12*box.h)
    patch = (300, 410, 120, 60)  # x, y, width, height in the source image
    view = s.group("product").photo_view((30, 80, 580, 560), "part.jpg",
                                        pixels=True, marks=[(patch, mark)])
    view.detail(s.group("zoom"), (730, 100, 330, 280), patch, padding=.5)

    # Compare two designs on one scene. A variant keeps the same crop, even for a close-up.
    def proposed(g, b):
        g.rect(*b, fill="#216959")
        g.text_box(b, "A", size=.42*b.h, color="#FFFFFF")
    blank = s.group("today").photo_view((48, 100, 560, 420), "yard.jpg")
    test = blank.variant(s.group("proposal"), (660, 100, 560, 420),
                         marks=[((.55, .38, .15, .28), proposed)])

    # Independent entrances. Use names as top-level animations.json group IDs.
    files = ["a.jpg", "b.jpg", "c.jpg", "d.jpg"]
    names = ["north", "east", "south", "west"]
    captions = ["North", "East", "South", "West"]
    targets = s.photo_groups(60, 90, 1160, 450, files, ids=names, layout="fan",
                             gap=16, labels=captions, border="#FFFFFF", border_width=3, backing="#FFFFFF",
                             filter=s.drop_shadow(), focals=[None, (.6, .5), None, None])  # morph_staging=True marks wholly off-canvas windows

    # Whole images of mixed shapes. Allow reordering only for unordered peers.
    frames = g.photos(60, 90, 1160, 470, files, layout="album", reorder=True)
    # Fill the frame with mixed formats, then cut one shared silhouette.
    g.photos(60, 90, 1160, 470, files, layout="poster", clip="arch", reorder=True)
    # Alternatives in one group g. Use one example per area.
    frames = g.photos(60, 90, 1160, 450, files, layout="slant", gap=14)
    frames = g.photos(0, 50, 1280, 620, files, layout="wall", gap=6, bend=.48)
    frames = g.photos(60, 90, 1160, 450, "vista.jpg", layout="wave", count=4)
    g.photo(60, 90, 540, 380, "a.jpg", focal=(.6, .5), clip="arch",
            overlay=s.scrim_fill(side="bottom", extent=.50))
    g.photo(640, 90, 540, 380, "b.jpg", fit="contain", anchor="top-left")

For g.photo, choose focal, keep OR an aspect-matched crop=(u,v,w,h).
With cover, keep=(x,y,w,h) protects a known rectangle in source fractions.
Optional avoid=(x,y,w,h) reserves a slide-space area for copy. For independent
windows use keeps=[box,None,...] to protect subjects from edges and labels.
If the subject cannot fit, change the frame or use contain. Use
unclipped contain for intact pictures. An overlay traces the silhouette.
For short names use labels= in source order (label_size=24, label_color
optional). Album and gallery place them below each photo. Other layouts
fit them inside with a native fade unless you supply your own overlay.
Check the fade against the subject. For custom text, each entry in
targets is a (group, box) pair. Use group.text_box or group.text.
view.point(x,y) and view.box(region) project source landmarks. For multiple
close-ups, call view.detail once per detail, always from the overview.
Coordinates refer to the file supplied to photo_view, after any trimming.
For a fixed selection use photo_view(..., crop=(x,y,w,h)) in those same
units. Use the complete original for detail. A variant repeats either view.
Native marks use the given source regions. In variant, omit marks to repeat
them, use marks=[] to remove them or supply the complete replacement list.
Scale strokes and text from the mapped box. Use guide for separated details
on the same slide. An unlinked detail can also appear on a later slide.
For an array, a list of files takes focals. One panorama takes count
(inferred from ids for s.photo_groups) and one focal. Optional backing
puts the shadow on a solid native shape cut to the same contour. Omit
backing for transparent artwork. On album, gallery, strip, steps and focus
try mount="print" for a paper margin or mount="stamp" for a perforated
edge. Both keep labels on the paper. For a single perforated photo use
clip="stamp". Use a mount only when paper fits the subject.
For an exhibit, see references/svg-effects.md on native effects= controls.
LibreOffice may omit perspective and reflections. Keep the flat layout
balanced and check PowerPoint before removing those effects.
Available layouts:
fan, bow, wave, wall (curved rows), fold, slant, strip, steps, focus, album, gallery, poster, seam (two pictures),
mosaic (supply normalized centers). Use album for aligned mixed formats
and gallery for equal picture areas. Both keep every edge and may leave
outer margins. Reserve caption_h=40 for a text_box under each photo at
(box.x,box.bottom,box.w,40). Omit focals and source_inset. Frames follow
the input sequence, even when reorder=True moves the pictures. Use source order for labels.
For a filled montage use poster with independent images. On cropped
layouts clip= takes a single shared outline across all windows. For
one continuous panorama use strip or slant with count. Each intersection
must leave one connected picture. Verify landmarks close to cut edges.
For printed margins on other layouts, source_inset=.04
ignores 4% at each source edge before fitting. Check narrow ends in preview.
For a fan, bend sets arc rise / frame height. Optional inner_ratio sets
inner span / outer span independently (e.g. bend=.38, inner_ratio=.72).
Geometry only: from photo_layout import photo_windows
    cells = photo_windows((60, 90, 1160, 450), 4, layout="fan", gap=12)
    x, y, w, h = cells[0].frame  # also .x, .y, .w, .h
Standalone project: python3 scripts/photo_layout_demo.py --help.
For details use --layout inspect and repeat --detail X Y W H in source fractions.
For a clickable overview use s.photo_groups(..., hrefs=["#slide-2",
"#slide-3", ...]) in source order. In the demo --tour adds linked pages
with intact originals and a way back to the overview.

Dependencies:
    Local SVG helpers and skia-pathops for closed contour bounds.
"""

from __future__ import annotations

import math
import sys
from bisect import bisect_left
from dataclasses import dataclass
from itertools import accumulate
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
    PathCommand,
    _intersection_commands,
    clip_contour_bounds,
    normalize_path_commands,
    parse_svg_path,
    path_commands_to_pathops,
    svg_path_to_absolute,
)

Frame = tuple[float, float, float, float]


def _interior_spans(frame, outline, lo, hi, *, vertical=False, avoid=None):
    """Project the complement of one band onto its long axis. Gaps fit the whole cross-section."""
    x, y, w, h = frame
    left, right = (y, y + h) if vertical else (x, x + w)
    holes = []
    if outline is not None:
        import pathops

        band = pathops.Path()
        band.moveTo(*((lo, left - 1) if vertical else (left - 1, lo)))
        for along, across in ((right + 1, lo), (right + 1, hi), (left - 1, hi)):
            band.lineTo(*((across, along) if vertical else (along, across)))
        band.close()
        try:
            outside = pathops.op(band, outline, pathops.PathOp.DIFFERENCE)
        except pathops.PathOpsError as exc:
            raise ValueError("Cannot resolve the interior of this picture window") from exc
        for u, v, a, b in (part.bounds for part in outside.contours):
            holes.append((v, b) if vertical else (u, a))
    if avoid is not None:
        u, v, a, b = avoid
        if vertical:
            u, v, a, b = v, u, b, a
        if v < hi and lo < v + b:
            holes.append((u, u + a))
    for start, stop in sorted(holes):
        if min(start, right) > left:
            yield left, min(start, right)
        left = max(left, stop)
    if left < right:
        yield left, right


def protected_crop(frame: Frame, size: Point, keep: Frame, *, contour=None,
                   avoid: Frame | None = None, inset: float = 0) -> Frame:
    """Pan an aspect-preserving cover crop so one source region survives the actual silhouette."""
    if (not all(type(v) in (int, float) and math.isfinite(v) for v in (*frame, *size))
            or min(*frame[2:], *size) <= 0):
        raise ValueError("Use a finite positive frame and picture size")
    if type(inset) not in (float, int) or not 0 <= inset < .5:
        raise ValueError("Use a source inset fraction in [0, 0.5)")
    if (not isinstance(keep, (tuple, list)) or len(keep) != 4
            or any(type(v) not in (float, int) or not math.isfinite(v) for v in keep)
            or min(keep[2:]) <= 0 or min(keep[:2]) < inset
            or max(keep[0] + keep[2], keep[1] + keep[3]) > 1 - inset + 1e-12):
        raise ValueError("Use keep=(x,y,w,h) in source fractions inside the untrimmed picture area")
    x, y, w, h = frame
    iw, ih = size
    # Cover fixes one axis completely. The other can slide continuously within the source.
    usable = 1 - 2 * inset
    scale = max(w / iw, h / ih) / usable
    displayed = (iw * scale, ih * scale)
    vertical = w * ih > h * iw
    along = int(vertical)
    across = 1 - along
    span = frame[along + 2]
    room = max(0, displayed[along] * usable - span)
    first = frame[along] + (keep[along] - inset) * displayed[along]
    length = keep[along + 2] * displayed[along]
    lo = frame[across] + (keep[across] - inset) * displayed[across]
    hi = lo + keep[across + 2] * displayed[across]
    outline = None
    if contour is not None:
        import pathops
        from svg_to_pptx.shape_boolean import _shape_commands

        outline = path_commands_to_pathops(_shape_commands(contour), pathops)
    choices = []
    center = frame[along] + (span - length) / 2
    for start, end in _interior_spans(frame, outline, lo, hi, vertical=vertical, avoid=avoid):
        lower, upper = max(first - room, start), min(first, end - length)
        if lower <= upper + 1e-7:
            choices.append(min(upper, max(lower, center)))
    if not choices:
        raise ValueError("Cannot preserve the keep region here. Move the caption, change the frame or use contain.")
    target = min(choices, key=lambda value: abs(value - center))
    origin = [inset, inset]
    origin[along] += min(room, max(0, first - target)) / displayed[along]
    u, v = origin
    return u, v, min(w / displayed[0], 1 - u), min(h / displayed[1], 1 - v)


@dataclass(frozen=True)
class PhotoWindow:
    """Pair a tight cover frame with an optional single closed slide-space path."""

    frame: Frame
    clip: str | None = None
    paper: Frame | None = None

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

    def caption_box(self, width: float, height: float, *, padding: float = 10) -> Frame:
        """Fit one horizontal label near the foot of the actual window, including curved edges."""
        if (not all(type(v) in (int, float) and math.isfinite(v) for v in (width, height, padding))
                or min(width, height) <= 0 or padding < 0):
            raise ValueError("Use positive label dimensions and nonnegative padding")
        need, depth = width + padding * 2, height + padding * 2
        if self.w >= need and self.h >= depth:
            if self.clip is None:
                return self.x + padding, self.y + self.h - padding - height, self.w - 2 * padding, height
            import pathops

            commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(self.clip)))
            outline = path_commands_to_pathops(commands, pathops)
            for step in range(33):
                bottom = self.y + self.h - (self.h - depth) * step / 64
                spans = _interior_spans(self.frame, outline, bottom - depth, bottom)
                span, x = max(((b - a, a) for a, b in spans), default=(0, 0))
                if span >= need:
                    return x + padding, bottom - depth + padding, span - 2 * padding, height
        raise ValueError("Caption does not fit this window. Shorten the label or use a wider layout.")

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


def stamp_outline(frame: Frame) -> str:
    """Draw four perforated edges as one closed contour with an integral pitch on each edge."""
    x, y, w, h = frame
    if min(w, h) <= 0 or not all(map(math.isfinite, frame)):
        raise ValueError("Use a positive finite stamp frame")
    pitch = min(18, max(6, min(w, h) / 16))
    parts = [f"M {_point(x, y)}"]
    for length, dx, dy in ((w, 1, 0), (h, 0, 1), (w, -1, 0), (h, 0, -1)):
        # Leave a solid bridge at the center for a seam between two pictures.
        count = min(160, max(2, 2 * round(length / (2 * pitch))))
        step = length / count
        radius = min(step / 4, pitch / 4, min(w, h) * .09)
        for i in range(count):
            mid = (i + .5) * step
            a = _point(x + (mid - radius) * dx, y + (mid - radius) * dy)
            b = _point(x + mid * dx - 2 * radius * dy, y + mid * dy + 2 * radius * dx)
            c = _point(x + (mid + radius) * dx, y + (mid + radius) * dy)
            parts.append(f"L {a} Q {b} {c}")
        x, y = x + length * dx, y + length * dy
        parts.append(f"L {_point(x, y)}")
    return " ".join(parts) + " Z"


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


def _wall(x, y, w, h, n, gap, bend):
    """Divide a single inward-curving surface into balanced rows of upright pictures."""
    rows = max(1, min(n // 2, round(math.sqrt(n * h / w))))
    cols, extra = divmod(n, rows)
    if gap * (cols + bool(extra) - 1) >= w or gap * (rows - 1) >= h * (1 - bend):
        raise ValueError("Reduce wall gap or bend to keep every window open")

    # At each x the wall contracts toward its midline. The quadratic control
    # ordinate for an interval [a, b] uses a*b in place of the endpoint square.
    def edge(level, inset, left, right):
        a, b = 2 * left / w - 1, 2 * right / w - 1
        mid = y + h / 2 + inset
        offset = h * (level / rows - .5)

        def point(dx, product):
            return _point(x + dx, mid + offset * (1 - bend + bend * product))

        return f"{point(left, a*a)} Q {point((left + right) / 2, a*b)} {point(right, b*b)}"

    for row in range(rows):
        count = cols + (row < extra)
        step = (w + gap) / count
        for col in range(count):
            left, right = col * step, (col + 1) * step - gap
            top = edge(row, gap * row / rows, left, right)
            bottom = edge(row + 1, gap * (row + 1 - rows) / rows, right, left)
            yield f"M {top} L {bottom} Z"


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


def _album(frame, aspects, gap, caption_h, layout):
    """Try justified rows and columns for whole prints or an edge-to-edge poster."""
    n = len(aspects)
    equal = layout == "gallery"
    best, score = None, -math.inf
    for across in (True, False):
        x, y, width, height = frame if across else (frame[1], frame[0], frame[3], frame[2])
        ratios = aspects if across else [1 / a for a in aspects]
        # A unit-area print of aspect r has width sqrt(r) and height 1/sqrt(r).
        widths = [math.sqrt(a) for a in ratios] if equal else ratios
        sums = list(accumulate(widths, initial=0.0))
        # A caption adds space below its row or inside its transposed column.
        inner, outer = (0, caption_h) if across else (caption_h, 0)
        capacity = math.ceil((width - inner) / (gap + inner)) if gap + inner else n
        for count in range(1, n + 1):
            available = height - (count - 1) * gap - count * outer
            if available <= 0:
                break
            if capacity * count < n:
                continue
            starts = [0]
            for i in range(1, count):
                # Place each break near the corresponding share of total natural width.
                target = sums[-1] * i / count
                low = max(starts[-1] + 1, n - (count - i) * capacity)
                high = min(starts[-1] + capacity, n - (count - i))
                split = bisect_left(sums, target, low, high)
                if split > low and target - sums[split - 1] <= sums[split] - target:
                    split -= 1
                starts.append(split)
            starts.append(n)
            rows = [(a, b, sum(widths[a:b]), (b - a - 1) * gap + (b - a) * inner)
                    for a, b in zip(starts, starts[1:])]
            if layout == "poster":
                # Fix each width from its source aspect at a natural row height.
                # A common height multiplier then fills the other dimension.
                # Every photo in this partition loses the same fraction to cover.
                natural = [(width - g) / k for _, _, k, g in rows]
                if min(natural) <= 0:
                    continue
                factor = available / sum(natural)
                sizes = [size * factor for size in natural]
                areas = [r * size * size * factor for (a, b, _, _), size in zip(rows, natural)
                         for r in ratios[a:b]]
                balance = n * n / (sum(areas) * sum(1 / area for area in areas))
                value = min(factor, 1 / factor) * math.sqrt(balance)
            elif equal:
                heights = [1 / min(widths[a:b]) for a, b, _, _ in rows]
                unit = min(available / sum(heights), min((width - g) / k for _, _, k, g in rows))
                if unit <= 0:
                    continue
                sizes = [h * unit for h in heights]
                value = unit * unit
            else:
                # Height of each row is (common width - gutters) / sum of its aspects.
                span = min(width, (available + sum(g / k for _, _, k, g in rows)) /
                           sum(1 / k for _, _, k, _ in rows))
                if any(span <= g for _, _, _, g in rows):
                    continue
                sizes = [(span - g) / k for _, _, k, g in rows]
                # Prefer a large harmonic mean of the areas. This penalizes tiny peers.
                value = n / sum(1 / (r * size * size) for (a, b, _, _), size in zip(rows, sizes)
                                for r in ratios[a:b])
            if value <= score:
                continue
            score, best = value, []
            top = y + (available - sum(sizes)) / 2
            for row, ((a, b, total, gutter), size) in enumerate(zip(rows, sizes)):
                factor = natural[row] if layout == "poster" else unit if equal else size
                left = x + (width - total * factor - gutter) / 2
                for ratio in widths[a:b]:
                    length = ratio * factor
                    extent = factor / ratio if equal else size
                    pos = top + (size - extent) / 2
                    bounds = (left, pos, length, extent) if across else (pos, left, extent, length)
                    best.append(PhotoWindow(bounds))
                    left += length + gap + inner
                top += size + gap + outer
    return score, tuple(best or ())


def _album_order(frame, aspects, gap, reorder, caption_h, layout):
    score, cells = _album(frame, aspects, gap, caption_h, layout)
    if reorder:
        # Keep captions and animations keyed to the input index even when moving a picture.
        order = sorted(range(len(aspects)), key=aspects.__getitem__)
        candidate, arranged = _album(frame, [aspects[i] for i in order], gap, caption_h, layout)
        if candidate > score * (1 + 1e-9):
            cells = tuple(cell for _, cell in sorted(zip(order, arranged)))
    if not cells:
        raise ValueError("Reduce the album gap to fit the source images")
    return cells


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
                  inner_ratio: float | None = None, aspects: Sequence[float] | None = None,
                  reorder: bool = False, caption_h: float = 0, mount: str | None = None) -> tuple[PhotoWindow, ...]:
    """Lay out pictures in source order. Mosaic centers are relative to the parent frame."""
    x, y, w, h = frame
    if (type(count) is not int or count < 2 or
            not all(type(v) in (float, int) and math.isfinite(v) for v in (*frame, gap)) or
            min(w, h) <= 0 or not 0 <= gap < w):
        raise ValueError("Use a finite positive frame, at least two windows and a gap in [0, width)")
    if mount is not None:
        if mount not in ("print", "stamp") or layout not in ("album", "gallery", "strip", "steps", "focus"):
            raise ValueError("Use a print or stamp mount with a rectangular layout")
        if type(caption_h) not in (float, int) or not 0 <= caption_h < h:
            raise ValueError("Use a nonnegative caption height smaller than the frame")
        # Intact layouts pack the prints, with room left around them for paper.
        # For prescribed slots, carve the image area out of the paper instead.
        pad = min(18, max(7, .06 * min(w / count, h)))
        intact = layout in ("album", "gallery")
        inner = (x + pad, y + pad, w - 2 * pad, h - 2 * pad)
        slots = photo_windows(inner if intact else frame, count, layout=layout,
                              gap=gap + 2 * pad if intact else gap, bend=bend, centers=centers,
                              inner_ratio=inner_ratio, aspects=aspects, reorder=reorder,
                              caption_h=caption_h if intact else 0)
        mounted = []
        for cell in slots:
            if intact:
                paper = (cell.x - pad, cell.y - pad, cell.w + 2 * pad, cell.h + 2 * pad + caption_h)
                mounted.append(PhotoWindow(cell.frame, paper=paper))
            else:
                image = (cell.x + pad, cell.y + pad, cell.w - 2 * pad, cell.h - 2 * pad - caption_h)
                if min(image[2:]) <= 0:
                    raise ValueError("Increase the window size to fit the paper and caption")
                mounted.append(PhotoWindow(image, paper=cell.frame))
        return tuple(mounted)
    if layout in ("album", "gallery", "poster"):
        if bend is not None or centers is not None or inner_ratio is not None:
            raise ValueError("Omit bend, centers and inner_ratio for aspect-based layouts")
        if (aspects is None or len(aspects) != count or
                any(type(a) not in (int, float) or not math.isfinite(a) or a <= 0 for a in aspects)):
            raise ValueError("Provide one finite positive aspect ratio (width/height) per photo")
        if layout == "poster" and caption_h:
            raise ValueError("Poster labels fit inside the pictures. Omit caption_h.")
        if type(caption_h) not in (float, int) or not math.isfinite(caption_h) or not 0 <= caption_h < h:
            raise ValueError("Use a nonnegative caption height smaller than the album")
        return _album_order(frame, aspects, gap, reorder, caption_h, layout)
    if aspects is not None or reorder or caption_h:
        raise ValueError("Supply aspects, reorder and caption_h only for album or gallery")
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
    elif layout == "wall":
        paths = _wall(*args)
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
        raise ValueError(f"Unknown photo layout {layout!r}. Choose fan, wave, bow, wall, slant, fold, "
                         "seam, mosaic, album, gallery, poster, focus, steps or strip")
    cells = []
    for path in paths:
        commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(path)))
        x0, y0, x1, y1 = clip_contour_bounds(commands, label=layout, min_area=1e-3)
        # Float32 path bounds can travel fractions of a pixel beyond a canvas edge.
        left, top = max(x0, x), max(y0, y)
        cells.append(PhotoWindow((left, top, min(x1, x+w)-left, min(y1, y+h)-top), path))
    return tuple(cells)


def clip_windows(windows: Sequence[PhotoWindow], contour) -> tuple[PhotoWindow, ...]:
    """Intersect a common outline with each cell, then re-fit the picture to the visible bounds."""
    import pathops
    from svg_to_pptx.shape_boolean import _shape_commands

    sheet = path_commands_to_pathops(_shape_commands(contour), pathops)
    edges = sheet.bounds

    def extend(value, axis):
        # Skia can bridge perforations when an outer tile edge is nearly
        # coincident with the sheet in float32. Let the sheet own this edge.
        if abs(value - edges[axis]) < .0005:
            return value - .01
        if abs(value - edges[axis + 2]) < .0005:
            return value + .01
        return value

    pieces = []
    for i, cell in enumerate(windows, 1):
        x, y, w, h = cell.frame
        if cell.paper is not None:
            raise ValueError("Cut the photos without paper mounts")
        path = cell.clip or _polygon([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])
        commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(path)))
        commands = [PathCommand(c.cmd, [extend(n, j % 2) for j, n in enumerate(c.args)]) for c in commands]
        tile = path_commands_to_pathops(commands, pathops)
        try:
            visible = pathops.op(sheet, tile, pathops.PathOp.INTERSECTION)
        except pathops.PathOpsError as exc:
            raise ValueError(f"Cannot cut picture {i} to the shared outline") from exc
        if not visible or abs(visible.area) < 1e-3 or sum(1 for _ in visible.contours) != 1:
            raise ValueError(f"The shared outline must leave one connected window for picture {i}")
        segments = _intersection_commands(visible, pathops)
        line = " ".join(" ".join((cmd.cmd, *(_num(a) for a in cmd.args))) for cmd in segments)
        a, b, c, d = visible.bounds
        left, top = max(a, x), max(b, y)
        pieces.append(PhotoWindow((left, top, min(c, x+w) - left, min(d, y+h) - top), line))
    return tuple(pieces)


def _rect_pathops(frame: Frame, pathops_mod):
    x, y, w, h = frame
    path = pathops_mod.Path()
    path.moveTo(x, y)
    path.lineTo(x + w, y)
    path.lineTo(x + w, y + h)
    path.lineTo(x, y + h)
    path.close()
    return path


def _clip_to_pathops(frame: Frame, clip: str | None, pathops_mod):
    """Convert a slide-space picture box and optional clip path/preset into a skia-pathops Path."""
    if clip is None:
        return _rect_pathops(frame, pathops_mod)
    if isinstance(clip, str) and clip.lstrip().startswith(("M", "m")):
        commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(clip)))
        return path_commands_to_pathops(commands, pathops_mod)
    from svg_slide import Rect, _contour
    from svg_to_pptx.shape_boolean import _shape_commands

    element = _contour(Rect(*frame), "framing", clip, None, 0)
    return path_commands_to_pathops(_shape_commands(element), pathops_mod)


def contour_intersects_rect(box: Frame, clip: str | None, rect: Frame) -> bool:
    """Test whether a clipped picture window actually intersects a reserved rectangle."""
    bx, by, bw, bh = box
    rx, ry, rw, rh = rect
    if not (rx < bx + bw and bx < rx + rw and ry < by + bh and by < ry + rh):
        return False
    if clip is None:
        return True
    try:
        import pathops
    except ImportError:
        return True
    try:
        outline = _clip_to_pathops(box, clip, pathops)
        target = _rect_pathops(rect, pathops)
        hit = pathops.op(outline, target, pathops.PathOp.INTERSECTION)
        return abs(hit.area) > 1e-3
    except (pathops.PathOpsError, ValueError):
        return True


def study_framing(
    boxes: Sequence[Frame],
    clips: Sequence[str | None],
    *,
    source_aspect: float | None = None,
) -> dict | None:
    """Compute compact objective framing metrics for one or more slide-space picture windows."""
    if not boxes:
        return None
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    ew, eh = x1 - x0, y1 - y0
    if ew <= 0 or eh <= 0:
        return None
    span_ar = round(ew / eh, 2)
    slot_ars = [round(b[2] / b[3], 2) for b in boxes if b[2] > 0 and b[3] > 0]
    coverage: float | None = None
    center: str | None = None
    try:
        import pathops
    except ImportError:
        pathops = None
    if pathops is not None:
        try:
            paths = [_clip_to_pathops(box, clip, pathops) for box, clip in zip(boxes, clips)]
            if len(paths) > 1:
                builder = pathops.OpBuilder()
                for p in paths:
                    builder.add(p, pathops.PathOp.UNION)
                union_path = builder.resolve()
            else:
                union_path = paths[0]
            coverage = round(min(1.0, max(0.0, abs(union_path.area) / (ew * eh))), 2)
            cx, cy = x0 + ew / 2.0, y0 + eh / 2.0
            center = "open" if union_path.contains((cx, cy)) else "gap"
        except (pathops.PathOpsError, ValueError):
            coverage = None
            center = None
    out: dict = {
        "windows": len(boxes),
        "span_ar": span_ar,
    }
    if coverage is not None:
        out["coverage"] = coverage
    if center is not None:
        out["center"] = center
    if len(boxes) > 1 and slot_ars:
        out["slot_ar"] = [min(slot_ars), max(slot_ars)]
    if source_aspect is not None and math.isfinite(source_aspect) and source_aspect > 0:
        span_exact = ew / eh
        if abs(source_aspect - span_exact) / max(source_aspect, span_exact) <= 0.03:
            out["pan_axis"] = "none"
        else:
            out["pan_axis"] = "x" if source_aspect > span_exact else "y"
    return out
