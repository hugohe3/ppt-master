# Visualization Template Authoring Guide

Maintain slide-level visualization references in `templates/charts/` and `templates/tables/`.
Each canonical reference in the indexes resolves to a generator or a static SVG.
Canvas, background and source readability requirements for standalone previews
apply only to static SVGs. Generators use project data, available space and the
theme to produce a `<g>` for the slide. Executor can adapt either form to the project.

| Family | Definition | Classification test |
|---|---|---|
| `chart` | Value-driven visualization | Values, categories, time, weights or durations determine a mark's position, length, area, angle, type size or link width |
| `table` | Row × column grid of facts | A row header and a column header jointly identify a cell's fact. Merges, alignment and borders preserve this intersection |

**Hard rule — Structure as a method** — In Quick Mode and Guided Mode,
first identify the slide's actual information model. When geometry must carry
qualitative order, hierarchy, roles, partitions or relationships, use
[`executor-structure.md`](../references/executor-structure.md) to compose them
on the slide. Never register a fixed `structure/<key>`, SVG roster or index.
Retiring the catalog removed only fixed examples. Both modes retain Structure.

**Hard rule — Layout ownership** — Chart/Table templates and runtime Structure
never own `data-pptx-master`, `data-pptx-layout`, `data-pptx-layer` or
`data-pptx-placeholder`. Cross-slide Masters and Layouts, page types, slot
geometry and placeholder contracts belong to [`layouts/`](./layouts/) or
[`decks/`](./decks/) workspaces. When both apply, Layout supersedes only
the structural segment of Deck.

## 0. Upstream Standards

**Hard rule** — This guide covers only the structure and neutral previews of
the Chart and Table catalog families. Use the upstream specifications for
general SVG syntax, effects, native data interfaces and PowerPoint structure.

| Contract | Authority |
|---|---|
| General SVG | [`shared-standards.md`](../references/shared-standards.md) |
| Effects and compatible inputs | [`svg-effects.md`](../references/svg-effects.md) |
| Native Chart/Table | [`native-data-interface.md`](../references/native-data-interface.md) |
| Canvas formats | [`canvas-formats.md`](../references/canvas-formats.md) |

**Forbidden — duplicate SVG specification** — Never restate or relax upstream
syntax here. The upstream specification takes precedence in a conflict.

---

## 1. Ownership Boundaries

### 1.1 Template Authoring and Project Use

The authoring contract governs individual library artifacts. It leaves the
project's slide composition open.

| Individual visualization template | Project slide decisions |
|---|---|
| Family and corresponding information model | Final slide structure, type and geometry |
| Data mapping or cell relationships within the artifact | Project fonts, sizes, palette and brand colors |
| Example structure and reading order | Actual grouping, frame and item counts, composition and capacity adjustments |
| Necessary distinctions in state and meaning | Slide background, header, footer and brand chrome |
| Neutral styling for standalone previews | Final emphasis and slide-level visual hierarchy |

**Hard rule — authoring integrity** — Preserve the template's family and
information model during maintenance. Charts map values and Tables arrange
facts in a row × column grid. If the result expresses qualitative topology,
use runtime Structure without creating a third family. If it belongs to the
other catalog family, register it there and remove the incorrect label.
The project supplies the final visual style independently of the example.

**Hard rule — flexible project references** — Executor uses `family/key` as
a flexible slide-level reference. For a Guided Mode planned outline, follow
§IX for slide intent and relationships. For an unrestricted outline or in Quick Mode,
resolve these from the sources and active context. The reference leaves
visualization type, geometry, group and item counts, and composition open.
Executor may adapt, regroup or replace it to serve the confirmed intent. Preserve
the actual data and relationships of the information model used on the slide.

### 1.2 What to Keep

Evaluate each visual element in order.

| Test | Action |
|---|---|
| Removal changes data meaning, relationships, state or reading order | Keep it |
| Removal weakens grouping, hierarchy, boundaries or text capacity | Keep the structural treatment. Simplify only styling that conveys no information |
| The element only makes the example look more polished, dimensional, branded or sophisticated | Consider simplifying it. Compare text and before/after renders before removal |
| The element works only for one project's style | Leave it to Executor to recreate |

**Default — prioritize information (may override for meaning)** — Prefer clear
lines, fills, labels and whitespace. Readers must be able to understand the
information without decoration.

### 1.3 Fidelity First

**Hard rule — preserve content before reducing size** — Keep visible titles,
labels, explanations, values, units, states, sources, order, capacity and
relationships intact. Preserve placeholder wording verbatim. Remove only
demonstrably duplicated information and record the reason.

**Explicit migration exception** — An explicitly approved `family/key` merger,
reorganization or retirement may rebuild the canonical SVG with neutral
placeholders or remove obsolete artifacts. Record the catalog boundary and
readable legacy semantics in §8. Ordinary simplification and every template
outside the approved migration still require verbatim fidelity.

**Hard rule — preserve structural frames** — Borders, fills, dividers, tabs
and panels are structural when they express information units, parent-child
hierarchy, stage boundaries, plot areas or output regions. Reduce layered
effects if appropriate. Never flatten meaningful hierarchy to save tokens.

**Forbidden — compression by rewriting** — Never abbreviate, summarize,
substitute words or delete sentences to save tokens. Use attribute inheritance,
consolidate repeated styles and simplify effects that carry no meaning.

---

## 2. Neutral Previews

### 2.1 Standalone Rendering

**Hard rule** — Each static template must contain a complete `<svg>`,
`viewBox="0 0 1280 720"` and a direct child covering the entire canvas in
white. It must open for review without external styles.

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" width="1280" height="720"
     font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif">
    <rect width="1280" height="720" fill="#FFFFFF"/>
    <!-- semantic content -->
</svg>
```

White is the preview baseline only. Executor must adapt the final background
to the current slide's style.

### 2.2 Neutral Reference Colors

These values keep standalone previews clear. The project selects its own palette.

| Role | Neutral reference | Use |
|---|---|---|
| Primary text | `#0F172A` | Titles, key values |
| Body text | `#475569` | Descriptions, legends |
| Secondary text | `#64748B` | Axis labels, supporting notes |
| Light lines | `#CBD5E1` / `#E2E8F0` | Grids, borders, dividers |
| Reference accent | `#2563EB` | First series, current state or structural focus |
| Positive | `#059669` | Increase, completion or target met only |
| Negative | `#E11D48` | Decline, exception or missed target only |
| Warning | `#D97706` | Risk or pending action only |

**Hard rule** — Readers must be able to distinguish multiple series and
states such as positive/negative and completed/planned. Preserve color when
it conveys these distinctions. Remove purely decorative color.

**Forbidden — fixed catalog palette** — Never require a different Tailwind hue
for each card, step or capability. Never derive the project palette from
template examples.

### 2.3 Slide Chrome

| Element | Template treatment |
|---|---|
| Title/subtitle | Short placeholders may show hierarchy and available space. Omit decorative bars, badges and brand graphics |
| Data source | Keep only when the visualization requires a source or footnote slot. Avoid a universal footer |
| Page number, logo, department name | Omit |
| Progress badges, status pills | Keep only informative states. Remove purely decorative frames |

---

## 3. Decoration and Effects

### 3.1 Reduce Redundant Effects

**Default — one clear treatment (may override for structural depth)** —
Avoid stacking shadows, glows, textures, gradients and layered frames in a
neutral template. Keep only effects that help readers recognize actual
boundaries, overlaps or spatial relationships.

| Effect | Default | Allowed when |
|---|---|---|
| Shadow/filter | Omit if stroke or fill already groups the content | Overlap, a floating layer or spatial depth is structural |
| Gradient | A solid fill may replace purely aesthetic shading | A continuous scale, flow, depth plane or direction encodes information |
| Translucent glow | Omit | Opacity encodes extent or uncertainty |
| Rounded card | Keep one boundary for a real information unit | The project adapts the radius and final appearance |
| Icon backplate | Omit by default | The icon slot or state needs a clear boundary |

**Hard rule** — Heatmap scales, Sankey flow widths, series distinctions,
isometric face orientations and meaningful module boundaries encode information
or structure. Ordinary card shadows, bubble highlights, arbitrary color bands
and large pale numerals without sequence meaning usually do not. Check that
removal preserves hierarchy.

### 3.2 Containers

**Hard rule** — Keep at least one clear boundary for each real information
unit using whitespace, a divider, a stroke or a fill. One usually suffices.
Keep two layers when a parent region and its contents express distinct levels.
Avoid stacking strokes, shadows, gradients and nested rounded frames without
semantic purpose.

**Reference** — A project may call for elaborate decoration. Executor
recreates it from project decisions in the Design Spec or active context.
Shared templates retain neutral defaults.

---

## 4. Source Readability and Size

### 4.1 Semantic Compression

**Hard rule** — Preserve normal line breaks, indentation, semantic `id` values
and necessary section comments. Reduce repetition while keeping XML readable.

| Technique | Requirement |
|---|---|
| Font inheritance | Place shared `font-family` on the root `<svg>` and local variations on a clear parent `<g>` |
| Attribute inheritance | Move repeated `fill`, `stroke`, font size or text anchor within a group to its parent. Keep paint off the root |
| Comments | Preserve structure, semantics and machine markers. Remove color names, promotional explanations and redundant notes |
| Text | Write ordinary single lines directly in `<text>`. Use `<tspan>` only for multiple runs or lines |
| Coordinates | Write slide coordinates at the required precision from the start. The quality checker validates read-only. Do not rewrite afterward |
| IDs | Use structural names such as `chart-area`, `series-1` and `card-1`. Avoid business names from the example |

### 4.2 Prohibited Compression

**Forbidden — unreadable source**

- Minifying to one line, abbreviating IDs arbitrarily or deleting structural comments.
- Splitting the core composition into a deeply nested `<symbol>/<use>` graph that is hard to follow just to save characters.
- Hiding essential information in external CSS, scripts or unregistered dependencies.
- Replacing readable visual geometry with Base64, compressed strings or generator instructions.

Use static same-document `<use>` only when repeated primitives remain clear
and the upstream conditions hold. Avoid it as a routine size reduction technique.

### 4.3 Text Readability

| Role | Neutral range |
|---|---|
| Slide title | `30–36`, weight `700–800` |
| Section heading | `18–24`, weight `600–700` |
| Body/labels | `13–16` |
| Captions/axis ticks | `12–14` |

**Hard rule** — All text requires finite, unitless `font-size >= 12`. For a
logical line with multiple formats that must remain one PowerPoint text box,
use one `<text>` with unpositioned `<tspan>` runs. Use separate `<text>`
elements for independent text boxes.

---

## 5. SVG Grouping and Bounds

### 5.1 Semantic Groups

**Hard rule** — Use descriptive top-level `<g id>` elements for slide-level
units such as Header, Chart, Legend, Card Grid or Process. Avoid separate
direct root groups for every text run, icon or data point.

| Top-level group | Typical contents |
|---|---|
| `header` | Title and subtitle |
| `chart-area` / replacement carrier | Chart axes, series, labels and required metadata |
| `legend` | Series or state descriptions |
| `table-area` / replacement carrier | Table rows, columns, cells and required metadata |
| `table-notes` | Sources, definitions or footnotes |

**Forbidden — workspace metadata** — Neither catalog family may declare
Master/Layout/placeholder ownership. Runtime Structure stays local to the
Slide even when it fills the entire `1280×720` canvas. It never becomes a
Layout workspace by filling the canvas.

### 5.2 `data-pptx-bounds`

**Hard rule** — Every visible direct root `<g>` must declare
`data-pptx-bounds="x y width height"` in root coordinates with positive
dimensions. Retain bounds even when the group has a native chart/table frame.

```xml
<g id="header" data-pptx-bounds="60 40 1160 72">
    <text x="60" y="74" font-size="32">Title</text>
</g>

<g id="card-1" data-pptx-bounds="60 150 560 250">
    <!-- complete card -->
</g>
```

| Bounds requirement | Behavior |
|---|---|
| Coordinate system | Use the root `viewBox` coordinates. Avoid transformed local coordinates |
| Extent | Cover the region available to the logical unit. Never infer it from the example text's tight bounding box |
| Precision | At most two decimal places |
| Nested groups | Omit bounds. The checker ignores nested bounds |
| Background/defs | Direct background primitives and invisible definitions require no bounds |

**Forbidden — redundant bounds** — Never add bounds to every nested `<g>`,
icon, data point or implementation fragment.

### 5.3 Shape-first

| Object | Template representation |
|---|---|
| Basic nodes/containers | `<rect>`, `<circle>`, `<ellipse>` |
| Straight relationships/dividers/leaders | `<line>` |
| Bent or curved relationships a preset can represent exactly | Complete compact authored `bentConnector*` / `curvedConnector*` `<g>` with unattached endpoints |
| Objects requiring a combination of closed shapes beyond one preset | Prefer `shape_boolean_svg.py` to materialize the Merge Shapes result |
| Data, semantic or locked-style geometry beyond primitives, presets and Booleans | `<path>`, `<polygon>`, `<polyline>` |
| Data charts | Shape fallback by default. Include a native replacement marker when eligible |

**Forbidden — inferred native semantics** — Never add
`data-pptx-replace-with="chart"` to concept diagrams, flowcharts or framework
diagrams. Never add Connector attachment metadata to ordinary relationship lines.

---

## 6. Chart and Native Data Contracts

### 6.1 Plot Area Markers

**Hard rule** — For data charts supported by the calculator, keep the exact
machine-readable comment inside `<g id="chartArea">`, after the axes and
before the first data element.

```xml
<!-- chart-plot-area: 140,150,1160,550 -->
```

Pie, Donut and Radar use the corresponding center and radius formats.
The comment is tool input. Never remove it during comment cleanup.

A catalog template contains one primary Chart and may keep this unscoped
marker and `id="chartArea"`. When combining multiple verified Chart objects
on a project slide, Executor must use the semantic object keys and scoped
markers in [`executor-chart.md`](../references/executor-chart.md).
Never repeat the `chartArea` ID within one SVG.

### 6.2 Native Chart/Table

**Hard rule** — Use replacement markers only for genuine Charts and text-only
Tables supported by [`native-data-interface.md`](../references/native-data-interface.md).
JSON metadata and the visible fallback must represent the same data.
Runtime Structure never uses Chart/Table replacement markers.

```xml
<g id="line-chart"
   data-pptx-bounds="100 140 1080 460"
   data-pptx-replace-with="chart">
    <metadata type="application/json">...</metadata>
    <g id="chartArea">...</g>
</g>
```

**Hard rule** — When adapting project colors, update visible series colors
and metadata `style.colors` together. Both default Shape output and explicitly
requested native output must be verifiable.

### 6.3 Data and Decoration

| Element | Classification |
|---|---|
| Axes, ticks, gridlines, legends | Structure |
| Series colors, positive/negative colors | Data encoding |
| Data point markers | Keep when required by types such as `lineMarker` |
| Area fill | Keep when area or cumulative volume carries information. For ordinary line charts, simplify only after verifying that fill conveys no range, baseline or emphasis |
| Bar gradients, node highlights, card shadows | Simplify purely aesthetic effects. Preserve their structural role when they distinguish overlaps, hierarchy or states |
| Sources and annotations | Keep when the content requires them. Avoid universal catalog chrome |

---

## 7. Placeholders and Registration

### 7.1 Placeholder Content

**Hard rule** — Use English placeholder text to show realistic text capacity
and data formats without project-specific facts.

| Demonstrate | Example |
|---|---|
| Title length | `Revenue Trend`, `Implementation Plan` |
| Data format | `$245.5M`, `98.5%`, `2026 Q1` |
| Normal line breaks | A short description spanning 2–3 lines |
| Structural capacity | Series, items or nodes within a realistic recommended range |

**Forbidden — storytelling through placeholders** — Omit lengthy marketing
copy, departmental affiliations, actual brands and project-specific background
that cannot be reused.

### 7.2 Family Indexes and Planning Vocabularies

Register a new template only in its own family index.

| Family | Directory | Machine index | Planning vocabulary |
|---|---|---|---|
| `chart` | `charts/` | `charts_index.json` → `charts` | `chart-vocabulary.md` |
| `table` | `tables/` | `tables_index.json` → `tables` | `table-vocabulary.md` |

Use the same selection sentence pattern for each `<key>.summary`.

```json
"line_chart": {
  "summary": "Pick for 1-3 time-series on a continuous axis showing direction. Skip if cumulative volume matters (use area_chart) or different units (use dual_axis_line_chart).",
  "kind": "visualization-generator",
  "generator": {"tool": "data_visual_svg.py", "type": "line_chart"}
}
```

Keep `Pick for ... Skip if ...` in `summary` for optional machine recall
diagnostics. The main planning workflow skips these records. Each Chart or Table
planning vocabulary must list the complete set of canonical `family/<key>`
references in its index. Describe only the information relationship.
Omit SVG implementation, layout parameters and selection decisions.

**Hard rule** — Count canonical references in each family's `meta.total`.
Vocabulary membership must match the index exactly. Static entries with no
`kind` require a sibling `<key>.svg`. Generator entries declare `generator`,
omit `path` and resolve through generator metadata alone. Retained SVG previews
do not participate in resolution. Never create another membership list.

---

## 8. Migration Boundaries

The two families retain 39 canonical references, comprising 33 Charts and
6 Tables. Static paths cover 10 charts and 3 tables. Of the 26 generator
references, [`data_visual_svg.py`](../scripts/docs/data-visual.md) measures
22 charts and 3 tables. It derives native metadata for 17 charts and all
3 tables from the same input. The remaining 5 charts use editable shapes.
`chart/word_cloud` uses [`diagram_fragment_svg.py`](../scripts/docs/diagram-fragment.md#wordcloud)
with kind `wordcloud`. Each index maintains its own membership.

**Hard rule — compose topology on demand** — Learn shape grammar and
composition from source decks without compiling a catalog of example slides.
Recover actual order, hierarchy, grouping, partitions, links and overlaps.
When geometry carries these relationships, use `executor-structure.md` to
compose fields, nodes, spines, edges, labels and garnish for the slide.

Guided Mode records relationships in §IX for a planned outline.
With an unrestricted outline or in Quick Mode, make the same decision
in active context. Neither mode relies on `structure/<key>` or a fixed SVG.
Quick Mode must still assess whether geometry should carry relationships
even though it skips §VII and the lock.

**Approved chart capacity migration**

| Canonical key | Approved scope | Compatibility |
|---|---|---|
| `gauge_chart` | On 2026-08-10, the neutral preview changed from three parallel gauges to a single KPI with a bounded domain and explicit target or threshold. Use `bullet_chart` or `progress_bar_chart` for multiple peer KPIs | The canonical key stays unchanged. The old three-metric example no longer defines capacity. No alias is needed |

**Canonical Table set**

| Canonical key | Core information relationship |
|---|---|
| `record_table` | One record per row, one stable field per column |
| `metric_table` | Each entity × KPI intersection holds a measure, change, status or in-cell graphic |
| `comparison_matrix` | Each row dimension × column option intersection holds text, an exact value or heterogeneous facts |
| `feature_matrix` | Each capability × option intersection shows full, absent or partial support, or an exception |
| `rating_matrix` | Each criterion × option intersection uses the same ordinal scale |
| `hierarchical_table` | Grouped or indented rows, detail, subtotals and totals form a hierarchical grid |

**Hard rule — classify meaning before physical objects** — A native
PowerPoint Table belongs to `table` only when a row and column header jointly
identify a fact. A schedule whose dates or durations determine `x`/`width`
belongs to `chart/gantt_chart`. Use runtime Structure when stages and swimlanes
express only the qualitative placement of activities.

**Canonical catalog aliases**

| Canonical reference | Legacy bare key |
|---|---|
| `table/record_table` | `basic_table` |
| `table/metric_table` | `consulting_table` |
| `table/comparison_matrix` | `comparison_table` |
| `table/feature_matrix` | `feature_matrix_table` |
| `table/rating_matrix` | `harvey_balls_table` |
| `table/hierarchical_table` | `financial_statement_table` |
| `chart/gantt_chart` | `project_schedule_table` |

Use only canonical `chart|table/<key>` references in new documents, §VII and
`page_visualizations`. The aliases above serve only reads of legacy
`page_charts`. Never use them to name new templates. Legacy family-qualified
keys receive no special compatibility treatment.

The 36 former canonical bare Structure keys resolve to `legacy-structure-intent`
only when reading legacy `page_charts`. These intents have no canonical SVG,
path or reference. They never participate in recall or enter a new §VII or
lock. Consumers convert the intent into a qualitative relationship hint for
runtime Structure. Never present it as an active template.

**Hard rule** — Before changing a canonical template, freeze its visible text,
data and structural hierarchy. Simplify only effects verified to carry no
meaning. Complete the direct root bounds, then review text differences,
render standalone and validate both export paths. Only catalog mergers,
reorganizations and retirements explicitly recorded here may omit old example
wording. Otherwise, unexplained text deletion, rewriting or loss of structural
boundaries blocks the change.

---

## 9. Checklist

### 9.1 Structure and Readability

- [ ] The SVG renders independently with `viewBox` set to `0 0 1280 720`.
- [ ] Source has normal indentation, semantic IDs and necessary structural comments.
- [ ] Original visible text, values, units, sources, states and relationships remain intact. Only reviewed duplicates were removed.
- [ ] Information units, parent-child hierarchy, stage extents and output regions still have clear boundaries.
- [ ] Each visible direct root `<g>` has accurate `data-pptx-bounds`. Nested groups carry no redundant bounds.
- [ ] The template retains only structure, data encoding and essential neutral preview styling.
- [ ] Fonts inherit from the root or a clear parent group. All text sizes are at least 12.

### 9.2 Style Ownership

- [ ] No fixed project palette, brand fonts or brand chrome.
- [ ] Decorative effects were reduced without removing structural frames or flattening hierarchy.
- [ ] Color differences convey series, state, positive/negative values or other meaning.
- [ ] Titles, subtitles and sources demonstrate only necessary structure or capacity.

### 9.3 Classification and PowerPoint

- [ ] Charts are value-driven. Tables are row × column grids of facts. Runtime Structure handles qualitative topology outside the catalog.
- [ ] Chart/Table templates contain no Master/Layout/layer/placeholder ownership metadata.
- [ ] Calculator-supported Charts retain accurate `chart-plot-area` markers.
- [ ] Eligible Chart/Table metadata matches visible fallback data.
- [ ] Default Shape-first export passes.
- [ ] Explicit native Chart/Table export passes when a replacement marker exists.
- [ ] `svg_quality_checker.py` reports no errors. Warnings have been reviewed manually.

### 9.4 Catalog

- [ ] Each entry appears once in its own family. Index and vocabulary agree. Generator and static SVG counts sum to `meta.total`.
- [ ] After key or summary changes, `visualization_recall.py validate` and a recall smoke test pass.
- [ ] Before/after visible text differences were reviewed. No unique content was lost or rewritten accidentally.
- [ ] Before/after renders confirm the structure remains readable.
- [ ] Byte and token changes are recorded without sacrificing source readability.

---

## 10. Validation Commands

```bash
# Static SVG
python3 skills/ppt-master/scripts/svg_quality_checker.py \
  skills/ppt-master/templates/<family-directory>/<key>.svg \
  --canonical-authoring

# Resolve a canonical reference
python3 skills/ppt-master/scripts/visualization_recall.py validate \
  <family>/<key>

# Generator entries
python3 skills/ppt-master/scripts/data_visual_svg.py describe line_chart
python3 skills/ppt-master/scripts/diagram_fragment_svg.py describe wordcloud

# Author compact source. The checker is read-only. Do not rewrite after checking.
```

**Validation** — After a template change, at minimum parse the XML, render the
standalone SVG, run the checker, verify default Shape-first export and verify
native Chart/Table export for templates with markers.
