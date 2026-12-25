> See [`executor-base.md`](./executor-base.md) for page authoring and [`executor-visualization.md`](./executor-visualization.md) for Table reference resolution.

# Executor Table Branch

Executor authority for semantic cell grids whose row/column intersections carry the information.

**Trigger**: the page contains an actual cell-grid table or its primary reference uses `table/<key>`.

---

## 1. Cell-grid Boundary

| Information model | Route |
|---|---|
| A row header and column header jointly address each body fact; summaries and optional rectangular spans preserve the same grid | This branch |
| Independent visual zones compare categories without a shared row/column grid | [`executor-structure.md`](./executor-structure.md) |
| Values determine marks, positions, lengths, areas, angles, radii, or color bins | [`executor-chart.md`](./executor-chart.md) |

**Hard rule — physical grid is insufficient**: a PowerPoint table object or rectangular drawing grid does not establish Table semantics. Dates or durations driving task-bar position and length route to `executor-chart.md`; qualitative stage/lane placement routes to `executor-structure.md`. Graphical indicators may sit inside cells while the grid still carries their meaning; a row of metric cards or two prose columns is a qualitative structure, not a table.

For `record_table` (record × field), `comparison_matrix` (criterion × alternative) or `hierarchical_table` (grouped headers or rows), start with `data_visual_svg.py` per [`executor-base.md`](./executor-base.md) Page Expression Core. Adapt freely. KPI grids, feature states, ordinal ratings and custom grids follow the same semantic boundary.

---

## 2. Grid Construction

**Hard rule — grid before decoration**: establish the logical grid from column and row counts, headers, row labels, summaries and rectangular spans. Allocate widths and heights by semantic weight and actual text fit. Avoid equal widths when content lengths differ materially. Place each value, unit, qualifier, status and source note in its intersection. Choose one alignment per body column, including mixed dates, numbers and labels. Headers may differ. Add rules, fills, banding, highlights and in-cell indicators only after the plain grid reads correctly. Keep native-ready cells and styles synchronized in the same edit. Graphical cells (badges, chips, mini bars) require `Native-ready=no` per [`native-data-interface.md`](./native-data-interface.md) §2.

**Per-cell completeness**: never drop a row, column, summary, footnote, unit, or qualifier to imitate a lighter catalog preview; reflow text, widen the column, rebalance neighbors, or increase row height within the page's information contract and [`executor-base.md`](./executor-base.md) typography bounds.

**Spans and chrome**: merge only rectangular regions whose repeated boundaries would obscure an intended shared heading or group, with no competing visible content in covered areas; native merge fields belong exclusively to [`native-data-interface.md`](./native-data-interface.md). Distinguish header/body/summary with the lightest sufficient weight, fill, rule, and whitespace; decorative card treatment must not break row or column continuity. **Reference — table defaults (treatment follows the locked style)**: a header set apart by weight and a rule, or by a fill with reversed text where the style carries fills; zebra rows at `fill-opacity` 0.05, numeric columns right-aligned and mixed or text columns left-aligned with consistent units and precision, one highlighted row in the accent at `fill-opacity` 0.1, and horizontal rules only — avoid a full grid of lines (a native-marked table projects them as per-cell `borders`; a uniform payload border means a full grid).

---

## 3. Object Boundary

Each semantic table is one independently bounded page object even with nested cell groups; captions, source notes, and callouts may sit outside the grid when ownership is visually explicit. Native readiness is decided per table object, not by family or numeric cells: reuse its §IX or active-context semantic object key in the `Native-ready` map; `<object-key>=yes` follows [`native-data-interface.md`](./native-data-interface.md), everything else stays Shape-first SVG.
