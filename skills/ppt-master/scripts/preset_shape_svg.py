#!/usr/bin/env python3
"""
PPT Master - Preset Shape SVG Fragment Tool

Browse and inspect DrawingML presets, print compact canonical native-preset
SVG groups to stdout, or expand inline ``data-pptx-preset`` shorthands in place
into canonical authored presets and ``<clipPath>`` fragments.

Usage:
    python3 scripts/preset_shape_svg.py list [--grouped] [--search QUERY]
    python3 scripts/preset_shape_svg.py describe PRESET [--compact]
    python3 scripts/preset_shape_svg.py render PRESET --id ID --frame X Y W H
    python3 scripts/preset_shape_svg.py render-batch --input FILE_OR_DASH
    python3 scripts/preset_shape_svg.py expand PATH [PATH ...] [--dry-run] [--json]

Examples:
    python3 scripts/preset_shape_svg.py list --search arrow
    python3 scripts/preset_shape_svg.py describe rightArrow --compact
    python3 scripts/preset_shape_svg.py render rightArrow --id next-step \
        --frame 160 210 320 112 --fill "#2563EB" --stroke none
    python3 scripts/preset_shape_svg.py render-batch --input shapes.json
    python3 scripts/preset_shape_svg.py expand projects/my_deck

Dependencies:
    None (only uses standard library and local PPT Master modules)
"""

from __future__ import annotations

import argparse
import json
import sys
from difflib import get_close_matches
from pathlib import Path
from typing import Mapping, Sequence

from cli_args import expand_rect_args
from console_encoding import configure_utf8_stdio, read_utf8_stdin
from pptx_shapes import CONNECTOR_PRESET_TYPES, get_preset_registry
from pptx_shapes.semantics import get_preset_shape_semantics
from pptx_to_svg.preset_authoring import (
    _validate_adjustments,
    authored_preset_layout,
    normalize_preset_adjustments,
    render_preset_clip_path_fragment,
    render_preset_shape_fragment,
)
from pptx_to_svg.preset_shorthand import (
    expand_preset_shorthands_in_file,
    resolve_expand_targets,
)
from svg_to_pptx.drawingml.utils import parse_shape_spec_json


configure_utf8_stdio()


_STYLE_FIELDS = (
    "fill",
    "fill_opacity",
    "stroke",
    "stroke_dasharray",
    "stroke_width",
    "stroke_opacity",
    "stroke_linecap",
    "stroke_linejoin",
    "stroke_miterlimit",
    "marker_start",
    "marker_end",
)
_BATCH_ITEM_FIELDS = frozenset({
    "preset",
    "id",
    "frame",
    "object_kind",
    "start_target",
    "end_target",
    "name",
    *_STYLE_FIELDS,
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


def _format_human_number(raw_val: float, *, is_angle: bool) -> str:
    """Format a DrawingML numeric guide value in human-friendly deg or % units."""
    divisor, suffix = (60000.0, "deg") if is_angle else (1000.0, "%")
    scaled = raw_val / divisor
    rounded = round(scaled, 3)
    if rounded == int(rounded):
        return f"{int(rounded)}{suffix}"
    return f"{rounded:.3f}".rstrip("0").rstrip(".") + suffix


def _format_human_adjustment(formula: str, *, is_angle: bool) -> str | None:
    """Format a default ``val <int>`` formula in human-friendly deg or % units."""
    parts = formula.split()
    if len(parts) != 2 or parts[0] != "val":
        return None
    try:
        raw_val = int(parts[1])
    except ValueError:
        return None
    return _format_human_number(raw_val, is_angle=is_angle)


def _effective_adjustment_value(
    definition: object,
    evaluated: object,
    guide_name: str,
) -> float | None:
    """Return the post-pin effective value when OOXML clamps an adjustment guide."""
    guides = getattr(definition, "guides", ())
    eval_guides = getattr(evaluated, "guides", {})
    for gd in guides:
        parts = gd.formula.split()
        if len(parts) == 4 and parts[0] == "pin" and parts[2] == guide_name:
            return eval_guides.get(gd.name)
    # leftCircularArrow negates abs(adj2) into a2 before pinning into aAng.
    if (
        getattr(definition, "name", None) == "leftCircularArrow"
        and guide_name == "adj2"
        and "aAng" in eval_guides
    ):
        return eval_guides["aAng"]
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Inspect DrawingML presets, print compact canonical preset SVG "
            "fragments, or expand inline data-pptx-preset shorthands in place."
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
        help="Evaluate text bounds and connection sites in parent coordinates. Accepts X Y W H or X,Y,W,H.",
    )
    describe_parser.add_argument(
        "--rotate",
        type=float,
        help="Rotate clockwise around the --frame center in degrees. Text bounds stay axis-aligned.",
    )
    describe_parser.add_argument(
        "--adjust",
        action="append",
        default=[],
        metavar="NAME=FORMULA",
        help="Repeat for multiple guides, e.g. adj3=33%%, adj1=222deg or 'adj3=val 33000'.",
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
        help="SVG frame in the fragment's insertion coordinate space. Accepts X Y W H or X,Y,W,H.",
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
        "--stroke-miterlimit",
        help="Unitless SVG miter limit for a stroked preset.",
    )
    for end in ("start", "end"):
        render_parser.add_argument(
            f"--{end}-target", metavar="ID:IDX",
            help=f"Attach the connector {end} to a same-page SVG shape and zero-based site.",
        )
        render_parser.add_argument(
            f"--marker-{end}",
            help=(
                f"Local marker id or url(#id) at the {end} of an unfilled, "
                "open stroke. Define the marker in the page's <defs>."
            ),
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

    expand_parser = subparsers.add_parser(
        "expand",
        help="Expand inline data-pptx-preset shorthands in SVG files in place.",
    )
    expand_parser.add_argument(
        "paths",
        nargs="+",
        metavar="PATH",
        help=(
            "Project directory (resolves svg_output/*.svg), SVG directory, "
            "or one or more .svg file paths."
        ),
    )
    expand_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and count expandable shorthands without modifying files.",
    )
    expand_parser.add_argument(
        "--json",
        action="store_true",
        help="Report newly expanded items with parent-local axis-aligned DrawingML text bounds "
             "after center rotation (text_rect_px or null) and rotated text_corners_px.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(expand_rect_args(argv, "--frame"))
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

    if args.command in ("describe", "render") and args.preset not in registry:
        names = {name.casefold(): name for name in registry.names}
        key = args.preset.casefold()
        matches = [key] if key in names else get_close_matches(key, names, n=1, cutoff=0.7)
        hint = f" Did you mean {names[matches[0]]!r}?" if matches else ""
        print(f"Unknown DrawingML preset: {args.preset!r}.{hint}", file=sys.stderr)
        return 1

    if args.command == "describe":
        definition = registry.get(args.preset)
        if args.rotate is not None and args.frame is None:
            print("Error: --rotate requires --frame X Y W H", file=sys.stderr)
            return 1
        layout = None
        try:
            supplied = _parse_adjustments(args.adjust)
            normalized_adjust = normalize_preset_adjustments(supplied)
            evaluated = _validate_adjustments(args.preset, normalized_adjust)
            if args.frame is not None:
                layout = authored_preset_layout(
                    args.preset, tuple(args.frame), adjustments=normalized_adjust, rotate=args.rotate,
                )
                evaluated = layout.geometry
        except (OverflowError, ValueError) as exc:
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
                raw_val = evaluated.adjustments[guide.name]
                entry["evaluated_value"] = raw_val
                entry["evaluated_human"] = _format_human_number(raw_val, is_angle=is_angle)
                effective = _effective_adjustment_value(definition, evaluated, guide.name)
                if effective is not None and abs(effective - raw_val) > 1e-6:
                    entry["effective_value"] = round(effective, 3)
                    entry["effective_human"] = _format_human_number(
                        effective, is_angle=is_angle
                    )
                    entry["clamped"] = True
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
        if layout and layout.text_rect_px:
            text_rectangle_px = dict(zip(("x", "y", "width", "height"), layout.text_rect_px))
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
        if supplied or (args.compact and adjustments):
            values = supplied or {guide.name: guide.formula for guide in definition.adjustments}
            payload["data-pptx-adj"] = "; ".join(f"{name}={value}" for name, value in values.items())
        if layout:
            payload["connection_sites_px"] = [
                {"idx": i, "x": round(x, 2), "y": round(y, 2)}
                for i, (x, y) in enumerate(layout.connection_sites_px)
            ]
            if layout.transform:
                payload["transform"] = layout.transform
                payload["text_corners_px"] = layout.text_corners_px or None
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

    if args.command == "expand":
        return _run_expand(args.paths, dry_run=args.dry_run, as_json=args.json)

    try:
        adjustments = _parse_adjustments(args.adjust)
        if args.as_clip_path:
            _validate_clip_path_disallowed_options(vars(args))
            fragment = render_preset_clip_path_fragment(
                args.preset,
                tuple(args.frame),
                adjustments=adjustments,
                element_id=args.element_id,
                rotate=args.rotate,
            )
        else:
            style = _style_from_values(vars(args))
            fragment = render_preset_shape_fragment(
                args.preset,
                tuple(args.frame),
                adjustments=adjustments,
                object_kind=args.object_kind,
                start_target=_parse_target(args.start_target),
                end_target=_parse_target(args.end_target),
                element_id=args.element_id,
                name=args.name,
                style=style,
                filter_id=args.filter_id,
                rotate=args.rotate,
            )
    except (OverflowError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(fragment)
    return 0


def _parse_target(value: object) -> tuple[str, int] | None:
    if value is None:
        return None
    target, _, site = str(value).rpartition(":")
    if not target or not site.isascii() or not site.isdecimal():
        raise ValueError(f"Invalid connector target {value!r}, expected ID:IDX")
    return target, int(site)


def _validate_clip_path_disallowed_options(item: Mapping[str, object]) -> None:
    if item.get("object_kind", "shape") != "shape":
        raise ValueError("--as-clip-path cannot be combined with connector object_kind")
    disallowed = [
        key for key in (*_STYLE_FIELDS, "filter_id", "name", "start_target", "end_target")
        if key in item and item[key] != ("none" if key in {"fill", "stroke"} else None)
    ]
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


def _style_from_values(item: Mapping[str, object]) -> dict[str, str]:
    """Map CLI and batch fields to the same preset style contract."""
    style = {"fill": "none", "stroke": "none"}
    for key in _STYLE_FIELDS:
        if key not in item:
            continue
        value = item[key]
        if value is None and key not in {"fill", "stroke"}:
            continue
        if key in {"marker_start", "marker_end"}:
            if not isinstance(value, str):
                raise ValueError(f"{key} requires a local marker id or url(#id)")
            if not value.startswith("url("):
                value = f"url(#{value})"
        style[key.replace("_", "-")] = str(value)
    if style["stroke"] == "none":
        for name in ("stroke-width", "stroke-miterlimit", "marker-start", "marker-end"):
            if name in style:
                raise ValueError(f"--{name} requires a non-none --stroke")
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
        payload = parse_shape_spec_json(raw)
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
                _validate_clip_path_disallowed_options(raw_item)
                fragment = render_preset_clip_path_fragment(
                    str(raw_item["preset"]),
                    tuple(frame),
                    adjustments=adjustments,
                    element_id=element_id,
                    rotate=raw_item.get("rotate"),
                )
            else:
                style = _style_from_values(raw_item)
                fragment = render_preset_shape_fragment(
                    str(raw_item["preset"]),
                    tuple(frame),
                    adjustments=adjustments,
                    object_kind=str(raw_item.get("object_kind", "shape")),
                    start_target=_parse_target(raw_item.get("start_target")),
                    end_target=_parse_target(raw_item.get("end_target")),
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
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError(f"{label}: {exc}") from exc
        fragments.append(fragment)
    return fragments


def _run_expand(
    raw_paths: Sequence[str],
    *,
    dry_run: bool,
    as_json: bool,
) -> int:
    try:
        targets = resolve_expand_targets(list(raw_paths))
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    total_shapes = 0
    total_clips = 0
    changed_files = 0
    per_file: list[dict[str, object]] = []
    errors: list[dict[str, str]] = []
    if not targets:
        errors.append({
            "file": ", ".join(raw_paths),
            "error": "No SVG files found. Pass an SVG file or a directory containing SVG files.",
        })

    for svg_path in targets:
        try:
            stats = expand_preset_shorthands_in_file(svg_path, dry_run=dry_run)
        except (OSError, OverflowError, ValueError) as exc:
            errors.append({"file": str(svg_path), "error": str(exc)})
            continue
        if stats.total > 0:
            changed_files += 1
            total_shapes += stats.shapes
            total_clips += stats.clips
            entry: dict[str, object] = {
                "file": str(svg_path),
                "shapes": stats.shapes,
                "clips": stats.clips,
            }
            if stats.items:
                entry["items"] = list(stats.items)
            per_file.append(entry)

    if as_json:
        payload = {
            "dry_run": dry_run,
            "files_scanned": len(targets),
            "files_changed": changed_files,
            "expanded": total_shapes + total_clips,
            "shapes": total_shapes,
            "clips": total_clips,
            "changed": per_file,
            "errors": errors,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        prefix = "[PRESET-EXPAND] dry-run" if dry_run else "[PRESET-EXPAND]"
        chg_label = "would_change" if dry_run else "changed"
        print(
            f"{prefix} files={len(targets)} {chg_label}={changed_files} "
            f"expanded={total_shapes + total_clips} "
            f"(shapes={total_shapes}, clips={total_clips})"
        )
    if errors:
        for err in errors:
            print(f"Error: {err['file']}: {err['error']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
