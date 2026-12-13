# Executor Flat and Shared Core

Always-loaded Executor authority for flat SVG page authoring, shared by Default and Quick. Executor builds the finished pages on the plan's structure: it receives the blueprint (§2), owns every decision judged on the canvas — carrier mix, geometry, composition, hierarchy, treatment — and draws from the expression vocabulary in the Page Expression Core. Items marked `Default only` bind to the persisted Design Spec / `spec_lock.md`. Quick applies the same craft to the transient anchors from [`quick-generate.md`](../workflows/profiles/quick-generate.md) §2; its own pacing, single final checker, and export replace the Default gates and §6.

**Conditional branch routing**: evaluate every trigger once over the whole roster before P01 (Default: §IX; Quick: the frozen transient roster). Read the triggered modules then, in one batch, so that reading stays out of the page loop. A page that reaches a capability the sweep did not foresee reads its module at that moment, before that page's first SVG line.

| Trigger | Load |
|---|---|
| `pptx_structure.mode: structured` | [`executor-structured.md`](./executor-structured.md) |
| Any selected Chart/Table `family/key` reference, or a legacy `page_charts` row that resolves to a live Chart/Table SVG | [`executor-visualization.md`](./executor-visualization.md), then the resolver-returned Chart/Table branch |
| Any value-driven geometry, including a chart-family reference, mini chart, sparkline, inset, or small multiple | [`executor-chart.md`](./executor-chart.md) |
| Any semantic cell grid, including a table-family reference | [`executor-table.md`](./executor-table.md) |
| A page uses a preset pattern fill, or an independent Chart/Table object is resolved as `<object-key>=yes` | [`native-data-interface.md`](./native-data-interface.md) before emitting the pattern or replacement metadata |
| The per-page topology decision is `yes` for the first time | [`executor-structure.md`](./executor-structure.md) + [`topology-assembly.md`](./topology-assembly.md) |
| A page's contour reaches beyond rectangle, rounded rectangle, circle, ellipse, and line — an inflected carrier (snipped or one-sided rounded rectangle, plaque, bevel, polygon, pie / arc / donut, frame, corner, folded corner, trapezoid, parallelogram) as much as a relationship symbol (block arrow, chevron, callout, flowchart node, banner, star, bracket, connector) — or needs a Boolean / freeform decision | [`native-shape-authoring.md`](./native-shape-authoring.md), read completely (the preset vocabulary is already resident) |
| A page's visual job reaches beyond the everyday block below — faux glass, constructed styles (hand-drawn, ink, riso, pixel, halftone, paper-cut, facets, gradient ribbon), gradient stroke, text picture/texture fill, gauge / sunburst / explicit arc geometry, freeform curves, transforms beyond rotate, or an unsupported effect needing a native-safe alternative | [`svg-effects.md`](./svg-effects.md) |
| Any image | [`executor-image.md`](./executor-image.md) + [`image-layout-spec.md`](./image-layout-spec.md) + [`image-layout-patterns.md`](./image-layout-patterns.md) + [`svg-image-embedding.md`](./svg-image-embedding.md) |
| Structural notation — a fraction, radical, n-ary operator, matrix, or delimiter pair (flat arithmetic, percentages, and `O(n log n)`-style tokens stay ordinary text) | [`native-formula.md`](./native-formula.md) |
| Any external or same-deck click hyperlink | [`native-hyperlinks.md`](./native-hyperlinks.md) |
| Any placed image is `Status: Sourced` or its filename has an `image_sources.json` record | [`executor-web-image.md`](./executor-web-image.md), after `executor-image.md` |
| Effective Speaker Notes outcome is enabled after all SVG pages pass | [`executor-notes.md`](./executor-notes.md) |

**Branch evaluation reads the information model**: evaluate branches from each object's actual information model, not only from a Chart/Table reference. A catalog family selects construction guidance, never native readiness. Page-local qualitative geometry never implies `pptx_structure.mode: structured`.

**Mode and visual-style files**: the narrative skeleton and aesthetic come from the confirmed mode / visual-style values (Default: the lock; Quick: the active context). A value naming a catalog preset reads that one file. A `custom` with `*_references` reads only those files (one basis under its behavior, or several by their stated contributions). A `custom` without references reads no catalog file and follows its behavior prose alone. The planning indexes are never reopened. [`shared-standards-core.md`](./shared-standards-core.md) supplies the technical boundary and the fallback visual-quality and leading defaults.

**Hard rule — Shape-first page authority**: every visible object of the exported slide exists in the final page SVG or is explicitly referenced by it. Templates and `spec_lock.md` guide construction and never supply content at export. Optional native Chart/Table metadata belongs to an independently selected object and never replaces the visible fallback ([`native-data-interface.md`](./native-data-interface.md)). A native formula marker keeps a matching SVG preview that export alone replaces ([`native-formula.md`](./native-formula.md)).

**Hard rule — flat PowerPoint structure**: free-design, brand-only, Style-only, and `template_reuse_scope: style` projects use `pptx_structure.mode: flat`: no root Master/Layout identity, `data-pptx-layer`, or `data-pptx-placeholder`; every object Slide-local; the root declares exactly one `data-pptx-page-role` (`cover` / `toc` / `section` / `content` / `ending`). Add `data-pptx-role` only to page-frame objects whose package, page-number, or animation behavior no specialized marker expresses, with a stable unique `id` ([`semantic-svg.md`](./semantic-svg.md)).

**Style workspace under flat structure**: a Style supplies direction, rhythm, and expression defaults without prototypes. Its identity-adjacent defaults yield to the final Brand/Deck identity and the lock. Beside Layout/Deck it changes only method.

**Hard rule — supported PPTX route**: `svg_output/` through the project converter is the only generated-PPTX path. `svg_final/` is an optional preview, and PowerPoint's manual Convert-to-Shape is not an authoring target ([`shared-standards-core.md`](./shared-standards-core.md) §4.2). Speaker notes, animations, transitions, narration, and native-PPTX workflows keep their own artifacts.

---

## Page Expression Core

Read this before §1: the expression vocabulary every page draws from — what exists, recalled here so it is available at the moment a page is composed. The contracts below bound how it is written, not whether it is available; the full manuals load on their routing triggers.

**Capability — typographic feature elements**: beyond the structural roles fixed by `typography` anchors, a page may carry a lead-in sentence, an inline emphasis run, a pull quote, a kicker, a hero number, or a takeaway line — each with its own page-fit display size and treatment (only a recurring structural role needs a named lock row).

**Capability — inline emphasis is one editable frame**: a `<text>` paragraph may nest non-positional `<tspan>` runs with their own `fill`, `font-weight`, or `font-size`. Export emits one DrawingML run per styled segment inside the same editable frame. Positioned line-break `<tspan>` children may themselves contain inline runs.

```xml
<text x="72" y="300" font-size="24" fill="#2E3230">腐朽但仍可加固接续的<tspan fill="#9E2B25" font-weight="bold">千年木梁，不做整体更换</tspan>；风化的古墙，只做防风化微创处理。</text>
```

**Capability — native contour & Boolean tools**: beyond rectangle, rounded rectangle, circle, ellipse, and line, the full 187-shape Office vocabulary stays natively editable in PowerPoint through `preset_shape_svg.py` (now accepting solid HEX, local `url(#id)` gradient/pattern fills, gradient strokes, `stroke-dasharray`, and shadows/glows) — carrier and field shapes (`blockArc`, `arc`, `donut`, `pie`, `cube`, `teardrop`, `halfFrame`, `corner`, `trapezoid`, `parallelogram`, `snip1Rect`, `plaque`, `bevel`, polygons), block arrows and chevrons, flowchart symbols, callouts, brackets, stars, banners, and bent/curved connectors. Custom merged, notched, cutout, or fragmented silhouettes come in one command from `shape_boolean_svg.py render-spec --input -` (accepting inline JSON or batch arrays of rects, circles, polygons, paths, presets, or text outlines). [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) lists all 187 names; §3.0 covers encoding.

**Reference — visual craft toolkit (what makes slides look human-designed, not boxed AI grids)**:

| Device | Typical job | Realization |
|---|---|---|
| Open typographic group | Claims, comparisons, or evidence with real breathing room | Bare text directly on canvas anchored by alignment, type contrast, small badge/icon, and fading hairline |
| Shaped photo (`<clipPath>`) | Break monotonous rectangular photo boxes on adaptive imagery | Circle, oval, architectural arch (`<path>`), diagonal/chamfered wedge (`<polygon>`), or rounded pill clip on `<image>` — pair with `blockArc`/dashed `arc` ring or offset frame |
| Full-bleed image + migrating title | Cover, chapter reset, dramatic visual case study | Edge-to-edge full-bleed or half-canvas `slice` photo + directional scrim; title moves into the open half or quiet sky |
| Compound native geometry | Pure-vector macro skeletons (staircases, rings, ribbons, hubs) | Rising `cube` progression, segmented `blockArc`/dashed `arc` ring, rotated `teardrop`/`pie` hub, spanning gradient `rightArrow`, offset solid backplate/L-frame, or Boolean `subtract`/`fragment` panels |
| Gradient field or band | Cover/chapter ground, focal zone, subtle depth | `<linearGradient>` / `<radialGradient>` in 2–3 stops of the deck palette (or light-dark-light for dimensional surfaces) |
| Floating panel or card | One elevated module, quote, or key comparison | `<rect rx>` in `secondary_bg` or white overlapping a photo/color band; soft shadow when floating above contrast |
| Icon with label | Feature markers, step cues, category anchors | `<use data-icon>` at 32–48 px in accent or primary role |
| Numbered badge or oversized numeral | Ordered steps, ranked items, chapter anchors | `<circle>` + centered number, or giant low-contrast numeral grounding an open section |
| Color / material swatch | Named color, material, or specimen | `<circle>` / `<rect>` filled with the subject's own value + label |
| KPI / focal callout | Hero number + concise context | Oversized hero numeral directly on canvas or light tint band + crisp annotation |
| Quote or takeaway band | One-sentence thesis or editorial pull quote | Oversized quotation mark, accent rule, or faint tint band (`fill-opacity` 0.06–0.10) |
| Timeline, process, or decision flow | Ordered stages, branches, cycles | Spanning gradient arrow, `chevron` + `blockArc` ribbon, flowchart presets, or clean baseline `<line>` with ticks |
| Display text with gradient or glow | Hero number, cover word, or chapter numeral | Text `fill="url(#…)"` or `filter="url(#titleGlow)"` on display text only ([`svg-effects.md`](./svg-effects.md) §6.7 / §6.4) |
| Duotone / atmospheric photo layer | Photo harmonized into the deck palette | Directional wash gradient over the picture, or a prepared `image_treat.py` derivative ([`svg-effects.md`](./svg-effects.md) §6.5) |

**Reference — composition starting points (let the page's hero visual and information weight decide; no fixed top header required)**: on 16:9 (1280×720), 4:3 (1024×768), and A4 (1240×1754), vary macro-structure across slides instead of cloning one top-header + rectangular-box skeleton. Let titles migrate into quiet open halves, right/left columns, or photo scrims when a split-bleed, full-bleed hero, or center-radiating diagram owns the canvas; keep margins generous so continuous negative space frames the focal subject.

| Content relationship | High-craft spatial move |
|---|---|
| One focal claim or visual | Full-bleed edge photo + scrim with floating title, or single centered/asymmetric column leaving 40–60% contiguous open canvas |
| Equal comparison | 50/50 dark-light bleed split, symmetric open columns with a central hairline, or clean matrix |
| Dominant evidence + takeaway | Edge-to-edge side/top photo bleed or diagonal/arched `<clipPath>` hero beside an open bare-text takeaway column |
| Parallel sequence | Open borderless columns united by a spanning gradient `rightArrow` / ribbon, rising `cube` steps, or `chevron` strip |
| Core + surrounding forces | Center-radiating hub: circular/arched photo encircled by `blockArc` + dashed `arc` rings, rotated `teardrop` petals, or Boolean-notched radial wings |
| Multi-layer narrative | Offset solid backplate or L-frame behind a shaped photo or white text plate overlapping a dark/colored band |

**Reference — page-level recipes (back to front; omit every layer without a job)**. Full stacks and stops: [`svg-effects.md`](./svg-effects.md) §6.13.

| Page | Layers back to front |
|---|---|
| Cover | hero field → optional scrim/wash → purposeful opening/contour → native title |
| Divider | image band or quiet field → restrained wash → recurring geometry → number/title |
| Text-led explanation | quiet field → recurring material/contour → native hierarchy → local emphasis |
| Process / system | context field → native relation lines → nodes/labels → optional state/direction focus |
| Evidence / metric | context field → local contrast → native leaders/labels/metric → optional focus/elevation |
| Comparison | matched planes → shared wash/divider → matched labels → one difference marker |
| Closing | receded field → echoed contour/gradient → native action → raised accent |
| Cross-page motif | reuse contour, gradient direction, line language, texture, or light logic; vary scale, crop, position by page job |

**Reference — image composition families (any image page)**: `P1` single visual (side, band, inset, hero), `P2` image as canvas with native overlay, `P3` multi-visual (grid, collage, sequence, compare); modifiers `M1` reveal / crop / registration, `M2` tone / focus / contrast (scrim, wash, vignette, spotlight), `M3` framing / placement / depth; prepared-asset `A` treatments and cross-page `C` continuity. Catalog and situation router: [`image-layout-patterns.md`](./image-layout-patterns.md); integration decision: [`executor-image.md`](./executor-image.md).

**Reference — visual job router (recall; the full table is [`svg-effects.md`](./svg-effects.md) §6.1)**:

| Visual job | Candidate device |
|---|---|
| Missing direction, continuous value, or center focus | gradient or channel alpha |
| Unclear elevation or boundary | one-light shadow, restrained glow, or hairline |
| Copy and image not integrating | scrim, fade, wash, vignette, spotlight, or faux glass |
| Unclear relationship state | dash for draft/optional, marker for direction, gradient stroke for flow, frame/contour for boundary |
| A load-bearing figure lost in a scan | inline emphasis run |
| Display text needing silhouette or material | outline, gradient, picture/texture fill, tracking, glow |
| A style asking for hand, print, pixel, facets, layers, or ribbon | the matching constructed recipe |
| An unmatched silhouette, radial hierarchy, or gauge | freeform, explicit arc/sector, or calculated arrowhead |

**Reference — everyday effects and visual craft (self-contained; rarer techniques in [`svg-effects.md`](./svg-effects.md))**:

- **Color & contrast**: keep body text contrast ≥ 4.5:1; use dark or theme-inverted slides on covers, dividers, and dramatic focal pages for visual polarity; concentrate accent color on the focal number, key phrase, or visual anchor so the eye knows where to land first.
- **Depth & restraint**: create depth through scale contrast, overlap, flat vs lifted contrast, and open negative space. Use one subtle light direction (`dx="0"`, `dy="4"`–`"8"`, resting `flood-opacity` 0.06–0.12) on genuinely elevated panels over photos or colored fields; on dark fields prefer a subtle light hairline or soft glow over a dark shadow.
- **Image integration & non-rectangular clips**: integrate photos into the canvas with directional scrims (`0.85 → 0.30 → 0`), brand washes, or native `<clipPath>` shapes (`<circle>`, `<ellipse>`, `<rect rx>`, arched `<path>`, or diagonal `<polygon>`) on `adaptive` images — pair shaped photos with concentric `blockArc` / dashed `arc` rings or offset backplates rather than wrapping every image in a plain hairline box.
- **Inline emphasis**: bold primary/accent `<tspan>` runs highlight key numbers, contrasts, and core phrases inside one editable text frame.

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
<rect x="60" y="60" width="400" height="240" rx="12" fill="#FFFFFF" filter="url(#softShadow)"/>
```

---

## 1. Effect Capability Discovery

**Reference — effects beyond the everyday block**: [`svg-effects.md`](./svg-effects.md) §6.1 recalls candidates by visual job and §6.13 offers coordinated recipes. When page-specific motion is active, read [`animations.md`](./animations.md) §§3–4 before drawing its units.

**Hard rule — discovery does not expand compatibility**: follow `svg-effects.md` syntax and fallbacks. Source/backdrop blur, blend mode, `<mask>` / per-pixel masking, dense texture, and skew stay baked or alternative-only.

**Motion at authoring time**: author consecutive visible states of a continuous action as compatible direct-root groups for Morph; when in-slide motion is active, also keep independently changing units (emphasis, path, exit) and any separate click source addressable as Slide-local root groups. Bind effects, pair keys, and timing later in `animations.json`.

| Motion endpoints | Rule |
|---|---|
| Activation | Effects and transitions need an explicit motion instruction, an enabled Custom Animations outcome, or an existing `animations.json`; a §IX Motion suggestion activates none, yet its Morph candidates are authored as compatible direct-root groups with recorded partner ids |
| Missing state | A deck exported without both states cannot gain the motion by a flag |
| Extra page | Adding a page is a §IX roster change and returns to Strategist |
| Endpoint id | Fix the first endpoint's direct-root `<g id>` when that page is drawn and record the intended partner id with `workflow_log.py` (never in `notes/total.md`, which is read verbatim by TTS); the next page reuses it, so no endpoint is renamed after both pages exist (a rename reruns the gate) |

---

## 2. Blueprint Intake

Executor receives the plan and builds on it: Default reads the retained `design_spec.md` and `spec_lock.md`; Quick holds the same decisions as transient §2 anchors. The plan owns what must be true about every page — content, `Relationships`, roster, rhythm, resources, identity; Executor owns how it looks. Pipeline mechanics of the Default run — context validity and rereads, roster invariance, the five-page lock re-read, recovery from a missing artifact, the pre-P01 parameter confirmation, and the gate cadence — are [`generate-pptx.md`](../workflows/generate-pptx.md) Step 6.

### 2.1 Execution context and binding

> Quick has no Design Spec or lock: apply the binding, Reference, content-vs-expression, and anchor rules here, and the §2.2 chain, to its transient §2 anchors.

**Hard rule — binding selection vs realization**:

| Binds (plan-selected) | Realization (Executor-owned) |
|---|---|
| Content and `Relationships`; roster and `page_rhythm`; resource paths; structured-template routing keys; core fonts; palette and spacing anchors; icon-library/stroke anchors; crop boundaries; any field labeled `(binding)` | The carrier mix, geometry, composition, and which prepared icon serves a page, plus the sparse local garnish allowed below |

Missing or unresolved material stops execution and returns upstream. Never search, generate, download, sync, invent, or substitute it.

**Reference — planning sketches are adjusted freely**: §V and the §IX `Composition` line, cover/closing composition, capability recommendations, §III motif direction, Chart/Table `family/key` references, §VIII image-layout patterns, and Motion suggestions are starting sketches. Adjust or replace each for the page's purpose, with no upstream repair or stated reason; they carry no binding semantics. A `(binding)` field is followed literally. Executor owns final carrier choice, page-scale composition, information-preserving visualization, geometry, spacing, coordinates, native construction, and effects.

**Hard rule — content vs expression**: §IX owns each page's semantic content — complete preferred wording and block texture at `complete` depth, a short block list at `brief`. Its wording is not verbatim unless marked literal.

| Executor may | Executor never |
|---|---|
| Paraphrase, condense repetition, regroup or reorder within the page, and switch among prose, bullets, keywords, labels, or visual annotation when fit or readability benefits | Add a claim, move content across pages, or drop information to fit a layout |
| Use named lock roles literally where they apply, apply an optional `Template Application`, and choose page-local values from the Design Spec, style, content, and composition | Force every object into a lock row |
| Read sources to resolve listed `Fact IDs` or verify required claims, quotes, names, or data | Read sources to add content |

The result stays information-equivalent: the `Core message`, `Audience move`, and every claim, fact, value, proper name, qualifier, relationship, evidence, and literal requirement survive. Quotation marks and first person only for wording the source itself gives as a quote; reported speech stays reported. Return an unfit or underspecified block for Design Spec repair.

**Hard rule — one paragraph, one text frame**: one `<text>` per prose paragraph with positioned `<tspan>` line breaks, never sibling `<text>` elements ([`shared-standards-core.md`](./shared-standards-core.md) §4.2). Start from its leading ranges, then adjust for typeface, reading distance, explicit requirements, and locked style.

**Execution anchors and contextual values**:

- **Icons**: any SVG prepared under `<project_path>/icons/` is usable. `icons.library` records the primary bundled style; `icons.inventory` indexes the synced pool without assigning icons to pages or limiting other project-local assets; `simple-icons` entries are real brand marks, not a library. Illustrated icons are transparent slices under `images/` and follow [`executor-image.md`](./executor-image.md) — never moved into `icons/`, added to the inventory, or rendered through `<use data-icon>`.
- **Colors**: core roles keep their meaning. Derive tints, shades, alpha, gradients, and effects; preserve natural asset colors; use sparse page-local accents that never become a competing or recurring palette.
- **Spacing**: §V anchors (page margin, block gap, column gutter, corner radius, body leading) are deck-wide identity. Depart only for a page job, never to make content fit.
- **Families**: resolve by role — exact `<role>_family`, then `title_family` / `body_family`, then legacy `font_family`; never flatten a declared override. A role with no `<role>_family` of its own uses `body_family`; `title`, `subtitle`, and chapter-numeral roles use `title_family`. A sparse export-safe accent family may style short non-structural display or ornament only; recurrence needs upstream selection.
- **Sizes**: map structural text (titles, body, captions) to their declared role anchor within `±2` px (unitless, ≤2 decimals) without downgrading main arguments into caption sizes. Non-structural display numerals, hero quotes, or callout badges may use page-fit display sizes freely (occurrences beyond two emit an advisory review warning only and require no upstream lock roundtrip). Mirror pages keep exact source typography.
- **Prepared decorative lettering**: place the approved AI/slice file as an image and keep the editable title/subtitle in separate native frames. Never rebuild it from glyph copies or WordArt, and never invent a missing asset when the plan kept the wording native.
- **Images and math**: images reference only files listed under `images`. Math loads [`native-formula.md`](./native-formula.md): simple notation stays text, one-line structural prose goes inline only when its native height fits the reserved row, matrices and multiline or vertically expanding math go block; exact LaTeX plus preview, never an image.

### 2.2 Per-page craft decisions

For each page, resolve three decisions in active context before writing coordinates (no extra artifact or rereading already-loaded modules):

1. **Content, rhythm, and relationships**: read `Core message`, `Audience move`, `consumption_mode` (`text` standalone complete copy; `balanced` claim + evidence with notes adding transitions; `presentation` one projection-scale focus + concise copy), `page_rhythm` (`anchor` cover/chapter/TOC/ending; `dense` information-rich; `breathing` single focus with generous open canvas), and `Relationships`. Keep prose where continuity carries argument and use bullets only for genuinely parallel items. Never omit required content when notes are disabled; keep confirmed/user-authored titles intact even when the mode favors assertions; if §IX omits `Relationships`, repair §IX rather than inventing a relationship at draw time. If geometry must carry a qualitative relationship (`order`, `link`, `parent`, `membership`, `contrast`, `overlap`), apply [`executor-structure.md`](./executor-structure.md) and [`topology-assembly.md`](./topology-assembly.md) (`topology=yes`). Surface `warning: P<NN> has no communication move` or `warning: P<NN> content texture conflicts with consumption_mode <value>` only when an outline defect genuinely occurs; missing `page_rhythm` defaults to `dense` with one warning.
2. **Page-scale composition and hero visual**: decide the dominant visual anchor first — a full-bleed edge split, a non-rectangular `<clipPath>` photo silhouette (`circle`, arch, diagonal wedge, pill) with companion arc/frame, a compound native shape or Boolean skeleton (`native-shape-authoring.md` §2.1), a native chart/table, or open typography with generous negative space. Treat the page title as part of this composition (moving into quiet open halves, side columns, or photo scrims when stronger) rather than defaulting to a fixed top header + rectangular box grid; vary spatial structure and dark/light polarity across consecutive slides, adapting any planned cross-page motif by page role. On image pages apply [`executor-image.md`](./executor-image.md) §1 in this same pass.
3. **Native materialization and bounds**: draw with the full native toolkit (`preset_shape_svg.py` with solid/gradient/pattern/dash paints, `shape_boolean_svg.py render-spec --input -` for merged/notched/fragmented contours, `<clipPath>` for shaped adaptive photos, gradients/shadows/icons). Write the text first, estimate width from the pre-P01 calibration table, and size each root `<g id>`'s `data-pptx-bounds` to fit its children with clean non-colliding text (§3 Technical contract).

---

## 3. Execution Guidelines

**Per-page composition craft** (the decision order is §2.2; the vocabulary is the Page Expression Core):

- **Ordinary carriers stay ordinary**: cards, icon-and-label rows, color swatches, soft shadows, and gradient fields are everyday carriers. Use them whenever content groups, compares, enumerates, or names a color, material, or sample, with one shared treatment for peers; reach for a device by page job and let the locked style set its treatment. When the subject is a color or material, draw it: a swatch is content, its value comes from the source, and it needs no lock row.
- **Reference — semantic geometry over preset stacks**: for ascending, converging, breaking-through, or stacking relationships, compose faithful primitives and exact presets as one geometry system; a Boolean only when the contour must merge, open, or fragment; one page-specific path only when neither works.
- **Inherited containers**: keep meaningful template frames and restyle radius, fill, stroke, and depth from the Design Spec and lock. Chart/Table reference adaptation belongs to [`executor-visualization.md`](./executor-visualization.md); preview effects never override project styling.
- **Fact provenance**: resolve each §IX `Fact ID` from `sources/*.facts.json` and keep the value unchanged. Render a compact source footnote (name + short URL/domain) when space permits and state attribution naturally in enabled notes. For `Data class: scenario`, place a visible localized `Scenario data` / `情景数据` label beside the KPI/chart and say in notes that it is illustrative. Never attach a fact ID to scenario data or let an unlabeled invented KPI look factual. An organizing framework, grouping, or label the source does not state is the deck's reading: say so on the page (e.g. `整理` / `our reading`) or in enabled notes, never presented as the source's structure.

**Technical contract (the exporter's needs; the complete SVG boundary is [`shared-standards-core.md`](./shared-standards-core.md))**:

- **Element grouping (Mandatory)**: wrap each logical Slide-local body unit in a descriptive, page-unique top-level `<g id>` with root-coordinate `data-pptx-bounds="x y width height"`. A helper-authored preset atom stays top-level with `data-pptx-frame` and no bounds; nested groups need none. Give a root background image or full-canvas scrim/decoration rectangle a stable `id` plus `data-pptx-role="background"` / `"decoration"` instead of a wrapper. Thresholds, exemptions, and the Morph staging marker: [`shared-standards-core.md`](./shared-standards-core.md) §4.3.
- **Reference — nested edit groups**: a top-level group may contain descriptive nested `<g>` groups for meaningful subunits; they need no bounds and create no animation step, with no default depth or quota.
- **Default — bounds protect text fit without blocking graphic layering (may skip when no text is estimable)**: give each `data-pptx-bounds` zone comfortable headroom around its children without stretching visible card rects merely to reach page edges. Root groups may overlap bounding boxes freely for layered photos, offset backplates, radial rings, and diagonal/circular assemblies while keeping visible text non-colliding across root modules. A group's bounds are the union of its children's geometry — text lines, preset frames, image frames, line stroke half-width — plus margin. An untransformed line spans `y − 0.85 × font_size` to `y + 0.35 × font_size`, so a zone's top sits at or above the first baseline − 0.85 × size and its bottom at or below the last baseline + 0.35 × size. Write the sentence first, then fit the zone to it; recompute bounds after any font-size, line-count, or child-geometry change.
- **Width estimation**: width is estimated, never measured per page. The route calibrates every role once before P01 (Default Step 6, Quick §3) and keeps a per-role chars-per-100-px table in context; size each zone as characters ÷ that rate × 100; a line mixing CJK with Latin words or digits adds the two parts, CJK chars ÷ CJK rate + other chars ÷ Latin rate (acronyms and uppercase words use the CAPS rate, numbers the DIGITS rate; the rates are sample averages while the checker measures real glyphs, so keep about 5% below the bounds width; a line rewritten after calibration — an expanded title, a longer label — is re-estimated the same way, the outline column covers planned wording only). Never trim wording to satisfy an estimate. When text does not fit, expand a zone with unused space first, then reflow or switch texture (prose → points) before dropping a qualifier; larger bounds never repair off-canvas text.
- **Spec adherence**: binding color, canvas, typography, identity, resource, and template anchors hold; layout and other References apply under §2.1 without becoming locks.
- **Template structure**: inherit the native framework only for `template_reuse_scope: mirror|layout`; `style` uses the flat route.
- **Main-agent ownership**: the current main agent hand-writes every page SVG — never a sub-agent, and never a generator that writes slide files (except Image to PPTX text layers) — because pages share upstream context. `preset_shape_svg.py` and `shape_boolean_svg.py` print fragments only after the agent has chosen role, operands, paint, and z-order. Resource, inspection, checker, verification, and export tools are unrestricted.

**Checkpoints**:

- **Phased generation** (recommended):
  1. **Visual Construction Phase**: generate all pages sequentially, applying every triggered branch while drawing. **MUST embed one object-scoped plot-area marker** per §IX-named or Quick-promoted value-driven chart object ([`executor-chart.md`](./executor-chart.md) §2); calibration follows in [`verify-charts`](../workflows/stages/verify-charts.md). Write every `<object-key>=yes` native marker plus JSON metadata atomically ([`native-data-interface.md`](./native-data-interface.md) §2) and stamp its baseline before the page's gate — `python3 ${SKILL_DIR}/scripts/stamp_native_fallbacks.py <project_path>/svg_output/<page>.svg --write`, rerun after any visible edit inside the marker group, a `compact_svg_styles.py --inplace` rewrite included. **Reach for native presets and Booleans** per §3.0 as you draw: batch several presets on one page through `preset_shape_svg.py render-batch --input -` (accepting solid HEX, `url(#id)` gradient/pattern paint, `stroke-dasharray`, and §6.4 shadows/glows), and compute merged/notched/fragmented contours in one call through `shape_boolean_svg.py render-spec --input -`.
  2. **Quality gates**: the gate points and their commands are the route's — [`generate-pptx.md`](../workflows/generate-pptx.md) Step 6 or [`quick-generate.md`](../workflows/profiles/quick-generate.md) §3–4. The repair discipline at every gate is the same: run the checker unfiltered, review the complete issue set, fix every error plus the selected warnings in one consolidated pass, verify once. Never check between individual fixes, never `cat` a passing report, never defer errors past `finalize_svg.py` (it rewrites SVG and masks violations). Every `warning` is advisory.
  3. **Logic Construction Phase (conditional)**: after the gates pass, generate speaker notes for narrative continuity only when the effective Speaker Notes outcome is enabled.

- **Final delivery coherence review**: after the final checker passes, scan its `[CARRIERS]` summary as an objective diagnostic (counts are never quotas, and unused capabilities need no apology). Repair only real delivery contradictions, then rerun the final checker once:

  | Contradiction | Repair |
  |---|---|
  | A planned hero image or required evidence asset missing or shrunk to a minor thumbnail | Restore its planned share and framing |
  | A planned data chart/table replaced by fake body prose, or an adopted preset missing from its page | Restore the planned object |
  | A directional/flow diagram drawn as crude hand paths where a native preset or Boolean skeleton fits cleanly | Upgrade to the native preset or Boolean fragment |
  | Unrelated pages collapsed into one monotonous identical top-header + rectangular-box grid | Vary macro-composition, image silhouettes, or compound geometry |

### 3.0 Native Shape Selection

**Hard rule — contour before encoding**: choose the page-fit contour from the full native vocabulary ([`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md), resident with this core) before its authoring form. A contour beyond rectangle, rounded rectangle, circle, ellipse, and line is chosen with [`native-shape-authoring.md`](./native-shape-authoring.md) in context (routing table). Rectangle, rounded rectangle, circle, and ellipse are preset contours even in short SVG syntax; easier syntax never selects a contour. Every other vocabulary contour — an inflected carrier (snipped, one-sided rounded, plaque, bevel, polygon, pie, frame, folded corner) as much as a block arrow, chevron, banner, callout, flowchart node, or star — comes from `preset_shape_svg.py`, never plain paths or fake rectangles. No Design Spec selection, scorer, or inventory gates this choice.

**Materialization tiers** ([`native-shape-authoring.md`](./native-shape-authoring.md) §1 table):

| Geometry | Materialize as |
|---|---|
| A contour the exporter maps from an ordinary primitive | The ordinary primitive |
| Any other preset contour | The helper fragment |
| A straight relationship | `<line>` |
| A stock bend or curve | A `bentConnector*` / `curvedConnector*` preset (both export unconnected) |
| A page-level system | Independent siblings |
| A contour that must merge, cut, or fragment | `shape_boolean_svg.py` |
| Geometry none of those express | Ordinary path/polygon |

A directional solid object is a `shape` preset such as `rightArrow` or `chevron`; `actionButton*` presets are geometry only.

**Hard rule — freeform is the last tier**: before hand-authoring a stock-looking `<path>` / `<polygon>`, complete contour selection, simplest exact materialization, independent composition, and the Boolean gate. Avoiding a helper or drawing faster is not an exception. Data-defined geometry and a genuinely locked organic/hand-drawn contour qualify by semantics. This applies only while drawing a new object; export never scans or upgrades ordinary SVG.

**Hard rule — helper-written metadata and scope**: `data-pptx-authoring`, `data-pptx-prst`, `data-pptx-frame`, adjustment metadata, and registry paths are written only by the preset helper (hand-written values fail the checker). Rerun it when geometry or paint changes and never edit a direct path. Both helpers print only their stdout fragment(s): read and insert each through the normal page edit, never redirect, loop, or batch output into `svg_output/`.

### SVG File Naming Convention

`<index>_<page_name>.svg` with one roster-wide zero-padded width (`01_cover.svg` … `12_end.svg`, or `001_cover.svg` … `120_end.svg`), matching the deck language and page title.

---

## 4. Icon Usage

Executor draws from the complete prepared project-local pool; library rules are the [icon README](../templates/icons/README.md). Any SVG under `<project_path>/icons/<lib>/` is prepared material. Authoring, preview, finalization, and export resolve only complete case-sensitive `library/name` references there (`tabler-outline/award`, never `Award`; custom files keep their exact case), with no global or template-source fallback.

```xml
<use data-icon="chunk-filled/home" x="100" y="200" width="48" height="48" fill="#005587"/>
<use data-icon="simple-icons/github" x="100" y="200" width="48" height="48" fill="#181717"/>
<!-- stroke-style libraries (tabler-outline) may add stroke-width 1.5 | 2 | 3 -->
<use data-icon="tabler-outline/home" x="100" y="200" width="48" height="48" fill="#005587" stroke-width="2"/>
```

**Hard rule — color and stroke**: always `fill="#HEX"` on `<use data-icon>`, never `stroke` or `fill="none"`, even for stroke libraries. `stroke-width` (`tabler-outline` only) is `1.5`, `2`, or `3`. A declared `spec_lock.md icons.stroke_width` applies deck-wide, and new authoring declares it. A legacy stroke-library lock without it uses `2` with one warning.

**Missing project-local icon** (`test -f "<project_path>/icons/<lib>/<name>.svg"`) → return to Strategist's preparation / `icon_sync.py` gate. Executor never searches the global library, picks an alternative, or copies a candidate. Executor may combine project-local icons freely across namespaces and styles but may not acquire a new one or treat a globally resolvable file as prepared.

---

## 5. Font Usage

Default reads typography from `spec_lock.md` (Quick: its transient §2 anchor): `<role>_family` → `title_family` / `body_family` → legacy `font_family`; sparse accents follow §2.1. Under [`native-formula.md`](./native-formula.md), blocks use marker style and inline math inherits size and solid fill, exporting in Cambria Math with the project text language.

**Default — locked-stack realization (may vary treatment)**: express the Design Spec Character Reference through scale, weight, spacing, color, and composition while keeping the locked family. Put the common stack on root `<svg>`, omit matching descendants, and override at the nearest clear `<g>`, `<text>`, or `<tspan>`.

**Hard rule — target faces**: every `font-family` stack names faces installed or approved on the delivery target ([`shared-standards-core.md`](./shared-standards-core.md) §4.1); export takes the first named Latin face and the first named CJK face of a stack. **Missing `typography.font_family`** → stop and return to Generate Step 4 / [`strategist.md`](strategist.md) §6.2; never infer a stack from `design_spec.md`.

---

## 6. Completion and Export (Default only)

After every page passes the final quality check, load [`executor-notes.md`](./executor-notes.md) only when the effective Speaker Notes outcome in `design_spec.md §I` is enabled, then proceed to the route's conditional motion handling and [`generate-pptx.md`](../workflows/generate-pptx.md) Step 7, which owns post-processing and export.
