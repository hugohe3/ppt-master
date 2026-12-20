#!/usr/bin/env python3
"""
PPT Master - Geographic Map Sources

Fetch bounded public map data, decode vector tiles and GeoJSON, and register
tile mosaics to a Web Mercator viewport. See scripts/docs/geo-map.md.

Usage:
    Import from geo_map.py.

Examples:
    python3 scripts/geo_map.py --source city --bounds 106.5,29.5,106.6,29.6 --svg-out city.svg

Dependencies:
    Standard library. Esri raster tiles additionally require Pillow.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import math
import re
import struct
import sys
import tempfile
import time
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from http.client import HTTPException, HTTPMessage
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

if TYPE_CHECKING:
    from PIL.Image import Image as PillowImage

Point = tuple[float, float]
Bounds = tuple[float, float, float, float]
Line = list[Point]
Polygon = list[Line]
MERCATOR_LIMIT = math.degrees(math.atan(math.sinh(math.pi)))
_PLANET = "https://tiles.openfreemap.org/planet"
_NOMINATIM = "https://nominatim.openstreetmap.org/search"
_DATAV = "https://geo.datav.aliyun.com/areas_v3/bound"
_ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas"
_GBOPEN = "https://www.geoboundaries.org/api/current/gbOpen"
_NE_DATASET = "ne_50m_admin_0_countries"
_NE_VERSION = "v5.1.2"
_NE_URL = (
    f"https://raw.githubusercontent.com/nvkelso/natural-earth-vector/{_NE_VERSION}/"
    f"geojson/{_NE_DATASET}.geojson"
)
_NE_DOWNLOAD_HOSTS = frozenset({"raw.githubusercontent.com"})
_HOSTS = frozenset(urlsplit(u).netloc for u in (_PLANET, _NOMINATIM, _DATAV, _ESRI, _GBOPEN))
_GB_DOWNLOAD_HOSTS = frozenset({
    urlsplit(_GBOPEN).netloc, "github.com",
    "raw.githubusercontent.com", "objects.githubusercontent.com",
})
_USER_AGENT = "PPT-Master/geo_map (+https://github.com/hugohe3/ppt-master)"
_MAX_BYTES = 16 * 1024 * 1024
_MAX_TILES = 32  # Even with a full raster retry, at most 64 tile requests per render.
_last_lookup = -math.inf


class SourceError(RuntimeError):
    """Report an unavailable remote resource separately from invalid user input."""


class _NotFound(SourceError):
    """Identify a missing resource without treating other network failures as 404s."""


def _check_url(url: str, hosts: frozenset[str] | None = None) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in (_HOSTS if hosts is None else hosts):
        raise ValueError("Map requests require an approved HTTPS provider")


class _ProviderRedirect(HTTPRedirectHandler):
    def __init__(self, download_hosts: frozenset[str] | None = None) -> None:
        super().__init__()
        self.download_hosts = download_hosts

    def redirect_request(self, req: Request, fp: BinaryIO, code: int, msg: str,
                         headers: HTTPMessage, newurl: str) -> Request | None:
        _check_url(newurl, self.download_hosts)
        if self.download_hosts is None and urlsplit(newurl).netloc != urlsplit(req.full_url).netloc:
            raise ValueError("Refusing a cross-provider map redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _unpack(data: bytes) -> bytes:
    if len(data) > _MAX_BYTES:
        raise ValueError("Map response exceeds 16 MiB")
    if data.startswith(b"\x1f\x8b"):
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(_MAX_BYTES + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise ValueError(f"Invalid gzip map data: {exc}") from exc
        if len(data) > _MAX_BYTES:
            raise ValueError("Decompressed map response exceeds 16 MiB")
    return data


def _download(url: str, download_hosts: frozenset[str] | None = None) -> bytes:
    request = Request(url, headers={"User-Agent": _USER_AGENT, "Accept-Encoding": "gzip"})
    try:
        with build_opener(_ProviderRedirect(download_hosts)).open(request, timeout=12) as response:
            data = response.read(_MAX_BYTES + 1)
    except (OSError, HTTPException) as exc:
        error = _NotFound if isinstance(exc, HTTPError) and exc.code == 404 else SourceError
        raise error(f"Cannot fetch {urlsplit(url).netloc}: {exc}") from exc
    return _unpack(data)


def _fetch(url: str, cache: Path, *, download_hosts: frozenset[str] | None = None) -> bytes:
    """Cache by complete URL. Refresh mutable indexes and metadata once a day."""
    global _last_lookup
    _check_url(url, download_hosts)
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()
    path = cache / key
    mutable = url == _PLANET or (download_hosts is None and url.startswith(_GBOPEN + "/"))
    if path.is_file() and (not mutable or time.time() - path.stat().st_mtime < 86400):
        with path.open("rb") as stream:
            return _unpack(stream.read(_MAX_BYTES + 1))
    cache.mkdir(parents=True, exist_ok=True)
    if url.startswith(_NOMINATIM + "?"):
        delay = _last_lookup + 1.05 - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _last_lookup = time.monotonic()
    data = _download(url, download_hosts)
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)
    return data


def _fetch_json(
    url: str, cache: Path, *, download_hosts: frozenset[str] | None = None,
) -> dict | list:
    try:
        return json.loads(_fetch(url, cache, download_hosts=download_hosts))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SourceError(f"Invalid JSON from {urlsplit(url).netloc}: {exc}") from exc


def geocode(
    query: str,
    region: str,
    cache: Path,
    bounds: Bounds | None = None,
) -> tuple[float, float, str | None]:
    """Resolve one user-supplied public place name, with optional regional context."""
    query, region = query.strip(), region.strip()
    if region and len(query) <= 40 and region.casefold() not in query.casefold():
        query += " " + region
    query_params: dict[str, str | int] = {"q": query, "format": "json", "limit": 1}
    if bounds is not None:
        west, south, east, north = bounds
        query_params["viewbox"] = f"{west},{north},{east},{south}"
    params = urlencode(query_params)
    rows = _fetch_json(f"{_NOMINATIM}?{params}", cache)
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"Nominatim found no match for {query!r}. Provide lon and lat instead.")
    try:
        lon, lat = float(rows[0]["lon"]), float(rows[0]["lat"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid Nominatim coordinates for {query!r}") from exc
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError(f"Nominatim coordinates out of range for {query!r}")
    raw_name = rows[0].get("display_name")
    resolved_name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else None
    return lon, lat, resolved_name


def mercator(lon: float, lat: float) -> Point:
    """Project geographic degrees to the north-up Web Mercator plane in radians."""
    lat = min(MERCATOR_LIMIT, max(-MERCATOR_LIMIT, lat))
    return math.radians(lon), math.asinh(math.tan(math.radians(lat)))


def _interval(low: float, high: float, span: float, limit: float) -> Point:
    """Shift a padded interval back inside the world at its edges."""
    span = min(2 * limit, span)
    start = max(-limit, min((low + high - span) / 2, limit - span))
    return start, start + span


def point_bounds(points: list[Point], size: tuple[int, int]) -> Bounds:
    """Pad in projected space, expand the short axis and keep a single POI visible."""
    if not points:
        raise ValueError("Tile maps require --bounds or at least one location in --points")
    xs, ys = zip(*(mercator(*p) for p in points))
    ratio = size[0] / size[1]
    height = max(max(ys) - min(ys), (max(xs) - min(xs)) / ratio) * 1.4
    height = height or math.radians(0.02)
    west, east = _interval(min(xs), max(xs), height * ratio, math.pi)
    south, north = _interval(min(ys), max(ys), height, math.pi)
    return (math.degrees(west), math.degrees(math.atan(math.sinh(south))),
            math.degrees(east), math.degrees(math.atan(math.sinh(north))))


@dataclass
class TileGrid:
    zoom: int
    columns: range
    rows: range
    # Upper left corner of the first tile and one tile edge, in output pixels.
    x: float
    y: float
    edge: float


def _tile_range(start: float, end: float, count: int) -> range:
    # Inverse projection can put an exact tile edge a few ulps into its
    # neighbor. Snap only the indices, never the fractional pixel transform.
    first = max(0, min(count - 1, math.floor(round(start, 9))))
    stop = min(count, max(first + 1, math.ceil(round(end, 9))))
    return range(first, stop)


def tile_grid(bounds: Bounds, size: tuple[int, int], max_zoom: int = 14) -> TileGrid:
    """Fit tiles to the same centered, uniform Mercator scale as the overlay."""
    west, south, east, north = bounds
    left, top = mercator(west, north)
    right, bottom = mercator(east, south)
    w, h = size
    scale = min(w / (right - left), h / (top - bottom))
    world = math.tau * scale
    zoom = max(10, min(max_zoom, round(math.log2(world / 256))))
    while True:
        n = 1 << zoom
        edge = world / n
        x0, x1 = ((x + math.pi) * n / math.tau for x in (left, right))
        y0, y1 = ((math.pi - y) * n / math.tau for y in (top, bottom))
        columns = _tile_range(x0, x1, n)
        rows = _tile_range(y0, y1, n)
        count = len(columns) * len(rows)
        if count <= 24 or zoom == 10:
            break
        zoom -= 1
    if not 1 <= count <= _MAX_TILES:
        raise ValueError(f"Requested {count} tiles (limit {_MAX_TILES}). Use local city --bounds.")
    return TileGrid(
        zoom=zoom, columns=columns, rows=rows, edge=edge,
        x=(w - (right - left) * scale) / 2 + (columns.start - x0) * edge,
        y=(h - (top - bottom) * scale) / 2 + (rows.start - y0) * edge,
    )


# Mapbox Vector Tile 2.1, https://github.com/mapbox/vector-tile-spec/tree/master/2.1
def _varint(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            raise ValueError("Truncated MVT varint")
        byte = data[pos]
        pos += 1
        if shift == 63 and byte > 1:
            break
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("Oversized MVT varint")


def _fields(data: bytes) -> Iterator[tuple[int, int, int | bytes]]:
    pos = 0
    while pos < len(data):
        key, pos = _varint(data, pos)
        field, wire = key >> 3, key & 7
        if not field or wire not in (0, 1, 2, 5):
            raise ValueError(f"Invalid MVT field {field} or wire type {wire}")
        if wire == 0:
            value, pos = _varint(data, pos)
            yield field, wire, value
        else:
            if wire == 2:
                length, pos = _varint(data, pos)
            else:
                length = 8 if wire == 1 else 4
            end = pos + length
            if end > len(data):
                raise ValueError(f"Truncated MVT field {field}")
            yield field, wire, data[pos:end]
            pos = end


def _packed(data: bytes) -> Iterator[int]:
    pos = 0
    while pos < len(data):
        value, pos = _varint(data, pos)
        yield value


def _uint32s(data: int | bytes) -> Iterator[int]:
    """Protobuf permits both packed and unpacked repeated integers."""
    values = (data,) if isinstance(data, int) else _packed(data)
    for value in values:
        if value > 0xFFFFFFFF:
            raise ValueError("MVT geometry and tags require uint32 values")
        yield value


def _zigzag(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


def _value(data: bytes) -> str | int | float | bool:
    for field, wire, value in _fields(data):
        if isinstance(value, bytes):
            if (field, wire) == (1, 2):
                return value.decode("utf-8")
            if (field, wire) == (2, 5):
                return struct.unpack("<f", value)[0]
            if (field, wire) == (3, 1):
                return struct.unpack("<d", value)[0]
        elif field == 4:
            return value - (1 << 64) if value >= 1 << 63 else value
        elif field == 5:
            return value
        elif field == 6:
            return _zigzag(value)
        elif field == 7:
            return bool(value)
    raise ValueError("Missing or invalid MVT tag value")


def _geometry(commands: Iterator[int], kind: int, version: int) -> list[Line]:
    """Decode cursor deltas. ClosePath closes a ring without moving the cursor."""
    paths = []
    x = y = 0
    active = False
    for word in commands:
        command, count = word & 7, word >> 3
        if not count or command not in (1, 2, 7):
            raise ValueError("Invalid MVT geometry command")
        if command == 7:
            # Some v1 producers repeated ClosePath for a single ring.
            if kind != 3 or (version >= 2 and count != 1) or not active or len(paths[-1]) < 3:
                raise ValueError("Invalid MVT ClosePath")
            paths[-1].append(paths[-1][0])
            active = False
            continue
        if command == 1:
            if kind != 1 and (count != 1 or (kind == 3 and active)):
                raise ValueError("Invalid MVT MoveTo")
            paths.append([])
            active = True
        elif not active or kind == 1:
            raise ValueError("Invalid MVT LineTo")
        for _ in range(count):
            try:
                x += _zigzag(next(commands))
                y += _zigzag(next(commands))
            except StopIteration as exc:
                raise ValueError("Truncated MVT geometry") from exc
            paths[-1].append((x, y))
    if not paths or (kind == 3 and active) or (kind == 2 and any(len(p) < 2 for p in paths)):
        raise ValueError("Incomplete MVT geometry")
    return paths


@dataclass
class TileFeature:
    layer: str
    extent: int
    tags: dict[str, str | int | float | bool]
    kind: int
    paths: list[Line]


def decode_mvt(data: bytes, layers: set[str] | None = None) -> Iterator[TileFeature]:
    """Decode selected layers in tile coordinates, independent of field order."""
    for field, wire, layer in _fields(_unpack(data)):
        if (field, wire) != (3, 2) or not isinstance(layer, bytes):
            continue
        name, extent, version = "", 4096, 1
        keys, values, features = [], [], []
        for number, encoding, value in _fields(layer):
            if isinstance(value, int):
                if number == 5:
                    extent = value
                elif number == 15:
                    version = value
            elif (number, encoding) == (1, 2):
                name = value.decode("utf-8")
            elif (number, encoding) == (2, 2):
                features.append(value)
            elif (number, encoding) == (3, 2):
                keys.append(value.decode("utf-8"))
            elif (number, encoding) == (4, 2):
                values.append(value)
        if not name or not 0 < extent <= 0xFFFFFFFF:
            raise ValueError("Invalid MVT layer name or extent")
        if layers is not None and name not in layers:
            continue
        decoded = [_value(v) for v in values]
        for feature in features:
            indices, geometry, kind = [], [], 0
            for number, encoding, value in _fields(feature):
                if number == 2 and encoding in (0, 2):
                    indices.extend(_uint32s(value))
                elif number == 3 and isinstance(value, int):
                    kind = value
                elif number == 4 and encoding in (0, 2):
                    geometry.append(value)
            if kind not in (1, 2, 3):
                continue
            try:
                tags = {keys[indices[i]]: decoded[indices[i + 1]] for i in range(0, len(indices), 2)}
            except IndexError as exc:
                raise ValueError(f"Invalid MVT tag index in {name}") from exc
            commands = (word for part in geometry for word in _uint32s(part))
            paths = _geometry(commands, kind, version)
            yield TileFeature(layer=name, extent=extent, tags=tags, kind=kind, paths=paths)


def _category(feature: TileFeature) -> str | None:
    layer = feature.layer
    road = feature.tags.get("class")
    if feature.kind == 3:
        if layer in ("park", "water"):
            return layer
        if layer in ("landcover", "landuse") and road in ("grass", "wood", "forest", "park"):
            return "park"
    if feature.kind == 2:
        if layer in ("boundary", "waterway"):
            return layer
        if layer == "transportation":
            if road in ("rail", "transit"):
                return "rail"
            if road in ("motorway", "trunk", "primary", "secondary", "bridge"):
                return "bridge" if feature.tags.get("brunnel") == "bridge" else road
    return None


def city_paths(grid: TileGrid, cache: Path, enabled: set[str]) -> Iterator[tuple[str, list[Line]]]:
    """Yield only styled basemap geometry, in the same pixels as the POI overlay."""
    index = _fetch_json(_PLANET, cache)
    tiles = index.get("tiles") if isinstance(index, dict) else None
    if not isinstance(tiles, list) or not tiles or not isinstance(tiles[0], str):
        raise SourceError("OpenFreeMap TileJSON is missing a tile template")
    template = tiles[0]
    pattern = re.escape(_PLANET) + r"/[\w-]+(?:\.[\w-]+)*/\{z\}/\{x\}/\{y\}\.pbf"
    if not re.fullmatch(pattern, template, re.ASCII):
        raise ValueError("Refusing untrusted OpenFreeMap tile template")
    layers = enabled & {"water", "waterway", "boundary"}
    if "park" in enabled:
        layers.update(("park", "landuse", "landcover"))
    if enabled - {"park", "water", "waterway", "boundary"}:
        layers.add("transportation")
    for row, y in enumerate(grid.rows):
        for col, x in enumerate(grid.columns):
            url = template.format(z=grid.zoom, x=x, y=y)
            data = _fetch(url, cache)
            dx, dy = grid.x + col * grid.edge, grid.y + row * grid.edge
            for feature in decode_mvt(data, layers):
                category = _category(feature)
                if category is not None and category in enabled:
                    scale = grid.edge / feature.extent
                    yield category, [
                        [(dx + u * scale, dy + v * scale) for u, v in path]
                        for path in feature.paths
                    ]


def esri_image(grid: TileGrid, cache: Path, dark: bool, size: tuple[int, int],
               border: Line, bg: str) -> PillowImage:
    """Resample a fractional tile crop without rounding its projected origin."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Esri tiles require Pillow. Install with 'python3 -m pip install Pillow'.") from exc

    service = "World_Dark_Gray_Base" if dark else "World_Light_Gray_Base"
    mosaic = None
    side = 0
    for row, y in enumerate(grid.rows):
        for col, x in enumerate(grid.columns):
            url = f"{_ESRI}/{service}/MapServer/tile/{grid.zoom}/{y}/{x}"
            with Image.open(io.BytesIO(_fetch(url, cache))) as tile:
                if tile.width != tile.height or tile.width > 1024:
                    raise ValueError("Invalid Esri tile dimensions")
                if mosaic is None:
                    side = tile.width
                    mosaic = Image.new("RGBA", (side * len(grid.columns), side * len(grid.rows)))
                if tile.width != side:
                    raise ValueError("Inconsistent Esri tile sizes")
                mosaic.paste(tile.convert("RGBA"), (col * side, row * side))
    if mosaic is None:
        raise ValueError("Empty Esri tile grid. Adjust --bounds.")
    # Round only the destination edges. Invert those pixels through the same
    # grid as vector vertices, retaining the subpixel source box for LANCZOS.
    x0, y0 = (max(0, round(min(axis))) for axis in zip(*border))
    x1, y1 = size[0] - x0, size[1] - y0
    if x1 <= x0 or y1 <= y0:
        raise ValueError("Esri crop is smaller than one pixel. Adjust --bounds or --size.")
    scale = side / grid.edge
    box = (max(0, (x0 - grid.x) * scale), max(0, (y0 - grid.y) * scale),
           min(mosaic.width, (x1 - grid.x) * scale), min(mosaic.height, (y1 - grid.y) * scale))
    image = Image.new("RGBA", size, (0, 0, 0, 0) if bg == "transparent" else bg)
    image.paste(mosaic.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS, box=box), (x0, y0))
    return image


_NAME_FIELDS = ("name", "shapeName", "NAME", "name_en", "NAME_EN", "N03_001")
_NE_CODE_FIELDS = ("ADM0_A3", "ISO_A3_EH", "ISO_A3")
_ID_FIELDS = (
    "adcode", "shapeISO", "shapeID", "iso_3166_2", "ISO_3166_2",
    "GEOID", *_NE_CODE_FIELDS, "N03_007",
)


@dataclass
class Region:
    name: str
    adcode: str | int | None
    polygons: list[Polygon]
    lines: list[Line]
    region_id: str | None = None


def _array(value: object) -> list:
    if not isinstance(value, list) or not value:
        raise ValueError("Expected a non-empty GeoJSON coordinate array")
    return value


def _line(coords: list, ring: bool = False) -> list[Point]:
    points = []
    for pair in _array(coords):
        if (not isinstance(pair, list) or len(pair) < 2
                or any(type(v) not in (int, float) for v in pair[:2])
                or not (-180 <= pair[0] <= 180 and -90 <= pair[1] <= 90)):
            raise ValueError("GeoJSON positions require longitude and latitude in degrees")
        points.append((pair[0], pair[1]))
    if ring and points[-1] != points[0]:
        points.append(points[0])
    if len(points) < (4 if ring else 2):
        raise ValueError("Insufficient GeoJSON line or polygon coordinates")
    return points


def _property(props: dict, fields: tuple[str, ...], *, is_id: bool = False) -> str | None:
    for field in fields:
        value = props.get(field)
        if value is None:
            continue
        text = str(value).strip()
        if is_id and field in _NE_CODE_FIELDS and (value == -99 or text == "-99"):
            continue
        if text:
            return str(value)
    return None


def _region_id(props: dict, id_field: str | None) -> str | None:
    return _property(props, (id_field,) if id_field else _ID_FIELDS, is_id=True)


def _feature_parts(feature: dict) -> tuple[dict, dict]:
    if not isinstance(feature, dict):
        raise ValueError("Expected a GeoJSON feature")
    geom = feature.get("geometry") if feature.get("type") == "Feature" else feature
    props = feature.get("properties") or {}
    if not isinstance(geom, dict) or not isinstance(props, dict):
        raise ValueError("Invalid GeoJSON feature geometry or properties")
    return geom, props


def _region(feature: dict, name_field: str | None = None, id_field: str | None = None) -> Region:
    geom, props = _feature_parts(feature)
    kind, coords = geom.get("type"), geom.get("coordinates")
    polygons, lines = [], []
    if kind in ("Polygon", "MultiPolygon"):
        for poly in ([coords] if kind == "Polygon" else _array(coords)):
            polygons.append([_line(ring, ring=True) for ring in _array(poly)])
    elif kind in ("LineString", "MultiLineString"):
        lines = [_line(line) for line in ([coords] if kind == "LineString" else _array(coords))]
    else:
        raise ValueError(f"Unsupported GeoJSON geometry: {kind}")
    return Region(
        name=_property(props, (name_field,) if name_field else _NAME_FIELDS) or "",
        adcode=props.get("adcode"), polygons=polygons, lines=lines,
        region_id=_region_id(props, id_field),
    )


def _geojson_features(data: dict | list) -> list[dict]:
    if not isinstance(data, dict):
        raise ValueError("Expected a GeoJSON object")
    features = data.get("features") if data.get("type") == "FeatureCollection" else [data]
    if not isinstance(features, list) or not features:
        raise ValueError("Expected a non-empty GeoJSON FeatureCollection")
    return features


def _parse_regions(data: dict | list, name_field: str | None, id_field: str | None) -> list[Region]:
    return [_region(feature, name_field, id_field) for feature in _geojson_features(data)]


def validate_adcode(adcode: str | None) -> None:
    """Allow only six ASCII digits in the DataV path segment."""
    if not adcode or not re.fullmatch(r"[0-9]{6}", adcode):
        raise ValueError("--source china-admin requires a six-digit --adcode")


def regions(
    path: Path | None, adcode: str | None, cache: Path, *,
    name_field: str | None = None, id_field: str | None = None,
) -> list[Region]:
    """Read local GeoJSON or the children of a DataV area, falling back to a leaf."""
    if path is not None:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    else:
        validate_adcode(adcode)
        base = f"{_DATAV}/{adcode}"
        try:
            data = _fetch_json(f"{base}_full.json", cache)
            if not isinstance(data, dict) or not data.get("type") or data.get("features") == []:
                raise SourceError("no child features")
        except SourceError as exc:
            print(f"DataV {adcode}_full unavailable ({exc}). Trying {adcode}.json.", file=sys.stderr)
            data = _fetch_json(f"{base}.json", cache)
    return _parse_regions(data, name_field, id_field)


def validate_gbopen(country: str | None, adm: int) -> str:
    """Check the requested layer before any network access and normalize its ISO3 code."""
    if not country or not re.fullmatch(r"[A-Za-z]{3}", country):
        raise ValueError("--source gbopen requires --country ISO3 (three ASCII letters)")
    if adm not in (0, 1, 2):
        raise ValueError("--adm must be 0, 1 or 2")
    country = country.upper()
    if country == "CHN" or (adm == 0 and country in {"HKG", "MAC", "TWN"}):
        raise ValueError(
            f"Cannot use gbOpen for {country} ADM{adm}. Use --source china-admin "
            "--adcode <6-digit> or an authorized local --source geojson."
        )
    return country


def gbopen_regions(
    country: str, adm: int, cache: Path, *,
    name_field: str | None = None, id_field: str | None = None,
) -> tuple[list[Region], dict]:
    """Load only the requested simplified gbOpen layer and its original attribution."""
    country = validate_gbopen(country, adm)
    layer = f"{country} ADM{adm}"
    hint = "Supply a locally simplified --source geojson --geojson PATH."
    try:
        meta = _fetch_json(f"{_GBOPEN}/{country}/ADM{adm}/", cache)
        if not isinstance(meta, dict):
            raise ValueError("Expected a gbOpen metadata object with simplifiedGeometryGeoJSON")
        url = meta.get("simplifiedGeometryGeoJSON")
        if not isinstance(url, str) or not url.strip():
            raise ValueError("Missing simplifiedGeometryGeoJSON")
        url = url.strip()
        data = _fetch_json(url, cache, download_hosts=_GB_DOWNLOAD_HOSTS)
    except _NotFound as exc:
        raise SourceError(
            f"{layer} is not available in geoBoundaries gbOpen (HTTP 404). {hint}"
        ) from exc
    except ValueError as exc:
        raise ValueError(f"geoBoundaries gbOpen {layer}: {exc}. {hint}") from exc

    features = _parse_regions(data, name_field, id_field)
    count = meta.get("admUnitCount")
    year = meta.get("boundaryYearRepresented")
    origin, license_name = meta.get("boundarySource"), meta.get("boundaryLicense")
    attribution = " · ".join(str(s) for s in ("geoBoundaries", origin, license_name) if s)
    source = {
        "provider": "geoBoundaries", "release_type": "gbOpen", "country": country,
        "admin_level": adm, "boundary_id": meta.get("boundaryID"),
        "year": str(year) if year is not None else None,
        "boundary_type": meta.get("boundaryCanonical") or meta.get("boundaryType"),
        "feature_count": int(count) if str(count).isdecimal() else len(features),
        "data_source": origin, "license": license_name, "license_url": meta.get("licenseSource"),
        "attribution": attribution, "download_url": url,
    }
    return features, source


def validate_ne_admin(country: str | None, adm: int) -> list[str]:
    """Validate an optional ordered list of ADM0 codes before any network access."""
    if adm != 0:
        raise ValueError(
            "--source ne-admin supports --adm 0 (50m countries) only; "
            "use --source gbopen --country <ISO3> --adm 1|2 for subnational divisions"
        )
    if country is None:
        return []
    countries = []
    for token in country.split(","):
        code = token.strip(" \t")
        if not re.fullmatch(r"[A-Za-z]{3}", code):
            raise ValueError("--source ne-admin expects --country ISO3[,ISO3...] (three ASCII letters each)")
        code = code.upper()
        if code in {"CHN", "HKG", "MAC", "TWN"}:
            raise ValueError(
                f"Cannot use ne-admin for {code}. Use --source china-admin "
                "--adcode <6-digit> or an authorized local --source geojson."
            )
        countries.append(code)
    return list(dict.fromkeys(countries))


def ne_admin_regions(
    countries: list[str], cache: Path, *,
    name_field: str | None = None, id_field: str | None = None,
) -> tuple[list[Region], dict]:
    """Load the pinned Natural Earth ADM0 snapshot and match all country code aliases."""
    data = _fetch_json(_NE_URL, cache, download_hosts=_NE_DOWNLOAD_HOSTS)
    requested = set(countries)
    missing = requested.copy()
    features = []
    for feature in _geojson_features(data):
        if requested:
            # Select by the resolved ID and all aliases before decoding the world's polygons.
            _, props = _feature_parts(feature)
            codes = {_region_id(props, field) for field in (*_NE_CODE_FIELDS, id_field)}
            matches = requested.intersection(code.strip().upper() for code in codes if code)
            if not matches:
                continue
            missing.difference_update(matches)
        region = _region(feature, name_field, id_field)
        if region.region_id and not id_field:
            region.region_id = region.region_id.strip().upper()
        features.append(region)
    if missing:
        raise ValueError(f"Unknown --country code(s) for ne-admin: {', '.join(sorted(missing))}")
    source = {
        "provider": "Natural Earth", "dataset": _NE_DATASET, "version": _NE_VERSION,
        "admin_level": 0, "countries": countries or "ALL", "feature_count": len(features),
        "license": "Public Domain",
        "license_url": "https://www.naturalearthdata.com/about/terms-of-use/",
        "attribution": "Made with Natural Earth", "download_url": _NE_URL,
    }
    return features, source


def region_bounds(features: list[Region], projection: str) -> Bounds:
    """Pad each geographic axis by five percent, including zero-span lines."""
    points = (p for f in features for shape in [*f.polygons, f.lines] for line in shape for p in line)
    xs, ys = zip(*points)
    lon_span, lat_span = max(xs) - min(xs), max(ys) - min(ys)
    span = max(lon_span, lat_span, 0.01)
    limit = MERCATOR_LIMIT if projection == "mercator" else 90
    west, east = _interval(min(xs), max(xs), (lon_span or span) * 1.1, 180)
    south, north = _interval(min(ys), max(ys), (lat_span or span) * 1.1, limit)
    return west, south, east, north
