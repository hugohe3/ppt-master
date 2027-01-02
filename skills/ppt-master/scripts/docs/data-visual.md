# Measured Charts and Tables

[`data_visual_svg.py`](../data_visual_svg.py) lays out one editable SVG group
from one JSON object. It measures Latin and CJK text, computes the marks or
cell grid and derives the PowerPoint data from the same input. For a
[`visualization-generator` resolution](./visualization-recall.md#validate-selected-references),
use `generator.type` as `type`. The separate `chart/word_cloud` entry routes to
[`diagram_fragment_svg.py describe wordcloud`](./diagram-fragment.md#wordcloud)
and uses that tool's input format.

The same input works with `Slide.chart(id, spec)` in [`svg_slide.py`](../svg_slide.py).
Omit `key` there and expand the slide before export. Of the 22 measured chart
types, 17 support native PowerPoint charts with embedded workbooks. Five
produce editable DrawingML shapes and text in both export modes.

## Commands

With `SKILL_DIR` pointing to the installed `skills/ppt-master` directory,
inspect all schemas, a family (`chart` or `table`), or one or more exact types
(two or more types return `{"items": {...}}` in one call; single-type output is
unchanged).

```bash
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" describe
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" describe table
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" describe dual_axis_line_chart donut_chart
```

Save the following example as `sales.json` (`frame` accepts either `{"x","y","width","height"}` or `[x, y, width, height]`).

```json
{
  "type": "dual_axis_line_chart",
  "key": "sales-margin",
  "frame": {"x": 80, "y": 160, "width": 1120, "height": 440},
  "theme": {"palette": ["#007875", "#A84522"], "font_family": "Arial"},
  "categories": ["Q1", "Q2", "Q3", "Q4"],
  "series": [
    {"name": "Sales", "values": [210, 248, 271, 324]},
    {"name": "Margin", "values": [18, 19, 17, 22]}
  ],
  "primary_type": "column",
  "value_title": "Sales in USD thousands",
  "secondary_title": "Operating margin",
  "secondary_unit": "%"
}
```

```bash
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" render --input - --check-only < sales.json
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" render --input sales.json
```

`--input -` reads UTF-8 JSON from stdin. Both forms run the same layout and
validation. `--check-only` prints a JSON receipt with `ok`, `key` and `native`.
Normal rendering prints the complete `<g>` for insertion at slide coordinates.

### Batch fragments

```bash
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" batch --input visuals.json --check-only
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" batch --input - --output-dir fragments < visuals.json
```

Pass mixed chart and table `render` inputs as an array or `{"objects":[...]}`.
Use unique keys (case-insensitive). [Diagram batches](./diagram-fragment.md#cli)
share the envelope and flags.

JSON reports `ok` and `failed` counts plus ordered `results` with `key`,
`status` (`ok` or `error`), `bounds` (`[x,y,width,height]`) and `output_path`.
Data visuals add `kind` (`chart` or `table`), `type` and `native_ready`.
Failures add `error`, `fix_hint` and nullable `min_required`. Exit 0 means
all succeeded, 1 means some failed, 2 means invalid batch input.

`--output-dir` writes each successful `<key>.svg` independently. Keep fragments
outside the page roster. With `--check-only` or no directory, nothing is
written and `output_path` is null.

## Inline expansion

Use a UTF-8 SVG with a valid zero-origin `viewBox`. Place a declaration
directly under the page `<svg>` or inside untransformed slide groups.
Keep native replacements outside translucent groups. Keep the declaration,
its ancestors and generated IDs out of local `<use>` targets.
Use only the two attributes shown and one JSON metadata child.
Its `id` supplies `key`. If the JSON also supplies `key`, the two must agree.
Escape XML text characters such as `&` and `<` as `&amp;` and `&lt;`. JSON
quotes remain literal.

```xml
<g id="team-sales" data-pptx-visual-spec="1">
  <metadata type="application/json">{
    "type": "hierarchical_table",
    "frame": {"x": 80, "y": 160, "width": 640, "height": 300},
    "headers": ["Team", "Sales", ""],
    "header_rows": 2,
    "rows": [["", "Q1", "Q2"], ["Retail", 36, 42], ["Stores", 20, 25], ["Online", 16, 17]],
    "merges": [{"row": 0, "col": 0, "row_span": 2}, {"row": 0, "col": 1, "col_span": 2}],
    "indents": [0, 1, 1]
  }</metadata>
</g>
```

```bash
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" expand "${PROJECT}"
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" expand "${PROJECT}"
```

Use a project (`svg_output/*.svg`), an SVG directory or a single SVG file.
Expansion validates the selected files before writing, replaces only declared
groups, checks generated IDs and verifies native fingerprints against each
completed document, including referenced definitions. The receipt counts
`checked` files, `changed` files and `expanded` groups. A second pass leaves
unchanged pages byte-identical. To revise the data, replace the generated
group with a revised declaration or render again.

## Input fields

`describe` returns closed schemas. Use `describe grouped_bar_chart stacked_bar_chart --compact`
for shared fields, type-specific fields and runnable examples. Rendering also checks
array lengths, span topology, numeric ranges and fit. Keep integers within ±2^53
and fixed-point labels within 30 decimal places.

| Shared field | Meaning |
|---|---|
| `key` | Unique page-local lowercase kebab-case ID beginning with a letter |
| `frame` | Nonnegative `x`, `y` and positive `width`, `height` in SVG units. Keep the full frame inside the page and within 5,376 px on each axis. |
| `native` | Defaults to `true` for native-ready charts and tables. Set `false` to omit replacement metadata and hash. The five SVG-only charts accept only `false` or omission. |
| `font_size` | Base text size, default 16, minimum 8 |
| `theme` | Optional `bg`, `surface`, `accent`, `text`, `secondary_text`, nonempty `palette` array and `font_family`. Use uppercase `#RRGGBB` colors. |

Charts cycle explicit `theme.palette` entries in order. Otherwise they derive tones
and neutral comparisons from `accent`, `bg` and `text`. Waterfall slots are positive,
negative and total. Annotations default to the explicit accent or first series color.

On bars, columns, lines, areas, dual axes, scatter and bubble charts, `thousands: true`
groups digits in numeric ticks and value labels without scaling workbook values.

### Category charts

Match each named series' `values` to string `categories`. Axis charts accept
`value_title` and a literal `unit` suffix without surrounding spaces (18 + `%` → 18%).

Bars, columns and `line_chart` accept `series[].point_colors` with one HEX or `null`
per category. A null inherits the series fill on bars and columns or hides the
line marker. Give isolated line points a HEX. Omit the array for default markers.

| Type | Data and options |
|---|---|
| `column_chart`, `horizontal_bar_chart` | One signed series, zero baseline. `labels` defaults to `all` and also accepts `none`. |
| `grouped_bar_chart`, `stacked_bar_chart` | At least two series. `orientation` is `vertical` (default) or `horizontal`. Set `labels` to `all` for grouped values or `show_totals` to `true` for stack totals. On stacks, `segment_labels: true` adds centered, contrasting values in either orientation. SVG and native labels share precision, units and fit-based omissions. Both stack options default to false. |
| `line_chart` | `null` breaks the line. Keep a number in every series. `labels` accepts `end` (default), `all` or `none`. |
| `area_chart`, `stacked_area_chart` | At least two categories. Stacking requires multiple series. The fill and top stroke share one workbook column per input series. |
| `dual_axis_line_chart` | Exactly two series. `primary_type` is `column` (default) or `line`. The second is a line with its own right-hand scale, `secondary_title` and `secondary_unit`. |
| `pie_chart`, `donut_chart` | One strictly positive series. The right-hand legend uses editable category and percentage labels with at least 4.5:1 contrast against `theme.bg`. Set `show_legend: false` to omit both columns and center the plot in the frame in SVG and PowerPoint. The donut accepts `center`, `center_title` and integer `hole_size` from 10 to 90 percent. |
| `radar_chart` | 3–10 categories, 1–3 nonnegative series on a common scale. Choose `style` from `standard` (default), `markers`, `filled`. Optional `unit`. |

### ChartEx breakdowns

Supply `categories` and one `series` entry with `name` and matching `values`.
Optional `value_title` and `unit` appear above the plot. ChartEx handles its
own axes and automatic labels. Conversion rates and Pareto annotations use
editable companion text.

| Type | Data and options |
|---|---|
| `waterfall_chart` | Signed changes. Zero-based `subtotals` defaults to `[0]`. Each indexed bar starts at zero and shows the balance without adding it again. After the opening bar, a subtotal must equal the running balance. For example, use `[10,5,-2,13]` with `subtotals: [0,3]`. |
| `funnel_chart` | Positive values in stage order. Each rate compares the stage to the first stage. |
| `treemap_chart` | Positive leaf values. Use leaf names as categories and optionally give one parent name per leaf in `groups`. Repeated parent names group the leaves. The workbook stores parents before leaves. |
| `pareto_chart` | Positive values with distinct categories. Bars and workbook rows sort together by descending value. The right axis tracks cumulative share. Set `show_80: true` for an 80% guide in SVG. |

### Numeric scatter and bubble charts

For `scatter_chart` and `bubble_chart`, give each series a name and matching
numeric `x` and `y` arrays. Bubbles also require a positive `size` array of
the same length. Circle area is proportional to size across series. Optional
point `labels` follow the same order. Use `x_title` and `x_unit` for X,
`value_title` and `unit` for Y. Guides take numeric axis values.

```json
{
  "type": "scatter_chart",
  "key": "stores",
  "frame": {"x": 80, "y": 140, "width": 600, "height": 400},
  "series": [{"name": "Stores", "x": [8, 19, 22], "y": [13, 9, 18], "labels": ["East", "West", "North"]}],
  "reference_x": 15, "reference_y": 12
}
```

### SVG-only charts

These five types accept `unit`. Each uses measured labels and a scoped plot
comment. Setting `native: true` raises an input error.

| Type | Data and options |
|---|---|
| `bullet_chart` | 1–10 `items` with `label`, nonnegative `actual` and `target`, and three increasing positive upper bounds in `ranges`. Each KPI has its own scale. Use `orientation` of `horizontal` (default) or `vertical`. |
| `dumbbell_chart` | 2–12 `categories` and two named `series` with matching `values`. Deltas equal second minus first. Same orientation options as bullet charts. |
| `heatmap_chart` | String `rows` and `columns`, plus a rectangular numeric `values` matrix in row order. Optional `low_color`, `high_color` and `show_values` (default `true`). |
| `gantt_chart` | Each entry in `tasks` has `name`, `start`, `end` and optional `group`, `progress` (0–1) and `milestone`. Use numbers or ISO `YYYY-MM-DD` throughout, including optional `today`. End follows start, with equality allowed for milestones drawn at end. Optional `axis_labels` span the timeline at equal intervals. |
| `sankey_chart` | Acyclic `links` with string `source`, `target` and positive `value`. Optional `nodes` list each endpoint once by `id` with optional `label` and nonnegative integer `stage`. Stages increase along links and are inferred when omitted. Node height uses the larger of inflow and outflow. |

### Text grids

`record_table`, `comparison_matrix` and `hierarchical_table` take string
`headers` and equal-width `rows` of strings or numbers. Use strings to preserve
display precision. Alignment is uniform within each column. Columns with only
numeric nonblank body values align right. Mixed, empty and indented label
columns align left. Header rows do not affect inference. A header spanning
multiple columns is centered.

- `header_rows` counts all header bands including `headers` (default 1).
  Put additional bands at the start of `rows`. Leave at least one body row.
- `column_widths` supplies one positive relative weight per column. Omit it
  to fit columns to the measured text.
- `highlight_row` indexes body rows. `highlight_column` indexes columns.
  `indents` gives one nonnegative first-column depth per body row.
- All indices start at zero. Each `merges` entry anchors a rectangle at
  `row`, `col` counting from the first header. Provide `row_span` or
  `col_span` greater than one. Keep covered cells empty (`""`) and spans
  disjoint.

## Verification and errors

### Independent geometry check

```bash
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" verify "${PROJECT}" --json
python3 "${SKILL_DIR}/scripts/data_visual_svg.py" verify "${PROJECT}/svg_output/03_sales.svg" --tolerance 0.5
```

`verify` scans native charts in `svg_output/`, an SVG directory or one SVG
without editing files. It projects embedded series using the scoped plot
comment or JSON `plot_area`, axis ranges and native slots. Missing SVG-first
spacing and tick crossing follow [native export](./native-data.md) §2.
It compares bar edges, line vertices and markers, area boundaries, scatter
centers, bubble radii, radar polygons and pie/doughnut arcs in SVG paint order
after transforms. For measured ChartEx fallbacks it checks waterfall balances,
funnel widths, treemap area shares and Pareto bars and cumulative points.
Shape-only groups have no embedded series and are excluded from `checked`.
Tolerance is finite and nonnegative, default 0.5 px per coordinate.

`--json` reports `checked`, `failed`, `tolerance_px` and per-page/key `results`
with the worst `drift_px` and zero-based `point` per failing series.
Exit 1 flags drift, missing marks, unsupported geometry or unavailable scales.
Invalid selections or tolerances exit 2. See [verify-charts](../../workflows/stages/verify-charts.md)
for source checks, shape-only charts and receipts.

### Native projection and layout errors

Charts include a keyed `chart-plot-area` comment. Native-ready groups carry
a single inline JSON projection and `data-pptx-fallback-sha256`. The tool
checks the replacement marker and projection in process. The default exporter
keeps editable DrawingML shapes. [Native export](./native-data.md) with
`--native-charts-and-tables` produces charts with embedded workbooks or real
tables from `ppt-master.semantic-table.v2`. Office can reflow native labels.
Keep page-level chart verification and the final quality check.

For `render` and `expand`, invalid input, projection errors and impossible layouts exit 2 with JSON on
stderr. When present, `min_required` suggests a `width` and `height` to retry.
Move or split a table that cannot fit the remaining page. Invalid declarations
and overflow leave the selected SVGs unchanged. If publication fails, the
tool restores pages whose expanded bytes still match and reports any pages
it could not restore. The checker and exporter reject unexpanded declarations.
