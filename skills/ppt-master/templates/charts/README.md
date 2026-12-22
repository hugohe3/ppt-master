# Chart Visualization Templates

This directory contains 33 canonical value-driven references. A chart belongs here
when source values, categories, time, weights, or durations determine visual
mark position, length, area, angle, font size, or connection width.

Qualitative page topology is built as a page-specific Structure by Executor.
Cell-grid semantics belong in [`tables/`](../tables/). Reusable PowerPoint
Master/Layout, page-type, slot, and placeholder contracts belong in
[`layouts/`](../layouts/).

## Planning vocabulary and source of truth

[`charts_index.json`](./charts_index.json) is the sole chart registry. Its
`charts` object maps each canonical key to one selection-rule `summary` in the
form `Pick for ... Skip if ...`. `meta.total` counts canonical keys. Of the 33
references, 10 resolve to `<key>.svg`, 22 use [`data_visual_svg.py`](../../scripts/docs/data-visual.md)
and `chart/word_cloud` uses [`diagram_fragment_svg.py`](../../scripts/docs/diagram-fragment.md#wordcloud)
with `kind` set to `wordcloud`. Generator entries carry no SVG path, even
when a same-named preview remains on disk.

[`chart-vocabulary.md`](./chart-vocabulary.md) is the complete planning
projection. It lists all 33 exact `chart/<key>` references by information
relationship and states only what each encoding represents. It contains no
chart-authoring instructions and does not prescribe selection.

Both Generate modes read this vocabulary and the complete
[`table-vocabulary.md`](../tables/table-vocabulary.md) before planning, then
resolve their selections with `visualization_recall.py validate`. Guided Mode
compiles `chart/<key>` into `page_visualizations`. Quick Mode keeps it in active context.
See [`visualization-recall.md`](../../scripts/docs/visualization-recall.md) for
SVG and generator resolutions, optional bilingual `recall --brief` diagnostics
and legacy bare keys.

## Authoring contract

[`VISUALIZATION_TEMPLATE_AUTHORING.md`](../VISUALIZATION_TEMPLATE_AUTHORING.md)
owns the shared standalone-SVG, neutral-preview, root-boundary, Shape-first,
family, and catalog rules. Chart-specific requirements are:

- Preserve the exact value-to-mark mapping, labels, units, categories, series,
  ordering, and source notes required by the information.
- Keep calculator-supported `chart-plot-area` markers accurate.
- Default output remains independently editable DrawingML shapes.
- Add native Chart replacement metadata only for a supported independent data
  object. The visible fallback and metadata describe the same data.
- Do not classify a named quadrant, process, hierarchy, or relationship diagram
  as a chart unless values actually determine its marks.

`matrix_2x2` is a chart: each item's x/y coordinates encode two values and its
radius encodes a third metric. A fixed 2×2 set of titled text regions is a
page-specific Structure. A schedule whose dates or durations determine task-bar
position and length is `chart/gantt_chart`; a qualitative stage/lane plan is a
Structure built from those relationships.

## Runtime boundary

One selected chart is a flexible reference for one mapped page. Design Spec §IX
or an active-context decision plus source data owns final semantics.
Project palette, typography, chrome, grouping, capacity, and geometry remain
adaptable. Selecting a chart reference does not itself select native output;
each mode names independent objects separately and decides
`<object-key>=yes|no`, while explicit `--native-charts-and-tables` export is a
second opt-in.
