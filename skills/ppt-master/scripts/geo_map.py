#!/usr/bin/env python3
"""
PPT Master - Geographic Basemap

Render unlabeled Natural Earth land and export matching coordinates for native
slide overlays. All outputs share a centered, aspect-preserving viewport.

Usage:
    python3 scripts/geo_map.py [--output PATH] [--svg-out PATH] [--coords-out PATH] [options]

Examples:
    python3 scripts/geo_map.py --size 1160x440 --output images/world.png --bg transparent
    python3 scripts/geo_map.py --bounds=-10,35,40,65 --svg-out images/europe.svg
    python3 scripts/geo_map.py --points cities.json --arcs routes.json --coords-out coords.json \
        --slide-frame 60,140,1160,440 --output images/world.png

Dependencies:
    Standard library for SVG and coordinates. PNG additionally requires Matplotlib (Agg).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()

_LAND = _SCRIPTS_DIR / "geo_data" / "ne_110m_land.json"
# Robinson's parallel length and ordinate at 5-degree intervals from the equator.
# Reference values: https://github.com/OSGeo/PROJ/blob/master/src/projections/robin.cpp
_ROBINSON = (
    (1.0000, 0.0000), (0.9986, 0.0620), (0.9954, 0.1240), (0.9900, 0.1860),
    (0.9822, 0.2480), (0.9730, 0.3100), (0.9600, 0.3720), (0.9427, 0.4340),
    (0.9216, 0.4958), (0.8962, 0.5571), (0.8679, 0.6176), (0.8350, 0.6769),
    (0.7986, 0.7346), (0.7597, 0.7903), (0.7186, 0.8435), (0.6732, 0.8936),
    (0.6213, 0.9394), (0.5722, 0.9761), (0.5322, 1.0000),
)


def project(lon: float, lat: float, projection: str = "robinson") -> tuple[float, float]:
    """Project degrees onto a unit sphere's map plane, with north pointing up."""
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("longitude must be in [-180,180] and latitude in [-90,90]")
    if projection == "equirectangular":
        return math.radians(lon), math.radians(lat)
    if projection != "robinson":
        raise ValueError(f"Unknown projection: {projection}")
    band = abs(lat) / 5
    i = min(int(band), len(_ROBINSON) - 2)
    x, y = _ROBINSON[i]
    x1, y1 = _ROBINSON[i + 1]
    x += (x1 - x) * (band - i)
    y += (y1 - y) * (band - i)
    return 0.8487 * math.radians(lon) * x, math.copysign(1.3523 * y, lat)


def _viewport(projection, bounds, size):
    """Fit the projected bounds and share the pixel transform with every consumer."""
    west, south, east, north = bounds
    width, height = size
    # Every meridian is linear between table knots. Include the equator even
    # when neither corner is there, since it can be the widest parallel.
    latitudes = [south, *(y for y in range(-85, 90, 5) if south < y < north), north]
    border = [(west, y) for y in latitudes] + [(east, y) for y in reversed(latitudes)]
    xs, ys = zip(*(project(lon, lat, projection) for lon, lat in border))
    span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
    if min(span_x, span_y) <= 0:
        raise ValueError("--bounds is too narrow to project, use a larger region")
    scale = min(width / span_x, height / span_y)
    # Off-screen rings still need finite coordinates before the clip is applied.
    if not math.isfinite(scale * math.tau):
        raise ValueError("--bounds is too narrow to project, use a larger region")
    mid_x, mid_y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    def pixel(lon, lat):
        x, y = project(lon, lat, projection)
        return width / 2 + (x - mid_x) * scale, height / 2 - (y - mid_y) * scale

    return pixel, latitudes, [pixel(*p) for p in border + border[:1]]


def _records(path, option):
    if path is None:
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{option}: invalid JSON in {path}: {exc}") from exc
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{option} must contain a JSON array of objects")
    return rows


def _number(value, field):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number")
    return value


def _coordinates(args, pixel):
    west, south, east, north = args.bounds
    width, height = args.size
    x, y, w, h = args.slide_frame
    points = {}
    for i, row in enumerate(_records(args.points, "--points")):
        key, label = row.get("id"), row.get("label", "")
        if not isinstance(key, str) or not key.strip() or key in points:
            raise ValueError(f"--points[{i}].id must be a unique, non-empty string")
        if not isinstance(label, str):
            raise ValueError(f"--points[{i}].label must be a string")
        lon = _number(row.get("lon"), f"--points[{i}].lon")
        lat = _number(row.get("lat"), f"--points[{i}].lat")
        px, py = pixel(lon, lat)
        points[key] = {
            "id": key, "label": label, "lon": lon, "lat": lat,
            "image_x": px, "image_y": py,
            "slide_x": x + px * (w / width), "slide_y": y + py * (h / height),
            "in_bounds": west <= lon <= east and south <= lat <= north,
        }

    arcs = []
    for i, row in enumerate(_records(args.arcs, "--arcs")):
        src, dst = row.get("from"), row.get("to")
        if not all(isinstance(key, str) and key in points for key in (src, dst)):
            raise ValueError(f"--arcs[{i}] from and to must reference existing point IDs")
        lift = _number(row.get("lift", 0.15), f"--arcs[{i}].lift")
        sx, sy = points[src]["slide_x"], points[src]["slide_y"]
        ex, ey = points[dst]["slide_x"], points[dst]["slide_y"]
        # Offset the midpoint along the normal. Positive lift arches upward
        # in slide space regardless of travel direction (right for vertical).
        normal = lift if ex > sx or (ex == sx and ey >= sy) else -lift
        arcs.append({
            "from": src, "to": dst, "lift": lift,
            "start_x": sx, "start_y": sy, "end_x": ex, "end_y": ey,
            "ctrl_x": (sx + ex) / 2 + (ey - sy) * normal,
            "ctrl_y": (sy + ey) / 2 - (ex - sx) * normal,
        })
    return {
        "projection": args.projection, "bounds": args.bounds,
        "size": args.size, "slide_frame": args.slide_frame,
        "points": list(points.values()), "arcs": arcs,
    }


@dataclass
class _Layer:
    paths: list[list[tuple[float, float]]]
    stroke: str
    width: float
    fill: str = "none"
    dashed: bool = False


def _layers(args, pixel, latitudes):
    """Keep path geometry, paint order and line widths identical in both formats."""
    west, south, east, north = args.bounds
    if args.grid != "none":
        grid = [
            [pixel(lon, lat) for lat in latitudes]
            for lon in range(-150, 180, 30) if west < lon < east
        ]
        grid.extend(
            [pixel(west, lat), pixel(east, lat)]
            for lat in range(-60, 90, 30)
            if south < lat < north and (lat != 0 or args.equator == "none")
        )
        if grid:
            yield _Layer(paths=grid, stroke=args.grid, width=0.6)

    # Keep the source winding in one compound path so holes expose the
    # background. Clip the paint, not the rings, to avoid artificial coasts.
    polygons = json.loads(_LAND.read_text(encoding="utf-8"))["polygons"]
    rings = [[pixel(*p) for p in ring] for polygon in polygons for ring in polygon]
    yield _Layer(paths=rings, stroke=args.coast, width=args.coast_width, fill=args.land)
    if args.equator != "none" and south <= 0 <= north:
        yield _Layer(paths=[[pixel(west, 0), pixel(east, 0)]], stroke=args.equator,
                     width=1, dashed=True)


def _svg_path(points, closed):
    path = "M" + " L".join(f"{x:.4f},{y:.4f}" for x, y in points)
    return path + " Z" if closed else path


def _write_svg(args, border, layers):
    w, h = args.size
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        f'<defs><clipPath id="bounds"><path d="{_svg_path(border, True)}"/></clipPath></defs>',
    ]
    if args.bg != "transparent":
        parts.append(f'<rect width="{w}" height="{h}" fill="{args.bg}"/>')
    parts.append('<g clip-path="url(#bounds)" stroke-linejoin="round">')
    for layer in layers:
        d = " ".join(_svg_path(path, layer.fill != "none") for path in layer.paths)
        dash = ' stroke-dasharray="5 4"' if layer.dashed else ""
        parts.append(
            f'<path fill="{layer.fill}" stroke="{layer.stroke}" stroke-width="{layer.width}"{dash} d="{d}"/>'
        )
    parts.extend(["</g>", "</svg>", ""])
    args.svg_out.write_text("\n".join(parts), encoding="utf-8")


def _write_png(args, border, layers):
    try:
        from matplotlib.backends.backend_agg import RendererAgg
        from matplotlib.colors import to_rgba
        from matplotlib.image import imsave
        from matplotlib.path import Path as MplPath
        from matplotlib.transforms import Affine2D, TransformedPath
    except ImportError as exc:
        raise RuntimeError(
            "PNG requires Matplotlib. Install with 'python3 -m pip install matplotlib' "
            "or use --svg-out without --output."
        ) from exc

    # Use an integer raster directly to avoid figsize/DPI rounding. At 72 DPI
    # one Agg point equals one SVG pixel. Write the requested print DPI on save.
    w, h = args.size
    renderer = RendererAgg(w, h, 72)
    renderer.clear()
    flip = Affine2D().scale(1, -1).translate(0, h)
    gc = renderer.new_gc()
    gc.set_snap(False)
    gc.set_antialiased(True)
    gc.set_joinstyle("round")
    if args.bg != "transparent":
        gc.set_linewidth(0)
        rect = MplPath([(0, 0), (w, 0), (w, h), (0, h), (0, 0)], closed=True)
        renderer.draw_path(gc, rect, flip, to_rgba(args.bg))
    gc.set_clip_path(TransformedPath(MplPath(border, closed=True), flip))
    for layer in layers:
        closed = layer.fill != "none"
        path = MplPath.make_compound_path(*(MplPath(r, closed=closed) for r in layer.paths))
        path.should_simplify = False
        gc.set_linewidth(layer.width if layer.stroke != "none" else 0)
        gc.set_foreground(layer.stroke)
        gc.set_dashes(0, [5, 4] if layer.dashed else None)
        renderer.draw_path(gc, path, flip, to_rgba(layer.fill) if closed else None)
    gc.restore()
    imsave(args.output, renderer.buffer_rgba(), format="png", origin="upper", dpi=args.dpi)


def _size(value):
    if not re.fullmatch(r"[0-9]+[xX][0-9]+", value):
        raise argparse.ArgumentTypeError("expected WxH in pixels, e.g. 1160x440")
    width, height = map(int, value.lower().split("x"))
    if min(width, height) <= 0:
        raise argparse.ArgumentTypeError("width and height must be positive")
    return width, height


def _rectangle(value):
    try:
        numbers = tuple(map(float, value.split(",")))
    except ValueError:
        numbers = ()
    if len(numbers) != 4 or not all(map(math.isfinite, numbers)):
        raise argparse.ArgumentTypeError("expected four comma-separated finite numbers")
    return numbers


def _color(value, keyword=None):
    if value == keyword or re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return value
    extra = f" or {keyword!r}" if keyword else ""
    raise argparse.ArgumentTypeError(f"expected #RRGGBB{extra}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render an unlabeled land map and coordinates for native slide overlays.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
        epilog=(
            "Select one or more outputs. Only PNG requires Matplotlib.\n"
            "Maps fit --size without stretching. Points and arcs appear only in the JSON.\n"
            "Arc start_x/y, end_x/y and ctrl_x/y are slide coordinates. Positive lift offsets\n"
            "the control point upward by a fraction of the chord length (default 0.15)."
        ),
    )
    parser.add_argument("--projection", choices=("robinson", "equirectangular"), default="robinson",
                        help="Map projection (default: robinson).")
    parser.add_argument("--bounds", type=_rectangle, metavar="LON_MIN,LAT_MIN,LON_MAX,LAT_MAX",
                        help="Geographic crop in degrees (default: -180,-60,180,82).")
    parser.add_argument("--include-antarctica", action="store_true",
                        help="Extend the default southern limit to -90. Explicit --bounds takes precedence.")
    parser.add_argument("--size", type=_size, default=(1160, 440), metavar="WxH",
                        help="Exact pixel canvas (default: 1160x440).")
    parser.add_argument("--dpi", type=int, default=200, help="PNG resolution in DPI (default: 200).")
    parser.add_argument("--bg", type=lambda s: _color(s, "transparent"), default="transparent",
                        help="Canvas color #RRGGBB or transparent (default).")
    parser.add_argument("--land", type=_color, default="#B6C8D5", help="Land fill #RRGGBB.")
    parser.add_argument("--coast", type=lambda s: _color(s, "none"), default="none",
                        help="Coastline #RRGGBB or none (default).")
    parser.add_argument("--coast-width", type=float, default=0.7, help="Coastline width in pixels (default: 0.7).")
    parser.add_argument("--grid", type=lambda s: _color(s, "none"), default="none",
                        help="30-degree graticule #RRGGBB or none (default).")
    parser.add_argument("--equator", type=lambda s: _color(s, "none"), default="none",
                        help="Dashed equator #RRGGBB or none (default).")
    parser.add_argument("--points", type=Path, help='JSON array of {"id":"01","label":"City","lon":10,"lat":30}.')
    parser.add_argument("--arcs", type=Path, help='JSON array of {"from":"01","to":"02","lift":0.15}.')
    parser.add_argument("--slide-frame", type=_rectangle, metavar="X,Y,W,H",
                        help="On-slide rectangle (default: 0,0,width,height).")
    parser.add_argument("--output", type=Path, help="PNG basemap path.")
    parser.add_argument("--svg-out", type=Path, help="Vector SVG path, reusable as an external <image> asset.")
    parser.add_argument("--coords-out", type=Path, help="Projected points and quadratic arcs JSON path.")
    return parser


def _validate(args):
    outputs = [p for p in (args.output, args.svg_out, args.coords_out) if p is not None]
    if not outputs:
        raise ValueError("select at least one of --output, --svg-out or --coords-out")
    if (args.points or args.arcs or args.slide_frame) and not args.coords_out:
        raise ValueError("use --coords-out to save --points, --arcs or --slide-frame coordinates")
    if args.arcs and not args.points:
        raise ValueError("--arcs requires --points for endpoint IDs")
    reserved = {_LAND.resolve(), *(p.resolve() for p in (args.points, args.arcs) if p)}
    for path in outputs:
        resolved = path.resolve()
        if resolved in reserved or path.is_dir():
            raise ValueError(f"select a distinct output file for each input and output: {path}")
        reserved.add(resolved)
    args.bounds = args.bounds or (-180, -90 if args.include_antarctica else -60, 180, 82)
    west, south, east, north = args.bounds
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("--bounds requires -180 <= west < east <= 180 and -90 <= south < north <= 90")
    args.slide_frame = args.slide_frame or (0, 0, *args.size)
    if min(args.slide_frame[2:]) <= 0:
        raise ValueError("--slide-frame width and height must be positive")
    # PNG pHYs encodes pixels per metre as an unsigned 32-bit integer.
    if not 0 < args.dpi <= (2**32 - 1) * 0.0254:
        raise ValueError("--dpi must be positive and fit PNG's pixels-per-metre field")
    if args.output and 4 * math.prod(args.size) >= 2**31:
        raise ValueError("--size exceeds a 2 GiB RGBA buffer, reduce the output dimensions")
    if not math.isfinite(args.coast_width) or args.coast_width < 0:
        raise ValueError("--coast-width must be a nonnegative finite number")
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    # argparse otherwise interprets a leading negative CSV value as an option.
    tokens = []
    for arg in sys.argv[1:] if argv is None else argv:
        if tokens and tokens[-1] in ("--bounds", "--slide-frame") and re.match(r"-[\d.]", arg):
            tokens[-1] += "=" + arg
        else:
            tokens.append(arg)
    args = parser.parse_args(tokens)
    try:
        outputs = _validate(args)
        pixel, latitudes, border = _viewport(args.projection, args.bounds, args.size)
        coords = _coordinates(args, pixel)
        if args.coords_out:
            payload = json.dumps(coords, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if args.output or args.svg_out:
            layers = list(_layers(args, pixel, latitudes))
        for path in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
        if args.output:
            _write_png(args, border, layers)
        if args.svg_out:
            _write_svg(args, border, layers)
        if args.coords_out:
            args.coords_out.write_text(payload, encoding="utf-8")
    except MemoryError:
        print("Error: insufficient memory, reduce --size or use --svg-out alone", file=sys.stderr)
        return 1
    except (OSError, ValueError, OverflowError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps({
        "projection": args.projection, "size": args.size, "points": len(coords["points"]),
        "arcs": len(coords["arcs"]), "outputs": [str(p) for p in outputs],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
