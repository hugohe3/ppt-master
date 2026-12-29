#!/usr/bin/env python3
"""
PPT Master - Geographic Basemap

Render unlabeled world, city and regional maps with matching coordinates for
native slide overlays. See scripts/docs/geo-map.md for sources and attribution.

Usage:
    python3 scripts/geo_map.py project --coords PATH --frame X,Y,W,H [--fit meet|slice] [--regions KEYS] [options]
    python3 scripts/geo_map.py [--output PATH] [--svg-out PATH] [--fragment-out PATH] [--coords-out PATH] [options]

Examples:
    python3 scripts/geo_map.py --size 1160x440 --output images/world.png --bg transparent
    python3 scripts/geo_map.py --bounds=-10,35,40,65 --svg-out images/europe.svg
    python3 scripts/geo_map.py --source china-admin --adcode 500000 --svg-out images/region.svg
    python3 scripts/geo_map.py --source gbopen --country DEU --adm 1 --svg-out images/states.svg
    python3 scripts/geo_map.py --source ne-admin --country FRA,DEU --fills colors.json --svg-out countries.svg
    python3 scripts/geo_map.py --source geojson --geojson areas.json --only A,B --fragment-out fragments/areas.svg
    python3 scripts/geo_map.py --points cities.json --arcs routes.json --coords-out coords.json \
        --slide-frame 60,140,1160,440 --output images/world.png

Dependencies:
    Standard library for SVG and coordinates. Vector PNG uses Matplotlib (Agg).
    Esri raster PNG uses Pillow.
"""

from __future__ import annotations

import argparse
import errno
import json
import math
import re
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from itertools import chain, groupby, pairwise
from pathlib import Path
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import geo_map_sources as sources  # noqa: E402
from cli_args import expand_rect_args  # noqa: E402
from console_encoding import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()

_LAND = _SCRIPTS_DIR / "geo_data" / "ne_110m_land.json"
_TILED = ("city", "esri-light", "esri-dark")
_REGIONAL = ("china-admin", "geojson", "gbopen", "ne-admin")
_VECTOR_REQUIRED = (
    "--svg-out requires a vector source: natural-earth, city via OpenFreeMap, "
    "china-admin, geojson, gbopen or ne-admin. Omit --svg-out for an Esri PNG."
)
_THEMES = {
    "light": dict(bg="#F6F5F0", water="#93C7DB", road="#D0C5B7", park="#DCE9D8",
                  land="#D6DFE4", coast="#FAFAF8", highlight_fill="#327B9B"),
    "dark": dict(bg="#172332", water="#285776", road="#687B8C", park="#203F3D",
                 land="#374D60", coast="#91A7B9", highlight_fill="#ECA462"),
}
_Pixel = Callable[[float, float], sources.Point]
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
    if projection == "mercator":
        return sources.mercator(lon, lat)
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


def _record_source(raw: str | None, option: str) -> Path | str | None:
    """Resolve paths once so collision checks and record loading agree."""
    if raw is None:
        return None
    if not raw.strip():
        kind = "object" if option == "--fills" else "array"
        raise ValueError(f"{option} requires a non-empty file path or inline JSON {kind}")
    path = Path(raw)
    # Let --fills diagnose JSON scalars as non-objects while giving existing files priority.
    if option != "--fills" and not raw.lstrip().startswith(("[", "{")):
        return path
    try:
        path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return raw
    except OSError as exc:
        # Prefer the native Windows code since unrelated failures can map to EINVAL.
        winerror = getattr(exc, "winerror", None)
        if winerror in {123, 206} or (
            winerror is None and exc.errno in {errno.ENAMETOOLONG, errno.EINVAL}
        ):
            return raw
        raise OSError(f"{option}: cannot check input path: {exc}") from exc
    return path


def _read_json(source: Path | str, option: str) -> object:
    if isinstance(source, str):
        try:
            return json.loads(source)
        except ValueError as exc:
            looks_like_path = source.lower().endswith(".json") or "/" in source or "\\" in source
            hint = "file not found or " if looks_like_path else ""
            raise ValueError(f"{option}: {hint}invalid inline JSON: {exc}") from exc
    try:
        return json.loads(source.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{option}: invalid JSON in {source}: {exc}") from exc


def _records(source: Path | str | None, option: str) -> list[dict]:
    if source is None:
        return []
    rows = _read_json(source, option)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{option} must contain a JSON array of objects")
    return rows


def _fills(source: Path | str) -> dict[str, str]:
    fills = _read_json(source, "--fills")
    if not isinstance(fills, dict):
        raise ValueError("--fills must contain a JSON object mapping region keys to #RRGGBB colors")
    for key, color in fills.items():
        if not key.strip():
            raise ValueError("--fills keys must be non-empty strings")
        try:
            _color(color)
        except argparse.ArgumentTypeError as exc:
            raise ValueError(f"--fills[{key!r}]: {exc}") from exc
    return fills


def _region_keys(region: sources.Region | dict) -> tuple[str | None, ...]:
    """Return the same lookup keys in paint priority order for features and saved rows."""
    if isinstance(region, sources.Region):
        values = region.region_id, region.adcode, region.name
    else:
        values = region.get("id"), region.get("adcode"), region.get("name")
    return tuple(str(value) if value is not None else None for value in values)


def _requested_keys(value: str, option: str) -> set[str]:
    keys = {key.strip() for key in value.split(",") if key.strip()}
    if not keys:
        raise ValueError(f"{option} requires at least one region ID, adcode or name")
    return keys


def _select_regions(rows, requested: set[str], option: str):
    selected = []
    missing = requested.copy()
    for row in rows:
        matches = requested.intersection(_region_keys(row))
        if matches:
            selected.append(row)
            missing.difference_update(matches)
    if missing:
        keys = ", ".join(sorted(missing))
        if option == "--only":
            raise ValueError(f"Unknown --only region keys: {keys}")
        print(f"Warning: unmatched {option} keys: {keys}", file=sys.stderr)
    return selected


def _number(value, field):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number")
    return value


def _points(args: argparse.Namespace) -> dict[str, dict]:
    points = {}
    for i, row in enumerate(_records(args.points, "--points")):
        key, label = row.get("id"), row.get("label", "")
        if not isinstance(key, str) or not key.strip() or key in points:
            raise ValueError(f"--points[{i}].id must be a unique, non-empty string")
        if not isinstance(label, str):
            raise ValueError(f"--points[{i}].label must be a string")
        resolved_name = None
        if "query" in row:
            if getattr(args, "command", None) == "project":
                raise ValueError("Offline project requires explicit lon and lat, not query")
            if args.source == "geojson":
                raise ValueError("Offline --source geojson requires explicit lon and lat")
            if "lon" in row or "lat" in row or not isinstance(row["query"], str) or not row["query"].strip():
                raise ValueError(f"--points[{i}] requires either lon and lat or a non-empty query")
            lon, lat, resolved_name = sources.geocode(
                row["query"], args.geocode_region, args.cache_dir, bounds=args.bounds,
            )
        else:
            lon = _number(row.get("lon"), f"--points[{i}].lon")
            lat = _number(row.get("lat"), f"--points[{i}].lat")
        project(lon, lat, args.projection)
        if args.projection == "mercator" and abs(lat) > sources.MERCATOR_LIMIT:
            raise ValueError(f"--points[{i}].lat is outside Web Mercator")
        entry = {"id": key, "label": label, "lon": lon, "lat": lat}
        if resolved_name:
            entry["resolved_name"] = resolved_name
        points[key] = entry
    return points


def _position(args: argparse.Namespace, px: float, py: float) -> dict[str, float]:
    width, height = args.size
    x, y, w, h = args.slide_frame
    return {
        "image_x": px, "image_y": py,
        "slide_x": x + px * (w / width), "slide_y": y + py * (h / height),
    }


def _place_points(args, pixel, points):
    west, south, east, north = args.bounds
    for point in points.values():
        lon, lat = point["lon"], point["lat"]
        point.update(_position(args, *pixel(lon, lat)))
        point["in_bounds"] = west <= lon <= east and south <= lat <= north


def _coordinates(args: argparse.Namespace, pixel: _Pixel, points: dict[str, dict]) -> dict:
    _place_points(args, pixel, points)
    arcs = _arcs(points, _records(args.arcs, "--arcs"))
    return {
        "projection": args.projection, "bounds": args.bounds,
        "size": args.size, "slide_frame": args.slide_frame,
        "points": list(points.values()), "arcs": arcs,
    }


def _arcs(points, rows):
    arcs = []
    for i, row in enumerate(rows):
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
    return arcs


@dataclass
class _Layer:
    paths: list[sources.Line]
    stroke: str
    width: float
    fill: str = "none"
    dashed: bool = False
    even_odd: bool = False
    feature_index: int | None = None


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


def _city_layers(args: argparse.Namespace, grid: sources.TileGrid) -> list[_Layer]:
    """Order the complete map by layer, independent of tile and feature order."""
    styles = {
        "park": (args.park, 0), "water": (args.water, 0), "waterway": (args.water, 1.2),
        "boundary": (args.boundary, 0.6), "rail": (args.rail, 0.8),
        "secondary": (args.road, 0.8), "primary": (args.road, 1.2),
        "trunk": (args.road, 1.6), "motorway": (args.road, 2.1), "bridge": (args.road, 2.3),
    }
    groups = {key: [] for key, (color, _) in styles.items() if color != "none"}
    if not groups:
        return []
    for key, paths in sources.city_paths(grid, args.cache_dir, set(groups)):
        groups[key].append(paths)
    layers = []
    for key, features in groups.items():
        color, width = styles[key]
        if not width:
            # Each feature owns its holes. Overlapping tile buffers must not
            # cancel one another under the SVG even-odd rule.
            layers.extend(_Layer(paths=p, stroke="none", width=0, fill=color, even_odd=True)
                          for p in features)
        elif features:
            paths = [path for feature in features for path in feature]
            layers.append(_Layer(paths=paths, stroke=color, width=width, dashed=key == "rail"))
    return layers


def _ring_moments(ring: sources.Line) -> tuple[float, float, float]:
    """Return signed double area and area-weighted centroid in image space."""
    area = mx = my = 0.0
    for (x, y), (u, v) in pairwise(ring):
        cross = x * v - u * y
        area += cross
        mx += (x + u) * cross
        my += (y + v) * cross
    return area, mx / 3, my / 3


def _inside_ring(point: sources.Point, ring: sources.Line) -> bool:
    """Count horizontal ray crossings using a half-open interval at each vertex."""
    x, y = point
    inside = False
    for (ax, ay), (bx, by) in pairwise(ring):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return inside


def _cross(a: sources.Point, b: sources.Point, c: sources.Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _path_visible(path: sources.Line, border: sources.Line) -> bool:
    """Test the actual projected clip path, including curved Robinson meridians."""
    if _inside_ring(path[0], border):
        return True
    for a, b in pairwise(path):
        left, right = sorted((a[0], b[0]))
        top, bottom = sorted((a[1], b[1]))
        for c, d in pairwise(border):
            if ((c[0] < left and d[0] < left) or (c[0] > right and d[0] > right)
                    or (c[1] < top and d[1] < top) or (c[1] > bottom and d[1] > bottom)):
                continue
            # With overlapping boxes, each segment must straddle the other
            # segment's line. Include touches and collinear overlap.
            if (_cross(a, b, c) * _cross(a, b, d) <= 0
                    and _cross(c, d, a) * _cross(c, d, b) <= 0):
                return True
    return False


def _polygon_visible(rings: sources.Polygon, border: sources.Line) -> bool:
    if any(_path_visible(ring, border) for ring in rings):
        return True
    # No edges meet. The entire viewport may be in the fill or in a hole.
    return _inside_ring(border[0], rings[0]) and not any(
        _inside_ring(border[0], hole) for hole in rings[1:]
    )


def _region_layers(
    args: argparse.Namespace, pixel: _Pixel, features: list[sources.Region],
    clip: sources.Line | None = None,
) -> tuple[list[_Layer], list[dict]]:
    layers, regions, lines = [], [], []
    width, height = args.size
    fills = args.fills or {}
    unmatched = set(fills)
    for index, feature in enumerate(features):
        keys = _region_keys(feature)
        # A key still matches when a higher-priority color wins or the crop hides the feature.
        unmatched.difference_update(keys)
        if not args.highlight.isdisjoint(keys):
            fill = args.highlight_fill
        else:
            fill = next((fills[key] for key in keys if key in fills), args.land)
        visible = False
        area = mx = my = 0.0
        for polygon in feature.polygons:
            rings = []
            for i, points in enumerate(polygon):
                ring = [pixel(*p) for p in points]
                a, x, y = _ring_moments(ring)
                # Agg uses non-zero winding. Normalize GeoJSON holes even when
                # the source did not follow the right-hand rule.
                if (i == 0 and a < 0) or (i > 0 and a > 0):
                    ring.reverse()
                    a, x, y = -a, -x, -y
                rings.append(ring)
                area += a
                mx += x
                my += y
            # Keep the full feature centroid even when only one island is visible.
            if clip is None or _polygon_visible(rings, clip):
                visible = True
                layers.append(_Layer(paths=rings, stroke=args.coast, width=args.coast_width,
                                     fill=fill, even_odd=True, feature_index=index))
        if area > 0 and visible:
            px, py = mx / area, my / area
            region_id, adcode, name = keys
            regions.append({
                "name": name, "adcode": feature.adcode, "id": region_id or adcode,
                **({"fill": fill} if args.fills is not None else {}),
                "in_bounds": 0 <= px <= width and 0 <= py <= height,
                **_position(args, px, py),
            })
        for line in feature.lines:
            path = [pixel(*p) for p in line]
            if clip is None or _path_visible(path, clip):
                lines.append(path)
    if unmatched:
        print(f"Warning: unmatched --fills keys: {', '.join(sorted(unmatched))}", file=sys.stderr)
    if lines:
        color = args.boundary if args.boundary != "none" else args.coast
        layers.append(_Layer(paths=lines, stroke=color, width=args.coast_width))
    return layers, regions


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
        rule = ' fill-rule="evenodd"' if layer.even_odd else ""
        parts.append(
            f'<path fill="{layer.fill}" stroke="{layer.stroke}" stroke-width="{layer.width}"{dash}{rule} d="{d}"/>'
        )
    parts.extend(["</g>", "</svg>", ""])
    args.svg_out.write_text("\n".join(parts), encoding="utf-8")


def _write_fragment(args: argparse.Namespace, features: list[sources.Region], layers: list[_Layer]) -> None:
    """Combine each feature's normalized rings into one editable, unclipped path."""
    w, h = args.size
    root = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox=f"0 0 {w} {h}",
                      width=str(w), height=str(h))
    group = ET.SubElement(root, "g", id="geo-map-regions")
    used = set()
    # Polygon layers are contiguous per feature. Names and business IDs need not be unique.
    for index, batch in groupby(layers, key=lambda layer: layer.feature_index):
        parts = list(batch)
        layer = parts[0]
        path = ET.SubElement(group, "path", fill=layer.fill, stroke=layer.stroke)
        if layer.stroke != "none":
            path.set("stroke-width", str(layer.width))
        if index is None:
            path.set("id", "geo-map-boundaries")
        else:
            key, adcode, name = _region_keys(features[index])
            region_id = key or adcode
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", region_id or name).strip("-") or str(index + 1)
            base = svg_id = f"region-{slug}"
            suffix = 2
            while svg_id in used:
                svg_id = f"{base}-{suffix}"
                suffix += 1
            used.add(svg_id)
            path.set("id", svg_id)
            path.set("data-pptx-shape-name", name or region_id or svg_id)
            if region_id:
                path.set("data-region-id", region_id)
            if name:
                path.set("data-region-name", name)
        path.set("d", " ".join(_svg_path(line, index is not None) for part in parts for line in part.paths))
    args.fragment_out.write_text(ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")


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
    if isinstance(value, str) and (value == keyword or re.fullmatch(r"#[0-9a-fA-F]{6}", value)):
        return value
    extra = f" or {keyword!r}" if keyword else ""
    raise argparse.ArgumentTypeError(f"expected #RRGGBB{extra}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render an unlabeled geographic basemap and coordinates for native slide overlays.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
        epilog=(
            "Select one or more outputs. Vector PNG uses Matplotlib. Esri PNG uses Pillow.\n"
            "Maps fit --size without stretching. Points and arcs appear only in the JSON.\n"
            "Arc start_x/y, end_x/y and ctrl_x/y are slide coordinates. Positive lift offsets\n"
            "the control point upward by a fraction of the chord length (default 0.15)."
        ),
    )
    project_parser = parser.add_subparsers(dest="command").add_parser(
        "project", help="Project saved coordinates into a slide frame offline", allow_abbrev=False)
    project_parser.add_argument("--coords", type=Path, required=True, help="Saved --coords-out JSON")
    project_parser.add_argument("--frame", type=_rectangle, required=True, metavar="X,Y,W,H")
    project_parser.add_argument("--fit", choices=("meet", "slice"), default="meet")
    project_parser.add_argument("--regions", metavar="KEYS",
                                help="Filter by comma-separated region IDs, adcodes or names without refitting.")
    project_parser.add_argument(
        "--points",
        help="Extra points JSON file path or inline JSON array with unique id, lon and lat",
    )
    parser.add_argument("--source", choices=("natural-earth", *_TILED, *_REGIONAL),
                        default="natural-earth", help="Basemap source (default: offline natural-earth).")
    parser.add_argument("--projection", choices=("robinson", "equirectangular", "mercator"),
                        help="Defaults to Robinson for natural-earth and global ne-admin, otherwise Web Mercator.")
    parser.add_argument("--bounds", type=_rectangle, metavar="LON_MIN,LAT_MIN,LON_MAX,LAT_MAX",
                        help="Crop in degrees (natural-earth and global ne-admin: -180,-60,180,82). "
                             "Otherwise fit points or regions.")
    parser.add_argument("--cache-dir", type=Path, help="Public data cache (default: <tempdir>/ppt_master_geo_cache).")
    parser.add_argument("--adcode", help="Six-digit DataV administrative code for china-admin.")
    parser.add_argument("--geojson", type=Path, help="Local GeoJSON for --source geojson.")
    parser.add_argument("--country", metavar="ISO3[,ISO3...]",
                        help="One required ISO3 code for gbopen, optional comma-separated codes for ne-admin.")
    parser.add_argument("--adm", type=int, choices=(0, 1, 2),
                        help="Administrative level (gbopen defaults to 1, ne-admin supports only 0).")
    parser.add_argument("--name-field", metavar="FIELD", help="GeoJSON property for region names.")
    parser.add_argument("--id-field", metavar="FIELD", help="GeoJSON property for regional IDs.")
    parser.add_argument("--only", metavar="KEYS",
                        help="Select comma-separated region IDs, adcodes or names before fitting the map.")
    parser.add_argument("--highlight", help="Comma-separated region names, IDs or adcodes.")
    parser.add_argument("--highlight-fill", type=_color, help="Highlight color #RRGGBB.")
    parser.add_argument("--fills", metavar="PATH|JSON",
                        help="File or inline JSON object mapping regional IDs, adcodes or names to #RRGGBB. "
                             "Explicit highlights take precedence.")
    parser.add_argument("--include-antarctica", action="store_true",
                        help="Extend the default southern limit to -90. Explicit --bounds takes precedence.")
    parser.add_argument("--size", type=_size, default=(1160, 440), metavar="WxH",
                        help="Exact pixel canvas (default: 1160x440).")
    parser.add_argument("--dpi", type=int, default=200, help="PNG resolution in DPI (default: 200).")
    parser.add_argument("--theme", choices=("light", "dark"), help="Vector palette, overridden by explicit colors.")
    parser.add_argument("--bg", type=lambda s: _color(s, "transparent"), help="Canvas color #RRGGBB or transparent.")
    parser.add_argument("--land", type=_color, help="Land fill #RRGGBB.")
    for name, description in (
        ("coast", "Coastline or regional border"), ("water", "City water"),
        ("park", "City green space"), ("road", "Major roads and bridges"),
        ("boundary", "City boundaries or regional lines"), ("rail", "Rail and transit"),
    ):
        parser.add_argument(f"--{name}", type=lambda s: _color(s, "none"), help=f"{description} #RRGGBB or none.")
    parser.add_argument("--coast-width", type=float, default=0.7, help="Coastline width in pixels (default: 0.7).")
    parser.add_argument("--grid", type=lambda s: _color(s, "none"), default="none",
                        help="30-degree graticule #RRGGBB or none (default).")
    parser.add_argument("--equator", type=lambda s: _color(s, "none"), default="none",
                        help="Dashed equator #RRGGBB or none (default).")
    parser.add_argument(
        "--points",
        help="JSON file path or inline JSON array with id, optional label, and lon/lat or query.",
    )
    parser.add_argument("--geocode-region", default="", help="Append a region to short Nominatim queries.")
    parser.add_argument(
        "--arcs",
        help='JSON file path or inline JSON array of {"from":"01","to":"02","lift":0.15}.',
    )
    parser.add_argument("--slide-frame", type=float, nargs=4, metavar=("X", "Y", "W", "H"),
                        help="On-slide rectangle as X Y W H or X,Y,W,H (default: 0,0,width,height).")
    parser.add_argument("--output", type=Path, help="PNG basemap path.")
    parser.add_argument("--svg-out", type=Path, help="Vector SVG path, reusable as an external <image> asset.")
    parser.add_argument("--fragment-out", type=Path, metavar="PATH",
                        help="Auto-fitted SVG component with one editable path per region. Omit --bounds.")
    parser.add_argument("--coords-out", type=Path, help="Projected points, regions and arcs JSON.")
    return parser


def _defaults(args: argparse.Namespace) -> None:
    world = args.source == "natural-earth" or (
        args.source == "ne-admin" and args.country is None and args.bounds is None and args.only is None
    )
    args.projection = args.projection or ("robinson" if world else "mercator")
    args.cache_dir = args.cache_dir or Path(tempfile.gettempdir()) / "ppt_master_geo_cache"
    if args.source == "gbopen" and args.adm is None:
        args.adm = 1
    if args.source == "ne-admin" and args.adm is None:
        args.adm = 0
    # A global region fragment also needs the full feature extent, including Antarctica.
    if world and not args.bounds and not args.fragment_out:
        args.bounds = (-180, -90 if args.include_antarctica else -60, 180, 82)
    palette = _THEMES.get(args.theme, {})
    if not args.bg and args.source == "city":
        args.bg = args.land or (palette or _THEMES["light"])["bg"]
    args.bg = args.bg or palette.get("bg", "transparent")
    args.land = args.land or palette.get("land", "#B6C8D5")
    args.coast = args.coast or palette.get("coast", "#536C7C" if args.source in _REGIONAL else "none")
    args.park = args.park or palette.get("park", "none")
    colors = palette or _THEMES["light"]
    args.water = args.water or colors["water"]
    args.road = args.road or colors["road"]
    args.rail = args.rail or "none"
    args.boundary = args.boundary or "none"
    args.highlight_fill = args.highlight_fill or colors["highlight_fill"]
    args.highlight = {s.strip() for s in (args.highlight or "").split(",") if s.strip()}


def _validate_bounds(args):
    if args.bounds:
        west, south, east, north = args.bounds
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("--bounds requires -180 <= west < east <= 180 and -90 <= south < north <= 90")
        if args.projection == "mercator" and max(abs(south), abs(north)) > sources.MERCATOR_LIMIT:
            raise ValueError("Web Mercator --bounds must lie between latitudes -85.05112878 and 85.05112878")


def _validate(args: argparse.Namespace) -> list[Path]:
    args.points = _record_source(args.points, "--points")
    args.arcs = _record_source(args.arcs, "--arcs")
    if args.source not in _REGIONAL and (
        args.fills is not None or args.highlight or args.name_field or args.id_field
        or args.only is not None or args.fragment_out
    ):
        raise ValueError(
            "--only, --fragment-out, --fills, --highlight, --name-field and --id-field require "
            "--source china-admin, geojson, gbopen or ne-admin"
        )
    if args.fragment_out and args.bounds is not None:
        raise ValueError(
            "--fragment-out requires unclipped, auto-fitted regions for native editing. "
            "Use --only or --country for subsets, or --svg-out/--output for arbitrary --bounds crops."
        )
    if args.only is not None:
        args.only = _requested_keys(args.only, "--only")
    args.fills = _record_source(args.fills, "--fills")
    if args.source == "natural-earth" and args.projection == "mercator":
        raise ValueError("Natural Earth supports --projection robinson or equirectangular")
    if args.source in _TILED and args.projection != "mercator":
        raise ValueError(f"--source {args.source} requires --projection mercator")
    if args.source.startswith("esri-") and args.svg_out:
        raise ValueError(_VECTOR_REQUIRED)
    if args.source == "geojson" and not args.geojson:
        raise ValueError("--source geojson requires --geojson PATH")
    if args.geojson and args.source != "geojson":
        raise ValueError("--geojson requires --source geojson")
    if args.source == "china-admin":
        sources.validate_adcode(args.adcode)
    elif args.adcode is not None:
        raise ValueError("--adcode requires --source china-admin")
    if args.source == "gbopen":
        args.country = sources.validate_gbopen(args.country, args.adm)
    elif args.source == "ne-admin":
        args.countries = sources.validate_ne_admin(args.country, args.adm)
    elif args.country is not None or args.adm is not None:
        raise ValueError("--country and --adm require --source gbopen or ne-admin")
    fields = (("--name-field", args.name_field), ("--id-field", args.id_field))
    for option, field in fields:
        if field is not None and not field.strip():
            raise ValueError(f"{option} requires a non-empty GeoJSON property name")
    outputs = [p for p in (args.output, args.svg_out, args.fragment_out, args.coords_out) if p is not None]
    if not outputs:
        raise ValueError("select at least one of --output, --svg-out, --fragment-out or --coords-out")
    if (args.arcs or args.slide_frame or (args.points and args.source not in _TILED)) and not args.coords_out:
        raise ValueError("use --coords-out to save --points, --arcs or --slide-frame coordinates")
    if args.arcs and not args.points:
        raise ValueError("--arcs requires --points for endpoint IDs")
    reserved = {
        _LAND.resolve(),
        *(p.resolve() for p in (args.points, args.arcs, args.fills, args.geojson) if isinstance(p, Path)),
    }
    for path in outputs:
        resolved = path.resolve()
        if resolved in reserved or path.is_dir():
            raise ValueError(f"select a distinct output file for each input and output: {path}")
        reserved.add(resolved)
    if args.fills is not None:
        args.fills = _fills(args.fills)
    _validate_bounds(args)
    args.slide_frame = args.slide_frame or (0, 0, *args.size)
    if not all(map(math.isfinite, args.slide_frame)):
        raise ValueError("--slide-frame values must be finite")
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


def _render_tiles(args: argparse.Namespace, border: sources.Line) -> list[_Layer] | None:
    """Return vector layers or write the raster-only output directly."""
    if args.source == "city":
        grid = sources.tile_grid(args.bounds, args.size)
        try:
            return _city_layers(args, grid)
        except sources.SourceError as exc:
            if args.svg_out:
                raise RuntimeError(f"OpenFreeMap unavailable ({exc}). {_VECTOR_REQUIRED}") from exc
            print(f"OpenFreeMap unavailable ({exc}). Using Esri Gray Canvas PNG.", file=sys.stderr)
    dark = args.source == "esri-dark" or (args.source == "city" and args.theme == "dark")
    grid = sources.tile_grid(args.bounds, args.size, max_zoom=16)
    image = sources.esri_image(grid, args.cache_dir, dark, args.size, border, args.bg)
    image.save(args.output, format="PNG", dpi=(args.dpi, args.dpi))
    return None


def _arc_in_frame(arc, frame):
    """Check quadratic extrema as well as endpoints. The control point can lie outside."""
    x, y, w, h = frame
    for axis, low, high in (("x", x, x + w), ("y", y, y + h)):
        start, ctrl, end = (arc[f"{name}_{axis}"] for name in ("start", "ctrl", "end"))
        if not (low <= start <= high and low <= end <= high):
            return False
        curvature = start - 2 * ctrl + end
        if curvature:
            t = (start - ctrl) / curvature
            if 0 < t < 1 and not low <= start + t * (ctrl - start) <= high:
                return False
    return True


def _project_frame(args: argparse.Namespace) -> dict:
    args.points = _record_source(args.points, "--points")
    saved = json.loads(args.coords.read_text(encoding="utf-8"))
    if not isinstance(saved, dict):
        raise ValueError("--coords requires a saved coordinate object")
    for name, count in (("size", 2), ("bounds", 4)):
        values = saved.get(name)
        if not isinstance(values, list) or len(values) != count:
            raise ValueError(f"--coords requires {count} numbers for {name}")
        for value in values:
            _number(value, name)
    for name in ("points", "arcs", "regions"):
        rows = saved.get(name, [])
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError(f"--coords {name} must be an array of objects")
    if args.regions is not None:
        if "regions" not in saved:
            raise ValueError("--regions requires a --coords file with a regions list")
        args.regions = _requested_keys(args.regions, "--regions")

    args.size, args.bounds, args.projection = saved["size"], saved["bounds"], saved.get("projection")
    _validate_bounds(args)
    width, height = args.size
    x, y, w, h = args.frame
    if min(width, height, w, h) <= 0:
        raise ValueError("Image and frame dimensions must be positive")
    pixel, _, _ = _viewport(args.projection, args.bounds, args.size)
    scale = (min if args.fit == "meet" else max)(w / width, h / height)
    iw, ih = width * scale, height * scale
    args.slide_frame = (x + (w - iw) / 2, y + (h - ih) / 2, iw, ih)

    def reposition(row):
        px, py = (_number(row.get(k), k) for k in ("image_x", "image_y"))
        return {**row, **_position(args, px, py)}

    points = {}
    for row in saved.get("points", []):
        key = row.get("id")
        if not isinstance(key, str) or not key.strip() or key in points:
            raise ValueError("--coords point IDs must be unique non-empty strings")
        points[key] = reposition(row)
    extra = _points(args)
    if points.keys() & extra.keys():
        raise ValueError("--points IDs must differ from saved IDs")
    _place_points(args, pixel, extra)
    points.update(extra)
    regions = [reposition(row) for row in saved.get("regions", [])]
    for row in chain(points.values(), regions):
        row["in_frame"] = x <= row["slide_x"] <= x + w and y <= row["slide_y"] <= y + h
    arcs = _arcs(points, saved.get("arcs", []))
    for arc in arcs:
        arc["in_frame"] = _arc_in_frame(arc, args.frame)
    result = dict(frame=args.frame, fit=args.fit, image_box=args.slide_frame,
                  points=list(points.values()), arcs=arcs)
    if "regions" in saved:
        if args.regions is not None:
            regions = _select_regions(regions, args.regions, "--regions")
        result["regions"] = regions
    return result


def _record_geo_map_provenance(output_path: Path, args: argparse.Namespace) -> None:
    """Record a project-local geo_map output in images/image_sources.json."""
    images_dir = output_path.parent
    if images_dir.name != "images" or images_dir.is_symlink():
        return
    project_root = images_dir.parent
    if not (
        (project_root / "svg_output").is_dir()
        or (project_root / "validation").is_dir()
        or (project_root / "design_spec.md").is_file()
    ):
        return
    manifest_path = images_dir / "image_sources.json"
    if manifest_path.is_symlink():
        return
    import os
    import tempfile
    from svg_write_guard import directory_write_lock

    entry = {
        "filename": output_path.name,
        "provider": "geo_map",
        "generated_by": "geo_map.py",
        "source": args.source,
        "projection": args.projection,
        "attribution_required": False,
    }
    with directory_write_lock(images_dir, lock_name=".image-sources.lock"):
        payload: dict = {"items": []}
        if manifest_path.is_file():
            try:
                loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("items"), list):
                    payload = loaded
            except (OSError, json.JSONDecodeError):
                return
        items = [
            item for item in payload["items"]
            if not (isinstance(item, dict) and str(item.get("filename", "")).casefold() == output_path.name.casefold())
        ]
        items.append(entry)
        payload["items"] = items
        text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(prefix=".image_sources.", suffix=".tmp", dir=str(images_dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp_name, manifest_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    # argparse otherwise interprets a leading negative CSV value as an option.
    tokens = []
    for arg in expand_rect_args(argv, "--slide-frame"):
        if tokens and tokens[-1] in ("--bounds", "--frame") and re.match(r"-[\d.]", arg):
            tokens[-1] += "=" + arg
        else:
            tokens.append(arg)
    args = parser.parse_args(tokens)
    try:
        if args.command == "project":
            if tokens[0] != "project":
                parser.error("project must be the first argument")
            print(json.dumps(_project_frame(args), ensure_ascii=False, allow_nan=False, separators=(",", ":")))
            return 0
        _defaults(args)
        outputs = _validate(args)
        points = _points(args)
        source = None
        explicit_bounds = args.bounds is not None
        if args.source in _REGIONAL:
            fields = {"name_field": args.name_field, "id_field": args.id_field}
            if args.source == "gbopen":
                features, source = sources.gbopen_regions(
                    args.country, args.adm, args.cache_dir, **fields,
                )
            elif args.source == "ne-admin":
                if not args.countries:
                    print(
                        "Notice: Natural Earth uses de facto international boundaries and is not "
                        "an official PRC standard map for public display of Chinese territory.",
                        file=sys.stderr,
                    )
                features, source = sources.ne_admin_regions(args.countries, args.cache_dir, **fields)
            else:
                features = sources.regions(args.geojson, args.adcode, args.cache_dir, **fields)
            if args.only is not None:
                features = _select_regions(features, args.only, "--only")
                if source is not None:
                    source["feature_count"] = len(features)
            args.bounds = args.bounds or sources.region_bounds(features, args.projection)
        elif args.source in _TILED and not args.bounds:
            args.bounds = sources.point_bounds([(p["lon"], p["lat"]) for p in points.values()], args.size)
        pixel, latitudes, border = _viewport(args.projection, args.bounds, args.size)
        coords = _coordinates(args, pixel, points)
        for path in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
        layers = None
        if args.source in _REGIONAL:
            clip = border if explicit_bounds else None
            layers, regions = _region_layers(args, pixel, features, clip)
            if regions or explicit_bounds:
                coords["regions"] = regions
            if source is not None:
                coords["source"] = source
        elif args.output or args.svg_out:
            if args.source in _TILED:
                layers = _render_tiles(args, border)
            else:
                layers = list(_layers(args, pixel, latitudes))
        if args.coords_out:
            payload = json.dumps(coords, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if layers is not None:
            if args.output:
                _write_png(args, border, layers)
                _record_geo_map_provenance(args.output, args)
            if args.svg_out:
                _write_svg(args, border, layers)
                _record_geo_map_provenance(args.svg_out, args)
            if args.fragment_out:
                _write_fragment(args, features, layers)
        if args.coords_out:
            args.coords_out.write_text(payload, encoding="utf-8")
    except MemoryError:
        print("Error: insufficient memory, reduce --size or use --svg-out alone", file=sys.stderr)
        return 1
    except (OSError, ValueError, OverflowError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.source == "ne-admin":
        print(
            f"Natural Earth {source['dataset']} ({source['version']}): "
            f"{source['feature_count']} features, license {source['license']}",
            file=sys.stderr,
        )
    elif source is not None:
        print(
            f"geoBoundaries gbOpen {args.country} ADM{args.adm}: "
            f"{source['feature_count']} features, year {source['year'] or 'unknown'}, "
            f"source {source['data_source'] or 'unknown'}, "
            f"license {source['license'] or 'unknown'}",
            file=sys.stderr,
        )
    print(json.dumps({
        "projection": args.projection, "size": args.size, "points": len(coords["points"]),
        "arcs": len(coords["arcs"]), "outputs": [str(p) for p in outputs],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
