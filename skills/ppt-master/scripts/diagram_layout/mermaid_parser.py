#!/usr/bin/env python3
"""PPT Master - Mermaid subset parser

Usage:
    Import parse from diagram_layout.mermaid_parser.

Examples:
    python3 scripts/mermaid_to_svg.py render --input diagram.mmd

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from svg_to_pptx.drawingml.utils import parse_project_paint


SHAPES = {
    "([": ("])", "flowChartTerminator"), "[(": (")]", "can"), "((": ("))", "ellipse"),
    "{{": ("}}", "hexagon"), "[/": ("/]", "parallelogram"), "[[": ("]]", "flowChartPredefinedProcess"),
    "[": ("]", "rect"), "(": (")", "roundRect"), "{": ("}", "diamond"),
}
ARROWS = ("<-->", "-.->", "-->", "==>", "---", "-.-")
MESSAGES = ("-->>", "->>", "-->", "->", "--x", "-x")
_ID = r"\w+(?:-\w+)*"
_NODE_RE = re.compile(_ID)
_MESSAGE_RE = re.compile(rf"({_ID})\s*({'|'.join(MESSAGES)})\s*([+-]?)\s*({_ID})\s*:\s*(.+)")


@dataclass
class Node:
    label: str
    shape: str = "roundRect"
    parent: str = ""
    style: dict[str, str] = field(default_factory=dict)


@dataclass
class Event:
    kind: str
    a: str = ""
    b: str = ""
    label: str = ""


@dataclass
class Diagram:
    kind: str
    direction: str = "TD"
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Event] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    blocks: int = 0


def color(value: str) -> str:
    """Normalize opaque SVG colors for preset fills and tint calculation."""
    if isinstance(value, str):
        kind, rgb, alpha = parse_project_paint(value, "fill")
        if kind == "color" and alpha == 1:
            return "#" + rgb
    raise ValueError(f"expected an opaque color, got {value!r}")


def _label(raw):
    value = raw.strip()
    if value.startswith('"'):
        if len(value) < 2 or not value.endswith('"'):
            raise ValueError("unterminated quoted label")
        value = value[1:-1]
    value = re.sub(r"<br\s*/?>|\\n", "\n", value, flags=re.I).strip()
    if not value:
        raise ValueError("expected a nonempty label")
    return value


def _statements(code):
    for number, raw in enumerate(code.splitlines(), 1):
        line = raw.strip()
        if line.startswith("%%"):
            continue
        # A semicolon inside a quoted label is literal.
        start = 0
        quoted = False
        for i, char in enumerate(line + ";"):
            if char == '"':
                quoted = not quoted
            if char == ";" and (not quoted or i == len(line)):
                if part := line[start:i].strip():
                    yield number, part
                start = i + 1


def _node(d, key, parent):
    node = d.nodes.setdefault(key, Node(key, parent=parent))
    if parent and not node.parent and key != parent and node.shape != "group":
        node.parent = parent
    return node


def _term(d, text, parent, classes, line):
    keys = []
    while True:
        match = _NODE_RE.match(text)
        if not match:
            raise ValueError(f"expected node at {text!r}")
        key = match[0]
        keys.append(key)
        node = _node(d, key, parent)
        text = text[match.end():].lstrip()
        for opening, (closing, shape) in SHAPES.items():
            if text.startswith(opening):
                if node.shape == "group":
                    raise ValueError(f"cannot redeclare group {key} as a node")
                rest = text[len(opening):]
                offset = rest.find('"', 1) + 1 if rest.startswith('"') else 0
                end = rest.find(closing, offset)
                if end < 0:
                    raise ValueError(f"expected {closing} for {key}")
                node.label, node.shape = _label(rest[:end]), shape
                text = rest[end + len(closing):].lstrip()
                break
        if tag := re.match(rf":::({_ID})", text):
            classes.append((line, key, tag[1]))
            text = text[tag.end():].lstrip()
        if not text.startswith("&"):
            return keys, text
        text = text[1:].lstrip()


def _split_class_declarations(raw: str) -> list[str]:
    """Split comma-separated classDef properties without breaking rgb(...)."""
    parts, start, depth = [], 0, 0
    for i, char in enumerate(raw):
        if char == "(":
            depth += 1
        elif char == ")" and depth > 0:
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(raw[start:i].strip())
            start = i + 1
    tail = raw[start:].strip()
    if tail or not parts:
        parts.append(tail)
    return parts


def _split_pipe_label(rest: str) -> tuple[str, str]:
    """Extract a |...| edge label while allowing literal | inside quotes."""
    body = rest[1:]
    stripped = body.lstrip()
    if stripped.startswith('"'):
        quote_start = len(body) - len(stripped)
        quote_end = body.find('"', quote_start + 1)
        if quote_end < 0:
            raise ValueError("unterminated quoted label")
        after_quote = body[quote_end + 1:].lstrip()
        if not after_quote.startswith("|"):
            raise ValueError("missing closing |")
        close = len(body) - len(after_quote)
        return body[:close], body[close + 1:]
    raw, sep, tail = body.partition("|")
    if not sep:
        raise ValueError("missing closing |")
    return raw, tail


def _flow(d, text, parent, classes, styles, line):
    if match := re.fullmatch(rf"classDef\s+({_ID})\s+(.+)", text):
        style = {}
        for pair in _split_class_declarations(match[2]):
            key, _, value = pair.partition(":")
            key = key.strip()
            if key not in ("fill", "stroke", "color"):
                raise ValueError(f"unsupported class property {key!r}")
            style[key] = color(value.strip())
        styles[match[1]] = style
        return
    if match := re.fullmatch(rf"class\s+({_ID}(?:\s*,\s*{_ID})*)\s+({_ID})", text):
        classes.extend((line, k.strip(), match[2]) for k in match[1].split(","))
        return
    left, rest = _term(d, text, parent, classes, line)
    while rest:
        label = ""
        if match := re.match(r'--\s+("[^"]*"|.+?)\s+-->', rest):
            arrow, label, rest = "-->", _label(match[1]), rest[match.end():].lstrip()
        else:
            arrow = next((op for op in ARROWS if rest.startswith(op)), None)
            if not arrow:
                raise ValueError(f"unsupported edge or statement at {rest!r}")
            rest = rest[len(arrow):].lstrip()
            if rest.startswith("|"):
                raw, rest = _split_pipe_label(rest)
                label = _label(raw)
        right, rest = _term(d, rest.lstrip(), parent, classes, line)
        if set(left).intersection(right):
            raise ValueError("self-messages are supported only in sequenceDiagram")
        d.edges.extend(Event(arrow, a, b, label) for a in left for b in right)
        left = right


def _state(d, text, parent):
    if match := re.fullmatch(rf'state\s+"(.+)"\s+as\s+({_ID})', text):
        _node(d, match[2], parent).label = _label(match[1])
    elif match := re.fullmatch(rf"({_ID})\s*:\s*(.+)", text):
        node = _node(d, match[1], parent)
        node.label += "\n" + _label(match[2])
    elif match := re.fullmatch(rf"({_ID}|\[\*\])\s*-->\s*({_ID}|\[\*\])(?:\s*:\s*(.+))?", text):
        keys = []
        for key, role in zip(match.groups()[:2], ("start", "end")):
            if key == "[*]":
                key = f"{parent}:{role}"
                d.nodes[key] = Node("", "ellipse", parent)
            else:
                _node(d, key, parent)
            keys.append(key)
        if keys[0] == keys[1]:
            raise ValueError("self-transitions are outside the state diagram subset")
        d.edges.append(Event("-->", *keys, _label(match[3]) if match[3] else ""))
    else:
        raise ValueError(f"unsupported state statement {text!r}")


def _sequence(d, text, stack, active, line):
    def activation(kind, key):
        if kind == "deactivate" and not active.get(key):
            raise ValueError(f"{key} is not active")
        active[key] = active.get(key, 0) + (1 if kind == "activate" else -1)
        d.events.append(Event(kind, key))

    if match := re.fullmatch(rf"(?:participant|actor)\s+({_ID})(?:\s+as\s+(.+))?", text):
        _node(d, match[1], "").label = _label(match[2] or match[1])
    elif match := _MESSAGE_RE.fullmatch(text):
        a, arrow, sign, b, label = match.groups()
        _node(d, a, "")
        _node(d, b, "")
        event = Event(arrow, a, b, _label(label))
        d.events.append(event)
        d.edges.append(event)
        if sign:
            activation("activate" if sign == "+" else "deactivate", b if sign == "+" else a)
    elif match := re.fullmatch(rf"(activate|deactivate)\s+({_ID})", text):
        _node(d, match[2], "")
        activation(*match.groups())
    elif match := re.fullmatch(r"(loop|alt|opt|else)(?:\s+(.+))?", text):
        if match[1] == "else":
            if not stack or stack[-1][0] != "alt":
                raise ValueError("else requires an alt block")
        else:
            stack.append((match[1], line))
            d.blocks += 1
        d.events.append(Event(match[1], label=_label(match[2]) if match[2] else ""))
    elif text == "end" and stack:
        stack.pop()
        d.events.append(Event("end"))
    elif match := re.fullmatch(rf"Note\s+(over|left of|right of)\s+({_ID})(?:\s*,\s*({_ID}))?\s*:\s*(.+)", text):
        side, a, b, label = match.groups()
        if b and side != "over":
            raise ValueError("use Note over for two participants")
        _node(d, a, "")
        _node(d, b or a, "")
        d.events.append(Event(side, a, b or a, _label(label)))
    else:
        raise ValueError(f"unsupported sequence statement {text!r}")


def parse(code: str) -> Diagram:
    """Parse one diagram and retain source lines for deferred diagnostics."""
    if not isinstance(code, str) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", code):
        raise ValueError("expected XML-safe Mermaid text")
    lines = _statements(code)
    line, header = next(lines, (1, ""))
    if match := re.fullmatch(r"(?:flowchart|graph)\s+(LR|RL|TD|TB|BT)", header):
        d = Diagram("flowchart", match[1])
    elif header in ("stateDiagram", "stateDiagram-v2"):
        d = Diagram("stateDiagram-v2")
    elif header == "sequenceDiagram":
        d = Diagram(header)
    else:
        raise ValueError(f"line {line}: expected flowchart with direction, sequenceDiagram or stateDiagram-v2")
    stack, classes, styles, active = [], [], {}, {}
    flow = d.kind == "flowchart"
    for line, text in lines:
        parent = stack[-1][0] if stack else ""
        try:
            if d.kind == "sequenceDiagram":
                _sequence(d, text, stack, active, line)
            elif text == ("end" if flow else "}"):
                if not stack:
                    raise ValueError(f"unexpected {text}")
                stack.pop()
                if not any(n.parent == parent for n in d.nodes.values()):
                    raise ValueError(f"empty group {parent}")
            elif match := re.fullmatch(r"direction\s+(LR|RL|TD|TB|BT)", text):
                if flow or parent:
                    raise ValueError("set the direction at diagram level")
                d.direction = match[1]
            elif match := re.fullmatch(rf"subgraph\s+({_ID})(?:\s*\[(.+)\])?" if flow
                                       else rf"state\s+({_ID})\s*\{{", text):
                key = match[1]
                node = d.nodes.setdefault(key, Node(key))
                if node.shape == "group":
                    raise ValueError(f"duplicate group {key}")
                if flow and match[2]:
                    node.label = _label(match[2])
                node.shape, node.parent = "group", parent
                stack.append((key, line))
                d.blocks += 1
            elif flow:
                _flow(d, text, parent, classes, styles, line)
            else:
                _state(d, text, parent)
        except ValueError as exc:
            raise ValueError(f"line {line}: {exc}") from exc
    if stack:
        raise ValueError(f"line {stack[-1][1]}: unclosed {stack[-1][0]}")
    if not d.nodes:
        raise ValueError(f"line {line}: diagram has no nodes")
    for line, key, name in classes:
        if key not in d.nodes or name not in styles:
            raise ValueError(f"line {line}: unknown node {key!r} or class {name!r}")
        d.nodes[key].style.update(styles[name])
    return d
