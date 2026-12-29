#!/usr/bin/env python3
"""
PPT Master - Diagram Variant Capabilities

Share input options, defaults and node limits between parsing and discovery.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py describe sequence

Dependencies:
    Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass


RICH_STYLES = ("badge-card", "icon-medallion", "ribbon-step", "capsule", "underline")
PROGRESS_STYLES = ("circular-progress", "progress-card")
CARD_STYLES = (*PROGRESS_STYLES, "indexed-card", "done-list", "candy-card")
STRUCTURAL_STYLES = ("card", "top-rule", "left-accent", "pill", "chevron", "homePlate", "minimal-line", *RICH_STYLES)
STYLES = (*STRUCTURAL_STYLES, *CARD_STYLES)
NETWORK_STYLES = ("icon-medallion", "badge-card", "pill", "card")
SCENES = ("ribbon-overlap", "cylinders-3d", "ascending-stairs-3d", "zigzag-pucks-3d", "mountain")


@dataclass(frozen=True)
class Capability:
    """List only caller-settable options. The first choice is the default."""

    fields: tuple[str, ...]
    required: tuple[str, ...] = ("nodes",)
    directions: tuple[str, ...] = ()
    connectors: tuple[str, ...] = ()
    fixed_connector: str = "none"
    styles: tuple[str, ...] = STYLES
    min_nodes: int = 0
    max_nodes: int | None = None
    title_required: bool = False
    default_style: str | None = None

    @property
    def options(self) -> tuple[str, ...]:
        fields = self.fields
        if self.directions:
            fields += ("direction",)
        if self.connectors:
            fields += ("connector",)
        return fields

    def check_count(self, items: list, name: str) -> None:
        """Check the number of peers before adding any optional center or flattening groups."""
        if not isinstance(items, list) or len(items) < self.min_nodes or (
                self.max_nodes is not None and len(items) > self.max_nodes):
            size = f"{self.min_nodes} to {self.max_nodes}" if self.max_nodes else f"at least {self.min_nodes}"
            if self.min_nodes == self.max_nodes:
                size = f"exactly {self.min_nodes}"
            raise ValueError(f"{name} requires {size} nodes")


def _track(maximum: int, *, minimum: int = 3, directions: tuple = ("horizontal",),
           connectors: tuple = ("none",), fixed_labels: bool = False) -> Capability:
    return Capability(fields=("nodes",), min_nodes=minimum, max_nodes=maximum, directions=directions,
                      connectors=connectors, styles=STRUCTURAL_STYLES if fixed_labels else STYLES,
                      default_style="card" if fixed_labels else None)


_TREE = ("nodes", "edges", "root", "tree", "level_gap", "level_styles")
_TREE_INPUT = ("tree or nodes + edges",)
_ELBOW = ("elbow", "elbow-arrow")
_CYCLE = ("nodes", "center")
_HORIZONTAL = ("horizontal", "vertical")
_VERTICAL = ("vertical",)
_QUADRANTS = ("quadrants", "axes")
_BOARD = ("sides", "center_label")
_FIXED = dict(styles=("card",), default_style="card", title_required=True,
              connectors=("arrow",), directions=("horizontal",))
_GRAPH = dict(min_nodes=3, required=("nodes", "edges"), title_required=True, default_style="card")
_SIDE = dict(required=("sides",), title_required=True)
_COLUMNS = Capability(fields=("columns",), required=("columns",), title_required=True)

# Keys without variants use the empty string internally and reject the variant field.
_TABLE = {
    "relation": {
        "network": Capability(fields=("nodes", "edges", "layout", "center"), max_nodes=12,
                              styles=NETWORK_STYLES, fixed_connector="arrow", **_GRAPH),
        "dagre-flow": Capability(fields=("nodes", "edges"), directions=("left-right", "top-down"),
                                 max_nodes=14, fixed_connector="elbow-arrow", **_GRAPH),
    },
    "wordcloud": {
        "": Capability(fields=("words", "orientation", "min_font_size", "max_font_size"),
                       required=("words",), styles=("card",), default_style="card"),
    },
    "sequence": {
        "standard": Capability(fields=("nodes", "sizing", "per_row", "row_gap"), min_nodes=2,
                               directions=(*_HORIZONTAL, "switchback"),
                               connectors=("arrow", "line", "interlock", "none")),
        "roadmap": _track(8, minimum=2, directions=_HORIZONTAL, fixed_labels=True),
        "ascending-steps": _track(7, fixed_labels=True),
        "zigzag-diamonds": _track(7, connectors=("line", "arrow", "none"), fixed_labels=True),
        "winding-road": _track(8, directions=_VERTICAL, fixed_labels=True),
        "funnel": _track(7, directions=_VERTICAL, connectors=("line",)),
        "color-snake": _track(8),
        "stairs-front": _track(7),
        "waterfall": _track(6, connectors=("elbow-arrow", "elbow")),
        "zigzag-vertical": _track(8, directions=_VERTICAL, connectors=("line",)),
        "interaction": Capability(fields=("actors", "steps", "interactions"),
                                  required=("actors", "steps or interactions"), **_FIXED),
        "filter-mesh": Capability(fields=("inputs", "filters", "outputs"),
                                  required=("inputs", "filters", "outputs"), **_FIXED),
        "ribbon-overlap": _track(6, fixed_labels=True),
        "cylinders-3d": _track(6),
        "ascending-stairs-3d": _track(6),
        "zigzag-pucks-3d": _track(7, connectors=("line",)),
        "mountain": _track(6),
    },
    "hierarchy": {
        "standard": Capability(fields=_TREE, required=_TREE_INPUT, directions=("top-down", "left-right"),
                               connectors=_ELBOW, min_nodes=2),
        "mindmap": Capability(fields=_TREE, required=_TREE_INPUT, directions=("left-right",),
                              connectors=_ELBOW, min_nodes=2),
        "architecture": Capability(fields=("layers", "nodes"), required=("layers or nodes",),
                                   directions=("top-down",), connectors=("none",), default_style="card"),
    },
    "swimlane": {
        "": Capability(fields=("nodes", "lanes", "edges"), required=("nodes", "lanes", "edges"), directions=_HORIZONTAL,
                       connectors=("elbow-arrow", "elbow"), min_nodes=2),
    },
    "cycle": {
        "ring": Capability(fields=_CYCLE, connectors=("arrow", "line", "none"), min_nodes=3, max_nodes=8),
        "radial": Capability(fields=_CYCLE, required=_CYCLE, connectors=("arrow", "inward", "bidirectional", "line"),
                             min_nodes=3, max_nodes=8),
        "segmented-ring": Capability(fields=(*_CYCLE, "label_mode"), connectors=("none",),
                                     min_nodes=3, max_nodes=8, styles=STRUCTURAL_STYLES, default_style="minimal-line"),
        "circle-arrows": Capability(fields=_CYCLE, connectors=("arrow",), min_nodes=3, max_nodes=6),
    },
    "quadrant": {
        "grid": Capability(fields=_QUADRANTS, required=("quadrants",), min_nodes=4, max_nodes=4, title_required=True),
        "quarter-circular": Capability(fields=_QUADRANTS, required=("quadrants",), min_nodes=4, max_nodes=4,
                                       title_required=True, styles=STRUCTURAL_STYLES, default_style="minimal-line"),
    },
    "pyramid": {
        "": Capability(fields=("nodes", "tiers", "label_mode", "apex"), required=("nodes or tiers",),
                       directions=("up", "down"),
                       min_nodes=3, max_nodes=6, styles=STRUCTURAL_STYLES, default_style="card"),
    },
    "compare": {
        "paired-cards": Capability(fields=_BOARD, **_SIDE),
        "mirror-bars": Capability(fields=_BOARD, styles=STRUCTURAL_STYLES, default_style="homePlate", **_SIDE),
        "opposing-arrows": Capability(fields=("sides",), styles=STRUCTURAL_STYLES, default_style="card", **_SIDE),
        "venn": Capability(fields=(*_BOARD, "intersection"), styles=STRUCTURAL_STYLES, default_style="card", **_SIDE),
        "hierarchy-left-right": Capability(fields=_BOARD, fixed_connector="elbow", **_SIDE),
    },
    "grid": {
        "": Capability(fields=("nodes", "columns", "col_gap", "row_gap"), min_nodes=2, max_nodes=12),
    },
    "columns": {"banner-columns": _COLUMNS, "pillar-cards": _COLUMNS},
}

INPUTS = tuple(_TABLE)
VARIANTS = {kind: tuple(rows) for kind, rows in _TABLE.items() if "" not in rows}


def capability(kind: str, variant: str) -> Capability:
    """Return the shared parser and discovery contract for one variant."""
    return _TABLE[kind][variant]
