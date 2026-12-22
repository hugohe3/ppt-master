#!/usr/bin/env python3
"""
PPT Master - Schedule and Flow Layout

Measure Gantt timelines and Sankey ribbons as editable shapes. See scripts/docs/data-visual.md.

Usage:
    Import gantt and sankey from visualization_layout.flow_charts.

Examples:
    python3 scripts/data_visual_svg.py render --input flow.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from graphlib import CycleError, TopologicalSorter

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.colors import tint_toward

from .geometry import Drawing, element
from .spec import LayoutError, Visual


def _schedule(data):
    """Project all dates onto the same day scale, including the optional guide."""
    dated = isinstance(data["tasks"][0]["start"], str)

    def time(value):
        if dated != isinstance(value, str):
            raise ValueError("Use either numbers or YYYY-MM-DD throughout start, end and today")
        if not dated:
            return Decimal(str(value))
        try:
            return Decimal(date.fromisoformat(value).toordinal())
        except ValueError as exc:
            raise ValueError(f"Use a valid YYYY-MM-DD date instead of {value!r}") from exc

    spans = []
    for task in data["tasks"]:
        start, end = time(task["start"]), time(task["end"])
        if end < start or (end == start and not task.get("milestone")):
            raise ValueError(f"{task['name']}: end must follow start, use milestone for an instant")
        spans.append((start, end))
    today = time(data["today"]) if "today" in data else None
    return spans, today, dated


def _time_ticks(d, lo, hi, dated, margin, fraction):
    """Thin automatic ticks before asking for more room. Keep all supplied labels."""
    v, s = d.v, d.v.size
    labels = v.data.get("axis_labels")
    unit = v.data.get("unit", "")
    if lo == hi and labels:
        raise ValueError("Omit axis_labels for a single milestone date")
    for count in (4, 2, 1):
        if labels:
            ticks = [(i / (len(labels) - 1), label + unit) for i, label in enumerate(labels)]
        else:
            values = [lo + (hi - lo) * i / count for i in range(count + 1)] if lo != hi else [lo]
            if dated:
                values = list(dict.fromkeys(round(value) for value in values))
            ticks = []
            for value in values:
                label = date.fromordinal(value).isoformat() if dated else f"{value.normalize():f}"
                ticks.append((fraction(value), label + unit))
        widths = [d.width(label) for _, label in ticks]
        left = max(margin, widths[0] / 2 + s / 2)
        right = max(s, widths[-1] / 2 + s / 2)
        required = 5 * s
        for i in range(1, len(ticks)):
            spacing = (widths[i - 1] + widths[i] + s) / 2
            required = max(required, spacing / (ticks[i][0] - ticks[i - 1][0]))
        if left + right + required <= v.width or labels:
            break
    return ticks, left, right, left + right + required


def gantt(v: Visual) -> None:
    """Draw tasks in input order with progress overlaid in the task group's color."""
    spans, today, dated = _schedule(v.data)
    dates = [value for span in spans for value in span]
    if today is not None:
        dates.append(today)
    lo, hi = min(dates), max(dates)

    def fraction(value):
        return float((value - lo) / (hi - lo)) if lo != hi else 0.5

    tasks, s = v.data["tasks"], v.size
    groups = dict.fromkeys(task.get("group", "") for task in tasks)
    d = Drawing(v, len(groups))
    colors = dict(zip(groups, d.colors))
    group_width = max((d.width(name) + s for name in groups if name), default=0)
    margin = group_width + max(d.width(task["name"]) for task in tasks) + 2 * s
    ticks, left, right, width = _time_ticks(d, lo, hi, dated, margin, fraction)
    height = max(4 * s, len(tasks) * 2 * s) + 2.5 * s
    if v.width < width or v.height < height:
        raise LayoutError("Make room for dates and task labels", width, height)
    d.plot(v.x + left, v.y + 2 * s, v.width - left - right, v.height - 2.5 * s)

    def position(value):
        return d.x + d.w * fraction(value)

    row = d.h / len(tasks)
    grid = element(d.root, "g", id=v.key + "-grid")
    for i in range(0, len(tasks), 2):
        element(grid, "rect", x=v.x, y=d.y + i * row, width=v.width, height=row,
                fill=v.theme["surface"])
    pale = v.theme.get("grid") or tint_toward(v.theme["secondary_text"], v.theme["bg"], 0.75)
    for offset, label in ticks:
        x = d.x + offset * d.w
        d.label(grid, label, x, v.y + 0.85 * s)
        element(grid, "line", x1=x, y1=d.y, x2=x, y2=d.y + d.h, stroke=pale)
    element(grid, "line", x1=d.x, y1=d.y, x2=d.x + d.w, y2=d.y, stroke=pale)
    bar = min(row * 0.55, s * 1.75)
    for i, (task, (start, end)) in enumerate(zip(tasks, spans)):
        group = task.get("group", "")
        color = colors[group]
        center = d.y + (i + 0.5) * row
        if group:
            d.label(d.root, group, v.x + s / 2, center, "start")
        d.label(d.root, task["name"], v.x + group_width + s / 2, center, "start",
                color=v.theme["text"])
        x, finish = position(start), position(end)
        if task.get("milestone"):
            r = min(bar * 0.6, 0.8 * s)
            corners = [(finish, center - r), (finish + r, center),
                       (finish, center + r), (finish - r, center)]
            element(d.root, "polygon", points=" ".join(f"{fmt(a)},{fmt(b)}" for a, b in corners),
                    fill=color)
            continue
        w = finish - x
        progress = task.get("progress")
        if fmt(w) == "0" or (progress and fmt(w * progress) == "0"):
            raise LayoutError("Widen the timeline to show short durations", v.width * 2, v.height)
        element(d.root, "rect", x=x, y=center - bar / 2, width=w, height=bar, fill=color,
                fill_opacity=0.28 if progress is not None else 1)
        if progress:
            element(d.root, "rect", x=x, y=center - bar / 2, width=w * progress, height=bar,
                    fill=color)
    if today is not None:
        x = position(today)
        element(d.root, "line", x1=x, y1=d.y, x2=x, y2=d.y + d.h,
                stroke=v.theme["text"], stroke_width=2, stroke_dasharray="5 4")


def _flow_graph(data):
    """Honor explicit stages and infer the earliest valid stage for every other node."""
    links = data["links"]
    endpoints = dict.fromkeys(link[key] for link in links for key in ("source", "target"))
    nodes = {item["id"]: item for item in data.get("nodes", [])}
    if "nodes" not in data:
        nodes = {key: {} for key in endpoints}
    elif len(nodes) != len(data["nodes"]) or nodes.keys() != endpoints.keys():
        raise ValueError("Give each Sankey link endpoint exactly one node with a unique id")
    parents = {key: [] for key in nodes}
    incoming, outgoing = defaultdict(Decimal), defaultdict(Decimal)
    for link in links:
        a, b = link["source"], link["target"]
        parents[b].append(a)
        amount = Decimal(str(link["value"]))
        incoming[b] += amount
        outgoing[a] += amount
    try:
        order = tuple(TopologicalSorter(parents).static_order())
    except CycleError as exc:
        raise ValueError("Remove cycles and self-links from the Sankey graph") from exc
    stages = {}
    for key in order:
        earliest = max((stages[p] + 1 for p in parents[key]), default=0)
        stages[key] = nodes[key].get("stage", earliest)
        if stages[key] < earliest:
            raise ValueError(f"{key}: set stage to at least {earliest} so all links move forward")
    columns = defaultdict(list)
    for key in nodes:
        columns[stages[key]].append(key)
    amounts = {key: max(incoming[key], outgoing[key]) for key in nodes}
    names = {key: node.get("label", key) for key, node in nodes.items()}
    return [columns[i] for i in sorted(columns)], amounts, names


def _flow_positions(d, columns, widths, weights, bar):
    """Use one pixels-per-unit factor while reserving two text lines for thin nodes."""
    s = d.v.size
    gap = (d.w - sum(widths)) / (len(columns) - 1)

    def slot(key, scale):
        height = weights[key] * scale
        return max(height, 2.8 * s) + 0.5 * s if isinstance(key, str) else height

    def extent(column, scale):
        return sum(slot(key, scale) for key in column)

    low, high = 0, d.h
    for _ in range(30):
        trial = (low + high) / 2
        if all(extent(column, trial) <= d.h for column in columns):
            low = trial
        else:
            high = trial
    positions = {}
    x = d.x
    for i, column in enumerate(columns):
        y = d.y + (d.h - extent(column, low)) / 2
        for key in column:
            h = weights[key] * low
            positions[key] = (x if i else x + widths[i] - bar, y + (slot(key, low) - h) / 2, h)
            y += slot(key, low)
        x += widths[i] + gap
    return positions, low


def _attachment_y(routes, heights, positions):
    """Stack each node's ribbons in order of the adjacent node or pass-through lane."""
    edges = defaultdict(list)
    for i, route in enumerate(routes):
        edges[route[0]].append((positions[route[1]][1], i))
    result = {}
    for key, group in edges.items():
        top = positions[key][1]
        for _, i in sorted(group):
            result[i] = top
            top += heights[i]
    return result


def _ribbon(points, height):
    """Keep both cubic boundaries parallel through every intermediate stage."""
    def curves(vertices):
        for (x1, y1), (x2, y2) in zip(vertices, vertices[1:]):
            mid = fmt((x1 + x2) / 2)
            yield f"C {mid} {fmt(y1)} {mid} {fmt(y2)} {fmt(x2)} {fmt(y2)}"

    bottom = [(x, y + height) for x, y in reversed(points)]
    return " ".join([f"M {fmt(points[0][0])} {fmt(points[0][1])}", *curves(points),
                     f"L {fmt(bottom[0][0])} {fmt(bottom[0][1])}", *curves(bottom), "Z"])


def sankey(v: Visual) -> None:
    """Lay out proportional nodes and route long links under the intervening nodes."""
    columns, amounts, names = _flow_graph(v.data)
    d = Drawing(v, len(names))
    colors = dict(zip(names, d.colors))
    s, bar = v.size, 0.85 * v.size
    values = {k: f"{n.normalize():f}" + v.data.get("unit", "") for k, n in amounts.items()}
    widths = [max(max(d.width(names[k]), d.width(values[k], bold=True)) for k in column)
              + bar + 0.6 * s for column in columns]
    width = sum(widths) + 2 * s * (len(columns) - 1) + s
    height = max(4, max(map(len, columns)) * 3.3 + 0.5) * s
    if v.width < width or v.height < height:
        raise LayoutError("Make room for flow stages and labels", width, height)
    d.plot(v.x + s / 2, v.y, v.width - s, v.height)
    maximum = max(amounts.values())
    weights = {k: float(amount / maximum) for k, amount in amounts.items()}
    ranks = {key: i for i, column in enumerate(columns) for key in column}
    # Lanes have a distinct position in each crossed column, even for parallel edges.
    links = v.data["links"]
    link_weights = [float(Decimal(str(link["value"])) / maximum) for link in links]
    routes = []
    for i, link in enumerate(links):
        a, b = link["source"], link["target"]
        lanes = [(i, stage) for stage in range(ranks[a] + 1, ranks[b])]
        routes.append([a, *lanes, b])
        for _, stage in lanes:
            weights[i, stage] = link_weights[i]
            columns[stage].append((i, stage))
    positions, scale = _flow_positions(d, columns, widths, weights, bar)
    heights = [weight * scale for weight in link_weights]
    if min(heights) < 0.01:
        raise LayoutError("Increase flow height to preserve thin links", v.width, v.height * 2)
    starts = _attachment_y(routes, heights, positions)
    ends = _attachment_y((route[::-1] for route in routes), heights, positions)
    for i, (a, *lanes, b) in enumerate(routes):
        points = [(positions[a][0] + bar, starts[i])]
        for key in lanes:
            x, y, _ = positions[key]
            points.extend([(x, y), (x + bar, y)])
        points.append((positions[b][0], ends[i]))
        element(d.root, "path", d=_ribbon(points, heights[i]), fill=colors[a], fill_opacity=0.28)
    for key, name in names.items():
        x, y, h = positions[key]
        element(d.root, "rect", x=x, y=y, width=bar, height=h, fill=colors[key])
        tx, anchor = (x + bar + 0.6 * s, "start") if ranks[key] else (x - 0.6 * s, "end")
        d.label(d.root, name, tx, y + h / 2 - 0.7 * s, anchor, color=v.theme["text"])
        d.label(d.root, values[key], tx, y + h / 2 + 0.7 * s, anchor,
                bold=True, color=v.theme["text"])
