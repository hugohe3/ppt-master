---
description: Conditional quality-gate stage for data-chart geometry and encoding verification.
---

# Verify Charts Stage

## When to Run

Run for any value-driven geometry or encoding, including embedded charts and composites, after all `svg_output/` pages exist and before post-processing/export. Guided Mode follows Step 6. Quick Mode verifies before its one lockless final checker.

## Step 1: Expand inline declarations and list chart objects

Expand any inline `data-pptx-visual-spec` declarations first (`python3 "${SKILL_DIR}/scripts/data_visual_svg.py" expand "<project_path>"`) so `s.chart()` outputs materialize `chart-plot-area` and `data-pptx-replace-with="chart"` before enumeration (preventing unexpanded charts from being misclassified as "no charts").

| Profile | Authority |
|---|---|
| Guided Mode | List the union of every keyed `design_spec.md §IX` data-driven visualization (empty when `Outline Mode: unrestricted`) AND any additional Executor-authored data chart in `svg_output/` (`chart-plot-area` or `data-pptx-replace-with="chart"`). §VII resolves references only, except one real data-chart row may supply a legacy object when §IX predates keys. |
| Quick Mode | Match active page decisions and keys one-for-one to a single search of `svg_output/` for `chart-plot-area` or `data-pptx-replace-with="chart"`. Investigate unexpected markers. Keep the list in session and restart Quick Mode if context is lost. |

Never infer data charts from incidental decorative graphics. Keep every Executor-added data chart verified under its own object key (no §IX rewrite needed unless a planned chart was dropped). In Quick Mode, decide promotion in context and update the marker.

| Mode | `charts_index.json` keys | Notes |
|------|--------------------------|-------|
| `direct-calc` | `column_chart`, `horizontal_bar_chart`, `histogram_chart` | `calc bar`; `--horizontal` for horizontal bars; histogram bins are contiguous bars on the numeric x-axis |
| `direct-calc` | `line_chart`, `area_chart`, `scatter_chart` | `calc line`. Close areas to data zero, including on signed axes. Close each stacked band to the prior cumulative series, starting at zero. |
| `direct-calc` | `pie_chart`, `donut_chart` | `calc pie`; donut passes `--inner-radius` |
| `direct-calc` | `radar_chart` | `calc radar` (separate subcommand) |
| `decomposable-calc` | `stacked_bar_chart`, `stacked_area_chart`, `grouped_bar_chart`, `dumbbell_chart`, `pareto_chart`, `dual_axis_line_chart`, `bullet_chart`, `butterfly_chart`, `waterfall_chart`, `box_plot_chart`, `gantt_chart`, `bar_of_pie_chart`, `pie_of_pie_chart`, `stock_chart` | Repeated direct calculations per the [verification recipes](../../scripts/docs/svg-pipeline.md#verification-recipes) |
| `partial-calc` | `bubble_chart`, `matrix_2x2` | `calc line` for x/y-driven `cx/cy`; radius only with an explicit size scale |
| `formula-verify` | `progress_bar_chart`, `gauge_chart`, `funnel_chart`, `sunburst_chart` | Quote the formula and resulting length/angle/width in the receipt |
| `manual-verify` | `sankey_chart`, `heatmap_chart`, `treemap_chart`, `word_cloud` | Inspect the encoding directly, including word weights against type sizes for generated clouds |

Give each embedded data chart its own key. Exclude qualitative shapes and tables. Use [executor-structure.md](../../references/executor-structure.md) for named quadrants and `chart/matrix_2x2` only for plotted x/y data.

If the list is empty, output `verify-charts: active profile declares no data-driven chart objects, nothing to verify` and stop.

---

## Step 2: Verify the expanded SVGs

Confirm Step 1 expanded all inline `data-pptx-visual-spec` declarations (`verify_charts.py` rejects unexpanded placeholders). Locate each key and its single scoped marker per [executor-chart.md](../../references/executor-chart.md) §2.1. Derive and add missing markers. Check embedded values and labels against the source and ranges against visible ticks.

If the deck contains native charts, verify them together in one pass.

```bash
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" verify "<project_path>" --json
```

Match results to Step 1 by page and key. A passing [geometry check](../../scripts/docs/data-visual.md#independent-geometry-check) supplies the calculation for those marks. Check every remaining encoding, shape-only chart or unsupported model with the matching [calculator or recipe](../../scripts/docs/svg-pipeline.md#svg_position_calculatorpy).

- Use absolute coordinates including translations. Convert plot `x y w h` to `x,y,x+w,y+h`. Read radial centers, radii and start angles from actual arcs.
- Pass first and last ticks as `--value-range=min,max`, `--x-range=…` or `--y-range=…` (X for horizontal bars, Y for columns and lines). Radar takes the outermost ring's `--max-value`. Use payload limits for deliberately hidden axes. Otherwise omit missing ranges and record `scale=auto (no ticks)`.
- Native bars use payload `--gap-width` (default 150). With ticks require `Value scale: axis ticks`. For signed bars compare the far edge from zero to the calculator endpoint measured from axis minimum.
- Use `--slot-midpoints` for complete `between` lines and areas. For gaps preserve breaks and pass only valid points at original zero-based `i + 0.5` with `--x-range=0,N` instead. Scatter, numeric and `mid_category` use edge-to-edge coordinates.

Confirm plot, scale and radial parameters before repair. Never apply results from mismatched scales. Regenerate only mismatched objects or repair by hand, synchronizing native data. Never use regex or bulk replacement. Reverify changes.

After repairs, finish all comparisons cleanly; both Guided Mode and Quick Mode run their single-command `project_manager.py quick-verify` gate afterward (no extra intermediate checker calls).

## Step 3: Per-object receipt

Emit one line per Step 1 key with page, type, mode, scale, calculation or inspection evidence and SVG changes. Record marker additions and manual checks with reasons. The count MUST match the list before leaving this stage. Quick Mode keeps receipts in session.

```
verify-charts: 03_market_share.svg | object=market-share | type=bar | mode=direct-calc | scale=0-100 (from ticks) | calc=ran | svg=updated
verify-charts: 18_market_bubbles.svg | object=market-bubbles | type=bubble | mode=partial-calc | xy=ran | radius=manual (scale missing) | svg=unchanged
```

## After verification

Guided Mode returns to [`generate-pptx`](../generate-pptx.md) Step 7 (notes/motion → `quick-verify` → `--publish-draft`). Quick Mode returns to [`quick-generate`](../profiles/quick-generate.md) §4 (`notes` → motion → `quick-verify` → `--publish-draft`).
