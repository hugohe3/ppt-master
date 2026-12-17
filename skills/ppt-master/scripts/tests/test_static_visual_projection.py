#!/usr/bin/env python3
"""Compare static chart geometry with native data and check export preflight."""

from __future__ import annotations

import json
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from statistics import median


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from stamp_native_fallbacks import prepare_native_fallback_baselines  # noqa: E402
from svg_to_pptx.pptx_package.cli import _native_object_preflight_findings  # noqa: E402


CHARTS = SCRIPTS_DIR.parent / "templates" / "charts"


def _fixture(name: str) -> tuple[ET.Element, dict]:
    root = ET.parse(CHARTS / f"{name}_chart.svg").getroot()
    return root, json.loads(root.findtext(".//{*}metadata"))


def _y_value(data: dict, axis: str, y: float) -> float:
    plot, scale = data["plot_area"], data["axes"][axis]
    fraction = (y - plot["y"]) / plot["height"]
    return scale["maximum"] - fraction * (scale["maximum"] - scale["minimum"])


class StaticVisualProjectionTests(unittest.TestCase):
    def test_stock_wicks_and_bodies_recover_each_ohlc_price(self) -> None:
        root, data = _fixture("stock")
        plot = data["plot_area"]
        for i, day in enumerate(data["categories"]):
            with self.subTest(day=day):
                group = root.find(f".//*[@id='day-{i + 1}']")
                wick, body = group.find("{*}line"), group.find("{*}rect")
                center = plot["x"] + (i + 0.5) * plot["width"] / len(data["categories"])
                self.assertEqual(float(wick.get("x1")), center)
                self.assertEqual(float(body.get("x")) + float(body.get("width")) / 2, center)
                high, low = float(wick.get("y1")), float(wick.get("y2"))
                self.assertLessEqual(plot["y"], high)
                self.assertLessEqual(low, plot["y"] + plot["height"])
                self.assertEqual(_y_value(data, "value", high), data["high"][i])
                self.assertEqual(_y_value(data, "value", low), data["low"][i])
                top = float(body.get("y"))
                bottom = top + float(body.get("height"))
                opening, closing = (bottom, top) if body.get("fill") == "#16A34A" else (top, bottom)
                self.assertEqual(_y_value(data, "value", opening), data["open"][i])
                self.assertEqual(_y_value(data, "value", closing), data["close"][i])

    def test_box_whisker_medians_quartiles_and_tech_notes(self) -> None:
        root, data = _fixture("box_plot")
        for i, series in enumerate(data["series"], 1):
            with self.subTest(series=series["name"]):
                values = sorted(series["values"])
                half = len(values) // 2  # ChartEx exclusive median
                group = root.find(f".//*[@id='box{i}']")
                box = group.find("{*}rect")
                mark = group.find("{*}line[@stroke='#FFFFFF']")
                top = float(box.get("y"))
                bottom = top + float(box.get("height"))
                self.assertEqual((550 - top) / 7, median(values[-half:]))
                self.assertEqual((550 - bottom) / 7, median(values[:half]))
                self.assertEqual((550 - float(mark.get("y1"))) / 7, median(values))
                self.assertEqual(mark.get("y1"), mark.get("y2"))
        self.assertEqual(root.findtext(".//*[@id='box1']/{*}text[@fill='#3B82F6']"), "30")
        self.assertEqual([n["text"] for n in data["notes"][-5:]], ["58", "45", "30", "15", "8"])
        self.assertIn("Tech 300K", "".join(root.find(".//*[@id='statsSummary']").itertext()))

    def test_histogram_bar_frequencies_and_median(self) -> None:
        root, data = _fixture("histogram")
        plot = root.find(".//*[@id='chartArea']")
        bins = [tuple(map(int, n["text"].split("-"))) for n in data["notes"] if "-" in n["text"]]
        counts = [sum(lo < value <= hi for value in data["values"]) for lo, hi in bins]
        self.assertEqual(counts, [4, 5, 5, 4, 3, 2, 2])
        ticks = plot.findall("{*}text[@text-anchor='end']")
        self.assertEqual([int(tick.text) for tick in ticks], [0, 2, 4, 6])
        step = (float(ticks[0].get("y")) - float(ticks[-1].get("y"))) / 6
        bars = plot.findall("{*}rect[@width='110']")
        self.assertEqual([float(bar.get("height")) / step for bar in bars], counts)
        for bar, (lo, _) in zip(bars, bins):
            self.assertEqual((float(bar.get("x")) - 150) / 11 + 10, lo)
            self.assertEqual(float(bar.get("y")) + float(bar.get("height")), 560)
        marker = plot.find("{*}line[@stroke='#F43F5E']")
        self.assertEqual((float(marker.get("x1")) - 150) / 11 + 10, median(data["values"]))

    def test_bubble_centers_and_areas_recover_product_data(self) -> None:
        root, data = _fixture("bubble")
        plot, scale = data["plot_area"], data["axes"]["x"]
        for series in data["series"]:
            with self.subTest(series=series["name"]):
                key = series["name"][-1].lower()
                group = root.find(f".//*[@id='bubble-{key}']")
                bubble = group.find("{*}circle")
                x, y, share = series["points"][0]
                fraction = (float(bubble.get("cx")) - plot["x"]) / plot["width"]
                x_span = scale["maximum"] - scale["minimum"]
                self.assertAlmostEqual(scale["minimum"] + fraction * x_span, x)
                cy = float(bubble.get("cy"))
                self.assertAlmostEqual(_y_value(data, "y", cy), y, places=6)
                self.assertAlmostEqual(float(bubble.get("r")) ** 2 / 81, share, places=5)
                self.assertAlmostEqual(float(group.find("{*}text").get("y")), cy + 5)

    def test_native_chart_fallbacks_are_current_and_projectable(self) -> None:
        native_files = []
        for path in sorted(CHARTS.glob("*.svg")):
            with self.subTest(chart=path.stem):
                source = path.read_bytes()
                stamped, count, json_first, changed = prepare_native_fallback_baselines(source, path)
                self.assertEqual(json_first, 0)
                if count:
                    native_files.append(path)
                    self.assertEqual(changed, 0, "Reconcile and re-stamp the visible fallback")
                    self.assertEqual(stamped, source)

        self.assertEqual(len(native_files), 12)
        self.assertEqual(_native_object_preflight_findings(native_files), ([], []))
