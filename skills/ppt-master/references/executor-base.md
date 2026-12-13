# Executor Flat and Shared Core

Always-loaded Executor authority for flat SVG page authoring, shared by Default and Quick. Executor receives the plan (§2) and owns every visual decision judged on the canvas — composition, silhouettes, shapes, hierarchy, spacing, and treatment. `Default only` items bind to `design_spec.md` / `spec_lock.md`; Quick applies the same craft to its transient [`quick-generate.md`](../workflows/profiles/quick-generate.md) §2 anchors.

## Conditional Module Routing

Evaluate every trigger once over the roster before P01 and read all triggered modules in one batch (load an unforeseen module right before the first page that uses it):

| Trigger | Load |
|---|---|
| `pptx_structure.mode: structured` | [`executor-structured.md`](./executor-structured.md) |
| Any Chart/Table `family/key` reference (or legacy `page_charts` row) | [`executor-visualization.md`](./executor-visualization.md), then the resolved Chart/Table branch |
| Any value-driven chart, sparkline, inset, or small multiple | [`executor-chart.md`](./executor-chart.md) |
| Any semantic cell grid / table | [`executor-table.md`](./executor-table.md) |
| Preset pattern fill, or any `<object-key>=yes` native Chart/Table marker | [`native-data-interface.md`](./native-data-interface.md) |
| Qualitative geometry relationship (`topology=yes`) | [`executor-structure.md`](./executor-structure.md) + [`topology-assembly.md`](./topology-assembly.md) |
| Contours beyond rect/roundRect/circle/ellipse/line, or Boolean shapes | [`native-shape-authoring.md`](./native-shape-authoring.md) (preset list is already resident) |
| Advanced effects beyond the everyday block (glass, constructed styles, gradient stroke, text picture fill, radial gauges, freeform curves, transforms beyond rotate) | [`svg-effects.md`](./svg-effects.md) |
| Any image | [`executor-image.md`](./executor-image.md) + [`svg-image-embedding.md`](./svg-image-embedding.md) |
| Complex multi-image collage/registration math or `#P/#M/#A/#C` catalog lookup (optional) | [`image-layout-patterns.md`](./image-layout-patterns.md) + [`image-layout-spec.md`](./image-layout-spec.md) |
| Structural math notation (fraction, radical, matrix, n-ary operator) | [`native-formula.md`](./native-formula.md) |
| Any external or same-deck hyperlink | [`native-hyperlinks.md`](./native-hyperlinks.md) |
| Any `Status: Sourced` or `image_sources.json`-backed image | [`executor-web-image.md`](./executor-web-image.md) |
| Speaker Notes enabled (after all SVGs pass) | [`executor-notes.md`](./executor-notes.md) |

Read the confirmed mode / visual-style catalog file once (a `custom` with `*_references` reads only those files; an unreferenced `custom` reads none; never reopen planning indexes). [`shared-standards-core.md`](./shared-standards-core.md) owns the SVG physics boundary.

**Core structure boundaries**:
- **Shape-first authority**: every visible slide element lives in `svg_output/<page>.svg` (or is referenced by it); templates and `spec_lock.md` never inject hidden visuals at export. `svg_output/` → `svg_to_pptx.py` is the only native PPTX route (`svg_final/` is preview only).
- **Flat PPTX mode** (`pptx_structure.mode: flat`, including Style-only / brand-only / free design): omit Master/Layout/layer/placeholder metadata; set one root `data-pptx-page-role` (`cover` / `toc` / `section` / `content` / `ending`); keep objects Slide-local; use `data-pptx-role` only on static page-frame objects.

---

## Page Expression Core (Tools & Positive Craft)

Start from what you can build natively and edit cleanly in PowerPoint:

- **187 Office native presets** ([`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md), resident): `preset_shape_svg.py render` / `render-batch --input -` — accepts `deg`/`%`, `--rotate`, solid/gradient/pattern fills, gradient/dash strokes, and shadows/glows (`blockArc`, `arc`, `donut`, `pie`, `cube`, `can`, `teardrop`, `round2SameRect`, `halfFrame`, `corner`, `trapezoid`, `parallelogram`, `rightArrow`, `chevron`, `homePlate`, `rightBrace`, `wedgeRoundRectCallout`, flowchart, callouts, connectors), plus `--as-clip-path` on single-contour closed presets. Pass target `--frame`, not non-uniform `scale()`.
- **One-command Booleans**: `shape_boolean_svg.py render-spec --input -` computes `subtract`, `union`, `combine`, `intersect`, `fragment`, or `partition` (`exclude_cutters`, `fills`, `"shared"`/`"$ref"`, `"rotate"`, `--as-clip-path`) from inline JSON (`rect`, `circle`, `ellipse`, `polygon`, `path`, `preset`, cutout `text`).
- **Shaped photos (`<clipPath>`)**: shape `adaptive` images to fit the subject — from subtle corner chamfers (`<path>`) and full-pill `<rect rx>` to `<circle>`/`<ellipse>`/arched `<path>`/parallel diagonal `<polygon>` or `--as-clip-path` — paired with `preserveAspectRatio="xMidYMid slice"` (or natural-ratio frame), companion `blockArc`/dashed `arc` rings, fine accent edge lines, or offset backplates (keep bitmap tone/duotone/blur treatment upstream in `image_treat.py`).
- **Editable text, paint, markers & effects**: nest non-positional `<tspan>` runs for color/bold, `text-decoration="underline|line-through"`, `baseline-shift="super|sub"`, `letter-spacing`, outlined (`stroke`) or picture-filled display text (`data-pptx-text-image-fill`, via `svg-effects.md`). Use linear/focal `<radialGradient>`, 54 preset patterns (`data-pptx-pattern`, `native-data-interface.md` §1), arrow/diamond/oval `marker-start`/`marker-end`, and one `softShadow` or zero-offset `glow` filter; use hero numerals, pull quotes, kickers, and takeaway lines freely (only recurring structural roles need lock rows).

### High-Craft Visual Toolkit & Spatial Moves

Vary macro-composition across slides rather than cloning one fixed top-header + boxed-card grid. Let titles migrate into quiet open halves, side columns, or photo scrims when a split-bleed, full-bleed hero, or center-radiating diagram owns the canvas; leave generous continuous negative space so the focal subject breathes.

**Photo vs concept visual gravity**: photo-led pages earn presence through `<clipPath>` silhouettes, edge bleeds, and calm open text. Concept, strategy, architecture, and process pages without a dominant photo earn the same editorial authority by building **one cohesive macro shape assembly** sharing a center, seam, or cutter (notched radial hub, `partition`-sliced pyramid/ring, ascending `cube` staircase, `blockArc` orbit, or spanning `chevron`/`rightArrow` spine) instead of lining up identical rectangular cards.

| Visual job | High-craft spatial & native move |
|---|---|
| Cover / dramatic focal claim | Full-bleed edge photo + directional scrim with floating title, or dark/theme-inverted reset leaving 40–60% contiguous open canvas |
| Dominant visual + takeaway | Edge-to-edge side/top photo bleed, or arched / diagonal `<clipPath>` photo beside an open bare-text column |
| Open claims & comparisons | Bare text on open canvas anchored by alignment, type contrast, small badge/icon (`<use data-icon>`), and fading gradient hairlines |
| Equal comparison | 50/50 dark-light bleed split, opposing `homePlate` signposts, diagonal `teardrop` spine, clean open columns with central divider, or native semantic table |
| Sequence / progression | Spanning gradient `rightArrow`, rising 3D `cube` steps, slanted `trapezoid` ramp, folded-gradient `parallelogram` ribbon, or `chevron` + `blockArc` S-ribbon over open columns |
| Core + surrounding forces | Circular/arched photo or central hub encircled by `blockArc` + dashed `arc` rings, rotated `teardrop` petals, or Boolean-notched radial wings (use `rightBrace` to collect into a summary column) |
| Depth without card clutter | Offset solid backplate or L-frame, faint tinted band + crisp 4px edge bar + full-pill chips (`rx = h/2`) or `round2SameRect` top tab, `oval` dot-endpoint dashed leaders, or dimensional light-dark-light gradients |
| Data & evidence | Native charts/tables, compact KPI rows pairing native `doughnut` rings + hero numerals + mini `area`/`line` sparklines on clean canvas or faint tint bands (`fill-opacity` 0.06–0.10), muted source footnotes |
| Display accent | Gradient-filled (`url(#…)`) or softly glowing display numerals/headlines (never body copy); color swatches rendered in the subject's true HEX |

### Everyday SVG `<defs>`, Shaped-Image & Compound-Shape Snippets

```xml
<defs>
  <filter id="softShadow" x="-15%" y="-20%" width="130%" height="150%">
    <feDropShadow dx="0" dy="6" stdDeviation="8" flood-color="#000000" flood-opacity="0.10"/>
  </filter>
  <linearGradient id="field" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0%" stop-color="#1A73E8"/><stop offset="100%" stop-color="#0D47A1"/>
  </linearGradient>
  <linearGradient id="scrim" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0%" stop-color="#1A1A2E" stop-opacity="0.85"/>
    <stop offset="55%" stop-color="#1A1A2E" stop-opacity="0.30"/>
    <stop offset="100%" stop-color="#1A1A2E" stop-opacity="0"/>
  </linearGradient>
  <clipPath id="archClip"><path d="M 80 620 L 80 260 A 180 180 0 0 1 440 260 L 440 620 Z"/></clipPath>
  <clipPath id="diagClip"><polygon points="0,0 760,0 640,720 0,720"/></clipPath>
</defs>
<image href="../images/hero.jpg" x="0" y="0" width="760" height="720" preserveAspectRatio="xMidYMid slice" clip-path="url(#diagClip)"/>
<text x="800" y="260" font-size="24" fill="#2E3230">Keep <tspan fill="#A84A32" font-weight="bold">key figures</tspan> editable in one frame.</text>
```

```bash
# Compound notched wings around one shared hub (more patterns in native-shape-authoring.md §2.2)
python3 ${SKILL_DIR}/scripts/shape_boolean_svg.py render-spec --input - <<'EOF'
{"shared":{"hub":{"type":"circle","cx":640,"cy":360,"r":116}},
 "items":[
  {"operation":"subtract","id":"wing-l","fill":"#1D4ED8","operands":[{"type":"rect","frame":[160,250,480,220],"rx":14},{"$ref":"hub"}]},
  {"operation":"subtract","id":"wing-r","fill":"#0F766E","operands":[{"type":"rect","frame":[640,250,480,220],"rx":14},{"$ref":"hub"}]}
 ]}
EOF
```

---

## 1. Effects & Motion at Authoring Time

Load [`svg-effects.md`](./svg-effects.md) for techniques beyond the everyday block (source/backdrop blur, blend modes, `<mask>`, and skew remain bake-required or native-alternative only).

When custom motion is active (explicit motion request, enabled Custom Animations outcome in §I, or existing `animations.json`), author consecutive Morph states and independently animated objects as compatible direct-root `<g id>` groups now (a §IX `Motion suggestion` never activates the custom stage by itself, yet authoring Morph candidates as compatible direct-root groups with partner ids recorded via `workflow_log.py` preserves continuity without touching `notes/total.md`). Effects, pairing, order, and timing are bound later in `animations.json` ([`animations.md`](./animations.md)).

---

## 2. Blueprint Intake

Default reads retained `design_spec.md` and `spec_lock.md`; Quick holds equivalent decisions as transient §2 anchors. Default pipeline mechanics (context validity, roster invariance, 5-page lock re-read, calibration, gate cadence) live in [`generate-pptx.md`](../workflows/generate-pptx.md) Step 6.

### 2.1 Execution Binding vs Realization

| Binds (plan-selected) | Executor-owned realization |
|---|---|
| Content, facts, `Relationships`, roster & `page_rhythm`, resource paths, structured-template routing keys, core fonts, palette/spacing anchors, icon-library/stroke anchors, crop policies, any `(binding)` field | Macro-composition, title placement, image silhouettes, carrier mix, compound geometry, spacing refinements, effects, and page-local icon picks |

Missing or unresolved required material stops execution and returns upstream — never search, generate, download, sync, or substitute assets at draw time. Planning sketches (§V, §IX `Composition`, §III motif direction, Chart/Table `family/key` references, §VIII `Image pattern`, Motion suggestions) are starting References adjusted freely without upstream edits unless labeled `(binding)`.

**Content fidelity**: keep the `Core message`, `Audience move`, and every claim, fact, number, proper name, qualifier, relationship, evidence, and literal quote intact. Executor may paraphrase, tighten repetition, reorder within a page, or shift between prose/points/labels when clarity improves, but never adds claims, drops facts, moves content across pages, or reads sources to add new content. Use quotation marks and first person only for wording sourced as a quote. Resolve every §IX `Fact ID` from `sources/*.facts.json` unchanged; label `Data class: scenario` visibly as `Scenario data` / `情景数据` (never attach a Fact ID); mark deck-added organizing groupings honestly (e.g. `整理` / `our reading`).

**Anchors & flexibility**:
- **One paragraph, one text frame**: one `<text>` per prose paragraph with positioned `<tspan>` line breaks ([`shared-standards-core.md`](./shared-standards-core.md) §4.2).
- **Icons**: any SVG under `<project_path>/icons/` is usable; `icons.inventory` indexes the synced pool without assigning pages; illustrated-icon slices stay under `images/` and follow `executor-image.md`.
- **Colors & spacing**: core palette and §V spacing set deck identity; derive tints, shades, alpha, gradients, and sparse local accents freely without lock edits.
- **Typography**: resolve `<role>_family` → `title_family` / `body_family` → legacy `font_family` (`title`/`subtitle`/chapter numerals use `title_family`; others use `body_family`). Keep structural text within `±2` px of its declared role anchor without downgrading main arguments into caption sizes. Non-structural display numerals, hero quotes, or callout badges may use page-fit sizes freely (occurrences beyond two emit an advisory warning only; no upstream lock stop). Mirror pages keep exact source typography.
- **Decorative lettering & math**: place approved lettering slices as images alongside native editable title/subtitle frames. Load [`native-formula.md`](./native-formula.md) only for structural math notation (exact LaTeX + preview).

### 2.2 Per-Page Craft Decisions

Resolve three decisions in active context before writing coordinates:

1. **Content, rhythm, and relationships**: read `Core message`, `Audience move`, `consumption_mode` (`text` standalone complete copy; `balanced` claim + evidence; `presentation` projection-scale focus + concise copy), `page_rhythm` (`anchor` structural cover/chapter/TOC/ending; `dense` information-rich; `breathing` single focus with generous open canvas), and `Relationships`. Keep prose where continuity carries argument and use bullets only for genuinely parallel items. Never omit required content when notes are disabled; keep confirmed/user-authored titles intact even when the mode favors assertions; if §IX omits `Relationships`, repair §IX rather than inventing a relationship at draw time. If geometry must carry a qualitative relationship (`order`, `link`, `parent`, `membership`, `contrast`, `overlap`), apply [`executor-structure.md`](./executor-structure.md) and [`topology-assembly.md`](./topology-assembly.md). Surface `warning: P<NN> has no communication move` or `warning: P<NN> content texture conflicts with consumption_mode <value>` only on genuine outline defects; missing `page_rhythm` defaults to `dense` with one warning.
2. **Page-scale composition and hero visual**: choose the dominant visual anchor first — full-bleed split, non-rectangular `<clipPath>` photo silhouette (`circle`, arch, diagonal wedge, pill) + arc/frame, compound native preset / Boolean skeleton (`native-shape-authoring.md` §2.1), native chart/table, or open typography with generous negative space. Treat the title as part of the composition (migrating into quiet open halves, side columns, or photo scrims when stronger) and vary spatial structure and dark/light polarity across consecutive slides, adapting any adopted cross-page motif by page role. Apply [`executor-image.md`](./executor-image.md) §1 on image pages.
3. **Native materialization and bounds**: draw with the full native toolkit (`preset_shape_svg.py` with solid/gradient/pattern/dash paints, `shape_boolean_svg.py render-spec --input -`, `<clipPath>` shaped imagery, gradients/shadows/icons). Write text first, estimate width from the pre-P01 calibration table, and size each root `<g id>`'s `data-pptx-bounds` to fit with non-colliding text (§3).

---

## 3. Technical Contract & Checkpoints

- **Element grouping & bounds**: wrap each logical Slide-local unit in a descriptive page-unique top-level `<g id>` with root-coordinate `data-pptx-bounds="x y width height"` covering all children (untransformed line height spans `y − 0.85 × font_size` to `y + 0.35 × font_size`) without stretching visible card boxes just to reach page margins. Standalone helper-authored presets stay top-level with `data-pptx-frame` and no bounds; root background images and full-canvas scrims/decorations take a stable `id` + `data-pptx-role="background"` / `"decoration"`. **Layered graphic freedom**: root groups may overlap bounding boxes freely for layered photos, offset backplates, concentric rings, and diagonal/circular assemblies while visible text stays non-colliding across modules ([`shared-standards-core.md`](./shared-standards-core.md) §4.3).
- **Width estimation**: calibrate roles once before P01 (`text_measure.py calibrate`) and estimate per line (`CJK ÷ CJK_rate + other ÷ Latin_rate`, × 100, keeping ~5% headroom; CAPS/DIGITS use their own rates). Never trim facts to satisfy an estimate — expand into free space, reflow, or switch texture first.
- **Main-agent ownership**: the main agent hand-writes every page SVG (never sub-agents or slide-writing scripts, except Image to PPTX OCR text layers). `preset_shape_svg.py` and `shape_boolean_svg.py` print fragments to stdout for manual insertion; never redirect helper output into `svg_output/`.
- **Native charts/tables**: embed one plot-area marker per value-driven chart ([`executor-chart.md`](./executor-chart.md)), write `<object-key>=yes` markers + inline JSON atomically ([`native-data-interface.md`](./native-data-interface.md)), and run `stamp_native_fallbacks.py <page>.svg --write` after any edit inside the marker group.
- **Gate discipline**: follow the route's early/final checker cadence (`generate-pptx.md` Step 6 / `quick-generate.md` §3–4); fix all errors + selected warnings in one consolidated repair pass and verify once; never `cat` a passing JSON report.
- **Final delivery coherence review**: scan `[CARRIERS]` after the final checker passes as an objective diagnostic (counts are never quotas, and unused capabilities need no apology). Repair only real delivery contradictions (missing/shrunken hero image, planned chart/table replaced by prose, crude hand paths where a preset/Boolean belongs, or unrelated slides collapsed into one monotonous identical top-header + rectangular-box grid), then rerun the final checker once.

### 3.0 Native Shape Selection

Choose the contour from [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) by page job before syntax (`<rect>` / `<circle>` / `<ellipse>` / `<line>` map natively as primitives; every other stock contour comes from `preset_shape_svg.py` — batch multiple presets per page via `render-batch --input -`; merged/notched/fragmented contours come from `shape_boolean_svg.py render-spec --input -`; freeform `<path>`/`<polygon>` is last). Never hand-write or hand-edit helper-owned preset metadata or registry paths — rerun the helper if geometry, paint, or filter changes. Full helper contract, compound patterns, and dimensional modelling techniques: [`native-shape-authoring.md`](./native-shape-authoring.md).

**SVG naming**: `<index>_<page_name>.svg` with uniform zero-padded width (`01_cover.svg` … `12_end.svg`), matching deck language and page title.

---

## 4. Icon Usage

Use any SVG prepared under `<project_path>/icons/<lib>/` via exact case-sensitive `library/name` ([icon README](../templates/icons/README.md)):

```xml
<use data-icon="chunk-filled/home" x="100" y="200" width="48" height="48" fill="#005587"/>
<use data-icon="tabler-outline/home" x="100" y="200" width="48" height="48" fill="#005587" stroke-width="2"/>
```

Also available: `phosphor-duotone/<name>` (layered two-tone), `tabler-filled/<name>`, and `simple-icons/<brand>` (real brand logos). Always set `fill="#HEX"` (never `stroke` or `fill="none"`); `tabler-outline` accepts `stroke-width` `1.5 | 2 | 3` (`spec_lock.md icons.stroke_width`). Missing local icon returns upstream to `icon_sync.py` (keyword search: `icon_sync.py search <keyword> --library <lib>`) — never invent or fall back globally.

---

## 5. Font Usage

Resolve stacks from `spec_lock.md` (Quick: §2 anchor): put the common stack on root `<svg>`, omit matching descendants, and override at the nearest `<g>`, `<text>`, or `<tspan>`. Every `font-family` stack names faces installed or approved on the delivery target ([`shared-standards-core.md`](./shared-standards-core.md) §4.1; export uses the first Latin face and first CJK face). Missing `typography.font_family` stops and returns upstream.

---

## 6. Completion and Export (Default only)

After every page passes the final checker, load [`executor-notes.md`](./executor-notes.md) when Speaker Notes is enabled in `design_spec.md §I`, then proceed to conditional motion handling and [`generate-pptx.md`](../workflows/generate-pptx.md) Step 7.
