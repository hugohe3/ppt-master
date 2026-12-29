#!/usr/bin/env python3
"""Exercise map projection, geographic clipping and editable overlay registration."""

from __future__ import annotations

import errno
import gzip
import hashlib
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

    def test_slide_frame_spellings_preserve_negative_origins(self) -> None:
        for frame in (("--slide-frame", "-10", "20", "400", "200"), ("--slide-frame", "-10 20 400 200"),
                      ("--slide-frame", "-10,20,400,200"), ("--slide-frame", "-10, 20, 400, 200"),
                      ("--slide-frame=-1e1,20,400,200",)):
            with self.subTest(frame=frame):
                data = self._map([dict(id="center", lon=0, lat=0)], *frame)
                self.assertEqual(data["slide_frame"], [-10, 20, 400, 200])
                self.assertEqual(data["points"][0]["slide_x"], 190)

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
            ["--slide-frame", "1,2,3,0"], ["--slide-frame", "0 0 nan 2"],
            ["--slide-frame", "1,2,3"], ["--slide-frame", "1,2,,3,4"], ["--slide-frame", "1 2 3 4 5"],
            ["--slide-frame", "inf", "0", "3", "4"], ["--coast-width", "nan"], ["--land", "red"],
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


_GB_API = "https://www.geoboundaries.org/api/current/gbOpen"
_GB_GEOMETRY = "https://github.com/wmgeolab/geoBoundaries/raw/version/DEU_simplified.geojson"
_NE_COUNTRIES = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/"
    "geojson/ne_50m_admin_0_countries.geojson"
)


def _box(west: float, south: float, east: float, north: float) -> list:
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def _area(properties: dict, *rings: list) -> dict:
    return {"type": "Feature", "properties": properties,
            "geometry": {"type": "Polygon", "coordinates": list(rings)}}


def _response(value: dict) -> io.BytesIO:
    return io.BytesIO(json.dumps(value).encode("utf-8"))


def _countries() -> dict:
    return {"type": "FeatureCollection", "features": [
        _area({"NAME": "France", "ADM0_A3": "FRA", "ISO_A3_EH": "FRA", "ISO_A3": "-99"},
              _box(0, 45, 4, 49)),
        _area({"NAME": "Norway", "ADM0_A3": -99, "ISO_A3_EH": "NOR", "ISO_A3": "-99"},
              _box(8, 60, 12, 65)),
        _area({"NAME": "Germany", "ADM0_A3": "-99", "ISO_A3_EH": -99, "ISO_A3": "DEU"},
              _box(6, 50, 10, 54)),
        _area({"NAME": "Antarctica", "ADM0_A3": "ATA"}, _box(-10, -85, 10, -70)),
    ]}


class MapSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.coords = self.root / "map.json"
        self.svg = self.root / "map.svg"
        self.png = self.root / "map.png"
        opener = patch.object(sources, "build_opener")
        self.opener = opener.start()
        self.http = self.opener.return_value.open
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

    def test_international_fields_and_highlight_by_name_id_and_adcode(self) -> None:
        cases = [
            ({"name": "First", "shapeName": "Other", "iso_3166_2": "US-NY"}, "First", "US-NY"),
            ({"shapeName": "Bayern", "shapeISO": "DE-BY", "shapeID": "other"}, "Bayern", "DE-BY"),
            ({"shapeName": "Hessen", "shapeISO": " ", "shapeID": "0007"}, "Hessen", "0007"),
            ({"NAME": "Alabama", "GEOID": "01"}, "Alabama", "01"),
            ({"N03_001": "北海道", "N03_007": "01001"}, "北海道", "01001"),
            ({"name_en": "North", "ISO_3166_2": "XX-N"}, "North", "XX-N"),
            ({"NAME_EN": "South", "ADM0_A3": "ABC", "ISO_A3": "DEF"}, "South", "ABC"),
            ({"name": "West", "ISO_A3": "DEF"}, "West", "DEF"),
            ({"name": "Central", "adcode": 500103, "shapeISO": "other"}, "Central", "500103"),
            ({"name": "", "NAME": "Zero", "GEOID": 0}, "Zero", "0"),
            ({}, "", None),
        ]
        features = [_area(props, _box(i, 0, i + 1, 1)) for i, (props, _, _) in enumerate(cases)]
        file = self._input("areas.geojson", {"type": "FeatureCollection", "features": features})
        data = self._run("--source", "geojson", "--geojson", file, "--svg-out", str(self.svg),
                         "--highlight", "First, DE-BY, 01, 500103", "--highlight-fill", "#FF5500",
                         "--land", "#889900")
        self.assertEqual([(r["name"], r["id"]) for r in data["regions"]],
                         [(name, key) for _, name, key in cases])
        self.assertTrue(all(r["in_bounds"] for r in data["regions"]))
        self.assertEqual(data["regions"][8]["adcode"], 500103)
        self.assertNotIn("source", data)
        paths = ET.parse(self.svg).findall(".//{*}g/{*}path")
        self.assertEqual([p.get("fill") for p in paths],
                         ["#FF5500" if i in (0, 1, 3, 8) else "#889900" for i in range(len(cases))])
        self.http.assert_not_called()

    def test_geojson_country_sentinels_only_affect_country_ids(self) -> None:
        properties = [
            {"ADM0_A3": -99, "ISO_A3_EH": "-99", "ISO_A3": -99, "N03_007": "007"},
            {"ISO_A3": "-99"},
            {"ISO_A3_EH": "AAA", "ISO_A3": "BBB"},
            {"shapeISO": "-99", "ADM0_A3": "CCC"},
        ]
        features = [_area(props, _box(i, 0, i + 1, 1)) for i, props in enumerate(properties)]
        file = self._input("areas.geojson", {"type": "FeatureCollection", "features": features})
        data = self._run("--source", "geojson", "--geojson", file, "--name-field", "ISO_A3")
        self.assertEqual([(r["name"], r["id"]) for r in data["regions"]],
                         [("-99", "007"), ("-99", None), ("BBB", "AAA"), ("", "-99")])

    def test_regional_field_overrides_preserve_numeric_adcode(self) -> None:
        props = {"name": "Old", "adcode": 500103, "title": "New", "code": "007"}
        feature = _area(props, _box(1, 2, 3, 4))
        file = self._input("area.geojson", feature)
        self.http.side_effect = [_response(feature)]
        cases = (("geojson", "--geojson", file), ("china-admin", "--adcode", "500000"))
        for source, flag, value in cases:
            with self.subTest(source=source):
                data = self._run(
                    "--source", source, flag, value, "--name-field", "title", "--id-field", "code",
                    "--highlight", "500103", "--highlight-fill", "#FF5500",
                    "--svg-out", str(self.svg),
                )
                region, = data["regions"]
                self.assertEqual((region["name"], region["id"]), ("New", "007"))
                self.assertEqual(region["adcode"], 500103)
                self.assertIn('fill="#FF5500"', self.svg.read_text(encoding="utf-8"))
        self.assertEqual(self.http.call_count, 1)

    def test_fills_file_and_inline_priorities_in_svg_png_and_coords(self) -> None:
        codes = ["FRA", "NOR", "DEU", "ITA", "ESP"]
        names = ["First", "Second", "Third", "Fourth", "Fifth"]
        geo = {"type": "FeatureCollection", "features": [
            _area({"name": name, "code": code, "adcode": 500101 + i}, _box(i, 0, i + 1, 1))
            for i, (code, name) in enumerate(zip(codes, names))
        ]}
        colors = {
            "UnusedZ": "#001122", "First": "#112233", "500101": "#223344", "FRA": "#aA0011",
            "Second": "#334455", "500102": "#114422", "Third": "#4466AA", "ITA": "#668899",
            "UnusedA": "#BBCCDD",
        }
        expected = ["#aA0011", "#114422", "#4466AA", "#FF5500", "#123456"]
        inputs = (self._input("fills.json", colors), json.dumps(colors))
        cases = [
            ("geojson", "--geojson", self._input("areas.geojson", geo), "Fourth"),
            ("china-admin", "--adcode", "500000", "500104"),
            ("gbopen", "--country", "DEU", "ITA"),
            ("ne-admin", "--country", ",".join(codes), "Fourth"),
        ]
        self.http.side_effect = [
            _response(geo), _response({"simplifiedGeometryGeoJSON": _GB_GEOMETRY}),
            _response(geo), _response(geo),
        ]
        options = ["--id-field", "code", "--projection", "equirectangular", "--bounds", "0,0,5,1",
                   "--size", "500x100", "--land", "#123456", "--highlight-fill", "#FF5500",
                   "--svg-out", str(self.svg)]
        if PNG_AVAILABLE:
            options.extend(["--output", str(self.png)])
        for source, flag, value, highlight in cases:
            for fills in inputs:
                with self.subTest(source=source, fills=fills):
                    data = self._run("--source", source, flag, value, "--highlight", highlight,
                                     "--fills", fills, *options)
                    self.assertEqual([r["id"] for r in data["regions"]], codes)
                    self.assertEqual([r["fill"] for r in data["regions"]], expected)
                    warnings = [line for line in self.errors.splitlines() if "--fills" in line]
                    self.assertEqual(warnings, ["Warning: unmatched --fills keys: UnusedA, UnusedZ"])
                    paths = ET.parse(self.svg).findall(".//{*}g/{*}path")
                    self.assertEqual([p.get("fill") for p in paths], expected)
                    if PNG_AVAILABLE:
                        with Image.open(self.png) as image:
                            for i, color in enumerate(expected):
                                rgba = (*bytes.fromhex(color[1:]), 255)
                                self.assertEqual(image.getpixel((50 + i * 100, 50)), rgba)
        self.assertEqual(self.http.call_count, 4)

    def test_fills_empty_object_and_omitted_option_keep_the_same_paint(self) -> None:
        file = self._input("area.geojson", _area({"name": "West"}, _box(0, 0, 1, 1)))
        options = ["--source", "geojson", "--geojson", file, "--svg-out", str(self.svg),
                   "--highlight", "West", "--highlight-fill", "#445566"]
        original = self._run(*options)
        self.assertNotIn("fill", original["regions"][0])
        svg = self.svg.read_bytes()
        data = self._run(*options, "--fills", "{}")
        self.assertEqual(data["regions"], [{**original["regions"][0], "fill": "#445566"}])
        self.assertEqual(self.svg.read_bytes(), svg)
        self.assertFalse(self.errors)

    def test_fills_reject_bad_inputs_and_collisions_before_network_or_output(self) -> None:
        options = ["--source", "ne-admin", "--country", "FRA", "--points", '[{"id":"p","query":"Paris"}]']
        invalid = [
            (" ", "non-empty"), ("{oops", "invalid inline JSON"),
            ("[]", "JSON object"), ("null", "JSON object"), ('"red"', "JSON object"),
            (self._input("invalid.json", [1]), "JSON object"),
            ('{"":"#112233"}', "non-empty"), ('{"  ":"#112233"}', "non-empty"),
        ]
        for color in ("red", "#abc", "#12345678", "#12345G", "none", None, 123, []):
            invalid.append((json.dumps({"FRA": color}), "#RRGGBB"))
        for value, message in invalid:
            with self.subTest(value=value):
                self._run(*options, "--fills", value, error=message)
                self.assertIn("--fills", self.errors)
        for source in ("natural-earth", "city", "esri-light", "esri-dark"):
            with self.subTest(source=source):
                self._run("--source", source, "--fills", "{}", error="--fills")
        path = self._input("colors.json", {"FRA": "#223344"})
        before = Path(path).read_bytes()
        self._run(*options, "--fills", path, "--svg-out", path, error="distinct")
        self.assertEqual(Path(path).read_bytes(), before)
        self.assertFalse(self.coords.exists())
        self.http.assert_not_called()

    def _islands(self):
        counts = [1] * 10 + [3, 4, 1, 1, 1, 5]
        features = []
        for i, count in enumerate(counts):
            x = i * 2
            polygons = [[_box(x, y, x + 1, y + 1)] for y in range(0, count * 2, 2)]
            polygons[0].append(_box(x + 0.2, 0.2, x + 0.8, 0.8))
            props = {"name": f'区 "{i}" & Islands', "GEOID": f"area:{i // 2}"}
            features.append({"type": "Feature", "properties": props,
                             "geometry": {"type": "MultiPolygon", "coordinates": polygons}})
        file = self._input("islands.geojson", {"type": "FeatureCollection", "features": features})
        return file, counts, [f["properties"] for f in features]

    def _check_native_regions(self, svg: Path, properties: list[dict]) -> None:
        from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes

        trace = []
        xml = convert_svg_to_slide_shapes(svg, resource_root=self.root, trace_out=trace)[0]
        self.assertEqual(trace[0]["summary"]["skipped"], 0)
        slide = ET.fromstring(xml)
        shapes = slide.findall(".//{http://schemas.openxmlformats.org/presentationml/2006/main}sp")
        self.assertEqual(len(shapes), 16)
        names = [sp.find("{*}nvSpPr/{*}cNvPr").get("name") for sp in shapes]
        self.assertEqual(names, [props["name"] for props in properties])
        self.assertEqual(len(slide.findall(".//{*}custGeom/{*}pathLst/{*}path/{*}close")), 41)

    def test_fragment_preserves_features_islands_holes_and_native_names(self) -> None:
        file, counts, properties = self._islands()
        fragment = self.root / "fragments" / "regions.svg"
        options = ["--source", "geojson", "--geojson", file, "--size", "800x400", "--bg", "#EEEEEE",
                   "--coast", "#112233", "--coast-width", "1.5", "--svg-out", str(self.svg)]
        self._run(*options)
        original = self.svg.read_bytes(), self.coords.read_bytes()
        self._run(*options, "--fragment-out", str(fragment))
        self.assertEqual((self.svg.read_bytes(), self.coords.read_bytes()), original)
        self.assertEqual(len(ET.parse(self.svg).findall(".//{*}g/{*}path")), 25)

        root = ET.parse(fragment).getroot()
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual(root.tag, ns + "svg")
        self.assertEqual(root.attrib, {"viewBox": "0 0 800 400", "width": "800", "height": "400"})
        group, = root
        self.assertEqual((group.tag, group.get("id")), (ns + "g", "geo-map-regions"))
        self.assertEqual([node.tag for node in root.iter()], [root.tag, group.tag] + [ns + "path"] * 16)
        self.assertEqual(len({path.get("id") for path in group}), 16)
        self.assertFalse(any({"clip-path", "href", "fill-rule"} & node.attrib.keys() for node in root.iter()))
        for i, path in enumerate(group):
            self.assertRegex(path.get("id"), r"^[A-Za-z_][A-Za-z0-9_.-]*$")
            self.assertEqual(path.get("data-region-id"), properties[i]["GEOID"])
            self.assertEqual(path.get("data-region-name"), properties[i]["name"])
            self.assertEqual(path.get("data-pptx-shape-name"), properties[i]["name"])
            self.assertEqual((path.get("stroke"), path.get("stroke-width")), ("#112233", "1.5"))
            self.assertEqual(path.get("d").count("Z"), counts[i] + 1)

        def signed_area(ring):
            points = [tuple(map(float, pair[1:].split(","))) for pair in ring.split()]
            return sum(x * v - u * y for (x, y), (u, v) in zip(points, points[1:])) / 2

        outer, hole = group[0].get("d").split("Z")[:2]
        self.assertLess(signed_area(outer) * signed_area(hole), 0)
        self._check_native_regions(fragment, properties)

    def test_fragment_expands_as_a_file_component_with_native_names(self) -> None:
        import svg_components

        file, _, properties = self._islands()
        fragment = self.root / "fragments" / "regions.svg"
        self._run("--source", "geojson", "--geojson", file, "--size", "800x400", "--fragment-out", str(fragment))
        self._input("svg_components.json", {"components": {"map": {"file": "fragments/regions.svg"}}})
        page = self.root / "svg_output" / "01_map.svg"
        page.parent.mkdir()
        page.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
                        '<g data-pptx-bounds="80 0 800 400" data-pptx-component="map" '
                        'data-pptx-component-x="80"/></svg>', encoding="utf-8")
        self.assertEqual(svg_components.expand(page)["expanded"], 1)
        self._check_native_regions(page, properties)

    def test_fragment_alone_handles_missing_ids_collisions_and_independent_lines(self) -> None:
        properties = [{}, {}, {"name": "A B"}, {"name": "A B"}, {"code": "A-B-2"}, {"adcode": 0}]
        features = [_area(props, _box(i, 0, i + 1, 1)) for i, props in enumerate(properties)]
        features.extend([{"type": "LineString", "coordinates": [[0, i], [4, i]]} for i in (1, 2)])
        file = self._input("mixed.geojson", {"type": "FeatureCollection", "features": features})
        args = ["--source", "geojson", "--geojson", file, "--id-field", "code", "--coast", "none",
                "--boundary", "#334455", "--fragment-out", str(self.svg)]
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(geo_map.main(args), 0)
        self.assertEqual(json.loads(out.getvalue())["outputs"], [str(self.svg)])
        *areas, lines = ET.parse(self.svg).findall(".//{*}path")
        self.assertEqual(len(areas), 6)
        self.assertEqual(len({p.get("id") for p in areas}), 6)
        self.assertEqual([p.get("data-pptx-shape-name") for p in areas],
                         [areas[0].get("id"), areas[1].get("id"), "A B", "A B", "A-B-2", "0"])
        self.assertNotIn("data-region-id", areas[0].attrib)
        self.assertNotIn("data-region-name", areas[-1].attrib)
        self.assertEqual(areas[-1].get("data-region-id"), "0")
        self.assertTrue(all(p.get("stroke") == "none" and "stroke-width" not in p.attrib for p in areas))
        self.assertEqual((lines.get("id"), lines.get("fill"), lines.get("stroke")),
                         ("geo-map-boundaries", "none", "#334455"))
        self.assertEqual((lines.get("d").count("M"), lines.get("d").count("Z")), (2, 0))

    def test_only_fits_selected_features_before_projection_and_preserves_order(self) -> None:
        geo = _countries()
        for feature, code in zip(geo["features"], ("FRA", "NOR", "DEU", "ATA")):
            feature["properties"]["code"] = code
        geo["features"][1]["properties"]["adcode"] = 123456
        self.http.side_effect = [_response(geo)]
        args = ["--source", "ne-admin", "--id-field", "code"]
        full = self._run(*args, "--fragment-out", str(self.svg))
        self.assertEqual(len(full["regions"]), 4)
        self.assertLessEqual(full["bounds"][1], -85)
        selected = self._run(*args, "--fragment-out", str(self.svg),
                             "--only", "Germany, 123456, FRA, FRA", "--land", "#112233",
                             "--fills", '{"FRA":"#334455","123456":"#445566"}',
                             "--highlight", "Norway", "--highlight-fill", "#997755")
        self.assertEqual([row["id"] for row in selected["regions"]], ["FRA", "NOR", "DEU"])
        self.assertEqual(selected["source"]["feature_count"], 3)
        for actual, expected in zip(selected["bounds"], [-0.6, 44, 12.6, 66]):
            self.assertAlmostEqual(actual, expected)
        paths = ET.parse(self.svg).findall(".//{*}path")
        self.assertEqual([p.get("fill") for p in paths], ["#334455", "#997755", "#112233"])
        self.assertEqual([p.get("data-region-id") for p in paths], ["FRA", "NOR", "DEU"])
        self.assertEqual(self._run(*args, "--only", "FRA,NOR,DEU")["bounds"], selected["bounds"])

    def test_only_and_fragment_reject_invalid_sources_keys_crops_and_collisions(self) -> None:
        for source in ("natural-earth", "city", "esri-light", "esri-dark"):
            with self.subTest(source=source):
                self._run("--source", source, "--fragment-out", str(self.svg), error="--fragment-out")
                self._run("--source", source, "--only", "FRA", error="--only")
        args = ["--source", "ne-admin", "--fragment-out", str(self.svg)]
        self._run(*args, "--bounds", "0,0,1,1", error="--bounds")
        self.assertIn("--only", self.errors)
        self._run(*args, "--svg-out", str(self.svg), error="distinct")
        self._run("--source", "ne-admin", "--fragment-out", str(self.coords), error="distinct")
        file = self._input("areas.geojson", _countries())
        self._run("--source", "geojson", "--geojson", file, "--fragment-out", file, error="distinct")
        for value in ("", " , "):
            self._run(*args, "--only", value, error="--only")
        self.http.assert_not_called()
        self.http.side_effect = [_response(_countries())]
        self._run(*args, "--only", "ZZZ,FRA,XXX", error="XXX, ZZZ")
        self.assertIn("--only", self.errors)
        self.assertFalse(self.svg.exists())
        self.assertFalse(self.coords.exists())

    def test_lower_48_crop_removes_offscreen_features_from_svg_and_coords(self) -> None:
        features = [
            _area({"NAME": "Colorado"}, _box(-109, 37, -102, 41)),
            _area({"NAME": "Alaska"}, _box(-165, 56, -140, 70)),
            _area({"NAME": "Hawaii"}, _box(-160, 18, -154, 22)),
        ]
        file = self._input("states.geojson", {"type": "FeatureCollection", "features": features})
        options = ["--source", "geojson", "--geojson", file, "--svg-out", str(self.svg)]
        self.assertEqual(len(self._run(*options)["regions"]), 3)
        for projection in ("mercator", "equirectangular", "robinson"):
            with self.subTest(projection=projection):
                data = self._run(*options, "--projection", projection, "--bounds", "-125,24,-66,50")
                region, = data["regions"]
                self.assertEqual(region["name"], "Colorado")
                self.assertTrue(region["in_bounds"])
                self.assertEqual(len(ET.parse(self.svg).findall(".//{*}g/{*}path")), 1)
        empty = self._run(*options, "--bounds", "0,0,1,1")
        self.assertEqual(empty["regions"], [])
        self.assertFalse(ET.parse(self.svg).findall(".//{*}g/{*}path"))

    def test_crop_tests_edges_containment_holes_padding_and_full_centroid(self) -> None:
        features = [
            _area({"name": "Across"}, _box(-2, 4, 12, 6)),
            _area({"name": "Around"}, _box(-2, -2, 12, 12)),
            _area({"name": "Hole"}, _box(-2, -2, 12, 12), _box(-1, -1, 11, 11)),
            _area({"name": "Padding"}, _box(11, 1, 12, 3)),
            _area({"name": "Miss"}, [[9, 12], [12, 9], [12, 12], [9, 12]]),
            {"type": "Feature", "properties": {"name": "Gap"},
             "geometry": {"type": "MultiPolygon", "coordinates": [
                 [_box(-4, 1, -3, 2)], [_box(13, 1, 14, 2)],
             ]}},
            _area({"name": "Partial"}, _box(9, 2, 25, 4)),
            {"type": "Feature", "properties": {"name": "Islands"},
             "geometry": {"type": "MultiPolygon", "coordinates": [
                 [_box(1, 1, 2, 2)], [_box(40, 1, 41, 2)],
             ]}},
            {"type": "MultiLineString", "coordinates": [[[-1, 7], [11, 7]], [[11, 7], [12, 7]]]},
        ]
        file = self._input("crop.geojson", {"type": "FeatureCollection", "features": features})
        data = self._run(
            "--source", "geojson", "--geojson", file, "--projection", "equirectangular",
            "--bounds", "0,0,10,10", "--size", "400x200", "--svg-out", str(self.svg),
        )
        self.assertEqual(
            [(r["name"], r["in_bounds"]) for r in data["regions"]],
            [("Across", True), ("Around", True), ("Partial", False), ("Islands", False)],
        )
        self.assertAlmostEqual(data["regions"][-1]["image_x"], 100 + 20 * (1.5 + 40.5) / 2)
        paths = ET.parse(self.svg).findall(".//{*}g/{*}path")
        self.assertEqual(len(paths), 5)
        self.assertEqual(paths[-1].get("d").count("M"), 1)

    def test_project_regions_share_point_transform_and_keep_metadata(self) -> None:
        features = [_area({"name": "West", "GEOID": "01"}, _box(-16, -1, -14, 1)),
                    _area({"name": "Center", "adcode": 123456}, _box(-1, -1, 1, 1))]
        file = self._input("areas.geojson", {"type": "FeatureCollection", "features": features})
        saved = self._run(
            "--source", "geojson", "--geojson", file, "--bounds", "-20,-10,20,10",
            "--projection", "equirectangular", "--size", "400x200", "--slide-frame", "10,20,90,30",
            "--points", '[{"id":"01","lon":-15,"lat":0},{"id":"02","lon":0,"lat":0}]',
            "--arcs", '[{"from":"01","to":"02"}]',
        )
        args = ["project", "--coords", str(self.coords), "--frame", "-10,20,200,200"]
        for fit in ("meet", "slice"):
            with self.subTest(fit=fit), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(geo_map.main([*args, "--fit", fit]), 0)
                data = json.loads(out.getvalue())
                self.assertEqual([r["in_frame"] for r in data["regions"]], [fit == "meet", True])
                for old, region, point in zip(saved["regions"], data["regions"], data["points"]):
                    for key in ("id", "name", "adcode", "image_x", "image_y", "in_bounds"):
                        self.assertEqual(region[key], old[key])
                    for key in ("slide_x", "slide_y"):
                        self.assertAlmostEqual(region[key], point[key])
                self.assertIs(data["arcs"][0]["in_frame"], fit == "meet")
        self.http.assert_not_called()

    def test_project_filters_regions_after_transform_without_changing_points_or_arcs(self) -> None:
        features = [_area({"name": name, "code": f"R{i}", "adcode": 100 + i}, _box(i, 0, i + 1, 1))
                    for i, name in enumerate(("West", "Center", "North", "East"))]
        file = self._input("regions.geojson", {"type": "FeatureCollection", "features": features})
        self._run("--source", "geojson", "--geojson", file, "--id-field", "code",
                  "--points", '[{"id":"A","lon":0,"lat":0},{"id":"B","lon":3,"lat":1}]',
                  "--arcs", '[{"from":"A","to":"B"}]')
        args = ["project", "--coords", str(self.coords), "--frame", "60,140,800,440",
                "--points", '[{"id":"C","lon":1,"lat":0.5}]']

        def project(*options):
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                self.assertEqual(geo_map.main([*args, *options]), 0, err.getvalue())
            return json.loads(out.getvalue()), err.getvalue().strip()

        for fit in ("meet", "slice"):
            with self.subTest(fit=fit):
                full, _ = project("--fit", fit)
                filtered, warning = project("--fit", fit, "--regions", "East, missing, 102, R0, West, unknown")
                self.assertEqual(warning, "Warning: unmatched --regions keys: missing, unknown")
                self.assertEqual(filtered, {**full, "regions": [full["regions"][i] for i in (0, 2, 3)]})
        empty, warning = project("--regions", "Nowhere")
        self.assertEqual(empty["regions"], [])
        self.assertIn("Nowhere", warning)

    def test_project_regions_requires_keys_and_saved_list(self) -> None:
        saved = {"size": [100, 50], "projection": "mercator", "bounds": [0, 0, 10, 5]}
        for keys, fields in (("A", {}), ("", {"regions": []}), (" , ", {"regions": []})):
            path = self._input("coords.json", {**saved, **fields})
            args = ["project", "--coords", path, "--frame", "0,0,200,200", "--regions", keys]
            with self.subTest(keys=keys), redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                self.assertEqual(geo_map.main(args), 1)
                self.assertIn("--regions", err.getvalue())
                self.assertEqual(out.getvalue(), "")

    def test_project_legacy_regions_without_point_ids(self) -> None:
        region = {"name": "West", "adcode": None, "image_x": 20, "image_y": 15,
                  "slide_x": 1, "slide_y": 2, "custom": "keep"}
        saved = {"size": [100, 50], "projection": "mercator", "bounds": [0, 0, 10, 5],
                 "regions": [region, {**region, "name": "East", "image_x": 80}]}
        path = self._input("legacy.json", saved)
        with redirect_stdout(io.StringIO()) as out:
            args = ["project", "--coords", path, "--frame", "0,0,200,200"]
            self.assertEqual(geo_map.main(args), 0)
        projected = json.loads(out.getvalue())
        self.assertEqual(projected["regions"], [
            {**old, "slide_x": x, "slide_y": 80, "in_frame": True}
            for old, x in zip(saved["regions"], (40, 160))
        ])
        self.assertEqual(projected["points"], [])
        self.assertEqual(projected["arcs"], [])
        self.http.assert_not_called()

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

    def test_gbopen_simplified_geometry_provenance_render_and_cache(self) -> None:
        meta = {
            "boundaryID": "DEU-ADM1-123", "boundaryYearRepresented": "2021",
            "boundaryCanonical": "States", "boundaryType": "ADM1", "admUnitCount": "2",
            "boundarySource": "BKG", "boundaryLicense": "DL-DE BY 2.0",
            "licenseSource": "https://www.govdata.de/dl-de/by-2-0",
            "simplifiedGeometryGeoJSON": _GB_GEOMETRY, "gjDownloadURL": "https://github.com/full",
        }
        features = [
            _area({"shapeName": "Bayern", "shapeISO": "DE-BY"},
                  _box(10, 48, 14, 52), _box(11, 49, 12, 50)),
            {"type": "Feature", "properties": {"shapeName": "Hessen", "shapeID": "007"},
             "geometry": {"type": "MultiPolygon", "coordinates": [
                 [_box(6, 49, 8, 51)], [_box(8, 52, 9, 53)],
             ]}},
        ]
        geo = {"type": "FeatureCollection", "features": features}
        geometry = gzip.compress(json.dumps(geo).encode())
        self.http.side_effect = [_response(meta), io.BytesIO(geometry)]
        options = ["--source", "gbopen", "--country", "deu", "--size", "200x200",
                   "--projection", "equirectangular", "--bounds", "5,45,15,55",
                   "--land", "#112233", "--coast", "#FFFFFF", "--highlight", "DE-BY",
                   "--highlight-fill", "#FF5500", "--svg-out", str(self.svg)]
        if PNG_AVAILABLE:
            options.extend(["--output", str(self.png)])
        data = self._run(*options, "--adm", "1")
        self.assertEqual(data["source"], {
            "provider": "geoBoundaries", "release_type": "gbOpen", "country": "DEU",
            "admin_level": 1, "boundary_id": "DEU-ADM1-123", "boundary_type": "States",
            "year": "2021", "feature_count": 2,
            "data_source": "BKG", "license": "DL-DE BY 2.0", "license_url": meta["licenseSource"],
            "attribution": "geoBoundaries · BKG · DL-DE BY 2.0", "download_url": _GB_GEOMETRY,
        })
        for text in ("geoBoundaries gbOpen DEU ADM1", "2 features", "2021", "BKG", "DL-DE BY 2.0"):
            self.assertIn(text, self.errors)
        self.assertEqual([(r["name"], r["id"]) for r in data["regions"]],
                         [("Bayern", "DE-BY"), ("Hessen", "007")])
        paths = ET.parse(self.svg).findall(".//{*}g/{*}path")
        self.assertEqual([p.get("fill") for p in paths], ["#FF5500", "#112233", "#112233"])
        self.assertTrue(all(p.get("stroke") == "#FFFFFF" for p in paths))
        self.assertEqual(paths[0].get("d").count("M"), 2)
        if PNG_AVAILABLE:
            with Image.open(self.png) as image:
                self.assertEqual(image.size, (200, 200))
                self.assertEqual(image.getpixel((160, 100)), (255, 85, 0, 255))
                self.assertEqual(image.getpixel((130, 110))[3], 0)
                self.assertEqual(image.getpixel((40, 100)), (17, 34, 51, 255))

        self.assertEqual(self._run(*options), data)
        api = f"{_GB_API}/DEU/ADM1/"
        urls = [c.args[0].full_url for c in self.http.call_args_list]
        self.assertEqual(urls, [api, _GB_GEOMETRY])
        self.assertEqual([c.kwargs["timeout"] for c in self.http.call_args_list], [12, 12])
        for url in urls:
            path = self.root / "cache" / hashlib.sha256(url.encode()).hexdigest()
            os.utime(path, (100, 100))
        updated = {**meta, "boundaryYearRepresented": 2022, "boundaryCanonical": ""}
        self.http.side_effect = [_response(updated)]
        with patch.object(sources.time, "time", return_value=100 + 86399):
            cached = self._run("--source", "gbopen", "--country", "DEU", "--projection", "robinson")
        self.assertEqual(cached["source"], data["source"])
        self.assertEqual(cached["projection"], "robinson")
        self.assertEqual(self.http.call_count, 2)
        with patch.object(sources.time, "time", return_value=100 + 86400):
            refreshed = self._run("--source", "gbopen", "--country", "DEU", "--bounds", "6,49,8,51",
                                  "--name-field", "shapeID", "--id-field", "shapeName")
        self.assertEqual(self.http.call_count, 3)
        self.assertEqual(self.http.call_args.args[0].full_url, api)
        self.assertEqual(refreshed["source"]["year"], "2022")
        self.assertEqual(refreshed["source"]["boundary_type"], "ADM1")
        self.assertEqual(refreshed["source"]["feature_count"], 2)
        region, = refreshed["regions"]
        self.assertEqual((region["name"], region["id"]), ("007", "Hessen"))

    def test_gbopen_rejects_invalid_options_and_restricted_layers_before_lookup(self) -> None:
        query = '[{"id":"p","query":"Place"}]'
        restricted = (("chn", "0"), ("CHN", "1"), ("CHN", "2"),
                      ("hkg", "0"), ("MAC", "0"), ("TWN", "0"))
        for code, adm in restricted:
            with self.subTest(country=code, adm=adm):
                self._run("--source", "gbopen", "--country", code, "--adm", adm, "--points", query,
                          error="--source china-admin --adcode <6-digit>")
                self.assertIn("--source geojson", self.errors)
        self._run("--source", "gbopen", error="--country")
        for code in ("", "DE", "DEU/", "D3U", "ＤＥＵ", "aß", "ıta", "JPN\n"):
            with self.subTest(country=code):
                self._run("--source", "gbopen", "--country", code, error="--country")
        unrelated = (("--country", "USA"), ("--adm", "2"),
                     ("--name-field", "n"), ("--id-field", "id"))
        for flag, value in unrelated:
            with self.subTest(flag=flag):
                self._run(flag, value, error=flag)
        for adm in ("-1", "3", "1.5", "ADM1"):
            with self.subTest(adm=adm), redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as error:
                    geo_map.main(["--source", "gbopen", "--country", "USA", "--adm", adm,
                                  "--coords-out", str(self.coords)])
                self.assertEqual(error.exception.code, 2)
                self.assertIn("--adm", stderr.getvalue())
        self.http.assert_not_called()
        self.assertFalse(self.coords.exists())

    def test_gbopen_404_and_missing_simplified_geometry_never_fall_back(self) -> None:
        url = f"{_GB_API}/KEN/ADM2/"
        self.http.side_effect = [HTTPError(url, 404, "missing", {}, None)]
        self._run("--source", "gbopen", "--country", "KEN", "--adm", "2",
                  error="KEN ADM2 is not available")
        self.assertIn("geoBoundaries gbOpen", self.errors)
        self.assertEqual(self.http.call_args.args[0].full_url, url)
        self.http.side_effect = [_response({"gjDownloadURL": _GB_GEOMETRY})]
        self._run("--source", "gbopen", "--country", "JPN", "--adm", "0",
                  error="simplifiedGeometryGeoJSON")
        self.assertIn("--source geojson", self.errors)
        self.assertEqual(self.http.call_args.args[0].full_url, f"{_GB_API}/JPN/ADM0/")
        self.assertEqual(self.http.call_count, 2)
        self.assertFalse(self.coords.exists())

    def test_gbopen_geometry_hosts_and_redirects_are_scoped(self) -> None:
        invalid = (("JPN", "https://evil.invalid/map"), ("FRA", _PLANET),
                   ("DEU", "http://github.com/map"), ("USA", "https://github.com@evil.invalid/map"))
        for code, url in invalid:
            with self.subTest(url=url):
                self.http.side_effect = [_response({"simplifiedGeometryGeoJSON": url})]
                self._run("--source", "gbopen", "--country", code, error="approved HTTPS provider")
        self.assertEqual(self.http.call_count, 4)
        url = "https://www.geoboundaries.org/data/snapshots/map.geojson"
        self.http.side_effect = [
            _response({"simplifiedGeometryGeoJSON": url}), _response(_area({}, _box(0, 0, 1, 1))),
        ]
        self._run("--source", "gbopen", "--country", "IND")
        metadata, geometry = [call.args[0] for call in self.opener.call_args_list[-2:]]
        with self.assertRaises(ValueError):
            api = Request(f"{_GB_API}/IND/ADM1/")
            metadata.redirect_request(api, None, 302, "", {}, _GB_GEOMETRY)
        request = Request(url)
        for target in (_GB_GEOMETRY, "https://raw.githubusercontent.com/file",
                       "https://objects.githubusercontent.com/f"):
            request = geometry.redirect_request(request, None, 302, "", {}, target)
            self.assertEqual(request.full_url, target)
        for target in ("http://github.com/file", _PLANET, "https://example.org",
                       "https://geo.datav.aliyun.com/"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                geometry.redirect_request(request, None, 302, "", {}, target)

    def test_gbopen_limits_raw_and_decompressed_geometry(self) -> None:
        oversized = b" " * (16 * 1024 * 1024 + 1)
        self.http.side_effect = [_response({"simplifiedGeometryGeoJSON": _GB_GEOMETRY}),
                                 io.BytesIO(oversized), io.BytesIO(gzip.compress(oversized))]
        for message in ("Map response exceeds 16 MiB", "Decompressed map response exceeds 16 MiB"):
            with self.subTest(message=message):
                self._run("--source", "gbopen", "--country", "DEU", error=message)
                self.assertIn("--source geojson", self.errors)
        self.assertEqual(self.http.call_count, 3)
        self.assertFalse(self.coords.exists())

    def test_ne_admin_country_ids_fills_provenance_and_persistent_cache(self) -> None:
        raw = json.dumps(_countries()).encode("utf-8")
        self.http.side_effect = [io.BytesIO(gzip.compress(raw))]
        options = ["--source", "ne-admin", "--country", "fra, NOR,deu,FRA",
                   "--fills", '{"FRA":"#112233","NOR":"#445566","Germany":"#778899"}',
                   "--svg-out", str(self.svg)]
        data = self._run(*options)
        self.assertEqual(data["projection"], "mercator")
        for actual, expected in zip(data["bounds"], [-0.6, 44, 12.6, 66]):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(data["source"], {
            "provider": "Natural Earth", "dataset": "ne_50m_admin_0_countries", "version": "v5.1.2",
            "admin_level": 0, "countries": ["FRA", "NOR", "DEU"], "feature_count": 3,
            "license": "Public Domain",
            "license_url": "https://www.naturalearthdata.com/about/terms-of-use/",
            "attribution": "Made with Natural Earth", "download_url": _NE_COUNTRIES,
        })
        self.assertEqual(self.errors.strip(),
                         "Natural Earth ne_50m_admin_0_countries (v5.1.2): 3 features, license Public Domain")
        self.assertEqual([(r["id"], r["fill"]) for r in data["regions"]],
                         [("FRA", "#112233"), ("NOR", "#445566"), ("DEU", "#778899")])
        paths = ET.parse(self.svg).findall(".//{*}g/{*}path")
        self.assertEqual([p.get("fill") for p in paths], ["#112233", "#445566", "#778899"])
        path = self.root / "cache" / hashlib.sha256(_NE_COUNTRIES.encode()).hexdigest()
        self.assertEqual(path.read_bytes(), raw)
        os.utime(path, (100, 100))
        self.assertEqual(self._run(*options, "--adm", "0"), data)
        single = self._run("--source", "ne-admin", "--country", "NOR", "--projection", "robinson")
        self.assertEqual(single["projection"], "robinson")
        self.assertEqual(single["source"]["countries"], ["NOR"])
        self.assertEqual([r["id"] for r in single["regions"]], ["NOR"])
        self.assertNotIn("fill", single["regions"][0])
        self.http.assert_called_once()
        self.assertEqual(self.http.call_args.args[0].full_url, _NE_COUNTRIES)
        self.assertEqual(self.http.call_args.kwargs["timeout"], 12)

    def test_ne_admin_aliases_match_once_and_keep_field_overrides(self) -> None:
        props = {"ADM0_A3": "ABC", "ISO_A3_EH": " def ", "ISO_A3": "GHI", "code": "jkl",
                 "NAME": "Original", "title": "Custom"}
        self.http.side_effect = [_response(_area(props, _box(0, 0, 1, 1)))]
        data = self._run("--source", "ne-admin", "--country", "DEF,GHI,ABC,JKL",
                         "--name-field", "title", "--id-field", "code")
        self.assertEqual(data["source"]["countries"], ["DEF", "GHI", "ABC", "JKL"])
        self.assertEqual(data["source"]["feature_count"], 1)
        region, = data["regions"]
        self.assertEqual((region["name"], region["id"]), ("Custom", "jkl"))
        default = self._run("--source", "ne-admin", "--country", "DEF")
        self.assertEqual(default["regions"][0]["id"], "ABC")

    def test_ne_admin_global_defaults_antarctica_notice_and_explicit_crop(self) -> None:
        self.http.side_effect = [_response(_countries())]
        options = ["--source", "ne-admin", "--svg-out", str(self.svg)]
        for extra, south, ids in [
            ([], -60, ["FRA", "NOR", "DEU"]),
            (["--include-antarctica"], -90, ["FRA", "NOR", "DEU", "ATA"]),
        ]:
            with self.subTest(south=south):
                data = self._run(*options, *extra)
                self.assertEqual(data["projection"], "robinson")
                self.assertEqual(data["bounds"], [-180, south, 180, 82])
                self.assertEqual(data["source"]["countries"], "ALL")
                self.assertEqual(data["source"]["feature_count"], 4)
                self.assertEqual([r["id"] for r in data["regions"]], ids)
                self.assertIn("de facto international boundaries", self.errors)
                self.assertIn("not an official PRC standard map", self.errors)
        crop = self._run(*options, "--bounds", "0,44,5,50", "--include-antarctica",
                         "--fills", '{"NOR":"#223344","FRA":"#335577"}')
        self.assertEqual(crop["projection"], "mercator")
        self.assertEqual(crop["bounds"], [0, 44, 5, 50])
        self.assertEqual([r["id"] for r in crop["regions"]], ["FRA"])
        self.assertEqual(len(ET.parse(self.svg).findall(".//{*}g/{*}path")), 1)
        self.assertIn("de facto", self.errors)
        self.assertNotIn("unmatched", self.errors)
        self.http.assert_called_once()

    def test_ne_admin_rejects_levels_invalid_and_restricted_codes_before_lookup(self) -> None:
        options = ["--source", "ne-admin", "--points", '[{"id":"p","query":"Paris"}]']
        for adm in ("1", "2"):
            self._run(*options, "--adm", adm, error=(
                "--source ne-admin supports --adm 0 (50m countries) only; "
                "use --source gbopen --country <ISO3> --adm 1|2 for subnational divisions"
            ))
        for country in ("", "FRA,", ",DEU", "FRA,,DEU", "DE", "DE1", "aß", "ıta", "ＦＲＡ"):
            with self.subTest(country=country):
                self._run(*options, "--country", country, error="--country")
        for code in ("CHN", "HKG", "MAC", "TWN"):
            with self.subTest(code=code):
                self._run(*options, "--country", f"FRA,{code.lower()},NOR",
                          error="--source china-admin --adcode <6-digit>")
                self.assertIn("--source geojson", self.errors)
        self._run("--source", "gbopen", "--country", "FRA,DEU", error="--country")
        self.http.assert_not_called()
        self.assertFalse(self.coords.exists())

    def test_ne_admin_reports_every_unknown_country_without_partial_output(self) -> None:
        self.http.side_effect = [_response(_countries())]
        self._run("--source", "ne-admin", "--country", "zzz,FRA,xxx", "--svg-out", str(self.svg),
                  error="XXX, ZZZ")
        self.assertIn("--country", self.errors)
        self.assertFalse(self.coords.exists())
        self.assertFalse(self.svg.exists())

    def test_ne_admin_redirects_require_the_same_https_host(self) -> None:
        self.http.side_effect = [_response(_countries())]
        self._run("--source", "ne-admin")
        handler = self.opener.call_args.args[0]
        request = Request(_NE_COUNTRIES)
        same = "https://raw.githubusercontent.com/file"
        self.assertEqual(handler.redirect_request(request, None, 302, "", {}, same).full_url, same)
        for url in ("http://raw.githubusercontent.com/file", _GB_GEOMETRY, _PLANET,
                    "https://raw.githubusercontent.com@evil.invalid/file"):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "approved HTTPS provider"):
                handler.redirect_request(request, None, 302, "", {}, url)

    def test_ne_admin_limits_raw_and_decompressed_geometry(self) -> None:
        oversized = b" " * (16 * 1024 * 1024 + 1)
        self.http.side_effect = [io.BytesIO(oversized), io.BytesIO(gzip.compress(oversized))]
        for message in ("Map response exceeds 16 MiB", "Decompressed map response exceeds 16 MiB"):
            self._run("--source", "ne-admin", error=message)
        self.assertFalse(self.coords.exists())
        self.assertFalse(list((self.root / "cache").iterdir()))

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
