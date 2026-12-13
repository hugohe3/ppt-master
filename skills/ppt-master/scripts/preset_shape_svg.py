#!/usr/bin/env python3
"""
PPT Master - Preset Shape SVG Fragment Tool

Browse and inspect DrawingML presets, or print compact canonical native-preset
SVG groups to stdout for manual insertion into a hand-authored page or
template.

Usage:
    python3 scripts/preset_shape_svg.py list [--grouped] [--search QUERY]
    python3 scripts/preset_shape_svg.py describe PRESET [--compact]
    python3 scripts/preset_shape_svg.py render PRESET --id ID --frame X Y W H
    python3 scripts/preset_shape_svg.py render-batch --input FILE_OR_DASH

Examples:
    python3 scripts/preset_shape_svg.py list --search arrow
    python3 scripts/preset_shape_svg.py describe rightArrow --compact
    python3 scripts/preset_shape_svg.py render rightArrow --id next-step \
        --frame 160 210 320 112 --fill "#2563EB" --stroke none
    python3 scripts/preset_shape_svg.py render-batch --input shapes.json

Dependencies:
    None (only uses standard library and local PPT Master modules)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from console_encoding import configure_utf8_stdio, read_utf8_stdin
from pptx_shapes import CONNECTOR_PRESET_TYPES, FormulaEvaluationError, get_preset_registry
from pptx_shapes.semantics import get_preset_shape_semantics
from pptx_to_svg.preset_authoring import (
    normalize_preset_adjustments,
    render_preset_clip_path_fragment,
    render_preset_shape_fragment,
)


configure_utf8_stdio()


_BATCH_ITEM_FIELDS = frozenset({
    "preset",
    "id",
    "frame",
    "object_kind",
    "name",
    "fill",
    "fill_opacity",
    "stroke",
    "stroke_dasharray",
    "stroke_width",
    "stroke_opacity",
    "stroke_linecap",
    "stroke_linejoin",
    "filter_id",
    "rotate",
    "as_clip_path",
    "adjustments",
    "adjust",
})


def _batch_adjustments(
    item: dict[str, object],
    label: str,
) -> dict[str, str | int | float]:
    """Accept ``adjustments`` as an object or, like ``render --adjust``, NAME=FORMULA strings."""
    raw = item.get("adjustments", item.get("adjust", {}))
    if isinstance(raw, dict):
        result: dict[str, str | int | float] = {}
        for name, formula in raw.items():
            if isinstance(formula, bool) or not isinstance(formula, (str, int, float)):
                raise ValueError(
                    f"{label}.adjustments[{name!r}] must be a formula string or number"
                )
            result[str(name)] = formula
        return result
    if isinstance(raw, str):
        raw = [raw]
    if isinstance(raw, list) and all(isinstance(value, str) for value in raw):
        return _parse_adjustments(raw)
    raise ValueError(
        f"{label}.adjustments must be a JSON object keyed by guide name "
        '({"adj": "val 32000"} or {"adj": "32%"}) or a list of NAME=FORMULA strings'
    )


def _format_human_adjustment(formula: str, *, is_angle: bool) -> str | None:
    """Format a default ``val <int>`` formula in human-friendly deg or % units."""
    parts = formula.split()
    if len(parts) != 2 or parts[0] != "val":
        return None
    try:
        raw_val = int(parts[1])
    except ValueError:
        return None
    divisor, suffix = (60000.0, "deg") if is_angle else (1000.0, "%")
    scaled = raw_val / divisor
    rounded = round(scaled, 3)
    if rounded == int(rounded):
        return f"{int(rounded)}{suffix}"
    return f"{rounded:.3f}".rstrip("0").rstrip(".") + suffix


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Print one compact canonical DrawingML preset SVG group. "
            "This tool never writes SVG files or page layouts."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser(
        "list",
        help="List preset names, optionally filtered by substring.",
    )
    list_parser.add_argument(
        "--search",
        default="",
        help=(
            "Case-insensitive preset-name substring; grouped output also "
            "searches semantic text."
        ),
    )
    list_parser.add_argument(
        "--grouped",
        action="store_true",
        help=(
            "Print a compact Office-category and semantic-group index with "
            "one-line intent summaries and preset names as JSON."
        ),
    )

    describe_parser = subparsers.add_parser(
        "describe",
        help="Print preset geometry and identity metadata as JSON.",
    )
    describe_parser.add_argument("preset", help="DrawingML preset name.")
    describe_parser.add_argument(
        "--compact",
        action="store_true",
        help=(
            "Print one flat objective identity view with key geometry facts."
        ),
    )
    describe_parser.add_argument(
        "--frame",
        nargs=4,
        type=float,
        metavar=("X", "Y", "W", "H"),
        help=(
            "Also evaluate the text rectangle for this page frame and print it "
            "as text_rectangle_px (page coordinates, same as render --frame)."
        ),
    )
    describe_parser.add_argument(
        "--adjust",
        action="append",
        default=[],
        metavar="NAME=FORMULA",
        help="Adjustment guide used when evaluating --frame (repeatable).",
    )

    render_parser = subparsers.add_parser(
        "render",
        help="Print one canonical authored-preset <g> fragment to stdout.",
    )
    render_parser.add_argument("preset", help="DrawingML preset name.")
    render_parser.add_argument(
        "--id",
        required=True,
        dest="element_id",
        help="Stable unique SVG group id.",
    )
    render_parser.add_argument(
        "--frame",
        required=True,
        nargs=4,
        type=float,
        metavar=("X", "Y", "WIDTH", "HEIGHT"),
        help="SVG frame in the fragment's insertion coordinate space.",
    )
    render_parser.add_argument(
        "--object-kind",
        choices=("shape", "connector"),
        default="shape",
        help="Emit a normal shape or a native PowerPoint connector.",
    )
    render_parser.add_argument(
        "--name",
        help="Optional PowerPoint object name.",
    )
    render_parser.add_argument(
        "--fill",
        default="none",
        help="Solid six-digit HEX fill, local url(#id) gradient/pattern reference, or none.",
    )
    render_parser.add_argument(
        "--fill-opacity",
        type=float,
        help="Fill opacity from 0 to 1.",
    )
    render_parser.add_argument(
        "--stroke",
        default="none",
        help="Solid six-digit HEX stroke, local url(#id) gradient reference, or none.",
    )
    render_parser.add_argument(
        "--stroke-dasharray",
        help="Optional SVG dash pattern such as '6,4' or '8 4'.",
    )
    render_parser.add_argument(
        "--stroke-width",
        type=float,
        help="Stroke width in SVG page units; defaults to 1 when stroked.",
    )
    render_parser.add_argument(
        "--stroke-opacity",
        type=float,
        help="Stroke opacity from 0 to 1.",
    )
    render_parser.add_argument(
        "--stroke-linecap",
        choices=("butt", "round", "square"),
    )
    render_parser.add_argument(
        "--stroke-linejoin",
        choices=("miter", "round", "bevel"),
    )
    render_parser.add_argument(
        "--filter-id",
        help=(
            "Optional local SVG filter id for one registered native shadow or "
            "glow; the complete page must define it in direct <defs>."
        ),
    )
    render_parser.add_argument(
        "--rotate",
        type=float,
        help=(
            "Optional clockwise rotation in degrees around the frame center "
            "(emits transform='rotate(deg cx cy)' on the preset <g>, or bakes "
            "rotation into the path when --as-clip-path is set)."
        ),
    )
    render_parser.add_argument(
        "--as-clip-path",
        action="store_true",
        help=(
            "Emit a <defs>-ready <clipPath id=...><path d=.../></clipPath> "
            "for <image clip-path='url(#id)' preserveAspectRatio='xMidYMid slice'/> "
            "instead of a painted shape group. Single-contour closed presets only."
        ),
    )
    render_parser.add_argument(
        "--adjust",
        action="append",
        default=[],
        metavar="NAME=FORMULA",
        help=(
            "DrawingML adjustment formula or human unit; repeat for multiple "
            "guides, e.g. --adjust 'adj1=270deg' or --adjust 'adj3=25%%' or "
            "--adjust 'adj1=val 50000'."
        ),
    )

    batch_parser = subparsers.add_parser(
        "render-batch",
        help="Print multiple canonical authored-preset fragments atomically.",
    )
    batch_parser.add_argument(
        "--input",
        required=True,
        metavar="FILE_OR_DASH",
        help=(
            "UTF-8 JSON array of shape objects; use - to read stdin. "
            "Use an 'adjustments' object such as "
            "{\"adj\": \"val 42000\"}; the command prints no fragments "
            "when any item is invalid."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    registry = get_preset_registry()

    if args.command == "list":
        if args.grouped:
            payload = get_preset_shape_semantics().grouped(args.search)
            if payload["preset_count"] == 0:
                print(f"No preset semantics match {args.search!r}", file=sys.stderr)
                return 1
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        query = args.search.casefold().strip()
        names = [
            name for name in registry.names
            if not query or query in name.casefold()
        ]
        if not names:
            print(f"No preset names match {args.search!r}", file=sys.stderr)
            return 1
        print("\n".join(names))
        return 0

    if args.command == "describe":
        if args.preset not in registry:
            print(f"Unknown DrawingML preset: {args.preset!r}", file=sys.stderr)
            return 1
        definition = registry.get(args.preset)
        try:
            normalized_adjust = normalize_preset_adjustments(
                _parse_adjustments(args.adjust)
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        evaluated = None
        if args.frame is not None or normalized_adjust:
            eval_w, eval_h = (
                (args.frame[2], args.frame[3])
                if args.frame is not None
                else (100000.0, 100000.0)
            )
            try:
                evaluated = registry.evaluate(
                    args.preset,
                    eval_w,
                    eval_h,
                    adjustments=normalized_adjust,
                )
            except (ValueError, FormulaEvaluationError) as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
        angle_refs = {
            handle.angle_reference
            for handle in definition.handles
            if handle.angle_reference
        }
        adjustments = []
        for guide in definition.adjustments:
            is_angle = guide.name in angle_refs
            entry: dict[str, object] = {
                "name": guide.name,
                "formula": normalized_adjust.get(guide.name, guide.formula),
                "default_formula": guide.formula,
                "unit_hint": (
                    "angle (deg or 60000/deg)"
                    if is_angle
                    else "ratio (% or 100000=100%)"
                ),
            }
            default_human = _format_human_adjustment(
                guide.formula, is_angle=is_angle
            )
            if default_human is not None:
                entry["default_human"] = default_human
            if evaluated is not None and guide.name in evaluated.adjustments:
                entry["evaluated_value"] = evaluated.adjustments[guide.name]
            adjustments.append(entry)
        connector_preset = definition.name in CONNECTOR_PRESET_TYPES
        path_count = len(definition.paths)
        connection_site_count = len(definition.connections)
        has_text_rectangle = definition.text_rectangle is not None
        text_rectangle = (
            None
            if definition.text_rectangle is None
            else {
                "left": definition.text_rectangle.left,
                "top": definition.text_rectangle.top,
                "right": definition.text_rectangle.right,
                "bottom": definition.text_rectangle.bottom,
            }
        )
        text_rectangle_px = None
        if args.frame is not None and has_text_rectangle and evaluated is not None:
            frame_x, frame_y, _frame_w, _frame_h = args.frame
            rect = evaluated.text_rectangle
            if rect is not None:
                text_rectangle_px = {
                    "x": round(frame_x + rect.left, 2),
                    "y": round(frame_y + rect.top, 2),
                    "width": round(rect.right - rect.left, 2),
                    "height": round(rect.bottom - rect.top, 2),
                }
        semantics = get_preset_shape_semantics().describe(args.preset)
        full_payload = {
            "preset": definition.name,
            "connector_preset": connector_preset,
            "adjustments": adjustments,
            "path_count": path_count,
            "connection_site_count": connection_site_count,
            "has_text_rectangle": has_text_rectangle,
            "text_rectangle": text_rectangle,
            "text_rectangle_px": text_rectangle_px,
            "semantics": semantics,
        }
        payload = (
            {
                "preset": definition.name,
                "identity": semantics["intent"],
                "office_category": semantics["office_category_label"],
                "family": semantics["label"],
                "scope": semantics["scope"],
                "literal_only": semantics["literal_only"],
                "adjustments": adjustments,
                "adjustment_notes": semantics.get("adjustment_notes"),
                "connector_preset": connector_preset,
                "path_count": path_count,
                "connection_site_count": connection_site_count,
                "has_text_rectangle": has_text_rectangle,
                "text_rectangle": text_rectangle,
                "text_rectangle_px": text_rectangle_px,
            }
            if args.compact
            else full_payload
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.command == "render-batch":
        try:
            items = _read_batch_items(args.input)
            fragments = _render_batch_items(items)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print("\n".join(fragments))
        return 0

    try:
        adjustments = _parse_adjustments(args.adjust)
        if args.as_clip_path:
            _validate_clip_path_disallowed_options(
                object_kind=args.object_kind,
                name=args.name,
                fill=args.fill,
                fill_opacity=args.fill_opacity,
                stroke=args.stroke,
                stroke_dasharray=args.stroke_dasharray,
                stroke_width=args.stroke_width,
                stroke_opacity=args.stroke_opacity,
                stroke_linecap=args.stroke_linecap,
                stroke_linejoin=args.stroke_linejoin,
                filter_id=args.filter_id,
            )
            fragment = render_preset_clip_path_fragment(
                args.preset,
                tuple(args.frame),
                adjustments=adjustments,
                element_id=args.element_id,
                rotate=args.rotate,
            )
        else:
            style = _style_from_args(args)
            fragment = render_preset_shape_fragment(
                args.preset,
                tuple(args.frame),
                adjustments=adjustments,
                object_kind=args.object_kind,
                element_id=args.element_id,
                name=args.name,
                style=style,
                filter_id=args.filter_id,
                rotate=args.rotate,
            )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(fragment)
    return 0


def _validate_clip_path_disallowed_options(
    *,
    object_kind: object = "shape",
    name: object | None = None,
    fill: object = "none",
    fill_opacity: object | None = None,
    stroke: object = "none",
    stroke_dasharray: object | None = None,
    stroke_width: object | None = None,
    stroke_opacity: object | None = None,
    stroke_linecap: object | None = None,
    stroke_linejoin: object | None = None,
    filter_id: object | None = None,
) -> None:
    if str(object_kind) != "shape":
        raise ValueError("--as-clip-path cannot be combined with connector object_kind")
    disallowed = []
    if str(fill) != "none":
        disallowed.append("fill")
    if fill_opacity is not None:
        disallowed.append("fill_opacity")
    if str(stroke) != "none":
        disallowed.append("stroke")
    if stroke_dasharray is not None:
        disallowed.append("stroke_dasharray")
    if stroke_width is not None:
        disallowed.append("stroke_width")
    if stroke_opacity is not None:
        disallowed.append("stroke_opacity")
    if stroke_linecap is not None:
        disallowed.append("stroke_linecap")
    if stroke_linejoin is not None:
        disallowed.append("stroke_linejoin")
    if filter_id is not None:
        disallowed.append("filter_id")
    if name is not None:
        disallowed.append("name")
    if disallowed:
        raise ValueError(
            "--as-clip-path emits geometry only and cannot be combined with: "
            + ", ".join(disallowed)
        )


def _parse_adjustments(values: Sequence[str]) -> dict[str, str]:
    adjustments: dict[str, str] = {}
    for value in values:
        name, separator, formula = value.partition("=")
        name = name.strip()
        formula = formula.strip()
        if not separator or not name or not formula:
            raise ValueError(
                f"Invalid adjustment {value!r}; expected NAME=FORMULA"
            )
        if name in adjustments:
            raise ValueError(f"Duplicate adjustment guide: {name!r}")
        adjustments[name] = formula
    return adjustments


def _style_from_args(args: argparse.Namespace) -> dict[str, str]:
    return _style_from_values(
        fill=args.fill,
        fill_opacity=args.fill_opacity,
        stroke=args.stroke,
        stroke_dasharray=args.stroke_dasharray,
        stroke_width=args.stroke_width,
        stroke_opacity=args.stroke_opacity,
        stroke_linecap=args.stroke_linecap,
        stroke_linejoin=args.stroke_linejoin,
    )


def _style_from_values(
    *,
    fill: object = "none",
    fill_opacity: object | None = None,
    stroke: object = "none",
    stroke_dasharray: object | None = None,
    stroke_width: object | None = None,
    stroke_opacity: object | None = None,
    stroke_linecap: object | None = None,
    stroke_linejoin: object | None = None,
) -> dict[str, str]:
    fill_text = str(fill)
    stroke_text = str(stroke)
    style = {
        "fill": fill_text,
        "stroke": stroke_text,
    }
    if fill_opacity is not None:
        style["fill-opacity"] = str(fill_opacity)
    if stroke_text != "none":
        style["stroke-width"] = str(
            1.0 if stroke_width is None else stroke_width
        )
    elif stroke_width is not None:
        raise ValueError("--stroke-width requires a non-none --stroke")
    if stroke_dasharray is not None:
        style["stroke-dasharray"] = str(stroke_dasharray)
    if stroke_opacity is not None:
        style["stroke-opacity"] = str(stroke_opacity)
    if stroke_linecap is not None:
        style["stroke-linecap"] = str(stroke_linecap)
    if stroke_linejoin is not None:
        style["stroke-linejoin"] = str(stroke_linejoin)
    return style


def _read_batch_items(input_path: str) -> list[object]:
    """Read one JSON array from a path or stdin."""
    try:
        raw = (
            read_utf8_stdin()
            if input_path == "-"
            else Path(input_path).read_text(encoding="utf-8")
        )
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Cannot read batch input {input_path!r}: {exc}") from exc
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid batch JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc
    if not isinstance(payload, list) or not payload:
        raise ValueError("Batch input must be a non-empty JSON array")
    return payload


def _render_batch_items(items: Sequence[object]) -> list[str]:
    """Validate every batch item, then return all fragments together."""
    fragments: list[str] = []
    element_ids = set()
    for index, raw_item in enumerate(items):
        label = f"items[{index}]"
        if not isinstance(raw_item, dict):
            raise ValueError(f"{label} must be a JSON object")
        unknown = sorted(set(raw_item) - _BATCH_ITEM_FIELDS)
        if unknown:
            supported = ", ".join(sorted(_BATCH_ITEM_FIELDS))
            raise ValueError(
                f"{label} has unsupported fields: {', '.join(unknown)}; "
                f"supported fields: {supported}"
            )
        missing = [
            name for name in ("preset", "id", "frame")
            if name not in raw_item
        ]
        if missing:
            raise ValueError(f"{label} is missing: {', '.join(missing)}")

        element_id = str(raw_item["id"])
        if element_id in element_ids:
            raise ValueError(f"{label} duplicates SVG element id {element_id!r}")
        element_ids.add(element_id)
        frame = raw_item["frame"]
        if not isinstance(frame, list) or len(frame) != 4:
            raise ValueError(f"{label}.frame must be a four-number JSON array")
        adjustments = _batch_adjustments(raw_item, label)

        as_clip_path = raw_item.get("as_clip_path", False)
        if not isinstance(as_clip_path, bool):
            raise ValueError(f"{label}.as_clip_path must be a boolean")
        try:
            if as_clip_path:
                _validate_clip_path_disallowed_options(
                    object_kind=raw_item.get("object_kind", "shape"),
                    name=raw_item.get("name"),
                    fill=raw_item.get("fill", "none"),
                    fill_opacity=raw_item.get("fill_opacity"),
                    stroke=raw_item.get("stroke", "none"),
                    stroke_dasharray=raw_item.get("stroke_dasharray"),
                    stroke_width=raw_item.get("stroke_width"),
                    stroke_opacity=raw_item.get("stroke_opacity"),
                    stroke_linecap=raw_item.get("stroke_linecap"),
                    stroke_linejoin=raw_item.get("stroke_linejoin"),
                    filter_id=raw_item.get("filter_id"),
                )
                fragment = render_preset_clip_path_fragment(
                    str(raw_item["preset"]),
                    tuple(frame),
                    adjustments=adjustments,
                    element_id=element_id,
                    rotate=raw_item.get("rotate"),
                )
            else:
                style = _style_from_values(
                    fill=raw_item.get("fill", "none"),
                    fill_opacity=raw_item.get("fill_opacity"),
                    stroke=raw_item.get("stroke", "none"),
                    stroke_dasharray=raw_item.get("stroke_dasharray"),
                    stroke_width=raw_item.get("stroke_width"),
                    stroke_opacity=raw_item.get("stroke_opacity"),
                    stroke_linecap=raw_item.get("stroke_linecap"),
                    stroke_linejoin=raw_item.get("stroke_linejoin"),
                )
                fragment = render_preset_shape_fragment(
                    str(raw_item["preset"]),
                    tuple(frame),
                    adjustments=adjustments,
                    object_kind=str(raw_item.get("object_kind", "shape")),
                    element_id=element_id,
                    name=(
                        str(raw_item["name"])
                        if raw_item.get("name") is not None
                        else None
                    ),
                    style=style,
                    filter_id=(
                        str(raw_item["filter_id"])
                        if raw_item.get("filter_id") is not None
                        else None
                    ),
                    rotate=raw_item.get("rotate"),
                )
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label}: {exc}") from exc
        fragments.append(fragment)
    return fragments


if __name__ == "__main__":
    raise SystemExit(main())
