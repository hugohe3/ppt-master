#!/usr/bin/env python3
"""Exercise map projection, geographic clipping and editable overlay registration."""

from __future__ import annotations

import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import geo_map  # noqa: E402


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
