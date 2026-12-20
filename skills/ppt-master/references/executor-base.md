# Executor Flat and Shared Core

Resident Executor authority for flat SVG page authoring, shared by Default and Quick. Executor receives the plan (§2) and owns every visual decision judged on the canvas — composition, silhouettes, shapes, hierarchy, spacing, and treatment. `Default only` items bind to `design_spec.md` / `spec_lock.md`; Quick applies the same craft to its transient [`quick-generate.md`](../workflows/profiles/quick-generate.md) §2 anchors.

## Executor Reference Bundle

Before P01, load only the compact resident set and discover the Python slide-composer API:

- **Always resident before P01**: `executor-base.md`, confirmed catalog leaves (`modes/<id>.md`, `visual-styles/<id>.md` for preset or exact `*_references` only; continuous Default runs already hold them from Step 4; never reopen indexes), plus one CLI lookup `python3 "${SKILL_DIR}/scripts/svg_slide.py" describe`.
- **When Speaker Notes are enabled**: load [`executor-notes.md`](./executor-notes.md) when validating or authoring `notes/total.md`.
- **Conditional routes only**:
  - `pptx_structure.mode: structured` (installed Layout/Deck template) → [`executor-structured.md`](./executor-structured.md) + [`pptx-structure-interface.md`](./pptx-structure-interface.md) (+ [`shared-standards-core.md`](./shared-standards-core.md) and [`semantic-svg.md`](./semantic-svg.md) for prototype SVG edits).
  - `Image to PPTX` OCR hand-finishing or hand-authored raw SVG pages → [`shared-standards-core.md`](./shared-standards-core.md) + [`semantic-svg.md`](./semantic-svg.md).
- **On-demand specialist lookups (do not preload before P01)**: open only if a page requires raw SVG grammar, catalog leaves, or edge-case behavior beyond `svg_slide.py describe` and tool `describe` — native shapes ([`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md), [`native-shape-authoring.md`](./native-shape-authoring.md)), advanced paint/effects/crops ([`svg-effects.md`](./svg-effects.md)), charts/tables/native data ([`executor-visualization.md`](./executor-visualization.md), [`executor-chart.md`](./executor-chart.md), [`executor-table.md`](./executor-table.md), [`native-data-interface.md`](./native-data-interface.md)), images & web attribution ([`executor-image.md`](./executor-image.md), [`svg-image-embedding.md`](./svg-image-embedding.md), [`executor-web-image.md`](./executor-web-image.md), [`image-layout-patterns.md`](./image-layout-patterns.md), [`image-layout-spec.md`](./image-layout-spec.md)), qualitative topology ([`executor-structure.md`](./executor-structure.md), [`topology-assembly.md`](./topology-assembly.md)), formulas ([`native-formula.md`](./native-formula.md)), and hyperlinks ([`native-hyperlinks.md`](./native-hyperlinks.md)).

**Boundaries**: `svg_output/` is the sole visible slide source ([`shared-standards-core.md`](./shared-standards-core.md) §4.0); flat vs structured root markers follow [`semantic-svg.md`](./semantic-svg.md) §1.

---

## Page Expression Core

**Primary flat authoring path (`svg_slide.py`)** — For flat Generate decks (Default and Quick), write `<project_path>/scripts/build_slides.py` using `svg_slide.py` (`Grid`, `Rect`, `Slide`) with **one bespoke composition function per slide** (`slide_01_*()` … `slide_N_*()`). Never collapse a deck into one generic `render_card_slide()` template loop. `svg_slide.py` handles 12-column grid math, `text_measure.py` line wrapping, automatic `data-pptx-bounds`, continuous focal crops, shaped clips, native presets, Booleans, charts, tables, formulas, icons, smoothstep scrims, and SHA-256 single-source-of-truth tracking (`validation/svg_slide_hashes.json`). Hand-authored raw SVG remains valid for structured prototypes (`executor-structured.md`), `Image to PPTX` OCR layers, or targeted manual XML edits (pass `force=True` only when intentionally discarding external SVG edits).

### Native Capability Menu (zero quotas — pick what fits the page)

- **Continuous focal crops & shaped photo frames**: `g.photo(*rect, "img.jpg", focal=(fx, fy), clip=...)` — arbitrary focal framing without pixel pre-cropping; `clip` accepts Office presets (`"snip1Rect"`, `"arch"`, `"roundRect"`, `"hexagon"`), `"ellipse"` / `"circle"`, or bespoke slide-space polygons/paths to echo subject geometry.
- **Native Office presets & Booleans**: `g.preset(...)` / `s.preset(...)` for editable 187 DrawingML contours (`chevron`, `homePlate`, `rightArrow`, callouts, brackets, shields) with adjustment handles; `g.boolean("subtract"|"intersect"|"union"|..., operands)` for real compound cutouts, notched frames, and overlap lenses.
- **Structured diagrams, flowcharts & engineering fragments**:
  - **Reference structural & flow diagrams (`diagram_fragment_svg.py` — 11 families, 35+ variants)**: run `diagram_fragment_svg.py recall --tag "..."` → `describe <kind>` (`sequence`, `hierarchy`, `swimlane`, `relation`, `cycle`, `quadrant`, `pyramid`, `compare`, `grid`, `columns`, `wordcloud`), then embed directly via **`s.diagram(id, spec)`** (measured native presets, connectors, and auto-lifted `<defs>` — zero manual XML splicing).
  - **Mermaid flowcharts & branching architectures (`mermaid_to_svg.py`)**: run `mermaid_to_svg.py describe`, declare via **`s.mermaid(id, spec)`** for branching flowcharts, swimlanes/subgraphs, sequence diagrams, and state machines, and expand via `mermaid_to_svg.py expand` (§3).
  - **Bespoke procedural schematics (`svg_draft.py`)**: `svg_draft.py describe` → `fragments/<name>.svg` + `svg_components.json` + **`s.component(name, x, y, ...)`** for physical/architectural cutaways and multi-part illustrations.
- **Reference charts & tables (`templates/charts/`, `templates/tables/`, `data_visual_svg.py`)**: resolve planned `family/key` references through `visualization_recall.py validate <family/key>` ([`executor-visualization.md`](./executor-visualization.md)):
  - `visualization-generator` → run `data_visual_svg.py describe <type>` (`column_chart`, `horizontal_bar_chart`, `line_chart`, `pie_chart`, `record_table`, `comparison_matrix`, etc.; single-line category labels with no `\n`), declare via **`s.chart(id, spec)`** / **`s.table(id, spec)`** (set `"native": false` for shape-only), expand in place (§3), and export with `--native-charts-and-tables` (use `s.diagram(id, {"kind": "wordcloud", ...})` for `chart/word_cloud`).
  - `visualization-svg` (bespoke chart/table SVG templates not covered by generators, e.g. radar, sankey, bullet, dumbbell, gantt, heatmap, treemap) → read the validated `path` once per `executor-visualization.md` and adapt faithfully with the deck's palette, fonts, and authoritative data (never copy preview sample numbers). On `data_visual_svg.py` exit 2, fix input or make room for `min_required` ([tool reference](../scripts/docs/data-visual.md)).
- **Offline real geographic maps**: prepare unlabeled basemaps via `geo_map.py --source natural-earth --coords-out analysis/world_coords.json` (Step 5 / Quick §2), embed with `g.photo`, and draw crisp native pins, leader lines, and non-overlapping labels from exact JSON coordinates (or `--fragment-out` + `s.component(...)` for editable native regional shapes).
- **Bundled vector icons**: sync one primary library via `icon_sync.py` (§4) and place via `g.icon("library/name", x, y, size=..., fill=...)`.
- **Math, links & text effects**: `s.formula(...)` for always-native editable Office Math (LaTeX + readable `preview_text`); inline `<tspan>` emphasis via `spans=[...]`; hyperlinks (`<a href="...">` / `#slide-N`); gradients and drop shadows via `s.linear_gradient` / `s.radial_gradient` / `s.drop_shadow`. Keep display text clean solid color by default — reserve `g.picture_text()` (`data-pptx-text-image-fill`) strictly for explicit user requests using uniform-luminance textures (never busy scene photos).

### Composition & Visual Craft

- **Open editorial canvas**: treat the slide canvas itself as the container — default to open typography, crisp grid alignment, and thin 0.5–1 px hairline dividers (`s.rule`) rather than habitually wrapping text in gray/tinted card boxes (reserve filled cards for genuine multi-item comparisons or compact metric blocks). Preserve **30%–40% continuous negative space** on ordinary content slides; when raising body size for projection, tighten on-slide phrasing and move elaboration to speaker notes. Vary layout structure and light / dark / thematic-solid polarity across slides (1–2 subject-resonant solid-color spreads add memorable pacing).
- **Clean photo-text separation by default**: on ordinary content and analysis slides, place copy on a clean solid/paper field and give photographs crisp rectangular or purposeful shaped frames (`snip1Rect`, `arch`, `ellipse`, diagonal polygons) instead of setting prose over busy imagery.
- **Full-bleed overlays — silky translucent `s.scrim()` over pixel edge-fading**: reserve full-bleed text-over-photo for 2–4 high-impact hero, chapter, or closing spreads. Pair full-bleed `s.bg_photo(...)` with a **wide, gentle, semi-transparent `s.scrim(..., max_opacity=0.78–0.82)`** spanning ~60%–75% of the canvas so the photograph stays subtly visible behind the text with a smooth transition and remains natively replaceable in PowerPoint. Do **not** default to `image_treat.py --edge-fade` or `--canvas-extend` (which wipe one side opaque and hide the image); use `image_treat.py` primarily for non-destructive tonal grading (`--warmth`, `--contrast`, `--brightness`, `--vignette`) or necessary focal cropping (`--edge-fade` / `--canvas-extend` remain opt-in specialty flags only).
- **Legible typography & single-frame paragraphs**: pass multi-line prose to `g.text()` as **one `\n`-joined string** — never loop `g.text()` per line (which splits one paragraph into sibling `<text>` elements). Keep body text legible (typically 16–20 px in `balanced`, captions/footers ≥ 14 px, refined 30–40 px titles) so small-text share stays low.

---

## 1. Effects & Motion at Authoring Time

**Effects** — Unsupported SVG filters (true blur, blend modes, masks, skew) require prepared assets or supported native alternatives ([`svg-effects.md`](./svg-effects.md)).

**Morph endpoints** — Draw continuing objects on both adjacent slides as compatible direct-root Slide-local `<g id>` groups even with motion disabled. For object motion or Morph read [`animations.md`](./animations.md) §§2–5 before drawing to reserve targets, click sources and travel bounds. Record partner IDs via `workflow_log.py` in the handoff, outside `notes/total.md`.

**Motion binding** — Bind effects, pairing, order, and timing in `animations.json` ([`animations.md`](./animations.md)) only when [`customize-animations`](../workflows/stages/customize-animations.md) runs (never invent unknown transition keys such as `direction`; verify with `animation_config.py validate`). A §IX `Motion suggestion` alone never activates it.

---

## 2. Blueprint Intake

Default reads retained `design_spec.md` and `spec_lock.md`; Quick holds equivalent decisions as transient §2 anchors. Default pipeline mechanics (context validity, roster invariance, 5-page lock re-read, gate cadence) live in [`generate-pptx.md`](../workflows/generate-pptx.md) Step 6.

### 2.1 Execution Binding vs Realization

| Binds (plan-selected) | Executor-owned realization |
|---|---|
| Content, facts, `Relationships`, roster & `page_rhythm`, resource paths, structured-template routing keys, core fonts, palette/spacing anchors, icon-library/stroke anchors, crop policies, any `(binding)` field | Macro-composition, title placement, image silhouettes, carrier mix, compound geometry, spacing refinements, effects, and page-local icon picks |

Missing or unresolved required material stops execution and returns upstream — never search, generate, download, sync, or substitute new assets at draw time (on-the-fly `image_treat.py` pixel derivatives of already-approved project rasters are permitted under §3 and [`plan-core.md`](./plan-core.md) §5.1). Planning sketches (§V, §IX `Composition`, §III motif direction, Chart/Table `family/key` references, §VIII `Image pattern`, Motion suggestions) are starting References adjusted freely without upstream edits unless labeled `(binding)`.

**Content fidelity**: keep the `Core message`, `Audience move`, and every claim, fact, number, proper name, qualifier, relationship, evidence, and literal quote intact. Executor may paraphrase, tighten repetition, reorder within a page, or shift between prose/points/labels when clarity improves, but never adds claims, drops facts, moves content across pages, or reads sources to add new content. Use quotation marks and first person only for wording sourced as a quote. Resolve every §IX `Fact ID` from `sources/*.facts.json` unchanged; label `Data class: scenario` visibly as `Scenario data` in the deck language (never attach a Fact ID); mark deck-added organizing groupings honestly (e.g. `our reading`).

**Anchors & flexibility**:
- **One paragraph, one text frame**: one `<text>` per prose paragraph with positioned `<tspan>` line breaks ([`shared-standards-core.md`](./shared-standards-core.md) §4.2; automatic when passing one `\n`-joined string to `g.text()`).
- **Icons**: any SVG under `<project_path>/icons/` is usable; `icons.inventory` indexes the synced pool without assigning pages; illustrated-icon slices stay under `images/`.
- **Colors & spacing**: core palette and §V spacing set deck identity; per-page corner geometry, contours, overlays, shadows, and local tints, shades, alpha, gradients, or sparse accents stay Executor-owned without lock edits. Judge text and icons at final size against the weakest local background contrast after cropping, gradients, and alpha. Show subject color swatches in their true HEX.
- **Typography**: resolve `<role>_family` → `title_family` / `body_family` → legacy `font_family` (`cover`/`chapter`/`title`/`subtitle`/numerals use `title_family`; others use `body_family`). Keep structural text within `±2` px of its declared role anchor without downgrading main arguments into caption sizes. Non-structural display numerals, hero quotes, or callout badges may use page-fit sizes freely (occurrences beyond two emit an advisory warning only; no upstream lock stop). Mirror pages keep exact source typography.
- **Decorative lettering & math**: place approved lettering slices as images alongside native editable title/subtitle frames. Use `s.formula(...)` (or [`native-formula.md`](./native-formula.md) in raw SVG) for structural math notation.

### 2.2 Per-Page Craft Decisions

Resolve three decisions in active context before authoring each slide function:

1. **Content, rhythm, and relationships**: read `Core message`, `Audience move`, `consumption_mode` (`text` standalone complete copy; `balanced` claim + evidence; `presentation` projection-scale focus + concise copy), `page_rhythm` (`anchor` structural cover/chapter/TOC/ending; `dense` information-rich; `breathing` single focus with generous open canvas), and `Relationships`. Keep prose where continuity carries argument and use bullets only for genuinely parallel items. Never omit required content when notes are disabled; keep confirmed/user-authored titles intact; if §IX omits `Relationships`, repair §IX rather than inventing a relationship at draw time. Surface `warning: P<NN> has no communication move` or `warning: P<NN> content texture conflicts with consumption_mode <value>` only on genuine outline defects; missing `page_rhythm` defaults to `dense` with one warning.
2. **Joint composition, topology and image role** — Decide whether spatial geometry carries `Relationships` (`topology=yes|no`) alongside focus, title entry, reading order, motif adaptation, and each image's role and crop policy (`no-crop` vs `adaptive`; anchor location-specific overlays only to verifiable details visible in the final crop). For `topology=yes`, prefer `diagram_fragment_svg.py`, `mermaid_to_svg.py`, or native presets/Booleans (`executor-structure.md` / `topology-assembly.md` if deeper rules are needed). Use schematic mechanism diagrams sparingly for internal physics photography cannot show.
3. **Native materialization**: select native contours (§3.0), shaped clips, charts/tables, and playback groups together with the resolved composition rather than squeezing primitives into uniform columns.

---

## 3. Technical Contract & Checkpoints

- **Grouping & bounds** — Group semantically related elements into direct-root `<g id>` playback units (`s.group("id")` computes `data-pptx-bounds` automatically from child envelopes; raw SVG follows [`shared-standards-core.md`](./shared-standards-core.md) §4.3).
- **Width estimation** — `svg_slide.py`'s `g.text()` measures and wraps directly through `text_measure.py` at compose time (no separate calibration needed). For hand-written raw SVG routes, run `text_measure.py calibrate` once before P01 per route rules and never measure phrase-by-phrase or trim facts to satisfy an estimate.
- **Main-agent ownership** — The main agent authors `<project_path>/scripts/build_slides.py` (with one bespoke function per slide — no sub-agents and no generic single-template slide loop) or hand-writes raw SVGs for structured / `Image to PPTX` routes. Never redirect arbitrary script stdout into `svg_output/`; let `s.save(...)` publish and hash-track each page atomically.
- **Procedural vector illustrations** — Place pre-built `fragments/<name>.svg` (including `geo_map.py --fragment-out` regional map fragments) with `s.component("<name>", ...)` (or `<g data-pptx-component="<name>"/>`) and `svg_components.py expand`. For intricate isometric, architectural, engineering or multi-part illustrations needed mid-authoring, run `svg_draft.py describe`, write `<project>/scripts/<name>.py` → `<project>/fragments/<name>.svg`, register `"file"` in `svg_components.json`, optionally check with `svg_draft.py preview`, then expand the same way.
- **On-the-fly image treatment** — When an already-approved raster under `project/images/` needs tonal grading (`--warmth`, `--tint`, `--brightness`, `--contrast`, `--vignette`, `--blur`, `--duotone`, `--desaturate`), focal aspect cropping (`--crop-aspect --focal`), or `--fit` downscaling to match a frame or fix preview contrast, run `image_treat.py` directly during authoring or post-preview polish (`plan-core.md` §5.1). Prefer full-bleed `s.bg_photo` + translucent `s.scrim()` over `--edge-fade` / `--canvas-extend` when blending photos behind text (`--edge-fade` / `--canvas-extend` remain opt-in specialty flags). Originals stay untouched, `image_sources.json` lineage records automatically, `svg_quality_checker.py` validates the child without editing `design_spec.md` or `spec_lock.md`, and `crop=no-crop` parents still forbid `--crop-aspect`.
- **Inline expansion** — Before preview, marker inspection, chart verification or checking, run `python3 "${SKILL_DIR}/scripts/<tool>.py" expand <project_path>` for outstanding declarations in order: `svg_components` (`data-pptx-component`) → `shape_boolean_svg` (`data-pptx-boolean`) → `preset_shape_svg` (`data-pptx-preset`) → `mermaid_to_svg` (`data-pptx-mermaid`) → `data_visual_svg` (`data-pptx-visual-spec`). (Note: `g.preset()`, `g.boolean()`, and `s.diagram()` inside `svg_slide.py` already emit expanded native geometry; `s.component()`, `s.mermaid()`, `s.chart()`, and `s.table()` emit inline declarations expanded by these tools.)
- **Coordinate verification & native replacement** — Place one object-level `chart-plot-area` marker per chart verified by `verify-charts` (`data_visual_svg.py` emits this automatically). Keep every `Native-ready` chart or table synchronized via `data_visual_svg.py` and activate native delivery with `--native-charts-and-tables`.
- **Gate discipline** — Follow the route's early/final `svg_quality_checker.py` gates (`generate-pptx.md` Step 6 / `quick-generate.md` §3–4). Fix errors and selected warnings in `build_slides.py` (or edited SVGs) in one consolidated pass and re-verify once. Never `cat` a passing JSON report or run per-slide checker loops. Only on explicit visual review requests, run `visual_review.py` in one batch against Live Preview after the final gate.
- **Final delivery coherence review** — After the final checker passes, scan `[CARRIERS]` for geometry, presets, effects and image treatments (`expressive_preset_shapes` alongside `shaped_clips`). Counts are never quotas and unused capabilities need no apology. Repair only real delivery contradictions (missing/shrunken hero image, planned chart/table replaced by prose, crude hand paths where a preset/Boolean belongs, or unrelated slides collapsed into one monotonous identical top-header + rectangular-box grid), then rerun the final checker once.

### 3.0 Native Shape Selection

Use native primitives for plain rectangles, circles, ellipses and lines. Choose Office presets (`g.preset(...)`; complete catalog in [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md)) when a contour clarifies hierarchy, direction, grouping or visual identity — never approximate Office contours with crude hand polygons, which lose PowerPoint adjustment handles. Reserve novelty bursts, seals, pictograms and action buttons for literal uses on serious editorial pages. Use `g.boolean(...)` (or `shape_boolean_svg.py`) for merged, notched, punched, ring-cutaway, or Venn-overlap contours — never fake a cutout with a background-colored patch. Pass optional `alt="..."` (`data-pptx-alt`) on meaningful photos.

**SVG naming**: `<index>_<page_name>.svg` with uniform zero-padded width (`01_cover.svg` … `12_end.svg`), matching deck language and page title.

---

## 4. Icon Usage

Use any SVG prepared under `<project_path>/icons/<lib>/` via exact case-sensitive `library/name` ([icon README](../templates/icons/README.md)), placed via `g.icon("library/name", x, y, size=..., fill="#HEX")` (or `<use data-icon="..."/>` in raw SVG):

Libraries and weights: `chunk-filled` (heavy solid), `tabler-filled` (medium solid), `tabler-outline` (light stroke on a `24×24` viewBox; pass locked/Quick `stroke_width` `1.5 | 2 | 3`), `phosphor-duotone` (two-tone with 20% backplate), `simple-icons` (real brand logos), plus prepared `custom/` multi-color `preserve_color=True` (`data-icon-style="preserve-color"`) SVGs. Never mix multiple primary bundled stylistic libraries in one deck. Monochrome bundled icons set `fill="#HEX"` (never `stroke` or `fill="none"`). When an SVG icon library is active, do not substitute emoji for semantic icons (preserve literal source text). Missing local icons return upstream to planning/icon sync — never invent or fall back globally.

---

## 5. Font Usage

Resolve stacks from `spec_lock.md` (Quick: §2 anchor): pass the deck body font stack to `Slide(..., font=...)` (written on root `<svg>`), omit matching descendants, and override `font=...` only where a title/display/numeral role uses `title_family`. Every `font-family` stack names faces installed or approved on the delivery target ([`shared-standards-core.md`](./shared-standards-core.md) §4.1; export uses the first Latin face and first CJK face). Missing `typography.font_family` stops and returns upstream.

---

## 6. Completion and Export (Default only)

After every page passes the final checker, load [`executor-notes.md`](./executor-notes.md) when Speaker Notes is enabled in `design_spec.md §I`, then proceed to conditional motion handling and [`generate-pptx.md`](../workflows/generate-pptx.md) Step 7.
