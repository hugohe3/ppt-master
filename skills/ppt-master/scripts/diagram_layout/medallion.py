#!/usr/bin/env python3
"""
PPT Master - Diagram Medallions

Size a native circular badge to contain a measured index or prepared icon.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library and local PPT Master modules.
"""

import math
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from text_measure import measure_text

from .spec import Node, Theme


def diameter(node: Node, theme: Theme, index: int, minimum: float) -> float:
    """Circumscribe the full text envelope, including the checker's descent."""
    if node.icon:
        return minimum
    label = node.badge or f"{index:02d}"
    if len(label.splitlines()) != 1:
        raise ValueError(f"{node.id}: use a single line for a circular badge")
    width = measure_text(label, family=theme.title_font_family, size=theme.title_size, weight="bold")
    return max(minimum, math.ceil(math.hypot(width, theme.title_size * 1.2) * 1.07))


def disc(group: ET.Element, cx: float, cy: float, radius: float, fill: str) -> ET.Element:
    return ET.SubElement(group, "circle", cx=fmt(cx), cy=fmt(cy), r=fmt(radius), fill=fill)


def paint(group: ET.Element, node: Node, theme: Theme, index: int, cx: float, cy: float,
          diameter: float, fill: str, ink: str) -> None:
    """Draw only the disc and its foreground. The host owns the outer ring."""
    disc(group, cx, cy, diameter / 2, fill)
    if node.icon:
        size = diameter * 0.54
        icon = ET.SubElement(group, "use", x=fmt(cx - size / 2), y=fmt(cy - size / 2),
                             width=fmt(size), height=fmt(size), fill=ink)
        icon.set("data-icon", node.icon)
        if node.stroke_width:
            icon.set("stroke-width", fmt(node.stroke_width))
    else:
        size = theme.title_size
        text = ET.SubElement(group, "text", x=fmt(cx), y=fmt(cy + size * 0.32), fill=ink)
        text.attrib.update({"font-family": theme.title_font_family, "font-size": str(size),
                            "font-weight": "bold", "text-anchor": "middle"})
        text.text = node.badge or f"{index:02d}"
