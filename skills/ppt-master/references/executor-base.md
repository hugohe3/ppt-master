# Executor Flat and Shared Core

Always-loaded Executor authority for flat SVG page authoring, shared by Default and Quick. Executor receives the plan (§2) and owns every visual decision judged on the canvas — composition, silhouettes, shapes, hierarchy, spacing, and treatment. `Default only` items bind to `design_spec.md` / `spec_lock.md`; Quick applies the same craft to its transient [`quick-generate.md`](../workflows/profiles/quick-generate.md) §2 anchors.

## Executor Reference Bundle

Load all **20 universal authoring references** in one batch before P01 (so every native PPT capability is known before drawing begins; continuous Default runs with intact context already hold `preset-shape-vocabulary.md`, `image-layout-patterns.md`, and `executor-structure.md` from Step 4.3):

- **Core & SVG physics**: [`shared-standards-core.md`](./shared-standards-core.md), `executor-base.md`, [`semantic-svg.md`](./semantic-svg.md), [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md)
- **Shapes, effects & native data**: [`native-shape-authoring.md`](./native-shape-authoring.md), [`svg-effects.md`](./svg-effects.md), [`native-data-interface.md`](./native-data-interface.md)
- **Images & layout geometry**: [`executor-image.md`](./executor-image.md), [`svg-image-embedding.md`](./svg-image-embedding.md), [`executor-web-image.md`](./executor-web-image.md), [`image-layout-patterns.md`](./image-layout-patterns.md), [`image-layout-spec.md`](./image-layout-spec.md)
- **Charts, tables, structure, formulas, hyperlinks & notes**: [`executor-chart.md`](./executor-chart.md), [`executor-table.md`](./executor-table.md), [`executor-visualization.md`](./executor-visualization.md), [`executor-structure.md`](./executor-structure.md), [`topology-assembly.md`](./topology-assembly.md), [`native-formula.md`](./native-formula.md), [`native-hyperlinks.md`](./native-hyperlinks.md), [`executor-notes.md`](./executor-notes.md)

**Only two specialized loads remain conditional**:
- `pptx_structure.mode: structured` → [`executor-structured.md`](./executor-structured.md) (+ [`pptx-structure-interface.md`](./pptx-structure-interface.md) in Quick)
- Confirmed catalog leaves → the locked `modes/<id>.md`, `visual-styles/<id>.md` (a `custom` with `*_references` reads only those files; an unreferenced `custom` reads none; never reopen planning indexes), and any Chart/Table SVG or generator resolved via `executor-visualization.md`. [`shared-standards-core.md`](./shared-standards-core.md) owns the SVG physics boundary.

**Core structure boundaries**:
- **Shape-first authority**: every visible slide element lives in `svg_output/<page>.svg` (or is referenced by it); templates and `spec_lock.md` never inject hidden visuals at export. `svg_output/` → `svg_to_pptx.py` is the only native PPTX route (`svg_final/` is preview only).
- **Flat PPTX mode** (`pptx_structure.mode: flat`, including Style-only / brand-only / free design): omit Master/Layout/layer/placeholder metadata; set one root `data-pptx-page-role` (`cover` / `toc` / `section` / `content` / `ending`); keep objects Slide-local; use `data-pptx-role` only on static page-frame objects.

---

## Page Expression Core

- **Charts and tables** — Run `data_visual_svg.py describe <type>` on first use of each supported type. Supply the object key, data, frame and theme once for measured SVG and, when native-ready, synchronized JSON and SHA-256. For Shape-only objects set `"native":false`. Write `<g id="sales" data-pptx-visual-spec="1"><metadata type="application/json">{…}</metadata></g>` with the key as `id` and XML-safe JSON, then expand in place (§3). Alternatively insert the complete `data_visual_svg.py render --input -` fragment. On exit 2 correct the input or make room for `min_required` ([tool reference](../scripts/docs/data-visual.md)). Frame or adapt the result freely under [`executor-visualization.md`](./executor-visualization.md) §2.
- **187 native Office presets** — See §3.0 and [`native-shape-authoring.md`](./native-shape-authoring.md) §1 for shapes, connectors, single-contour image clips, `deg`/`%` adjustments, rotation, solid/gradient/pattern fills, gradient or dashed strokes, shadows and glows.
- **Booleans** — See §3.0 and [`native-shape-authoring.md`](./native-shape-authoring.md) §2 for compound shapes, shared cutters, glyph outlines and piece fills.
- **Diagram fragments** — See §2.2 for `sequence`, `hierarchy`, `swimlane`, `cycle`, `quadrant`, `pyramid`, `compare`, `grid`, `columns`, `relation` and `wordcloud`. Handwrite bespoke editorial pages (covers, narrative arguments, photo spreads, closings).
- **Images** — Compose beyond plain rectangular slots: full-bleed or asymmetric fields (`P1`/`P3`), image-as-canvas native annotations, hotspots, callouts, and detail lenses (`P2`), single-contour preset/Boolean/path `<clipPath>` crops and foreground cutout openings (`M1`; pair ordinary `<clipPath>` with `preserveAspectRatio="xMidYMid slice"` or a natural-ratio frame), directional scrims/spotlights/fades (`M2`), print framing/overlap/contour echoes (`M3`), cross-page continuity (`C1–C3`), and prepared pixel/cutout/registered-layer assets (`A1–A3`). Full catalog and selection procedure: [`image-layout-patterns.md`](./image-layout-patterns.md) §2, §7.1.
- **Editable text** — Use non-positional `<tspan>` runs with independent `fill`, `fill-opacity`, `font-weight`, or `font-size` for meaning-bearing emphasis within one editable paragraph; also supports `text-decoration="underline|line-through"`, `baseline-shift="super|sub"`, `letter-spacing`, inline `dx`, solid outlines, gradient fill, native picture fill (`data-pptx-text-image-fill`), and native bullets (`· • ● ▪ ■ ◆ ◇ ◦ ‣`). Only recurring structural roles need lock rows.
- **Paint and effects** — Use `<linearGradient>`, focal `<radialGradient>`, channel alpha, 54 preset patterns (`data-pptx-pattern`, [`native-data-interface.md`](./native-data-interface.md) §1), native `marker-start`/`marker-end` line ends, and filters for outer shadow or glow.

**Composition** — Choose the dominant visual relationship from the content, assets, and reading order. Use geometry when it clarifies that relationship. Preserve continuous negative space and let quiet regions breathe. Vary composition and light–dark polarity across slides as their roles change.

---

## 1. Effects & Motion at Authoring Time

**Effects** — Follow [`svg-effects.md`](./svg-effects.md) for advanced work. True blur, blend modes, masks, and skew require prepared assets or supported native alternatives.

**Morph endpoints** — Draw continuing objects on both adjacent slides as compatible direct-root Slide-local `<g id>` groups even with motion disabled. For object motion or Morph read [`animations.md`](./animations.md) §§2–5 before drawing to reserve targets, click sources and travel bounds. Record partner IDs via `workflow_log.py` in the handoff, outside `notes/total.md`.

**Motion binding** — Bind effects, pairing, order, and timing in `animations.json` ([`animations.md`](./animations.md)) only when [`customize-animations`](../workflows/stages/customize-animations.md) runs. A §IX `Motion suggestion` alone never activates it.

---

## 2. Blueprint Intake

Default reads retained `design_spec.md` and `spec_lock.md`; Quick holds equivalent decisions as transient §2 anchors. Default pipeline mechanics (context validity, roster invariance, 5-page lock re-read, calibration, gate cadence) live in [`generate-pptx.md`](../workflows/generate-pptx.md) Step 6.

### 2.1 Execution Binding vs Realization

| Binds (plan-selected) | Executor-owned realization |
|---|---|
| Content, facts, `Relationships`, roster & `page_rhythm`, resource paths, structured-template routing keys, core fonts, palette/spacing anchors, icon-library/stroke anchors, crop policies, any `(binding)` field | Macro-composition, title placement, image silhouettes, carrier mix, compound geometry, spacing refinements, effects, and page-local icon picks |

Missing or unresolved required material stops execution and returns upstream — never search, generate, download, sync, or substitute assets at draw time. Planning sketches (§V, §IX `Composition`, §III motif direction, Chart/Table `family/key` references, §VIII `Image pattern`, Motion suggestions) are starting References adjusted freely without upstream edits unless labeled `(binding)`.

**Content fidelity**: keep the `Core message`, `Audience move`, and every claim, fact, number, proper name, qualifier, relationship, evidence, and literal quote intact. Executor may paraphrase, tighten repetition, reorder within a page, or shift between prose/points/labels when clarity improves, but never adds claims, drops facts, moves content across pages, or reads sources to add new content. Use quotation marks and first person only for wording sourced as a quote. Resolve every §IX `Fact ID` from `sources/*.facts.json` unchanged; label `Data class: scenario` visibly as `Scenario data` in the deck language (never attach a Fact ID); mark deck-added organizing groupings honestly (e.g. `our reading`).

**Anchors & flexibility**:
- **One paragraph, one text frame**: one `<text>` per prose paragraph with positioned `<tspan>` line breaks ([`shared-standards-core.md`](./shared-standards-core.md) §4.2).
- **Icons**: any SVG under `<project_path>/icons/` is usable; `icons.inventory` indexes the synced pool without assigning pages; illustrated-icon slices stay under `images/` and follow `executor-image.md`.
- **Colors & spacing**: core palette and §V spacing (margins, gaps, gutters, leading) set deck identity; per-page corner geometry, contours, overlays, shadows, and local tints, shades, alpha, gradients, or sparse accents stay Executor-owned without lock edits. Judge text and icons at final size against the weakest local background contrast after cropping, gradients, and alpha. Show subject color swatches in their true HEX.
- **Typography**: resolve `<role>_family` → `title_family` / `body_family` → legacy `font_family` (`cover`/`chapter`/`title`/`subtitle`/numerals use `title_family`; others use `body_family`). Keep structural text within `±2` px of its declared role anchor without downgrading main arguments into caption sizes. Non-structural display numerals, hero quotes, or callout badges may use page-fit sizes freely (occurrences beyond two emit an advisory warning only; no upstream lock stop). Mirror pages keep exact source typography.
- **Decorative lettering & math**: place approved lettering slices as images alongside native editable title/subtitle frames. Apply [`native-formula.md`](./native-formula.md) (already loaded) for structural math notation (exact LaTeX + preview).

### 2.2 Per-Page Craft Decisions

Resolve three decisions in active context before writing coordinates:

1. **Content, rhythm, and relationships**: read `Core message`, `Audience move`, `consumption_mode` (`text` standalone complete copy; `balanced` claim + evidence; `presentation` projection-scale focus + concise copy), `page_rhythm` (`anchor` structural cover/chapter/TOC/ending; `dense` information-rich; `breathing` single focus with generous open canvas), and `Relationships`. Keep prose where continuity carries argument and use bullets only for genuinely parallel items. Never omit required content when notes are disabled; keep confirmed/user-authored titles intact even when the mode favors assertions; if §IX omits `Relationships`, repair §IX rather than inventing a relationship at draw time. Surface `warning: P<NN> has no communication move` or `warning: P<NN> content texture conflicts with consumption_mode <value>` only on genuine outline defects; missing `page_rhythm` defaults to `dense` with one warning.
2. **Joint composition, topology and image role** — Before splitting into columns, decide whether geometry carries `Relationships`. Resolve focus, title entry, reading order, motif adaptation and each image's role and evidence together ([`executor-image.md`](./executor-image.md) §1 and [`image-layout-patterns.md`](./image-layout-patterns.md) §7.1).
   - **`topology=yes`** — Apply [`executor-structure.md`](./executor-structure.md) and [`topology-assembly.md`](./topology-assembly.md). For structured relationships, start with [`diagram_fragment_svg.py recall --tag "..."`](../scripts/docs/diagram-fragment.md) → `describe <kind>` → `render` or `batch`. Prefer the solver for multiple nodes, measured labels, interlocking stages and connectors.
   - **Layout examples** — Use `{"kind":"pyramid"}` for tiers, `{"kind":"sequence","variant":"funnel"}` for a funnel or `{"kind":"sequence","variant":"ribbon-overlap"}` for overlapping ribbons. For circular relationships use `{"kind":"cycle","variant":"segmented-ring"}` or `{"kind":"cycle","variant":"circle-arrows"}`. A standard horizontal sequence can use `{"kind":"sequence","direction":"horizontal","item_style":"chevron","connector":"interlock"}` or switch `item_style` to `homePlate`.
   - **Diagram preflight** — Run `--input - --check-only` with a unique ID, free frame, deck palette, root-matching `font_family`, title/body sizes, item style and synced icons at deck stroke width. Fix failures or reserve `min_required` and recheck. Rerun identical JSON without `--check-only`. For `batch`, supply unique keys and `--output-dir <project_path>/fragments`.
   - **Diagram Reference** — Insert the complete `<g>` and its `<defs>` at page coordinates without inherited paint or transforms, or recompose around the verified geometry. Preserve authoritative content.
   - **Other structures** — For branching architectures, swimlanes/subgraphs, sequence diagrams or state machines beyond the solver’s layouts, run `mermaid_to_svg.py describe`, declare `<g id="arch" data-pptx-mermaid="1"><metadata type="application/json">…</metadata></g>` and run `mermaid_to_svg.py expand` (§3), or use `render --out` with `svg_draft.py preview`. Use `svg_draft.py` for engineering cutaways and physical mechanisms. Use prepared `geo_map.py` assets for maps.
3. **Native materialization and bounds**: select native contours (§3.0 and [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md)) together with the resolved composition rather than fitting primitives into pre-drawn columns. Prepare copy, estimate widths from the pre-P01 calibration, and size each root group's bounds to contain its content without text collisions (§3).

---

## 3. Technical Contract & Checkpoints

- **Grouping & bounds** — Follow [`shared-standards-core.md`](./shared-standards-core.md) §4.3. Each `data-pptx-bounds` covers all children in root coordinates, including the untransformed line envelope from `y − 0.85 × font_size` to `y + 0.35 × font_size`.
- **Width estimation** — Estimate lines from the single pre-P01 `text_measure.py calibrate` table (`CJK ÷ CJK_rate + other ÷ Latin_rate`, × 100, ~5% headroom, separate CAPS/DIGITS rates). Never call `text_measure.py measure` phrase-by-phrase during authoring. Never trim facts to satisfy an estimate — expand into free space, reflow, or switch texture first.
- **Main-agent ownership** — The main agent hand-writes every page SVG (no sub-agents or slide-writing scripts except Image to PPTX OCR text layers). Only declared inline objects expand in place. Insert bundled helpers' stdout fragments manually. Never redirect output into `svg_output/`.
- **Procedural vector illustrations** — Place pre-built `fragments/<name>.svg` with `<g data-pptx-component="<name>" .../>` and `svg_components.py expand`. For intricate isometric, architectural, engineering or multi-part illustrations needed mid-authoring, run `svg_draft.py describe`, write `<project>/scripts/<name>.py` → `<project>/fragments/<name>.svg`, register `"file"` in `svg_components.json`, optionally check with `svg_draft.py preview`, then expand the same way. Never generate whole slides or replace charts/tables. Never write inline `python3` snippets that print coordinates or raw paths for pasting into `svg_output/`.
- **Inline expansion** — Before preview, marker inspection, chart verification or checking, run `python3 "${SKILL_DIR}/scripts/<tool>.py" expand <project_path>` for outstanding declarations in order. Expand `svg_components` (`data-pptx-component`) → `shape_boolean_svg` (`data-pptx-boolean`) → `preset_shape_svg` (`data-pptx-preset`) → `mermaid_to_svg` (`data-pptx-mermaid`) → `data_visual_svg` (`data-pptx-visual-spec`). See `svg_components.py describe` for the local fragment contract.
  - **Optional label preflight** — When label fit matters, run `preset_shape_svg.py expand <project_path> --dry-run --json` before materializing presets. Read `text_rect_px` ([`native-shape-authoring.md`](./native-shape-authoring.md) §1), place sibling labels, then run the normal expansion. Photo clips can expand directly.
- **Coordinate verification** — Place exactly one object-level `chart-plot-area` marker per chart listed in Default §IX `Visualization` and per Quick chart promoted for coordinate verification ([`executor-chart.md`](./executor-chart.md) §2).
- **Native replacement** — For each `Native-ready: <object-key>=yes` chart or table, keep its visible fallback, marker, inline JSON and stamp synchronized per [`native-data-interface.md`](./native-data-interface.md) §2. Activate separately with `--native-charts-and-tables`.
- **Gate discipline** — Rely on pre-P01 calibration and the route's early/final `svg_quality_checker.py` gates (`generate-pptx.md` Step 6 / `quick-generate.md` §3–4). Fix all errors and selected warnings in one pass and verify once. Never `cat` a passing JSON report. For explicit text-flow requests where no multiline slots exist, export supports `--reflow-text` (PowerPoint reflow) or `--no-merge` (one shape per visual line).
  - Only on explicit visual review requests, run `visual_review.py` in one batch against Live Preview after the final gate — never incrementally per slide during authoring. Never script ad hoc slide previews, screenshots or per-page render loops.
- **Final delivery coherence review** — After the final checker passes, scan `[CARRIERS]` for geometry, presets, effects and image treatments. Read `expressive_preset_shapes` alongside `shaped_clips` to include photo-led pages. Counts are never quotas and unused capabilities need no apology. Repair only real delivery contradictions (missing/shrunken hero image, planned chart/table replaced by prose, crude hand paths where a preset/Boolean belongs, or unrelated slides collapsed into one monotonous identical top-header + rectangular-box grid), then rerun the final checker once.

### 3.0 Native Shape Selection

Use native primitives for plain `<rect>`, `<circle>`, `<ellipse>` and `<line>`. Choose from [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) when a contour clarifies hierarchy, direction, grouping or visual identity.

**Office contours** — For editable stages, shaped photo clips and Draft fragments see [`native-shape-authoring.md`](./native-shape-authoring.md) §1. Reserve novelty bursts, seals, pictograms and action buttons for literal uses on serious editorial pages. Never approximate Office contours with handwritten `<polygon>` or `<path>`, which loses PowerPoint adjustment handles.

**Compound and freeform contours** — For merged, notched, punched, ring-cutaway, Venn-overlap or fragmented contours, use `shape_boolean_svg.py describe` → inline `data-pptx-boolean` + `expand`, `render-spec`, or `d.boolean(...)` in `svg_draft.py`. Never fake a cutout with a background-colored patch. Reserve freeform paths and polygons for bespoke contours.

**Accessibility** — See [`svg-image-embedding.md`](./svg-image-embedding.md) for optional `data-pptx-alt` on images or semantic groups.

**SVG naming**: `<index>_<page_name>.svg` with uniform zero-padded width (`01_cover.svg` … `12_end.svg`), matching deck language and page title.

---

## 4. Icon Usage

Use any SVG prepared under `<project_path>/icons/<lib>/` via exact case-sensitive `library/name` ([icon README](../templates/icons/README.md)):

```xml
<use data-icon="chunk-filled/home" x="100" y="200" width="48" height="48" fill="#333333"/>
<use data-icon="tabler-outline/home" x="100" y="200" width="48" height="48" fill="#333333" stroke-width="2"/>
<use data-icon="custom/arch_section" x="100" y="170" width="600" height="200" data-icon-style="preserve-color"/>
```

Libraries and weights: `chunk-filled` (heavy solid), `tabler-filled` (medium solid), `tabler-outline` (light stroke on a `24×24` viewBox), `phosphor-duotone` (two-tone with 20% backplate), `simple-icons` (real brand logos), plus prepared `custom/` multi-color `data-icon-style="preserve-color"` SVGs (selection and coexistence rules: [icon README](../templates/icons/README.md)). Monochrome bundled icons always set `fill="#HEX"` (never `stroke` or `fill="none"`); for `tabler-outline`, write the locked or Quick `stroke-width` (`1.5 | 2 | 3`) on every instance and judge stroke weight at final display size (`24`-unit viewBox scales stroke proportionally). For prepared `preserve-color` drawings (marked on either the asset `<svg>` root or `<use>`), omit `fill` and pass matching `width`/`height`, one dimension alone (uniform scale), or `size` (scales the longest edge). When an SVG icon library is active, do not substitute emoji for semantic icons (preserve literal source text). Missing local icons return upstream to planning/icon sync — never invent or fall back globally.

---

## 5. Font Usage

Resolve stacks from `spec_lock.md` (Quick: §2 anchor): put the common stack on root `<svg>`, omit matching descendants, and override at the nearest `<g>`, `<text>`, or `<tspan>`. Every `font-family` stack names faces installed or approved on the delivery target ([`shared-standards-core.md`](./shared-standards-core.md) §4.1; export uses the first Latin face and first CJK face). Missing `typography.font_family` stops and returns upstream.

---

## 6. Completion and Export (Default only)

After every page passes the final checker, apply [`executor-notes.md`](./executor-notes.md) (already loaded) when Speaker Notes is enabled in `design_spec.md §I`, then proceed to conditional motion handling and [`generate-pptx.md`](../workflows/generate-pptx.md) Step 7.
