#!/usr/bin/env python3
"""Exercise map projection, geographic clipping and editable overlay registration."""

from __future__ import annotations

import errno
import gzip
import io
import json
import math
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request
from xml.etree import ElementTree as ET

from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import geo_map  # noqa: E402
import geo_map_sources as sources  # noqa: E402


CITIES = [
    {"id": "01", "label": "苏州", "lon": 120.58, "lat": 31.30},
    {"id": "02", "label": "上海", "lon": 121.47, "lat": 31.23},
    {"id": "03", "label": "淡水", "lon": 121.44, "lat": 25.17},
    {"id": "04", "label": "米兰", "lon": 9.19, "lat": 45.46},
    {"id": "05", "label": "纽约", "lon": -74.01, "lat": 40.71},
    {"id": "06", "label": "洛杉矶", "lon": -118.24, "lat": 34.05},
    {"id": "07", "label": "阿布扎比", "lon": 54.38, "lat": 24.45},
    {"id": "08", "label": "达喀尔", "lon": -17.45, "lat": 14.69},
]
PNG_AVAILABLE = find_spec("matplotlib") is not None


class ProjectionTests(unittest.TestCase):
    def test_robinson_table_interpolation_and_symmetry(self) -> None:
        # Include the midpoint between 60 and 65 degrees and the final table entry.
        anchors = [(0, 1, 0), (45, .8962, .5571), (62.5, .77915, .76245), (90, .5322, 1)]
        for lat, width, height in anchors:
            with self.subTest(lat=lat):
                x, y = geo_map.project(180, lat)
                self.assertAlmostEqual(x, math.pi * .8487 * width)
                self.assertAlmostEqual(y, 1.3523 * height)
                self.assertEqual(geo_map.project(-180, -lat), (-x, -y))

    def test_equirectangular_scale_and_projection_order(self) -> None:
        x, y = geo_map.project(-120, 45, "equirectangular")
        self.assertAlmostEqual(x, -2 * math.pi / 3)
        self.assertAlmostEqual(y, math.pi / 4)
        for name in ("robinson", "equirectangular"):
            ys = [geo_map.project(40, lat, name)[1] for lat in range(-90, 91)]
            xs = [geo_map.project(lon, 40, name)[0] for lon in range(-180, 181)]
            self.assertEqual(ys, sorted(set(ys)))
            self.assertEqual(xs, sorted(set(xs)))


class GeoMapCliTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.coords = self.root / "coords.json"

    def _input(self, name: str, data: list) -> str:
        path = self.root / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def _map(self, points: list, *options: str) -> dict:
        args = ["--points", self._input("points.json", points), "--coords-out", str(self.coords)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(geo_map.main([*args, *options]), 0, errors.getvalue())
        data = json.loads(self.coords.read_text(encoding="utf-8"))
        self.assertCountEqual([p["id"] for p in data["points"]], [p["id"] for p in points])
        return data

    def test_project_fits_image_and_arcs_without_io_side_effects(self):
        arcs = self._input("arcs.json", [
            {"from": "left", "to": "right", "lift": 0.2},
            {"from": "left", "to": "right", "lift": 1.5},
        ])
        self._map([dict(id="left", lon=-15, lat=0), dict(id="right", lon=15, lat=0)],
                  "--size", "400x200", "--projection", "equirectangular", "--bounds", "-20,-10,20,10",
                  "--slide-frame", "50,60,400,400", "--arcs", arcs)
        extra = self._input("extra.json", [dict(id="center", lon=0, lat=0), dict(id="east", lon=5, lat=5)])
        args = ["project", "--coords", str(self.coords), "--frame", "-10,20,200,200", "--points", extra]

        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.iterdir()}

        before = snapshot()
        with patch("socket.socket", side_effect=AssertionError), patch.object(sources, "geocode") as geocode:
            for fit in ("meet", "slice"):
                flags = [] if fit == "meet" else ["--fit", "slice"]
                with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(geo_map.main(args + flags), 0, err.getvalue())
                data = json.loads(out.getvalue())
                self.assertEqual(data["fit"], fit)
                self.assertEqual(data["frame"], [-10, 20, 200, 200])
                meet = fit == "meet"
                self.assertEqual(data["image_box"], [-10, 70, 200, 100] if meet else [-110, 20, 400, 200])
                left, right, center, east = data["points"]
                self.assertEqual([p["in_frame"] for p in data["points"]], [meet, meet, True, True])
                self.assertEqual((center["slide_x"], center["slide_y"]), (90, 120))
                self.assertEqual((east["slide_x"], east["slide_y"]), (115, 95) if meet else (140, 70))
                route, high = data["arcs"]
                self.assertEqual((route["start_x"], route["end_x"]), (left["slide_x"], right["slide_x"]))
                self.assertEqual((route["ctrl_x"], route["ctrl_y"]), (90, 90 if meet else 60))
                self.assertIs(route["in_frame"], meet)
                self.assertFalse(high["in_frame"])
            geocode.assert_not_called()
        self.assertEqual(snapshot(), before)

    def test_project_rejects_queries_duplicate_ids_and_invalid_frames(self):
        self._map([dict(id="a", lon=0, lat=0)])
        for point, frame in [(dict(id="b", query="Oslo"), "0,0,10,10"),
                             (dict(id="a", lon=1, lat=2), "0,0,10,10"),
                             (dict(id="b", lon=1, lat=2), "0,0,0,10")]:
            extra = self._input("extra.json", [point])
            with patch.object(sources, "geocode", side_effect=AssertionError), redirect_stderr(io.StringIO()):
                self.assertEqual(geo_map.main(["project", "--coords", str(self.coords), "--frame", frame,
                                               "--points", extra]), 1)

    def _use_input_directory(self) -> None:
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)

    def test_json_like_relative_paths_are_read_as_files(self) -> None:
        self._use_input_directory()
        self._input("[2026] cities.json", CITIES[:2])
        (self.root / "{west}").mkdir()
        self._input("{west}/routes.json", [{"from": "01", "to": "02"}])
        self._input("[extra].json", CITIES[2:3])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            rc = geo_map.main([
                "--points", "[2026] cities.json", "--arcs", "{west}/routes.json",
                "--coords-out", str(self.coords),
            ])
        self.assertEqual(rc, 0, err.getvalue())
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            rc = geo_map.main([
                "project", "--coords", str(self.coords), "--frame", "0,0,960,540",
                "--points", "[extra].json",
            ])
        self.assertEqual(rc, 0, err.getvalue())
        projected = json.loads(out.getvalue())
        self.assertEqual([p["id"] for p in projected["points"]], ["01", "02", "03"])
        self.assertEqual([(arc["from"], arc["to"]) for arc in projected["arcs"]], [("01", "02")])

    def test_json_array_filename_cannot_be_overwritten(self) -> None:
        self._use_input_directory()
        path = Path(self._input("[]", CITIES))
        original = path.read_bytes()
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            rc = geo_map.main(["--points", "[]", "--coords-out", "[]"])
        self.assertEqual(rc, 1)
        self.assertIn("distinct", err.getvalue())
        self.assertEqual(path.read_bytes(), original)

    def test_json_array_filename_survives_stat_error(self) -> None:
        self._use_input_directory()
        path = Path(self._input("[]", CITIES))
        original = path.read_bytes()
        real_stat = os.stat
        failed = False

        def fail_first_probe(target, *args, **kwargs):
            nonlocal failed
            if target == Path("[]") and not failed:
                failed = True
                raise OSError(errno.EIO, "I/O error")
            return real_stat(target, *args, **kwargs)

        with (
            patch.object(os, "stat", fail_first_probe),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as err,
        ):
            rc = geo_map.main(["--points", "[]", "--coords-out", "[]"])
        self.assertEqual(rc, 1)
        self.assertIn("--points", err.getvalue())
        self.assertIn("I/O error", err.getvalue())
        self.assertEqual(path.read_bytes(), original)

    def test_long_chinese_filename_takes_precedence_over_inline_json(self) -> None:
        name = "[2026] " + "城" * 90 + ".json"
        self.assertLess(len(name), 255)
        self.assertGreater(len(name.encode("utf-8")), 255)
        existing = Path(self._input("cities.json", CITIES))
        with patch.object(Path, "stat", autospec=True, return_value=existing.stat()) as stat:
            source = geo_map._record_source(name, "--points")
        stat.assert_called_once_with(Path(name))
        self.assertEqual(source, Path(name))

    def test_blank_inputs_fail_before_reads_or_geocoding(self) -> None:
        query = self._input("query.json", [{"id": "p", "query": "Place"}])
        city = ["--source", "city", "--svg-out", str(self.root / "out.svg")]
        project = ["project", "--coords", str(self.coords), "--frame", "0,0,960,540"]
        cases = ((city, "--points"), (city + ["--points", query], "--arcs"), (project, "--points"))
        with (
            patch.object(Path, "read_text", side_effect=AssertionError),
            patch.object(sources, "geocode") as geocode,
        ):
            for args, option in cases:
                for blank in ("", " \t "):
                    with self.subTest(option=option, blank=blank), redirect_stderr(io.StringIO()) as err:
                        self.assertEqual(geo_map.main([*args, option, blank]), 1)
                        self.assertIn(option, err.getvalue())
                        self.assertIn("non-empty", err.getvalue())
            geocode.assert_not_called()

    def test_missing_json_like_paths_identify_the_option(self) -> None:
        self._use_input_directory()
        for name in ("[missing].json", "{missing}/cities"):
            with self.subTest(name=name), redirect_stderr(io.StringIO()) as err:
                rc = geo_map.main(["--points", name, "--coords-out", str(self.coords)])
                self.assertEqual(rc, 1)
                self.assertIn("--points", err.getvalue())
                self.assertIn("file not found", err.getvalue())
                self.assertIn("invalid inline JSON", err.getvalue())

    def test_inline_json_points_and_arcs_support_long_payloads(self) -> None:
        inline_points = json.dumps(CITIES, ensure_ascii=False)
        self.assertGreater(len(inline_points.encode("utf-8")), 255)
        arcs = [{"from": city["id"], "to": "01", "lift": 0.15} for city in CITIES[1:]]
        inline_arcs = json.dumps(arcs)
        self.assertGreater(len(inline_arcs.encode("utf-8")), 255)
        coords = self.root / "inline_coords.json"
        with redirect_stdout(io.StringIO()):
            rc = geo_map.main([
                "--size", "1160x440",
                "--points", inline_points,
                "--arcs", inline_arcs,
                "--coords-out", str(coords),
            ])
        self.assertEqual(rc, 0)
        data = json.loads(coords.read_text(encoding="utf-8"))
        self.assertEqual(len(data["points"]), len(CITIES))
        self.assertEqual(len(data["arcs"]), len(arcs))

        extra = json.dumps([{"id": "extra", "label": "Tokyo", "lon": 139.69, "lat": 35.68}])
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = geo_map.main([
                "project", "--coords", str(coords), "--frame", "60,120,1000,400",
                "--points", extra,
            ])
        self.assertEqual(rc, 0)
        projected = json.loads(buf.getvalue())
        self.assertIn("extra", {p["id"] for p in projected["points"]})

        with redirect_stderr(io.StringIO()) as err:
            bad_rc = geo_map.main(["--points", "[{invalid", "--coords-out", str(coords)])
        self.assertEqual(bad_rc, 1)
        self.assertIn("invalid inline JSON", err.getvalue())

    def test_regional_bounds_do_not_stretch_or_count_padding_as_in_bounds(self) -> None:
        points = [
            {"id": "nw", "lon": -10, "lat": 25},
            {"id": "se", "lon": 0, "lat": 15},
            {"id": "outside", "lon": 2.5, "lat": 20},
        ]
        data = self._map(
            points, "--projection", "equirectangular", "--size", "400x200", "--bounds", "-10,15,0,25",
        )
        expected = {"nw": (100, 0, True), "se": (300, 200, True), "outside": (350, 100, False)}
        for point in data["points"]:
            x, y, visible = expected[point["id"]]
            self.assertAlmostEqual(point["image_x"], x)
            self.assertAlmostEqual(point["image_y"], y)
            self.assertAlmostEqual(point["slide_x"], x)
            self.assertAlmostEqual(point["slide_y"], y)
            self.assertIs(point["in_bounds"], visible)

    def test_antarctica_is_opt_in(self) -> None:
        pole = [{"id": "pole", "lon": 0, "lat": -90}]
        self.assertFalse(self._map(pole)["points"][0]["in_bounds"])
        self.assertTrue(self._map(pole, "--include-antarctica")["points"][0]["in_bounds"])

    def test_svg_and_coords_are_independent_of_matplotlib(self) -> None:
        svg, png = self.root / "land.svg", self.root / "land.png"
        with patch.dict(sys.modules, {"matplotlib.backends.backend_agg": None}):
            self._map(CITIES, "--svg-out", str(svg))
            self.assertTrue(svg.is_file())
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(geo_map.main(["--output", str(png)]), 1)
            self.assertIn("pip install matplotlib", errors.getvalue())
            self.assertFalse(png.exists())

    def test_svg_contains_only_the_basemap_and_requested_grid(self) -> None:
        svg = self.root / "images" / "map.svg"
        args = [
            "--size", "1160x440", "--svg-out", str(svg), "--land", "#CAFE00",
            "--grid", "#AABBCC", "--equator", "#884400",
        ]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(geo_map.main(args), 0)
        base = svg.read_bytes()
        arcs = self._input("arcs.json", [{"from": "06", "to": "05", "lift": .15}])
        self._map(CITIES, *args, "--arcs", arcs)
        self.assertEqual(svg.read_bytes(), base)
        root = ET.parse(svg).getroot()
        self.assertEqual(root.get("viewBox"), "0 0 1160 440")
        self.assertTrue(root.findall(".//{http://www.w3.org/2000/svg}path"))
        self.assertFalse(any(el.tag.endswith(("}image", "}text", "}circle")) for el in root.iter()))
        xml = svg.read_text(encoding="utf-8").lower()
        for token in ("#cafe00", "#aabbcc", "#884400", "stroke-dasharray"):
            self.assertIn(token, xml)

    def test_city_order_slide_frame_and_exact_native_arc_endpoints(self) -> None:
        arcs = [{"from": "06", "to": "05", "lift": .15}, {"from": "01", "to": "05", "lift": .2}]
        data = self._map(
            CITIES, "--size", "1160x440", "--slide-frame", "11,70,580,110",
            "--arcs", self._input("arcs.json", arcs),
        )
        points = {p["id"]: p for p in data["points"]}
        for city in CITIES:
            p = points[city["id"]]
            self.assertEqual(p["label"], city["label"])
            self.assertIs(p["in_bounds"], True)
            self.assertAlmostEqual(p["slide_x"], 11 + p["image_x"] / 2, delta=.001)
            self.assertAlmostEqual(p["slide_y"], 70 + p["image_y"] / 4, delta=.001)
            self.assertEqual(p["image_x"] < 580, city["lon"] < 0)
            self.assertLess(p["image_y"], 220)
        west_to_east = sorted(points, key=lambda i: points[i]["image_x"])
        north_to_south = sorted(points, key=lambda i: points[i]["image_y"])
        self.assertEqual(west_to_east, "06 05 08 04 07 01 02 03".split())
        self.assertEqual(north_to_south, "04 05 06 01 02 03 07 08".split())
        self.assertEqual(len(data["arcs"]), len(arcs))
        for arc, spec in zip(data["arcs"], arcs):
            for side, key in (("start", "from"), ("end", "to")):
                self.assertEqual(arc[key], spec[key])
                for axis in ("x", "y"):
                    self.assertEqual(arc[f"{side}_{axis}"], points[spec[key]][f"slide_{axis}"])
            dx = arc["end_x"] - arc["start_x"]
            dy = arc["end_y"] - arc["start_y"]
            cx = arc["ctrl_x"] - (arc["start_x"] + arc["end_x"]) / 2
            cy = arc["ctrl_y"] - (arc["start_y"] + arc["end_y"]) / 2
            self.assertLess(cy, 0)
            self.assertAlmostEqual(cx * dx + cy * dy, 0)
            self.assertAlmostEqual(math.hypot(cx, cy), spec["lift"] * math.hypot(dx, dy))

    @unittest.skipUnless(PNG_AVAILABLE, "PNG output requires matplotlib")
    def test_transparent_png_matches_coastal_cities_at_exact_pixel_size(self) -> None:
        png = self.root / "images" / "world.png"
        data = self._map(
            CITIES, "--output", str(png), "--size", "1160x440", "--dpi", "300",
            "--bg", "transparent", "--grid", "none", "--equator", "none",
        )
        with Image.open(png) as image:
            self.assertEqual(image.size, (1160, 440))
            self.assertEqual(image.mode, "RGBA")
            self.assertAlmostEqual(image.info["dpi"][0], 300, delta=.02)
            alpha = image.getchannel("A")
            self.assertEqual(alpha.getpixel((0, 0)), 0)
            # Natural Earth 110m generalizes coastlines, especially on small islands.
            for point in data["points"]:
                x, y = round(point["image_x"]), round(point["image_y"])
                near = alpha.crop((x - 3, y - 3, x + 4, y + 4))
                self.assertGreater(near.getextrema()[1], 127, point["label"])

    @unittest.skipUnless(PNG_AVAILABLE, "PNG output requires matplotlib")
    def test_regional_png_clips_land_at_geographic_bounds(self) -> None:
        png = self.root / "sahara.png"
        self._map(
            CITIES, "--projection", "equirectangular", "--bounds=-10,15,0,25",
            "--size", "400x200", "--bg", "transparent", "--land", "#123456",
            "--grid", "none", "--equator", "none", "--output", str(png),
        )
        with Image.open(png) as image:
            self.assertEqual(image.getpixel((200, 100)), (18, 52, 86, 255))
            self.assertEqual(image.getpixel((50, 100))[3], 0)
            self.assertEqual(image.getpixel((350, 100))[3], 0)

    @unittest.skipUnless(PNG_AVAILABLE, "PNG output requires matplotlib")
    def test_opaque_basemap_preserves_inland_water_and_antarctica(self) -> None:
        png = self.root / "land.png"
        points = [
            {"id": "sea", "lon": 51, "lat": 42},
            {"id": "ice", "lon": 0, "lat": -83},
        ]
        data = self._map(
            points, "--size", "1301x647", "--bg", "#102030", "--land", "#ABCDEF",
            "--coast", "#FFFFFF", "--coast-width", "0.5", "--include-antarctica",
            "--output", str(png),
        )
        with Image.open(png) as image:
            self.assertEqual(image.size, (1301, 647))
            for point, color in zip(data["points"], [(16, 32, 48, 255), (171, 205, 239, 255)]):
                xy = round(point["image_x"]), round(point["image_y"])
                self.assertEqual(image.getpixel(xy), color, point["id"])

    def test_invalid_options_and_overlay_inputs_fail_before_writing(self) -> None:
        valid = self._input("cities.json", CITIES)
        dangling = self._input("invalid.json", [{"from": "01", "to": "99", "lift": .15}])
        invalid = (
            ["--size", "0x200"], ["--dpi", "0"], ["--projection", "mercator"],
            ["--dpi", "1000000000"], ["--bounds", "0,0,1e-305,1e-305"],
            ["--bounds", "10,20,5,30"], ["--bounds", "0,0,180,91"],
            ["--slide-frame", "1,2,3,0"], ["--coast-width", "nan"], ["--land", "red"],
            ["--points", self._input("bad.json", [{"id": "a", "lon": False, "lat": 0}])],
            ["--points", self._input("duplicates.json", [CITIES[0], CITIES[0]])],
            ["--points", self._input("range.json", [{"id": "a", "lon": 181, "lat": 0}])],
            ["--points", valid, "--arcs", dangling],
        )
        for options in invalid:
            with self.subTest(options=options), redirect_stderr(io.StringIO()) as errors:
                try:
                    code = geo_map.main(["--coords-out", str(self.coords), *options])
                except SystemExit as exc:
                    code = exc.code
                self.assertNotEqual(code, 0)
                self.assertTrue(errors.getvalue().strip())
                self.assertFalse(self.coords.exists())


def _varint(value: int) -> bytes:
    encoded = bytearray()
    while value >= 128:
        encoded.append(128 | (value & 127))
        value >>= 7
    return bytes([*encoded, value])


def _field(key: int, value: bytes | int) -> bytes:
    if isinstance(value, int):
        return _varint(key * 8) + _varint(value)
    return _varint(key * 8 + 2) + _varint(len(value)) + value


def _mvt(name: str, kind: int, geometry: list[int], tags: dict[str, bytes] | None = None,
         version: int = 2) -> bytes:
    """Build a one-feature layer with its dictionary after the feature."""
    tags = tags or {}
    indices = bytes(index for i in range(len(tags)) for index in (i, i))
    commands = b"".join(_varint(v) for v in geometry)
    feature = _field(2, indices) + _field(3, kind) + _field(4, commands)
    layer = _field(1, name.encode()) + _field(2, feature) + _field(5, 256) + _field(15, version)
    for key, value in tags.items():
        layer += _field(3, key.encode()) + _field(4, value)
    return _field(3, layer)


# A 176px square with a counterwound 64px island. The second MoveTo is
# relative to (40, 216), the cursor just before the first ClosePath.
_RINGS = [9, 80, 80, 26, 352, 0, 0, 352, 351, 0, 15,
          9, 112, 239, 26, 0, 128, 128, 0, 0, 127, 15]
_PLANET = "https://tiles.openfreemap.org/planet"
_TEMPLATE = _PLANET + "/20261020_001000_pt/{z}/{x}/{y}.pbf"


def _position(x: float, y: float) -> tuple[float, float]:
    """Independently invert fractional pixels of XYZ tile 14/13040/6780."""
    lon = (13040 + x / 256) * 360 / 16384 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (6780 + y / 256) / 16384))))
    return lon, lat


def _bounds(left: float, right: float) -> str:
    return ",".join(map(str, (*_position(left, 224), *_position(right, 32))))


class VectorTileTests(unittest.TestCase):
    def test_exact_tile_boundaries_do_not_request_neighbors(self) -> None:
        for x in (0, 256, 512):
            bounds = (*_position(x, 256), *_position(x + 256, 0))
            grid = sources.tile_grid(bounds, (256, 256))
            self.assertEqual(grid.zoom, 14)
            self.assertEqual(list(grid.columns), [13040 + x // 256])
            self.assertEqual(list(grid.rows), [6780])
            self.assertAlmostEqual(grid.edge, 256)
            self.assertAlmostEqual(grid.x, 0)
            self.assertAlmostEqual(grid.y, 0)

    def test_unpacked_repeated_fields_and_major_road_classes(self) -> None:
        commands = b"".join(_field(4, word) for word in (9, 0, 0, 10, 256, 256))
        feature = _field(3, 2) + _field(2, 0) + _field(2, 0) + commands
        header = _field(1, b"transportation") + _field(15, 2) + _field(3, b"class")
        for kind in ("motorway", "trunk", "primary", "secondary", "bridge", "rail", "transit",
                     "residential", "service", "track", "path"):
            tile = _field(3, header + _field(4, _field(1, kind.encode())) + _field(2, feature))
            road, = sources.decode_mvt(tile)
            self.assertEqual(road.paths, [[(0, 0), (128, 128)]])
            self.assertEqual(road.extent, 4096)
            if kind in ("residential", "service", "track", "path"):
                self.assertIsNone(sources._category(road))
            else:
                self.assertEqual(sources._category(road), "rail" if kind == "transit" else kind)

    def test_polygon_cursor_multiline_values_and_layer_filter(self) -> None:
        line = [9, 4, 6, 10, 396, 0, 9, 399, 5, 10, 0, 128]
        tags = {
            "class": _field(1, b"primary"), "float": b"\x15" + struct.pack("<f", 1.5),
            "double": b"\x19" + struct.pack("<d", 2.25), "signed": _field(4, 2**64 - 1),
            "uint": _field(5, 515), "sint": _field(6, 13), "flag": _field(7, 1),
        }
        tile = _mvt("water", 3, _RINGS) + _mvt("transportation", 2, line, tags)
        tile += _mvt("place", 1, [9, 1, 2])
        for data in (tile, gzip.compress(tile)):
            water, road = sources.decode_mvt(data, {"water", "transportation"})
            self.assertEqual((water.extent, water.layer, road.kind), (256, "water", 2))
            self.assertEqual(water.paths, [
                [(40, 40), (216, 40), (216, 216), (40, 216), (40, 40)],
                [(96, 96), (96, 160), (160, 160), (160, 96), (96, 96)],
            ])
            self.assertEqual(road.paths, [[(2, 3), (200, 3)], [(0, 0), (0, 64)]])
            self.assertEqual(road.tags, {
                "class": "primary", "float": 1.5, "double": 2.25,
                "signed": -1, "uint": 515, "sint": -7, "flag": True,
            })

    def test_malformed_protobuf_and_geometry_fail_cleanly(self) -> None:
        repeated = [9, 0, 0, 18, 2, 0, 0, 2, 23]
        self.assertEqual(len(list(sources.decode_mvt(_mvt("water", 3, repeated, version=1)))), 1)
        for data in (b"\x80", b"\xff" * 11, b"\x1b", b"\x1a\x09ab", b"\x1f\x8b",
                     _mvt("water", 3, repeated), _mvt("water", 3, [9, 0, 0, 15]),
                     _mvt("road", 2, [10, 4, 4]), _mvt("road", 2, [9, 2, 2, 10, 4])):
            with self.subTest(data=data), self.assertRaises(ValueError):
                list(sources.decode_mvt(data))


class MapSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.coords = self.root / "map.json"
        self.svg = self.root / "map.svg"
        self.png = self.root / "map.png"
        opener = patch.object(sources, "build_opener")
        self.http = opener.start().return_value.open
        self.addCleanup(opener.stop)
        self.http.side_effect = AssertionError("Unexpected HTTP request")

    def _input(self, name: str, value: object) -> str:
        path = self.root / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return str(path)

    def _run(self, *options: str, error: str = "") -> dict:
        args = [*options, "--cache-dir", str(self.root / "cache"), "--coords-out", str(self.coords)]
        with redirect_stderr(io.StringIO()) as stderr, redirect_stdout(io.StringIO()) as stdout:
            code = geo_map.main(args)
        self.assertEqual(code, 1 if error else 0, stderr.getvalue())
        self.errors = stderr.getvalue()
        if error:
            self.assertIn(error, self.errors)
            self.assertFalse(stdout.getvalue())
            return {}
        summary = json.loads(stdout.getvalue())
        self.assertTrue(all(Path(p).is_file() for p in summary["outputs"]))
        return json.loads(self.coords.read_text(encoding="utf-8"))

    def test_explicit_natural_earth_keeps_default_svg_and_json_bytes(self) -> None:
        options = ["--points", self._input("cities.json", CITIES), "--svg-out", str(self.svg)]
        data = self._run(*options)
        self.assertEqual(list(data), ["projection", "bounds", "size", "slide_frame", "points", "arcs"])
        baseline = self.svg.read_bytes(), self.coords.read_bytes()
        self._run(*options, "--source", "natural-earth")
        self.assertEqual(baseline, (self.svg.read_bytes(), self.coords.read_bytes()))
        self.http.assert_not_called()

    @unittest.skipUnless(PNG_AVAILABLE, "PNG output requires matplotlib")
    def test_city_mvt_draw_order_island_filter_and_exact_registration(self) -> None:
        def road(kind: str, y: int) -> bytes:
            return _mvt("transportation", 2, [9, 0, y * 2, 10, 512, 0], {"class": _field(1, kind.encode())})

        tile = (road("residential", 130) + road("rail", 67) + road("primary", 80)
                + _mvt("boundary", 2, [9, 0, 140, 10, 512, 0])
                + _mvt("waterway", 2, [9, 0, 120, 10, 512, 0])
                + _mvt("water", 3, _RINGS)
                + _mvt("park", 3, [9, 0, 0, 26, 80, 0, 0, 512, 79, 0, 15])
                + _mvt("place", 1, [9, 10, 10]))
        self.http.side_effect = [
            io.BytesIO(json.dumps({"tiles": [_TEMPLATE]}).encode()), io.BytesIO(gzip.compress(tile)),
        ]
        lon, lat = _position(96, 96)
        points = self._input("points.json", [{"id": "corner", "lon": lon, "lat": lat}])
        options = ["--source", "city", "--bounds", _bounds(32, 224), "--size", "192x192",
                   "--bg", "#123456", "--theme", "dark", "--park", "#339933", "--road", "#AABB88",
                   "--rail", "#ABC123", "--water", "#0077FF", "--boundary", "#FEAD12",
                   "--points", points, "--slide-frame", "10,20,96,384",
                   "--output", str(self.png), "--svg-out", str(self.svg)]
        data = self._run(*options)
        self.assertEqual(data["projection"], "mercator")
        point = data["points"][0]
        for field, expected in (("image_x", 64), ("image_y", 64), ("slide_x", 42), ("slide_y", 148)):
            self.assertAlmostEqual(point[field], expected)
        paths = ET.parse(self.svg).findall(".//{*}g/{*}path")
        self.assertEqual([p.get("fill") if p.get("fill") != "none" else p.get("stroke") for p in paths],
                         ["#339933", "#0077FF", "#0077FF", "#FEAD12", "#ABC123", "#AABB88"])
        self.assertEqual(paths[1].get("fill-rule"), "evenodd")
        self.assertIn("M64.0000,64.0000", paths[1].get("d"))
        self.assertEqual(paths[-1].get("d").count("M"), 1)
        with Image.open(self.png) as image:
            self.assertEqual(image.size, (192, 192))
            self.assertEqual(image.getpixel((96, 96)), (18, 52, 86, 255))
            self.assertEqual(image.getpixel((62, 66)), (0, 119, 255, 255))
            self.assertEqual(image.getpixel((66, 66)), (18, 52, 86, 255))
            self.assertEqual(image.getpixel((3, 80)), (51, 153, 51, 255))
        self.assertEqual(self._run(*options), data)
        self.assertEqual([c.args[0].full_url for c in self.http.call_args_list],
                         [_PLANET, _TEMPLATE.format(z=14, x=13040, y=6780)])

    def test_nominatim_suffix_spacing_disk_cache_and_projected_auto_bounds(self) -> None:
        points = self._input("query.json", [
            {"id": "a", "query": "洪崖洞"}, {"id": "b", "query": "磁器口 重庆"},
            {"id": "c", "query": "洪崖洞 重庆"}, {"id": "d", "lon": 106.5, "lat": 29.57},
        ])
        self.http.side_effect = [
            io.BytesIO(b'[{"lat":"29.56","lon":"106.58","display_name":"Hongyadong, Yuzhong, Chongqing"}]'),
            io.BytesIO(b'[{"lat":"29.59","lon":"106.44"}]'),
        ]
        options = ["--source", "city", "--points", points, "--geocode-region", "重庆", "--size", "800x400"]
        with patch.object(sources, "_last_lookup", -math.inf), \
                patch.object(sources.time, "monotonic", return_value=100), \
                patch.object(sources.time, "sleep") as sleep:
            data = self._run(*options)
            self.assertEqual(self._run(*options), data)
            sleep.assert_called_once()
            self.assertAlmostEqual(sleep.call_args.args[0], 1.05)
        self.assertEqual(self.http.call_count, 2)
        for call, query in zip(self.http.call_args_list, ["洪崖洞 重庆", "磁器口 重庆"]):
            request = call.args[0]
            url = urlsplit(request.full_url)
            self.assertEqual(url.netloc, "nominatim.openstreetmap.org")
            self.assertEqual(parse_qs(url.query), {"q": [query], "limit": ["1"], "format": ["json"]})
            self.assertIn("PPT-Master", request.get_header("User-agent"))
            self.assertGreater(call.kwargs["timeout"], 0)
        a, b, c, d = data["points"]
        self.assertEqual((a["lat"], a["lon"]), (29.56, 106.58))
        self.assertEqual(a["resolved_name"], "Hongyadong, Yuzhong, Chongqing")
        self.assertNotIn("resolved_name", d)
        self.assertEqual(a["image_x"], c["image_x"])
        self.http.reset_mock()
        self.http.side_effect = [io.BytesIO(b'[{"lat":"29.55","lon":"106.60","display_name":"Nanshan, Chongqing"}]')]
        bounded = self._input("bounded.json", [{"id": "n", "query": "南山"}])
        with patch.object(sources, "_last_lookup", -math.inf):
            res = self._run("--source", "city", "--bounds", "106.4,29.5,106.65,29.62", "--points", bounded)
        self.assertEqual(res["points"][0]["resolved_name"], "Nanshan, Chongqing")
        self.assertEqual(parse_qs(urlsplit(self.http.call_args.args[0].full_url).query)["viewbox"],
                         ["106.4,29.62,106.65,29.5"])
        self.assertTrue(all(p["in_bounds"] for p in (a, b, c, d)))
        self.assertAlmostEqual(b["image_x"], 800 / 7)
        self.assertAlmostEqual(a["image_x"], 800 * 6 / 7)
        west, south, east, north = data["bounds"]
        x0, y0 = geo_map.project(west, south, "mercator")
        x1, y1 = geo_map.project(east, north, "mercator")
        self.assertAlmostEqual((x1 - x0) / (y1 - y0), 2)
        self.assertAlmostEqual(math.degrees(y1 - y0), 0.14 * 1.4 / 2)

    def test_city_single_point_and_missing_geocode(self) -> None:
        file = self._input("single.json", [{"id": "one", "lon": 30, "lat": 55}])
        point = self._run("--source", "city", "--points", file)["points"][0]
        self.assertAlmostEqual(point["image_x"], 580)
        self.assertAlmostEqual(point["image_y"], 220)
        self.http.side_effect = [io.BytesIO(b"[]")]
        file = self._input("unknown.json", [{"id": "one", "query": "Unknown place"}])
        with patch.object(sources, "_last_lookup", -math.inf):
            self._run("--source", "city", "--points", file, error="no match")

    @unittest.skipUnless(PNG_AVAILABLE, "PNG output requires matplotlib")
    def test_offline_geojson_holes_weighted_centroid_multilines_and_highlight(self) -> None:
        outer = [[0, 0], [6, 0], [6, 6], [0, 6], [0, 0]]
        hole = [[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]]
        file = self._input("areas.geojson", {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"name": "A", "adcode": "123456"},
             "geometry": {"type": "Polygon", "coordinates": [outer, hole]}},
            {"type": "Feature", "properties": {"name": "B"},
             "geometry": {"type": "MultiPolygon", "coordinates": [
                 [[[7, 1], [9, 1], [9, 3], [7, 3], [7, 1]]],
                 [[[7, 6], [8, 6], [8, 7], [7, 7], [7, 6]]],
             ]}},
            {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[1, 9], [8, 9]]}},
            {"type": "Feature", "geometry": {"type": "MultiLineString",
                                             "coordinates": [[[1, 8], [2, 8]], [[3, 8], [4, 8]]]}},
        ]})
        data = self._run("--source", "geojson", "--geojson", file, "--projection", "equirectangular",
                         "--highlight", "Missing, A", "--highlight-fill", "#FF5500", "--land", "#889900",
                         "--boundary", "#777777", "--bg", "#101010", "--bounds", "0,0,10,10",
                         "--size", "200x200", "--slide-frame", "10,20,400,100",
                         "--output", str(self.png), "--svg-out", str(self.svg))
        a, b = data["regions"]
        self.assertEqual((a["name"], a["adcode"], b["name"]), ("A", "123456", "B"))
        self.assertAlmostEqual(a["image_x"], 20 * (36 * 3 - 1.5) / 35)
        self.assertAlmostEqual(a["image_y"], 200 - a["image_x"])
        self.assertAlmostEqual(a["slide_x"], 10 + a["image_x"] * 2)
        self.assertAlmostEqual(b["image_y"], 200 - 20 * (4 * 2 + 6.5) / 5)
        self.assertAlmostEqual(b["slide_y"], 20 + b["image_y"] / 2)
        paths = ET.parse(self.svg).findall(".//{*}g/{*}path")
        self.assertEqual(paths[0].get("fill"), "#FF5500")
        self.assertEqual(paths[0].get("fill-rule"), "evenodd")
        self.assertEqual(paths[-1].get("stroke"), "#777777")
        self.assertEqual(paths[-1].get("d").count("M"), 3)
        with Image.open(self.png) as im:
            self.assertEqual(im.getpixel((30, 170)), (16, 16, 16, 255))
            self.assertEqual(im.getpixel((60, 140)), (255, 85, 0, 255))
            self.assertEqual(im.getpixel((160, 160)), (136, 153, 0, 255))
        auto = self._run("--source", "geojson", "--geojson", file, "--projection", "robinson")
        self.assertEqual(auto["projection"], "robinson")
        self.assertLess(auto["bounds"][0], 0)
        self.assertGreater(auto["bounds"][3], 9)
        self.http.assert_not_called()

    @unittest.skipUnless(PNG_AVAILABLE, "PNG output requires matplotlib")
    def test_datav_children_and_leaf_fallback_with_auto_bounds(self) -> None:
        feature = {"type": "Feature", "properties": {"name": "Central", "adcode": 500103},
                   "geometry": {"type": "Polygon", "coordinates": [
                       [[106, 29], [107, 29], [107, 30], [106, 30], [106, 29]],
                   ]}}
        self.http.side_effect = [
            io.BytesIO(json.dumps({"type": "FeatureCollection", "features": [feature]}).encode()),
            HTTPError("url", 404, "missing", {}, None), io.BytesIO(json.dumps(feature).encode()),
        ]
        options = ["--source", "china-admin", "--size", "320x200", "--highlight", "Central",
                   "--highlight-fill", "#6600FF", "--svg-out", str(self.svg), "--output", str(self.png)]
        data = self._run(*options, "--adcode", "500000")
        self.assertEqual(data["projection"], "mercator")
        self.assertEqual(data["bounds"], [105.95, 28.95, 107.05, 30.05])
        region = data["regions"][0]
        self.assertEqual(region["adcode"], 500103)
        self.assertAlmostEqual(region["image_x"], 160)
        self.assertAlmostEqual(region["image_y"], 100, delta=.1)
        self.assertIn("#6600FF", self.svg.read_text(encoding="utf-8"))
        with Image.open(self.png) as im:
            self.assertEqual(im.getpixel((160, 100)), (102, 0, 255, 255))
        self.assertEqual(self._run(*options, "--adcode", "500000"), data)
        self.assertEqual(self._run(*options, "--adcode", "500103"), data)
        self.assertIn("Trying 500103.json", self.errors)
        self.assertEqual([call.args[0].full_url for call in self.http.call_args_list], [
            f"https://geo.datav.aliyun.com/areas_v3/bound/{name}.json"
            for name in ("500000_full", "500103_full", "500103")
        ])

    def test_esri_lanczos_stitch_and_city_fallback_use_same_fractional_crop(self) -> None:
        def tile(color: str) -> io.BytesIO:
            out = io.BytesIO()
            im = Image.new("RGB", (256, 256), color)
            im.paste("#00FF00", (0, 128, 256, 256))
            im.save(out, "PNG")
            out.seek(0)
            return out

        self.http.side_effect = [
            URLError("offline"), tile("#FF0000"), tile("#0000FF"),
            tile("#FF0000"), tile("#0000FF"),
        ]
        lon, lat = _position(256, 128)
        points = self._input("points.json", [{"id": "seam", "lon": lon, "lat": lat}])
        options = ["--bounds", _bounds(64.25, 448.25), "--size", "480x240", "--output", str(self.png),
                   "--slide-frame", "50,30,240,60", "--points", points, "--dpi", "180"]
        data = self._run("--source", "city", "--theme", "dark", *options)
        self.assertIn("Using Esri", self.errors)
        p = data["points"][0]
        self.assertAlmostEqual(p["image_x"], (256 - 64.25) * 1.25)
        self.assertAlmostEqual(p["image_y"], 120)
        self.assertAlmostEqual(p["slide_x"], 50 + p["image_x"] * .5)
        self.assertAlmostEqual(p["slide_y"], 60)
        with Image.open(self.png) as image:
            self.assertEqual(image.size, (480, 240))
            self.assertAlmostEqual(image.info["dpi"][0], 180, delta=.02)
            self.assertEqual(image.getpixel((235, 115)), (255, 0, 0, 255))
            self.assertEqual(image.getpixel((245, 115)), (0, 0, 255, 255))
            self.assertEqual(image.getpixel((235, 125)), (0, 255, 0, 255))
            self.assertTrue(0 < image.getpixel((239, 60))[2] < 128)
        self.assertEqual(self._run("--source", "esri-dark", *options), data)
        self.assertEqual(self._run("--source", "esri-light", *options), data)
        urls = [c.args[0].full_url for c in self.http.call_args_list]
        self.assertEqual(urls, [_PLANET] + [
            f"https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_{theme}_Gray_Base/"
            f"MapServer/tile/14/6780/{x}" for theme in ("Dark", "Light") for x in (13040, 13041)
        ])

    def test_svg_does_not_silently_fall_back_to_raster(self) -> None:
        self.http.side_effect = [URLError("offline")]
        for source in ("esri-light", "esri-dark", "city"):
            self._run("--source", source, "--bounds", _bounds(32, 224),
                      "--output", str(self.png), "--svg-out", str(self.svg), error="requires a vector")
        self.assertEqual(self.http.call_count, 1)
        self.assertFalse(any(path.exists() for path in [self.svg, self.png, self.coords]))

    def test_disallow_untrusted_templates_urls_and_redirects(self) -> None:
        request = Request(_PLANET)
        for url in ("http://tiles.openfreemap.org/planet", "https://127.0.0.1",
                    "https://tiles.openfreemap.org@evil.invalid", "file:///tmp/data"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                sources._fetch(url, self.root)
            with self.assertRaises(ValueError):
                sources._ProviderRedirect().redirect_request(request, None, 302, "", {}, url)
        self.http.assert_not_called()
        for template in ("https://127.0.0.1/{z}/{x}/{y}.pbf", _PLANET + "/../{z}/{x}/{y}.pbf"):
            with patch.object(sources, "_fetch_json", return_value={"tiles": [template]}):
                self._run("--source", "city", "--bounds", _bounds(32, 224),
                          "--output", str(self.png), error="untrusted")
        self.http.assert_not_called()

    def test_guard_tiles_and_reject_invalid_inputs_before_network_or_output(self) -> None:
        query = self._input("query.json", [{"id": "p", "query": "Place"}])
        geojson = self._input("line.json", {"type": "LineString", "coordinates": [[0, 0], [1, 1]]})
        bad = self._input("bad.json", {"type": "Polygon", "coordinates": [[[0, 0], [190, 1]]]})
        invalid = (
            (["city"], "require --bounds"),
            (["city", "--bounds", "-90,-70,90,70"], "tiles"),
            (["esri-light", "--bounds", "-180,-80,180,80"], "tiles"),
            (["city", "--bounds", "0,0,1,90"], "Mercator"),
            (["city", "--projection", "robinson"], "requires --projection"),
            (["china-admin"], "six-digit"),
            (["china-admin", "--adcode", "50000A"], "six-digit"),
            (["china-admin", "--adcode", "../123"], "six-digit"),
            (["china-admin", "--adcode", "１２３４５６"], "six-digit"),
            (["geojson"], "requires --geojson"),
            (["geojson", "--geojson", geojson, "--points", query], "explicit lon"),
            (["geojson", "--geojson", bad], "longitude"),
            (["city", "--points", self._input("blank.json", [{"id": "p", "query": " "}])], "non-empty"),
            (["city", "--points", self._input("mix.json", [{"id": "p", "query": "a", "lon": 1}])], "either"),
        )
        for options, message in invalid:
            with self.subTest(options=options):
                self._run("--source", *options, "--output", str(self.png), error=message)
        self._run("--source", "geojson", "--geojson", geojson, "--svg-out", geojson, error="distinct")
        self.assertFalse(self.png.exists())
        self.assertFalse(self.coords.exists())
        self.http.assert_not_called()
