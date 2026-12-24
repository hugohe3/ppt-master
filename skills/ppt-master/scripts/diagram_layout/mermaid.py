#!/usr/bin/env python3
"""PPT Master - Native Mermaid diagram layout

Measure in font-relative units, fit once, then emit page-space Office presets.
Usage:
    Import build from diagram_layout.mermaid.
Examples:
    python3 scripts/mermaid_to_svg.py render --input diagram.mmd
Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from pptx_to_svg.preset_authoring import render_preset_shape_fragment
from svg_to_pptx.drawingml.connectors import connection_sites, resolve_connector_targets
from text_measure import wrap_text
from visualization_layout.spec import LayoutError

from .colors import tint_toward
from .dagre_flow import ordered_layers
from .geometry import centered, connector_geometry, segment_crosses_box
from .mermaid_parser import MESSAGES, color, parse
from .spec import Box


THEME = {
    "surface": "#FFFFFF", "card_fill": "#FFFFFF", "accent": "#2359C4", "secondary": "#007869",
    "text": "#162C49", "muted": "#526C89", "border": "#9CB4CF",
    "font_family": "Arial, Microsoft YaHei, sans-serif", "font_size": 20,
}
_SMALL = 0.82


@dataclass
class Caption:
    lines: list[str]
    w: float
    h: float
    size: float
    bold: bool
    paragraph_starts: frozenset[int] = frozenset()


def _caption(raw, family, size=1, bold=True, limit=12):
    lines, widths = [], []
    starts = set()
    for paragraph in raw.splitlines():
        if lines:
            starts.add(len(lines))
        parts, lengths, _ = wrap_text(paragraph, size=size * 20, max_width=limit * 20,
                                      family=family, weight="bold" if bold else "normal")
        lines.extend(parts)
        widths.extend(lengths)
    return Caption(lines, max(widths, default=0) / 20, len(lines) * size * 1.23, size, bold,
                   paragraph_starts=frozenset(starts))


def _center(box):
    return box.x + box.w / 2, box.y + box.h / 2


class _Canvas:
    def __init__(self, key, frame, theme):
        self.frame = frame
        self.theme = theme
        self.key = key
        self.group = ET.Element("g", {"id": key, "data-pptx-bounds": " ".join(map(fmt, frame)),
                                      "font-family": theme["font_family"]})
        self.defs = ET.SubElement(self.group, "defs")
        self.count = 0
        self.scale = theme["font_size"]
        self.origin = (0, 0)

    def fit(self, w, h):
        minimum = min(12, self.scale)
        error = LayoutError("Enlarge the frame or split the diagram", w * minimum, h * minimum)
        self.minimum = error.min_required
        self.scale = min(self.scale, self.frame.w / w, self.frame.h / h)
        if self.scale < minimum - 1e-7:
            raise error
        return self.frame.w / self.scale, self.frame.h / self.scale

    def place(self, width, height):
        self.origin = centered(self.frame, width * self.scale, height * self.scale)[:2]

    def point(self, x, y):
        return (self.origin[0] + x * self.scale, self.origin[1] + y * self.scale)

    def label(self, caption, x, y, ink, *, left=False):
        x, y = self.point(x, y - caption.h / 2 + caption.size * .96)
        text = ET.SubElement(self.group, "text", x=fmt(x), y=fmt(y), fill=ink)
        text.set("font-size", fmt(caption.size * self.scale))
        if caption.bold:
            text.set("font-weight", "bold")
        if not left:
            text.set("text-anchor", "middle")
        if caption.paragraph_starts:
            # The measured caption includes headroom and excludes the node's sloping sides.
            text.set("data-pptx-reflow-width", fmt(caption.w * self.scale))
        text.text = caption.lines[0]
        for index, line in enumerate(caption.lines[1:], 1):
            span = ET.SubElement(text, "tspan", x=fmt(x), dy=fmt(1.23 * caption.size * self.scale))
            if index in caption.paragraph_starts:
                span.set("data-paragraph-soft-break", "0")
                span.set("data-paragraph-line-break", "1")
            span.text = line

    def shape(self, preset, box, fill, stroke="none", *, name=None, alpha=None):
        self.count += 1
        style = {"fill": fill, "stroke": stroke}
        if stroke != "none":
            style["stroke-width"] = "1.6"
        if alpha:
            style["fill-opacity"] = alpha
        frame = (*self.point(box.x, box.y), box.w * self.scale, box.h * self.scale)
        element = ET.fromstring(render_preset_shape_fragment(
            preset, frame, element_id=f"{self.key}--s{self.count}", style=style, name=name))
        self.group.append(element)
        return element

    def port(self, shape, side):
        x, y, w, h = map(float, shape.get("data-pptx-frame").split())
        target = x + (.5 + side[0] / 2) * w, y + (.5 + side[1] / 2) * h
        index, point = min(enumerate(connection_sites(shape)), key=lambda pair: math.dist(pair[1], target))
        return point, (shape.get("id"), index)

    def marker(self):
        key = self.key + "--arrow"
        if not len(self.defs):
            marker = ET.SubElement(self.defs, "marker", id=key, orient="auto-start-reverse",
                                   markerWidth="4", markerHeight="4", refX="4", refY="2")
            ET.SubElement(marker, "path", d="M 0 0 L 4 2 L 0 4 Z", fill=self.theme["muted"])
        return f"url(#{key})"

    def connect(self, start, end, kind, bends=(), *, sequence=False):
        self.count += 1
        style = {"fill": "none", "stroke": self.theme["muted"], "stroke-width": "4" if kind == "==>" else "2"}
        if kind in (("-->>", "-->", "--x", "life") if sequence else ("-.->", "-.-")):
            style["stroke-dasharray"] = "6 5"
        if kind == "life":
            style.update({"stroke": self.theme["border"], "stroke-width": "1.4"})
        if kind in (("->>", "-->>") if sequence else ("-->", "-.->", "==>", "<-->")):
            style["marker-end"] = self.marker()
        if kind == "<-->":
            style["marker-start"] = self.marker()
        route = [start[0], *bends, end[0]]
        preset, frame, matrix, guides = connector_geometry(route)
        element = ET.fromstring(render_preset_shape_fragment(
            preset, frame, object_kind="connector", element_id=f"{self.key}--c{self.count}",
            adjustments=guides, style=style, start_target=start[1], end_target=end[1]))
        element.set("transform", "matrix(" + " ".join(map(fmt, matrix)) + ")")
        self.group.append(element)
        return route


def _ranks(keys, links):
    """Peel sources, breaking cycles in declaration order for stable return edges."""
    parents = {key: set() for key in keys}
    for a, b in links:
        parents[b].add(a)
    depths = {}
    while parents:
        ready = [k for k, p in parents.items() if p <= depths.keys()] or [next(iter(parents))]
        for key in ready:
            depths[key] = max((depths[p] + 1 for p in parents.pop(key) if p in depths), default=0)
    return ordered_layers(depths, links)


def _node_size(node, title):
    if not title.lines:
        return 1.16, 1.16
    w, h = max(4.6, title.w + 1.7), max(2.7, title.h + 1.2)
    if node.shape == "diamond":
        return max(w, 2 * title.w + 1.2), max(3.8, 2 * title.h + 1)
    if node.shape in ("ellipse", "hexagon", "parallelogram", "flowChartTerminator", "flowChartPredefinedProcess"):
        w = max(w, title.w * 1.4 + 1.5)
    if node.shape in ("can", "ellipse"):
        h += .7
    return w, h


def _flow(canvas, d):
    theme = canvas.theme
    family = theme["font_family"]
    titles = {k: _caption(n.label, family, _SMALL if n.shape == "group" else 1) for k, n in d.nodes.items()}
    labels = {i: _caption(e.label, family, _SMALL, False, 9) for i, e in enumerate(d.edges) if e.label}
    incoming = Counter(e.b for e in d.edges)
    outgoing = Counter(e.a for e in d.edges)
    horizontal = d.direction in ("LR", "RL")
    reverse = d.direction in ("RL", "BT")
    children = defaultdict(list)
    for key, node in d.nodes.items():
        children[node.parent].append(key)

    def axes(a, b):
        return (a, b) if horizontal else (b, a)

    def arrange(parent, extra=(0, 0)):
        # Contract each complete child cluster before ranking its siblings.
        sizes, nested, owners = {}, {}, {}
        for k in children[parent]:
            if children[k]:
                w, h, nested[k] = arrange(k)
            else:
                w, h = _node_size(d.nodes[k], titles[k])
                nested[k] = {}
            sizes[k] = axes(w, h)
            owners[k] = k
            owners.update(dict.fromkeys(nested[k], k))
        links = {i: (owners[e.a], owners[e.b]) for i, e in enumerate(d.edges)
                 if e.a in owners and e.b in owners and owners[e.a] != owners[e.b]}
        levels = _ranks(sizes, list(links.values()))
        if reverse:
            levels.reverse()
        rank = {k: i for i, level in enumerate(levels) for k in level}
        gaps = [2.3] * (len(levels) - 1)
        for i, (a, b) in links.items():
            if i in labels and rank[a] != rank[b]:
                j = min(rank[a], rank[b])
                edge = d.edges[i]
                branch = outgoing[edge.a] > 1 or incoming[edge.b] > 1
                clearance = (2.5 if horizontal else 1.6) + (1.3 if branch else 0)
                gaps[j] = max(gaps[j], axes(labels[i].w, labels[i].h)[0] + clearance)
        lengths = [max(sizes[k][0] for k in level) for level in levels]
        spans = [sum(sizes[k][1] for k in level) + (len(level) - 1) * 1.45 for level in levels]
        along = sum(lengths) + sum(gaps)
        across = max(spans)
        if not horizontal:
            across = max([across] + [labels[i].w + 1 for i in links if i in labels])
        surplus, lateral = axes(*extra)
        stretch = min(4, surplus / max(1, len(gaps)))
        along += stretch * len(gaps)
        across += min(lateral, max(map(len, levels)) * 2.5)
        w, h = axes(along, across)
        dx = dy = 0
        if parent:
            dx, dy = max(.95, (titles[parent].w + 1.9 - w) / 2), titles[parent].h + 1.3
            w, h = w + 2 * dx, h + dy + .95
        boxes = {}
        u = 0
        for j, level in enumerate(levels):
            pitch = min(2.8, (across - spans[j]) / max(1, len(level)))
            v = (across - spans[j] - pitch * (len(level) - 1)) / 2
            for k in level:
                length, span = sizes[k]
                x, y = axes(u + (lengths[j] - length) / 2, v)
                box = Box(x + dx, y + dy, *axes(length, span))
                boxes[k] = box
                for key, inner in nested[k].items():
                    boxes[key] = inner._replace(x=inner.x + box.x, y=inner.y + box.y)
                v += span + 1.45 + pitch
            if j < len(gaps):
                u += lengths[j] + gaps[j] + stretch
        return w, h, boxes

    w, h, boxes = arrange("")
    if len(boxes) != len(d.nodes):
        raise ValueError("invalid recursive group membership")
    # Keep a return lane outside intervening ranks for cycles and long jumps.
    def blocked(a, b):
        segment = (_center(boxes[a]), _center(boxes[b]))
        return any(k not in (a, b) and d.nodes[k].parent not in (a, b)
                   and not children[k] and segment_crosses_box(segment, box, .1)
                   for k, box in boxes.items())

    def crossings(edge, sign):
        count = 0
        for key in (edge.a, edge.b):
            start = _center(boxes[key])
            along, _ = axes(*start)
            end = axes(along, axes(w, h)[1] if sign > 0 else 0)
            count += sum(segment_crosses_box((start, end), box, .1) for k, box in boxes.items()
                         if k != key and not children[k])
        return count

    bypass, pairs = {}, set()
    margins = {1: 0, -1: 0}
    for i, edge in enumerate(d.edges):
        pair = frozenset((edge.a, edge.b))
        if pair in pairs or blocked(edge.a, edge.b):
            breadth = axes(labels[i].w, labels[i].h)[1] if i in labels else 0
            side = min(margins, key=lambda sign: (crossings(edge, sign), margins[sign]))
            bypass[i] = side, margins[side] + 1 + breadth / 2
            margins[side] += 2 + breadth
        pairs.add(pair)
    mx, my = axes(0, sum(margins.values()))
    width, height = canvas.fit(w + mx + .6, h + my + .6)
    w, h, boxes = arrange("", (max(0, width - w - mx - .6), max(0, height - h - my - .6)))
    canvas.place(w + mx, h + my)
    canvas.origin = canvas.point(*axes(0, margins[-1]))
    shapes, obstacles = {}, []
    for key, box in boxes.items():
        node, title = d.nodes[key], titles[key]
        if children[key]:
            ink = theme["secondary"]
            fill = tint_toward(ink, theme["surface"], .94)
            shapes[key] = canvas.shape("rect", box, fill, theme["border"], name=key)
            canvas.label(title, box.x + .85, box.y + .65 + title.h / 2, ink, left=True)
            obstacles.append(Box(box.x + .6, box.y + .35, title.w + .5, title.h + .5))
    position = len(canvas.group)
    for key, box in boxes.items():
        if children[key]:
            continue
        node, title = d.nodes[key], titles[key]
        fill = node.style.get("fill", theme["card_fill"] if node.label else theme["accent"])
        stroke = node.style.get("stroke", theme["accent"])
        shapes[key] = canvas.shape(node.shape, box, fill, stroke, name=key)
        obstacles.append(box)
        if node.label:
            canvas.label(title, *_center(box), node.style.get("color", theme["text"]))
        elif key.endswith(":end"):
            canvas.shape("ellipse", centered(box, .92, .92), theme["surface"])
            canvas.shape("ellipse", centered(box, .64, .64), stroke)
    before = len(canvas.group)
    routes = []
    for i, edge in enumerate(d.edges):
        a, b = edge.a, edge.b
        x, y = _center(boxes[a])
        u, v = _center(boxes[b])
        sideways = horizontal if abs(axes(u - x, v - y)[0]) > .01 else not horizontal
        side = ((1 if u > x else -1), 0) if sideways else (0, (1 if v > y else -1))
        start_side, end_side = side, (-side[0], -side[1])
        if i in bypass:
            sideways = not horizontal
            start_side = end_side = axes(0, bypass[i][0])
        start = canvas.port(shapes[a], start_side)
        end = canvas.port(shapes[b], end_side)
        (x, y), (u, v) = start[0], end[0]
        bends = []
        if i in bypass:
            sign, distance = bypass[i]
            lane = canvas.point(w + distance, h + distance) if sign > 0 else canvas.point(-distance, -distance)
            lane = lane[0 if sideways else 1]
            # A native elbow needs two positive extents, even on a level return.
            if abs((u - x) if sideways else (v - y)) < .02:
                u, v = (u + .25, v) if sideways else (u, v + .25)
                end = (u, v), end[1]
            bends = [(lane, y), (lane, v)] if sideways else [(x, lane), (u, lane)]
        elif abs(x - u) > .01 and abs(y - v) > .01:
            first, last = (x, u) if sideways else (y, v)
            mid = (first + last) / 2
            if i in labels and (outgoing[a] > 1) != (incoming[b] > 1):
                # Put the pill on the private leg, clear of the shared trunk.
                inset = math.copysign(min(abs(last - first) / 2, 1.2 * canvas.scale), last - first)
                mid = first + inset if outgoing[a] > 1 else last - inset
            bends = [(mid, y), (mid, v)] if sideways else [(x, mid), (u, mid)]
        routes.append(canvas.connect(start, end, edge.kind, bends))
    # Keep all card text above lines and the container fills below them.
    canvas.group[position:] = list(canvas.group)[before:] + list(canvas.group)[position:before]
    for i, title in labels.items():
        edge = d.edges[i]
        preferred = -1 if outgoing[edge.a] > 1 else 0 if incoming[edge.b] > 1 else None
        _pill(canvas, title, routes[i], obstacles, None if i in bypass else preferred)


def _pill(canvas, title, route, obstacles, preferred):
    w, h = title.w + 1, title.h + .38
    points = [((x - canvas.origin[0]) / canvas.scale, (y - canvas.origin[1]) / canvas.scale) for x, y in route]
    legs = list(zip(points, points[1:]))
    priority = legs[preferred] if preferred is not None else None
    legs.sort(key=lambda leg: (leg != priority, -math.dist(*leg)))
    for t in (.5, .3, .7, .15, .85):
        for (x, y), (u, v) in legs:
            cx, cy = x + t * (u - x), y + t * (v - y)
            box = Box(cx - w / 2, cy - h / 2, w, h)
            if any(box.x < b.right + .12 and box.right > b.x - .12
                   and box.y < b.bottom + .12 and box.bottom > b.y - .12 for b in obstacles):
                continue
            if not all(lo + 1 <= p <= hi - 1 for point in (canvas.point(box.x, box.y),
                                                           canvas.point(box.right, box.bottom))
                       for p, lo, hi in zip(point, canvas.frame, (canvas.frame.right, canvas.frame.bottom))):
                continue
            canvas.shape("flowChartTerminator", box, canvas.theme["surface"], canvas.theme["border"])
            canvas.label(title, cx, cy, canvas.theme["text"])
            obstacles.append(box)
            return
    raise ValueError("No clear edge label position. Shorten the label or enlarge the frame.")


def _sequence(canvas, d):
    theme = canvas.theme
    family = theme["font_family"]
    titles = {k: _caption(n.label, family) for k, n in d.nodes.items()}
    order = {k: i for i, k in enumerate(titles)}
    count = len(order)
    card = max(6, max(t.w for t in titles.values()) + 1.7)
    header = max(t.h for t in titles.values()) + 1
    pitch = card + 1
    left = right = card / 2
    y = header + .25
    stack, blocks, rows, bars = [], [], [], []
    active = defaultdict(list)
    inset = .25
    for e in d.events:
        if e.kind == "end":
            y += .4
            top, indent = stack.pop()
            blocks.append((top, y, indent))
            y += .25
            continue
        if e.kind == "activate":
            active[e.a].append(y)
            continue
        if e.kind == "deactivate":
            bars.append((e.a, active[e.a].pop(), y))
            continue
        message = e.kind in MESSAGES
        block = not e.a
        label = (e.kind.upper() + "   " if block else "") + e.label
        cap = _caption(label, family, _SMALL, block, 20 if block else 13)
        if block:
            if e.kind != "else":
                stack.append((y, len(stack) * .48))
                inset = max(inset, .25 + len(stack) * .48)
            rows.append((e, cap, y, stack[-1][1]))
            y += cap.h + .6
            continue
        span = abs(order[e.a] - order[e.b])
        if message and span:
            pitch = max(pitch, (cap.w + 1.8) / span)
        elif e.kind in ("left of", "right of") or message:
            space = cap.w + 2
            pitch = max(pitch, space + .5)
            if e.kind == "left of" and order[e.a] == 0:
                left = max(left, space)
            elif e.kind != "left of" and order[e.a] == count - 1:
                right = max(right, space)
        else:
            left = right = max(left, right, cap.w / 2 + 1)
        rows.append((e, cap, y, 0))
        y += cap.h + (2.15 if message and span == 0 else 1.05)
    h = y + .8
    for k, starts in active.items():
        bars.extend((k, top, y) for top in starts)
    w = left + right + (count - 1) * pitch + 2 * inset
    w = max([w] + [cap.w + 2 * indent + 2 for e, cap, _, indent in rows if not e.a])
    width, height = canvas.fit(w + .5, h + .5)
    w = width - .5
    stretch = min(1.35, (height - .5) / h)
    canvas.place(w, h * stretch)
    pitch = (w - left - right - 2 * inset) / max(1, count - 1)
    xs = {k: (inset + left + pitch * i if count > 1 else (w + left - right) / 2) for k, i in order.items()}
    for top, bottom, indent in reversed(blocks):
        canvas.shape("rect", Box(indent, top * stretch, w - 2 * indent, (bottom - top) * stretch),
                     theme["accent"], theme["border"], alpha="0.045")

    def dot(x, y, ink):
        return canvas.shape("ellipse", Box(x - .12, y - .12, .24, .24), ink)

    for k, x in xs.items():
        box = Box(x - card / 2, 0, card, header)
        head = canvas.shape("roundRect", box, theme["card_fill"], theme["accent"], name=k)
        canvas.label(titles[k], x, header / 2, theme["text"])
        foot = dot(x, h * stretch - .15, theme["border"])
        canvas.connect(canvas.port(head, (0, 1)), canvas.port(foot, (0, -1)), "life", sequence=True)
    for key, top, bottom in bars:
        canvas.shape("rect", Box(xs[key] - .23, top * stretch, .46, max(.2, (bottom - top) * stretch)),
                     tint_toward(theme["accent"], theme["surface"], .78), theme["accent"])
    for e, cap, top, indent in rows:
        y = top * stretch
        if not e.a:
            if e.kind == "else":
                ET.SubElement(canvas.group, "line", {
                    "x1": fmt(canvas.point(indent, y)[0]), "x2": fmt(canvas.point(w - indent, y)[0]),
                    "y1": fmt(canvas.point(0, y)[1]), "y2": fmt(canvas.point(0, y)[1]),
                    "stroke": theme["border"], "stroke-dasharray": "6 5",
                })
            canvas.shape("rect", Box(indent + .28, y + .1, cap.w + .54, cap.h + .4),
                         tint_toward(theme["accent"], theme["surface"], .955))
            canvas.label(cap, indent + .55, y + .3 + cap.h / 2, theme["secondary"], left=True)
            continue
        a, b = xs[e.a], xs[e.b]
        cx = (a + b) / 2
        if e.kind not in MESSAGES:
            if e.kind != "over":
                cx += (1 if e.kind == "right of" else -1) * (cap.w / 2 + 1.1)
            box = Box(cx - cap.w / 2 - .5, y + .2, cap.w + 1, cap.h + .6)
            canvas.shape("roundRect", box, tint_toward(theme["secondary"], theme["surface"], .89))
            canvas.label(cap, *_center(box), theme["text"])
            continue
        y += cap.h + .55
        self_message = a == b
        sign = 1 if b >= a else -1
        if self_message:
            cx = a + cap.w / 2 + .65
        canvas.label(cap, cx, y - cap.h / 2 - .27, theme["text"])
        start = canvas.port(dot(a, y, theme["muted"]), (sign, 0))
        end = canvas.port(dot(b, y + int(self_message), theme["muted"]), (-sign, 0))
        bends = []
        if self_message:
            rail = canvas.point(a + 1.8, y)[0]
            bends = [(rail, start[0][1]), (rail, end[0][1])]
        canvas.connect(start, end, e.kind, bends, sequence=True)
        if e.kind.endswith("x"):
            canvas.label(_caption("×", family), b, y, theme["muted"])


def build(spec: dict) -> tuple[ET.Element, dict]:
    """Compile a spec and return a standalone group and its fit report."""
    if not isinstance(spec, dict) or set(spec) - {"id", "theme", "frame", "code"}:
        raise ValueError("expected a Mermaid object with code, id, theme and frame")
    key = spec.get("id", "mermaid")
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]*", key):
        raise ValueError("invalid Mermaid group id")
    raw = spec.get("frame", [0, 0, 1280, 720])
    if (not isinstance(raw, (list, tuple)) or len(raw) != 4
            or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in raw)
            or not min(raw[2:])):
        raise ValueError("expected frame [x,y,width,height] with nonnegative origin and positive dimensions")
    custom = spec.get("theme", {})
    if not isinstance(custom, dict) or custom.keys() - THEME.keys():
        raise ValueError("unknown theme keys, see mermaid_to_svg.py describe")
    theme = {**THEME, **custom}
    size = theme["font_size"]
    if type(size) not in (int, float) or not 10 <= size <= 120:
        raise ValueError("font_size must be between 10 and 120")
    family = theme["font_family"]
    if not isinstance(family, str) or not family.strip() or not re.fullmatch(r"[\w ,.'-]+", family):
        raise ValueError("invalid font_family")
    for name in THEME.keys() - {"font_size", "font_family"}:
        theme[name] = color(theme[name])
    d = parse(spec.get("code"))
    canvas = _Canvas(key, Box(*raw), theme)
    if d.kind == "sequenceDiagram":
        _sequence(canvas, d)
    else:
        _flow(canvas, d)
    if not len(canvas.defs):
        canvas.group.remove(canvas.defs)
    root = ET.Element("svg")
    root.append(canvas.group)
    resolve_connector_targets(root)
    return canvas.group, {"kind": d.kind, "nodes": sum(n.shape != "group" for n in d.nodes.values()),
                          "edges": len(d.edges), "groups": d.blocks, "min_required": canvas.minimum}
