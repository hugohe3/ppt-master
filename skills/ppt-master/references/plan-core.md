# Planning Core

[Quick Mode](../workflows/profiles/quick-generate.md) §2 keeps decisions in context. In Guided Mode Step 4, the [Strategist](./strategist.md) records restrictions in `design_spec.md` and runs `compile-lock` to derive `spec_lock.md`.

Honor source facts, prepared resources and explicit restrictions. With a planned outline, content, `Relationships`, roster and rhythm bind. Macro `Composition`, motif and pattern hints remain flexible References unless marked `(binding)`.

## 1. Communication Contract

Resolve six open-prose answers directly in Quick Mode or as editable, clearable Stage-1 drafts in Guided Mode.

| Field | Question |
|---|---|
| `audience` | Who receives this deck, and what do they already know or care about? |
| `communication_intent` | What must it accomplish? May combine purposes with explicit priority or sequence. |
| `audience_outcome` | What observable change proves success (know, understand, believe, decide, do)? |
| `core_message` | Which claim(s), decision ask(s), or action(s) must land even if little else stays? |
| `delivery_context` | Primary channel — presenter-led, reader-led, hybrid (which leads), or recorded/self-running — plus secondary use, occasion, and time constraint. Open prose, never an enum. |
| `artifact_afterlife` | Post-session role: review, approval, audit, archive, hand-off, reuse, or none. |

**Open-ended intent**: *inform / explain / persuade / decide / align / teach / report and account / mobilize / record and hand off* are reasoning prompts, never a checkbox list or `primary_job` field. Translate every named purpose into an outline obligation while preserving priority and sequence:
- **Inform**: relevant facts + why they matter. **Explain**: traceable mechanism, cause, or relationship.
- **Persuade**: claim + evidence + material objections/alternatives. **Decide**: explicit ask + options + criteria + trade-offs + cost of delay.
- **Align**: shared frame + priorities + owners + next steps. **Teach**: prerequisites + sequence + worked application / check.
- **Report & account**: baseline + progress + variance + evidence + risk + ownership.
- **Mobilize**: urgency + agency + concrete action + immediate next step. **Record & hand off**: context + decisions + status + owners + open items + provenance.

## 2. Reading Mode

`text` / `balanced` (default) / `presentation` (compatibility key `delivery_purpose`; lock key `consumption_mode`). Reading mode governs **information carriage**, not intent; body font size follows from it:

| Reading mode | Primary carrier | Page grammar & copy budget (with notes ON) | Granularity / rhythm | Speaker notes |
|---|---|---|---|---|
| `text` (read-close) | Page / document | Complete assertions, concise prose paragraphs, captions, tables, needed detail; bullets only for parallel/ordered lists | Fewer, fuller pages; leans `dense` | Supplemental context, not missing logic |
| `balanced` (default) | Page + presenter | One primary claim + concise explanation (~80–150 CJK chars / ~60–110 English words per content slide), structured evidence, or needed list | Moderate granularity; mixed rhythm | Interpretation, depth, and transitions |
| `presentation` | Presenter + visuals | One claim per page + short phrases/keywords (~30–80 CJK chars / ~25–60 English words), large visual or hero numeral; move long explanations into notes — never cram paragraph dumps at large body size | More, sparser pages; leans `anchor` / `breathing` | Carries explanation, story, transitions, and detail |

With notes disabled, all required meaning stays on the slide or confirmed presenter channel. Derive initial mode from `audience`, `delivery_context`, and `artifact_afterlife` (async review/approval/handout → `text`; thematic talks, design/architecture shares, multi-case briefings, and dual live + leave-behind decks → **`balanced`**; ultra-sparse stage keynotes or explicit minimal-text requests → `presentation`). Start body sizes from [`canvas-formats.md`](./canvas-formats.md) § Typography Scale Start. A `presentation` deck and a `text` deck from the same source must differ in page grammar, count, text density, visual load, rhythm, and notes — not only font size. `page_rhythm` leans are a bias, not a quota.

## 3. Content

- **Page count** — For `planned` outlines, freeze one exact `Page Count` within the confirmed Stage 2 constraints before Gate 1. Use source volume, outcome, delivery context, and reading mode when the count is open. Exact-count and 1:1 preservation requirements bind directly. When source material spans multiple parallel cases, artworks, or options, reserve room before locking the count for cross-case comparison or typology synthesis; on presenter-led decks that also serve as post-session leave-behinds, separate lean live slides from denser reference/appendix spreads rather than crowding every page with both roles. For a planned outline, finalized roster IDs, count, and order are invariant unless repaired upstream.
- **Material divergence** (`content_divergence`): spectrum from *stay close* → *balanced* (default when blank) → *free*. **Hard rule — facts stay sourced however free the user asks**: divergence reshapes source material and never licenses outside claims or numbers (gap-filling belongs to [`topic-research`](../workflows/stages/topic-research.md)).
- **Fact provenance**: when `sources/*.facts.json` exists, cite its stable IDs (`Fact IDs: F001, ...`) on every page using external claims. Mark invented demo KPIs/targets/ratios `Data class: scenario` (never with a `fact_id`). Values readable only inside a source image are source facts naming that image as origin; when actionable reference material (such as a checklist, matrix, or worked steps) is trapped inside a low-legibility source photograph, transcribe it into an editable native slide or table instead of displaying the unreadable photo as the content.
- **Per-block expression**: semantic relationship chooses the form — prose for argument, cause, and continuity; bullets/numbers only for genuinely parallel or ordered items, never to make layout easier or fill a template list slot. Guided Mode §IX (`planned`) at `complete` depth writes usable phrasing; `brief` depth writes one compact bullet per block with every claim, fact, relationship, and qualifier intact (neither is a skeleton).
- **Information model, not source object type**:
  - Qualitative `order` / `link` / `parent` / `membership` / `contrast` / `overlap` → record units and source-stated relationship (or `none`) on the page's `Relationships` line; no shapes, coordinates, or named models (Executor decides topology at runtime).
  - Values/dates/durations determining mark geometry → **Chart** (prefer native Excel). Row × column header matrix → **Table** (prefer native).
  - Use structured infographics whenever a slide's core meaning is a multi-unit relationship readers should trace visually (processes, funnels, architectures, hierarchies, mindmaps, comparisons, quadrants, cycles, roadmaps, networks, word clouds). Favor bespoke editorial SVG for covers, thesis arguments, and closings, and photography for visible subjects. Vary diagram structures across slides so adjacent pages never repeat the same shape pattern.
- **Math & Hyperlinks**: record exact source equations on `Mathematical content` as delimiter-free LaTeX (no `$`, `$$`, `\(`, `\[`; never in §VIII or lock — Executor picks text vs native marker). Record explicit/source links on `Hyperlinks` as linked text/object + exact absolute URI or `#slide-N` (never guessed; authored under [`native-hyperlinks.md`](./native-hyperlinks.md)).

## 4. Roster and Rhythm

- **Page rhythm** (`page_rhythm`): tag each page `anchor` (cover, section, TOC, ending), `dense` (multi-part synthesis, data, reference), or `breathing` (lighter single-focus pause). `page_rhythm` leans are a bias, not a quota; add no empty filler to manufacture pauses.
- **Mandatory — whole-roster rhythm check**: while finalizing the roster, verify chapter entries visibly reset, consecutive same-density/same-resource runs serve an intentional sub-arc (and do not merely flip left/right while repeating the same visual evidence job; break long serial case runs with a comparison or synthesis spread where helpful), every `breathing` page genuinely carries low cognitive load rather than a packed multi-part brief (retag `dense` or split), repeated motifs carry a continuity job, visible-state Morph sequences keep recognizable anchors with clear deltas, and the final arc resolves the objective before lowering load. Repair in place (preserve 1:1 Beautify order and legitimately dense material); no extra pass or artifact.
- **Cover impact (`P01`, mandatory outside Beautify)**: concrete binding hook from the source's strongest claim, number, conflict, or visual moment + optional macro composition Reference (default away from generic card grids unless warranted).
- **Closing impact (only when the deck genuinely closes; Beautify exempt)**: binding final takeaway/CTA + optional composition Reference — never a content-free "Thank you" or cover reprise, and never invent a closing slide. Social carousels give every card its own title/source and treat slide number as sequence.
- **Cross-slide visual continuity (roster-time capability)**: when adjacent beats share one scene, subject, or progression, plan consecutive states explicitly while setting the roster so Morph or visual continuity can carry the transition — common moves (illustrative, not a quota) include a persistent image with advancing overlays, overview → detail push-in/pull-out or wide-image pan, matched framing across sequential peer cases, or a recurring anchor/stage axis advancing across pages. Record the previous-page partner in §IX `Motion suggestion` when planned, otherwise in context; Executor still authors both endpoints natively.
- **Macro `Composition` & optional motif (References)** — Sketch hierarchy, focal balance, and reading priority in plain words without pre-slicing free-design pages into uniform box grids, repeating twin-image + bottom-strip templates, or pre-locking non-binding pixel widths and corner radii (preserve explicit user, template, or resource `(binding)` contracts; otherwise keep geometry open so Executor chooses native contours, evidence overlays, and image framing). For a cross-page motif, describe its continuity purpose and fixed or adaptive reuse in §III `Theme` when applicable or in context. Executor decides geometry and may decline the motif.

## 5. Resources

During roster planning, identify pages needing prepared images, decorative lettering or illustrated icons. Flag native illustrations worth drafting upfront (§5.1). When contours clarify hierarchy, direction, grouping or identity, describe the visual intent in §III `Theme` or in context (e.g. interlocking directional stages, tiers narrowing toward the top, or a recurring edge treatment across related photos). Suggest page opportunities in §IX `Composition` as References. Leave preset names, geometry and carrier choices to Executor.

| Communication job | Prepared resource or information model |
|---|---|
| Real subject, place, product, scene, atmosphere, or visual evidence | Supplied/extracted, web, AI, or sliced image |
| Reusable coherent ornaments, illustrated anchors, figures, or accents | Transparent AI illustration family (`slice` assets) |
| Compact semantic cue (category, step, KPI, state) | Project-local SVG/emoji icon and/or illustrated-icon `slice` |
| Real company, product, or social brand mark | Exact supplied logo or `simple-icons` mark (not a user library choice) |
| Values/time/weights determining geometry | Value-driven Chart |
| Qualitative sequence, hierarchy, contrast, or grouping | Qualitative `Relationships` (Executor decides topology) |
| Row × column structured data | Cell-grid Table |
| Stable display string benefiting from artistic/material lettering | Decorative lettering image alongside a native title where search/outline matters |

### 5.1 Image Sources and Native Illustrations

Sources: `none` (no meaningful image job), `provided` (user/extracted authoritative assets, plus optional local deterministic `script` assets when authorized in `image_notes`), `ai` (invented/stylized scenes, illustrations, backgrounds, decorative lettering), `web` (real-world named subjects needing documentary identity + photographic mood/scenes), `placeholder` (deferred required image). Local deterministic `script` blocks (`Acquire Via: script`, `Status: Rendered`) cover standalone non-chart visuals that native SVG or Charts cannot build accurately — geographic basemaps via `geo_map.py`, QR/barcode plates, or procedural/geometric reference plates — never full slides, never replacing value-driven Charts (§5.2) or Tables, and never merging multiple separately registered/attributed source photos (build multi-photo triptychs/filmstrips natively in SVG, optionally from single-parent `image_treat.py` focal crops). `script` is not a separate Confirm UI `image_usage` option.

- **Hard rule — credentials never decide image need**: never choose `none` or drop a planned role because of missing `IMAGE_BACKEND` or stock credentials; do not probe providers during planning (acquisition checks capability first). Default AI path recommendation is `auto` unless user specifies otherwise.
- **Visual grounding, source hygiene & per-image source**: honor explicit no-image rules; otherwise ground real subjects/places/products with `provided`/`web` and use `ai` where invented/stylized imagery genuinely elevates the page. When reviewing extracted webpage or document images (`provided`), drop trailing ads, book promos, QR codes, and irrelevant boilerplate rather than forcing every extracted file onto a slide. Decide source **per image** (mixed sources are normal): style/rendering never overrides documentary identity of a named place, building, artwork, product, or person. For `script` visuals, `geo_map.py` locations must use real verified coordinates (never fabricated), while non-map procedural visuals consume verified source/research facts or explicitly declared `Data class: scenario` inputs.
- **Native vector illustrations** — Prepare planned `svg_draft.py` fragments before authoring. Note each fragment's name, target local size, palette roles and key subassemblies in §IX `Composition` or in context. Executor can also draft on demand ([`executor-base.md`](./executor-base.md) §1.3). Keep fragments out of §VIII, `images/` and `spec_lock.md images`.
- **Image preparation & crop policy** — Before acquisition closes, assign `no-crop` for complete visibility or `adaptive`, then `none`, `native` (SVG) or `prepared derivative`. Finish `ai`/`web` acquisition, slicing, registered layers and custom scripts writing to `project/images/` before authoring ([`image-base.md`](./image-base.md) §1).
  - Local `geo_map.py` basemaps and `image_treat.py` derivatives of approved rasters may also run during authoring or post-preview polish. Both record `image_sources.json` automatically without spec/lock edits. Use a PNG parent for pixel processing. Never overwrite originals, chain derivatives or apply `--crop-aspect` to `no-crop`.

  | Visual need | Preparation path | Handoff |
  |---|---|---|
  | Mood darkening/lifting, contrast shift, color warmth/tint, or display-size downscale | `image_treat.py` (`--brightness`, `--contrast`, `--warmth`, `--tint`, `--fit`, opaque `.jpg`) | `Derived from` row (or on-the-fly in Step 6/§3) |
  | Opt-in pixel edge vignette, directional fade, or non-cropping canvas extension | `image_treat.py` (`--vignette`, or opt-in `--edge-fade` / `--canvas-extend`) — prefer a wide translucent native `s.scrim()` for full-bleed overlays ([`executor-base.md`](./executor-base.md) §1.2) | `Derived from` row (or on-the-fly in Step 6/§3; `no-crop` safe) |
  | Blurred atmospheric backdrop or frosted-panel base | `image_treat.py --blur` | `Derived from` row |
  | Palette-harmonized two-tone or receded/monochrome comparison base | `image_treat.py --duotone` / `--desaturate` / `--grayscale` | `Derived from` row |
  | Pre-cropped focus for fixed rectangular banners, strips or slots | `image_treat.py --crop-aspect W:H\|WxH --focal FX,FY` (runs before tone/blur/`--fit`) | `Derived from` row |
  | Opt-in material texture for explicit picture-filled title/numeral requests | Existing uniform-luminance asset or `image_treat.py` tonal derivative (`stretch`/`tile` fill only; never default on editorial covers or busy scenes) | Placed image row (or `Derived from` child; `Type: Source` only for unplaced parent) for `data-pptx-text-image-fill` |
  | World, city or regional basemap with exact image-space overlay coordinates (proactively consider for multi-city, cross-country, global-footprint, regional, or route stories even when sources supply no map) | `geo_map.py` (unlabeled PNG/SVG with coastlines, city roads and water, or highlighted/filled regions + `--coords-out` JSON for Executor's native SVG pins, arcs and labels; or `--fragment-out fragments/<name>.svg` for individually editable native PowerPoint regional shapes via `svg_components.py`) | Placed `script` row (`Status: Rendered`) or on-the-fly in Step 6/§3 (auto-tracked in `image_sources.json`) + coords JSON under `analysis/` (fragment maps register in `svg_components.json` `"file"`) |
  | Non-chart deterministic visual plate (QR/barcode plate, procedural/geometric reference visual) | Saved reproducible generator in `project/scripts/` emitting one asset into `project/images/` | Placed `script` row (`Status: Rendered`; never a whole slide, value-driven Chart, Table, or multi-photo composite) |
  | Intricate procedural native vector illustrations (isometric stacks, engineering cutaways, architectural cross-sections, multi-part schematics) | `svg_draft.py` via `project/scripts/<name>.py` → `project/fragments/<name>.svg` upfront or on demand | `svg_components.json` `"file"` + optional `svg_draft.py preview` |
  | Shared or cut contours, e.g. notched cards, Venn overlap lenses, punched cutaways, merged silhouettes, segmented rings | Boolean geometry | Optional composition cue only |
  | Familiar contours, e.g. cut corners on related photos, interlocking stages or tapered tiers | Native Office presets | Optional visual cue (§5) |
  | Transparent ornaments, illustrated icons, or exact-string decorative lettering | `Illustration Sheet` (`ai`) + `slice_images.py` | Placed `slice` rows (`images/`, never `icons/`) |
  | Foreground subject crossing native content or layered base + subject | Clean full-canvas base + registered `no-crop` RGBA layers | Matching-frame base + RGBA rows |
  | Real or AI animated loop | Supplied or supported-backend `.gif` (`no-crop`) | Placed `.gif` row |

  **Image-led pages** — Before sourcing or generating, consult [`image-layout-patterns.md`](./image-layout-patterns.md) as needed (90 patterns, §2 situations, §7.1 combinations, §7.2 seven recipes). Choose the job first. P1 single, P2 native overlays (P2-03 mark in place vs P2-04 overview + independent same-source zoom), P3 peers (shaped tiling, arc/fan, curved wall, spanning type, image/text mosaic).

  Layer as useful, without quotas. M1 shaped clips/glyph subtraction/same-source `crop=` windows, M2 soft native scrims/gradients/tone, M3 print frames/contour echoes and C1–C3 continuity reuse assets. Prepare A1 composites, A2-02 transparent breakouts, A2-03 full-canvas registered plates and A3 registered derivatives (including frosted panels) **upfront**.

  At composition, consult [`executor-image.md`](./executor-image.md) §1 for image-first decisions, [`image-layout-spec.md`](./image-layout-spec.md) §4 for `vector`/`shared-baseline`/`curve-spine`/`panel` arrays and [`svg-effects.md`](./svg-effects.md) §6.5 for registered windows as needed.

- **Illustration families, illustrated icons & decorative lettering**: batch compatible transparent AI illustrations, illustrated-icon cues, or exact-string decorative lettering through Illustration Sheets ([`image-generator.md`](./image-generator.md) §4.3) when AI is permitted and they win over plain text/icons. Selecting zero is always valid; never trim titles to feel wordmark-like; keep a separate native title whenever searchable/outline text is needed; chrome and body stay native.

### 5.2 Chart and Table References

The loaded Chart/Table vocabularies list selectable references (never ranked; custom objects and qualitative visuals stay outside). Pick at most one flexible `family/key` per page (or retain `no-template-match`) and validate before locking:

```bash
python3 "${SKILL_DIR}/scripts/visualization_recall.py" validate <family>/<key> [<family>/<key> ...]
```

**Native-ready boundary**: before deciding, check [`native-data-interface.md`](./native-data-interface.md) §2 (and the selected family in `scripts/docs/native-data.md` where needed). Assign every independent data chart and pure text-grid table a page-local `kebab-case` key and `<key>=yes|no` (`yes` by default; `no` when §2 has no native type — e.g. dumbbell, bullet, gantt, heatmap, sankey, word cloud — OR when its supported native payload cannot express the required data or topology). Qualitative visuals and incidental microvisuals stay unlisted.

## 6. Visual System

One communication `mode` ([`modes/_index.md`](./modes/_index.md)) and one `visual_style` ([`visual-styles/_index.md`](./visual-styles/_index.md)) per deck — preset or `custom` with executable behavior prose. Style carries no color and never restricts carrier eligibility.

### 6.1 Color

Precedence: user/brand → active template → project-specific proposal (60-30-10 starting balance, ≥4.5:1 WCAG AA body contrast). Industry anchors (`scripts/config.py`) and polarity ramps are recall aids only; brand identities come from a Brand/Deck workspace. Anchor core semantic roles and the reusable status and neutral tiers the style needs, pairing body, secondary, and emphasis colors with each recurring light or dark background so hierarchy and contrast survive polarity shifts. Leave local paint choices to Executor.

### 6.2 Typography

- **Target & portability** (owner: [`shared-standards-core.md`](./shared-standards-core.md) §4.1): user/template first, else Windows PowerPoint — never the authoring host's fonts; max 4 families; concrete named faces (max one Latin + one CJK face per stack, no alternative fallback lists because export takes the first face per script). Avoid near-equivalent splits (`YaHei`↔`PingFang`, `SimSun`↔`Songti`, `Arial`↔`Helvetica`↔`Segoe UI`). Across multi-direction sets include both concord and contrast pairings unless fixed; let the style pick the title character rather than defaulting automatically to neutral sans.
- **PPT-safe face recall (not a whitelist)**:
  - Simplified Chinese: sans `Microsoft YaHei` / `DengXian` / `SimHei` (for modern architectural, design, tech, or executive titles, prefer `Microsoft YaHei` Bold or `DengXian` Bold paired with `Cambria` / `Calibri` / `Arial` / `Consolas` lining numerals — never `Georgia` for numerals/data due to old-style bouncing figures, and avoid thin legacy `SimSun` for modern display titles); serif/calligraphic `SimSun` / `FangSong` / `KaiTi` reserved for heritage, literary, classical, or accent pull-quote duties (pair with Latin when bilingual, e.g. `SimSun, Cambria`). Traditional: `Microsoft JhengHei`, `PMingLiU` / `DFKai-SB`. Japanese: `Yu Gothic` / `Meiryo`, `Yu Mincho`. Korean: `Malgun Gothic`, `Batang`.
  - Latin / Cyrillic / Greek: sans `Arial` / `Calibri` / `Segoe UI` / `Verdana` / `Trebuchet MS`; serif `Times New Roman` / `Georgia` (old-style figures — use `Cambria`/`Times New Roman`/sans/mono for hero numbers & data) / `Cambria` / `Palatino` / `Garamond`; mono `Consolas` / `Courier New`; math `Cambria Math`; display `Impact` / `Arial Black`.
  - Arabic: `Segoe UI` / `Tahoma` / `Times New Roman`. Hebrew: `Segoe UI` / `Arial` / `David`. Indic: `Nirmala UI` / `Mangal`. Thai: `Leelawadee UI` / `Tahoma`.
  - Non-pre-installed/brand fonts need user-confirmed installation on target or stay Design Spec upgrade references.
- **Role extensions & size anchors (px only)**: add recurring snake_case family roles (`display`, `annotation`, `data`, `quote`, `code`, `footer`, `footnote`, `emphasis`) only when justified (`display` falls back to `body_family` unless `display_family` is declared). Start body size from [`canvas-formats.md`](canvas-formats.md) § Typography Scale Start, then snap recurring roles to clean even px (Executor's ±2 px band and display freedom: [`executor-base.md`](./executor-base.md) §2, Typography & colors):

| Recurring role | Ratio to body |
|---|---:|
| Cover title / single-focus hero | 2.8–5× |
| Chapter title | 2.2–2.8× |
| Page title / KPI hero | 1.8–2.4× |
| Subtitle | 1.2–1.5× |
| Lead / subheading | 1.1–1.4× |
| Body | 1× |
| Second-language line (bilingual) | 0.75–0.9× |
| Annotation | 0.7–0.85× |
| Footnote / page number | 0.5–0.65× |

### 6.3 Icons

Single-select base identity (**A** Emoji · **B** Built-in generic SVG library · **C** Custom/template/imported SVG icons · **D** None), not a material whitelist. One primary stylistic library per pool (`stroke_width` ∈ `{1.5, 2, 3}` for `tabler-outline`). When an SVG icon library is active, do not substitute emoji for semantic icons (preserve literal source text). AI illustrated icons are §VIII image slices (`images/`), never `icons/`.

For multiple concepts run `icon_sync.py search-batch` once per library before syncing a curated pool unassigned to pages. See [`../templates/icons/README.md`](../templates/icons/README.md) for drawable-object search and the `simple-icons` brand exception.
