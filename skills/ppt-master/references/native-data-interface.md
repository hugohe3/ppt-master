> See [`executor-base.md`](./executor-base.md) for page authoring and [`shared-standards-core.md`](./shared-standards-core.md) for the mandatory SVG foundation and object-local authority boundary.

# Native Data Interface

Interface for preset pattern fills and PowerPoint-native chart/table replacement (consult on demand. Planning checks §2 before setting `Native-ready`). Import rules: [`conversion.md`](../scripts/docs/conversion.md#native-table-and-chart-import-claims).

## 1. Pattern Fill — `<pattern>` with PPTX preset annotation

A `<pattern>` requests one fixed DrawingML preset; the converter never renders the tile's own geometry. Write `data-pptx-pattern="<preset>"` strictly from the closed table below (invalid names corrupt PowerPoint open; absent annotation falls back to `ltUpDiag` with a fidelity warning; `patternTransform` is forbidden). Colors come from `data-pptx-fg` / `data-pptx-bg` or the pattern's child paint — first child `<rect>` fill is background (default white) and first stroke or other fill is foreground (required).

| Category | Values |
|---|---|
| Grids | `smGrid` · `lgGrid` · `dotGrid` |
| Diagonal lines | `dnDiag` · `upDiag` · `ltUpDiag` · `ltDnDiag` · `dkUpDiag` · `dkDnDiag` · `wdUpDiag` · `wdDnDiag` · `dashUpDiag` · `dashDnDiag` · `diagCross` |
| Horizontal / vertical lines | `horz` · `vert` · `ltHorz` · `ltVert` · `dkHorz` · `dkVert` · `narHorz` · `narVert` · `dashHorz` · `dashVert` · `cross` |
| Percent fills | `pct5` · `pct10` · `pct20` · `pct25` · `pct30` · `pct40` · `pct50` · `pct60` · `pct70` · `pct75` · `pct80` · `pct90` |
| Checks & confetti | `smCheck` · `lgCheck` · `smConfetti` · `lgConfetti` |
| Decorative | `horzBrick` · `diagBrick` · `weave` · `plaid` · `trellis` · `zigZag` · `wave` · `sphere` · `divot` · `shingle` · `solidDmnd` · `openDmnd` · `dotDmnd` |

## 2. PowerPoint-Native Chart / Table Replacement Markers (Opt-in)

The complete visible SVG fallback stays required for preview and default export; Chart/Table authority is object-local:

- **SVG-first (default)** — free-design, Brand-only, and Style-only authoring omits `data-pptx-native-authority`; the visible subtree is the design authority and JSON its derived projection. Canonical authoring records `data-pptx-fallback-sha256` only after fallback and JSON are synchronized; a later visible edit regenerates the JSON and re-stamps. A missing or stale baseline keeps fallback export available but makes `--native-charts-and-tables` fail closed.
- **JSON-first (template / native source)** — a validated PPTX import or template-owned object writes `data-pptx-native-authority="json"`; inline JSON is the authority and the visible subtree an approximate derived preview regenerated from it. Legal only on active `chart` / `table` replacement groups.

Both keep the JSON inside the SVG; `native_payloads.json.gz` is for opaque shape restoration only.

**Hard rule — selected-object authoring**: every supported chart and pure text-grid table is native-ready by default. Never skip an eligible object. Advanced Mode with `planned` reads the key from §IX `Native-ready: <object-key>=yes|no; …`. Advanced Mode with `unrestricted` and Standard Mode assign a page-local `kebab-case` key before drawing (and Advanced Mode with `planned` may also add valid Executor-authored native charts/tables on slides with no `=no` ban). Use it for the marker group `id` and metadata `name`. A catalog `family/key`, §VII row, numeric content or another ready object never implies eligibility. Keep `=no` entries and incidental microvisuals on the fallback route. Legacy bare `Native-ready: yes|no` maps only to the page's sole eligible object.

**MUST — atomic authoring** — Generate or write the visible fallback, `data-pptx-replace-with` marker and single JSON `<metadata>` child together while the data is in context. Expand inline declarations before per-page verification. `data_visual_svg.py` stamps native-ready output. `s.native_object()` signs a custom fallback on serialization. Run the stamp command for manual SVG-first objects and synchronized edits.

```bash
python3 ${SKILL_DIR}/scripts/stamp_native_fallbacks.py "<svg-file-or-directory>" --write   # read-only without --write; skips JSON-first
```

The hash is a synchronization receipt, not proof of semantic equivalence; never stamp stale JSON to satisfy validation.

**Hard rule — activation is the opt-in**. Default export converts the fallback into editable shapes. `--native-charts-and-tables` replaces it with the native object and is required for structured chart/table slots. Resolve blocking parity findings before activation. Keep eligible markers and preserve unsupported details as companion text or unmarked siblings.

| Replacement marker | Native output | Required metadata |
|---|---|---|
| `<g data-pptx-replace-with="table">` | `<p:graphicFrame>` with `<a:tbl>` | bounds + `columns` or `rows` |
| `<g data-pptx-replace-with="chart">` | `<p:graphicFrame>` with `c:chart` / `cx:chart` + chart part + embedded workbook | bounds + `type`, plus chart data |

**Metadata placement and bounds**: one child `<metadata type="application/json">`; the marker's `data-pptx-replace-with` selects the schema. Provide `x`, `y`, `width`, `height` in metadata or as `data-pptx-x/y/width/height` on the group (complete explicit bounds are absolute slide coordinates; omitted bounds are inferred from the fallback geometry); JSON-first markers require all four in metadata. Classic charts accept a root `plot_area` rectangle inside the frame. Ranges, read-compatible spellings, and what the checker validates: [`native-data.md`](../scripts/docs/native-data.md).

```xml
<g id="p03-revenue-chart" data-pptx-replace-with="chart">
  <metadata type="application/json">
    {
      "x": 120, "y": 150, "width": 520, "height": 320,
      "name": "p03-revenue-chart",
      "type": "column",
      "title": "Revenue by Segment",
      "categories": ["Q1", "Q2", "Q3"],
      "series": [
        {"name": "Cloud", "values": [12, 15, 19]},
        {"name": "Services", "values": [8, 9, 11]}
      ]
    }
  </metadata>
  <!-- Visible SVG fallback for live preview / non-native export goes here. -->
</g>
```

**Hard rule — project by the selected authority**: SVG-first metadata describes the same data and visible chrome as its fallback — for a chart every category/point and series value (`null` for a break in a line), x/y/size data, visible point colors and markers (`line_style` / `point_colors`), line/area treatment (a line over a translucent fill is a `combo` of an area plot and a line plot), title/axis/legend chrome, companion text, bounds, and typography native export cannot infer; bar categories follow payload order top-down, and bar spacing, clustered overlap, and where a line starts inside `plot_area` are read from the fallback; for a table every resolved cell, header/summary line, rectangular span, cell style, alignment, bounds, and typography. JSON-first metadata is the authority and its preview may be approximate. Never simplify the artwork to fit the payload: when the closed payload cannot carry required data or topology, Advanced Mode returns the native-ready decision upstream and Standard Mode revises it before drawing; only the resolved non-native object stays unmarked, and an explicit `=yes` is never silently ignored. **Per-page verification**: every `=yes` key matches exactly one marker with one JSON child, and `=no` / unlisted objects have none — `rg -n 'data-pptx-replace-with="(chart|table)"|<metadata type="application/json">' <project_path>/svg_output/<current_page>.svg`.

### Table schema — `ppt-master.semantic-table.v2`

Every payload carries that exact `schema`; `columns` holds the optional header row and `rows` the body rows; `column_widths` / `row_heights` are relative weights. Table-wide `style` supports header/body/band fills and text colors (`header_fill`, `header_text`, `body_fill`, `body_text`, `band_fill`, `band_row`), typeface, `header_font_size`, `padding`, `valign`, and default borders. A cell is a string or object with `text` (or `paragraphs` supporting `align: "just"`, `line_spacing_percent`, and `runs[]` with `bold`/`italic`/`underline`/`strike`/`color`/`font_size`/face/`baseline_percent`/`outline`), `fill`, `fill_opacity`, `color`, `align` (`l` / `ctr` / `r`), `valign` (`top` / `middle` / `bottom`), `bold`, `font_size`, `padding`, and per-side `borders` (`left` / `right` / `top` / `bottom` / `diagonal_down` / `diagonal_up`, each `{"style": "none"}` or `{"style": "solid", "color", "width"}`); factor repetition into `defaults.cell` / `defaults.paragraph` / `defaults.run` and named `cell_styles`. Merges use positive `row_span` / `col_span` on the anchor with `{"merge_continuation": true}` on covered cells. Full grammar: [`native-data.md`](../scripts/docs/native-data.md).

**Hard rule — complete table payload**. Include summaries, header bands, row/column fills, first-column emphasis, row heights and sparse rules in the metadata. Translucent bands need cell `fill` plus `fill_opacity`. Set numeric/currency columns to `align: "r"` (`text-anchor="end"` does not carry).

### Chart schemas

Supported `type` values: `column`, `bar`, `line`, `area` (each with `grouping`; `gap_width`/`overlap` on column/bar; `fill_opacity` on area; `line_width`, `line_style`, `marker_size`), `pie`, `doughnut` (`hole_size`), `pieOfPie`, `barOfPie`, `radar`, `radarMarkers`, `radarFilled`, `scatter` (`scatter_style`), `bubble`, `combo` (`plots[]` with optional `axis: "secondary"` or typed `series[]`), `treemap` / `sunburst` (`levels`), `histogram`, `pareto`, `boxWhisker`, `waterfall` (`subtotals`), `funnel`, `stock` (OHLC). Category charts take `categories` + `series[].values`; XY charts take `series[].x` / `y` (+ `size`). Chrome: `data_labels` (column/bar/line/area only; supports `position`, `number_format`, `color`, per-point `points[]`), `axes` (`kind`, `visible`, `label_position`, `number_format`, `minimum`/`maximum`/`major_unit`, `reverse`, `major_gridlines`, `tick_marks`, `cross_between`, per-axis `color`), `axis_titles`, `show_legend`/`legend_position`, companion text (`caption`, `source`, `notes`, `footnotes`), and `style` (`colors`, `chart_area_fill`, `plot_area_fill`, `text_color`, `axis_color`, `grid_color`). 3D aliases, `surface`, exploded pie, `map`, `heatmap`, `bullet`, and `gantt` fail fast. Full grammar: [`native-data.md`](../scripts/docs/native-data.md).

**ChartEx** draws its own axes. `waterfall`, `funnel`, `treemap`, and `sunburst` already show native values. Reserve `notes[]` for additional annotations, including value labels on `histogram`, `pareto`, and `boxWhisker`. Match repeated text in fallback order.

**Chart chrome and color**: SVG-first metadata matches the fallback chrome literally — strokes named `axis`/`grid` drive `style.axis_color`/`grid_color`, `number_format` sits on `data_labels` or `axes` (never at chart root; `73.0` renders as `73` without it), and extra marker text needs a companion entry (including pie categories without a legend); JSON-first owns its chrome. Generated payloads use uppercase `#RRGGBB`; negative bars keep series fill. Parity findings tagged `blocks --native-charts-and-tables export` must clear before native export.

**Forbidden — replacement marker transforms**: no rotate, skew, or matrix on table/chart groups; translate/scale only, because native frames cannot carry arbitrary SVG transforms.
