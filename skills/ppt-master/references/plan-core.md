# Planning Core

Both Generate routes think through all ten `design_spec` dimensions before asset acquisition or slide authoring, while treating first-pass open thinking as a mutable **Reference** that may evolve on canvas:
- [Quick Mode](../workflows/profiles/quick-generate.md) §2 executes this full planning pass silently in active context without writing `design_spec.md`/`spec_lock.md` or pausing.
- [Guided Mode](../workflows/generate-pptx.md) Step 4 adds interactive confirmation and writes the full 10-section `design_spec.md` ([Strategist](./strategist.md)), marking AI-proposed open sections/subsections `(Reference)` so `compile-lock` locks **only** explicit user/template restrictions, `§VIII` prepared assets, `## Forbidden` (each rule ending with `(user)`), and `§IX` when a planned outline is active.

Honor source facts, prepared resources and explicit restrictions. With a `planned` outline, §IX content, `Relationships`, roster and rhythm bind; under `unrestricted` or `(Reference)` sections, initial choices stay starting blueprints that Executor adapts freely on canvas without upstream repair. Macro `Composition`, motif and pattern hints remain flexible References unless marked `(binding)`.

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

`text` / `balanced` (default) / `presentation` (compatibility key `delivery_purpose`, lock key `consumption_mode`). Choose how the page and speaker share the argument.

| Reading mode | Primary carrier | Page content (with notes ON) | Granularity / rhythm | Speaker notes |
|---|---|---|---|---|
| `text` (read-close) | Page / document | Complete assertions, concise prose paragraphs, captions, tables, needed detail; bullets only for parallel/ordered lists | Fewer, fuller pages; leans `dense` | Supplemental context, not missing logic |
| `balanced` (default) | Page + presenter | One primary claim with concise explanation, structured evidence or a list | Moderate granularity, mixed rhythm | Interpretation, depth and transitions |
| `presentation` | Presenter + visuals | One claim with short phrases, a leading visual or a hero numeral | More, sparser pages, often `anchor` / `breathing` | Explanation, story, transitions and detail |

With notes disabled, keep all required meaning on the page or confirmed presenter channel. Infer the mode from audience, delivery, later use, and target surface ([`surface-archetypes.md`](./surface-archetypes.md) for non-slide/custom/cross-format runs). A handout should stand alone, a briefing should pair claims with evidence, and a stage talk can unfold through visual beats. Let that choice shape page breaks, density and notes.

## 3. Content

- **Page count** — For `planned` outlines, freeze one exact `Page Count` within the confirmed Stage 2 constraints before Gate 1. Use source volume, outcome, delivery context, target surface (`surface-archetypes.md` §1), and reading mode when the count is open. Exact-count and 1:1 preservation requirements bind directly. On multi-section slide decks, when source material spans multiple parallel cases, artworks, or options, reserve room before locking the count for cross-case comparison or typology synthesis; when an open-count slide source spans 6–9 substantive sections (or 3–4 thematic acts) with distinct evidence charts/tables, cases or visual motifs, group them into 3–4 acts with dedicated visual section dividers (`role="section"`), breathing hero pauses and separate evidence spreads (typically 13–16 slides) rather than flattening one-section-per-slide into 10–11 dense pages or collapsing data charts/tables into inline hand-drawn micro-bars; on presenter-led decks that also serve as post-session leave-behinds, separate lean live slides from denser reference/appendix spreads rather than crowding every page with both roles. For a planned outline, finalized roster IDs, count, and order are invariant unless repaired upstream.
- **Material divergence** (`content_divergence`): spectrum from *stay close* → *balanced* (default when blank) → *free*. **Hard rule — facts stay sourced however free the user asks**: divergence reshapes source material and never licenses outside claims or numbers (gap-filling belongs to [`topic-research`](../workflows/stages/topic-research.md)).
- **Fact provenance**: when `sources/*.facts.json` exists, cite its stable IDs (`Fact IDs: F001, ...`) in §IX for internal provenance (visible slides render resolved human-readable source names, never raw internal IDs). Mark invented demo KPIs/targets/ratios `Data class: scenario` (never with a `fact_id`). Values readable only inside a source image are source facts naming that image as origin; when actionable reference material (such as a checklist, matrix, or worked steps) is trapped inside a low-legibility source photograph, transcribe it into an editable native slide or table instead of displaying the unreadable photo as the content.
- **Per-block expression**: semantic relationship chooses the form — prose for argument, cause, and continuity; bullets/numbers only for genuinely parallel or ordered items, never to make layout easier or fill a template list slot. Guided Mode §IX (`planned`) at `complete` depth writes usable phrasing; `brief` depth writes one compact bullet per block with every claim, fact, relationship, and qualifier intact (neither is a skeleton).
- **Information model, not source object type**:
  - Qualitative `order` / `link` / `parent` / `membership` / `contrast` / `overlap` → record units and source-stated relationship (or `none`) on the page's `Relationships` line; no shapes, coordinates, or named models (Executor decides topology at runtime).
  - Values/dates/durations determining mark geometry → **Chart** (prefer native Excel). Row × column header matrix → **Table** (prefer native).
  - Use structured infographics whenever a slide's core meaning is a multi-unit relationship readers should trace visually (processes, funnels, architectures, hierarchies, mindmaps, comparisons, quadrants, cycles, roadmaps, networks, word clouds). Choose covers, openings, closings and visual subjects via §5 rather than defaulting to text-only layouts. Reuse a structure for direct comparison and vary it when the relationship changes.
- **Math & Hyperlinks**: record exact source equations on `Mathematical content` as delimiter-free LaTeX (no `$`, `$$`, `\(`, `\[`; never in §VIII or lock — Executor picks text vs native marker). Record explicit/source links on `Hyperlinks` as linked text/object + exact absolute URI or `#slide-N` (never guessed; authored under [`native-hyperlinks.md`](./native-hyperlinks.md)). On multi-case, TOC, or reference/leave-behind decks, consider clickable `#slide-N` agenda/map jumps paired with a quiet return link back to the TOC/overview slide.

## 4. Roster and Rhythm

- **Page rhythm** (`page_rhythm`): tag each page `anchor` (cover, section, TOC, ending), `dense` (multi-part synthesis, data, reference), or `breathing` (lighter single-focus pause). `page_rhythm` leans are a bias, not a quota; add no empty filler to manufacture pauses.
- **Mandatory — whole-roster rhythm check**: group multi-case or multi-theme material into natural thematic acts separated by high-impact visual section dividers (`role="section"` — full-bleed hero, multi-window panorama, oversized numeral, tonal pivot or sculptural cutout) rather than running long back-to-back chains of identical dense case slides. Let rich subjects breathe across slides instead of cramming one dense case per page. Reset the scene at chapter entries, give peer runs a clear comparison purpose, connect arcs with synthesis, keep `breathing` pages low in cognitive load, and check motif continuity and recognizable Morph anchors. Resolve the objective before easing the pace. Adjust in place, preserving 1:1 Beautify order and necessary detail.
- **Cover impact (`P01`, mandatory outside Beautify)**: concrete binding hook from the source's strongest claim, number, conflict, or visual moment. Reach beyond timid default side-by-side splits toward a statement cover matched to the subject — full-bleed photography with monumental type or Boolean glyph cutouts (`#M1-05`), a sweeping curved/slanted photo wall, a multi-window panorama, or a tactile scrolling filmstrip/object carrier with Morph arrival (§4.1).
- **Closing impact (only when a multi-page deck genuinely closes; Beautify exempt)**: binding final takeaway/CTA — never a content-free "Thank you" or cover reprise, and never invent a closing slide. Non-slide sequences follow `surface-archetypes.md` §1.
- **Cross-slide visual continuity (roster-time capability)**: when adjacent beats share one scene, subject, or progression, plan consecutive states explicitly while setting the roster so Morph or visual continuity can carry the transition — common moves (illustrative, not a quota) include a visual section divider or cover hero photo pulling into a tighter side frame or detail zoom on the immediately following slide, a persistent image with advancing overlays, overview → detail push-in/pull-out or wide-image pan, or a recurring stage axis with a changing focal point (reusing the same image across adjacent slides is surfaced automatically as a `[morph-candidates]` pair in `animation_config.py`). Record the previous-page partner in §IX `Motion suggestion` when planned, otherwise in context; Executor still authors both endpoints natively.

### 4.1 Per-slide Composition

**Mandatory planning, mutable Reference** — Give every slide a bespoke `Composition` before P01. In Quick Mode hold it mentally. In Guided Mode write it in each §IX slide block for both outline modes. Derive a visual metaphor from the evidence. Name the focal subject, how its geometry leads the eye through the argument, where the claim lives and what stays quiet. Leave coordinates, exact contours and tools to Executor. Keep only explicit mandates binding.

“Left image / right text” and “top/bottom split” describe partitions and cannot stand alone as blueprints. For a watershed, for example, let a river bend carry the eye from upstream loss to a downstream gauge, with the claim in the open bank. Give any recurring motif a continuity job in §III `Theme` or active context.

**Compose the whole before dividing it.** Decide what should register from across the room and what a closer look should reveal. Let one boundary do two jobs. The outline gathering several views can also open a space for their shared claim. A line through a succession of events can give the captions their reading order. When comparison needs a common scale, let that scale organize the page.

**Group by meaning.** Which observations share one conclusion? Which step needs several pieces of evidence? Keep those memberships clear as the counts change. For a data page, decide whether readers should see the judgment first, discover a pattern, or look up an exact value.

**Plan the arrival.** When a picture enters, decide where it lands, which edge it travels through and what stays readable along the way. For a moving strip, account for the next views waiting beyond the frame and the ones leaving it. A recalled study shows the visible layout. Choose a single-slide entrance or adjacent states per [animations](./animations.md) §3.1.

**Transfer the relationship.** Imagine changing the subject, doubling the headline or adding a peer. Keep the reason the composition works and let the arrangement change. A portrait sequence may need equal eye lines where a performance needs one wider opening for the soloist. Across a deck, repeat the cue that helps the viewer stay oriented and vary the view when their task changes.

**Spatial references** — Develop the subject's own geometry. The [90 image patterns](./image-layout-patterns.md) extend these possibilities.

| Spatial idea | Reading path |
|---|---|
| Headerless edge bleed | Let a full-height subject cut the canvas asymmetrically. Embed the title in the quiet half. |
| Sculptural aperture | Reveal a detail through a circle, arch, diagonal or custom image `<clipPath>`, Boolean cutout or subtracted lettering. |
| Center stage | Place a hero, cutaway or diagram at the center. Send leaders radially or to both flanks. |
| Subject as geometry | Follow an arch or sweeping arc, concentric rings, stepped timeline, strata cross-section or map as canvas. |
| Monumental or poetic `breathing` spread | Give a single numeral, quotation or claim enough quiet space to hold attention. Move multi-item breakdowns elsewhere. |
| Dramatic pivot | Change tone at a reversal or reveal. Use a dark ground or full-bleed atmospheric photograph with a restrained local native overlay. |
| Dense synthesis | Bring evidence together in a high-density native chart, borderless editorial table or annotated map. |

**Roster check** — Compare adjacent compositions. Keep a shared axis for comparison, continuity or Morph. Before offloading facts to notes, ask what dates, scales, costs, statuses or cross-case evidence viewers must compare or look up on screen rather than infer from photos alone. Where repetition obscures a new idea, change the focal point or reading path. Preserve template geometry and reconstruction fidelity.

## 5. Resources

During roster planning, treat PPT Master's full visual and native capability kit as active by default: (1) role-tiered exposed canvas grounds (`§5.1`), (2) transparent spot illustrations (`Illustration Sheet` + `slice_images.py`) or procedural vector diagrams (`svg_draft.py`), (3) recalled compositions and shaped photography, and (4) native charts, tables, Office presets, diagrams, maps, and icons. Omitting any capability requires a concrete subject, surface-fit, fidelity, reading-mode or environment reason (strict 1:1 reconstruction, explicit no-image rules, single-card/cover scope, print-first tables needing crisp white ground, or non-quantitative prose) — never because extra tool steps feel slower, flat rectangles are easier, or source material already supplies photos. Pair documentary photography (`provided`/`web`) with bespoke imagery, grounds, and illustration sheets (`ai`) across both text-only decks and photo-supplied articles wherever visual metaphor, setting, atmosphere, or artifacts elevate the page. Flag native illustrations worth drafting upfront (§5.1). When contours clarify hierarchy, direction, grouping or identity, describe the visual intent in §III `Theme` or in context (e.g. interlocking directional stages, tiers narrowing toward the top, or a recurring edge treatment across related photos). Suggest page opportunities in §IX `Composition` as References. Leave preset names, geometry and carrier choices to Executor.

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
- **Visual grounding, source hygiene & per-image source**: honor explicit no-image rules; otherwise ground real subjects/places/products with `provided`/`web` and use `ai` where invented/stylized imagery genuinely elevates the page. When reviewing extracted webpage or document images (`provided`), drop trailing ads, book promos, QR codes, and irrelevant boilerplate rather than forcing every extracted file onto a slide. Decide source **per image** (mixed sources are normal): style/rendering never overrides documentary identity of a named place, building, artwork, product, or person. Real physical artifacts, natural/mineral specimens, precision mechanical or optical assemblies, and authentic craft/workshop macros belong to `provided`/`web` documentary photography whenever visual identity, surface or craft is the evidence — never AI fake macro photos, clipart or crude line-art stand-ins (use layered technical SVG only when an annotated schematic or cutaway explains internal structure better than a photograph). Use `ai` actively for bespoke editorial/conceptual illustrations, covers, chapter scenes, architectural scale-model cutaways, transparent motif sheets, or atmospheric visuals that elevate the deck alongside documentary photography. For `script` visuals, `geo_map.py` locations must use real verified coordinates (never fabricated), while non-map procedural visuals consume verified source/research facts or explicitly declared `Data class: scenario` inputs.
- **Reusable canvas grounds** — Plan grounds for exposed canvases by default; skip backdrops behind full-bleed heroes (re-crop or `--blur` a cover photo for echoing endings). Group exposed grounds by role into 2 reusable tiers (anchor ground for cover/ending/open dividers + quiet low-contrast content ground for TOC/content), or 3–4 when dividers or cover/ending diverge: default to 1–2 subtle AI material/light textures, `--blur`/`--duotone` photo bases, or restrained gradients; keep plain solid fills only for a concrete minimalist, brand-mandated, or dense print-table reason.
- **Native vector illustrations** — Prepare planned `svg_draft.py` fragments before authoring. Note each fragment's name, target local size, palette roles and key subassemblies in §IX `Composition` or in context. Executor can also draft on demand ([`executor-base.md`](./executor-base.md) §1.3). Keep fragments out of §VIII, `images/` and `spec_lock.md images`.
- **Image preparation & crop policy** — Before acquisition closes, assign `no-crop` for complete visibility or `adaptive`, then `none`, `native` (SVG) or `prepared derivative`. In Guided Mode, finish planned upfront `ai`/`web` acquisition, slicing, registered layers and custom scripts writing to `project/images/` before authoring ([`image-base.md`](./image-base.md) §1); Quick Mode prepares its core visual kit upfront and may also perform targeted single fetches during §3 ([`quick-generate.md`](../workflows/profiles/quick-generate.md) §3).
  - Local `geo_map.py` basemaps and `image_treat.py` derivatives of approved rasters may also run during authoring or post-preview polish. Both record `image_sources.json` automatically without spec/lock edits. Use a PNG parent for pixel processing. Never overwrite originals, chain derivatives or apply `--crop-aspect` to `no-crop`.

  | Visual need | Preparation path | Handoff |
  |---|---|---|
  | Mood darkening/lifting, contrast shift, color warmth/tint, or display-size downscale | `image_treat.py` (`--brightness`, `--contrast`, `--warmth`, `--tint`, `--fit`, opaque `.jpg`) | `Derived from` row (or on-the-fly in Step 6/§3) |
  | Opt-in pixel edge vignette, directional fade, or non-cropping canvas extension | `image_treat.py` (`--vignette`, or opt-in `--edge-fade` / `--canvas-extend`) — prefer a wide translucent native gradient scrim for full-bleed overlays ([`executor-base.md`](./executor-base.md) §1.2) | `Derived from` row (or on-the-fly in Step 6/§3; `no-crop` safe) |
  | Blurred atmospheric backdrop or frosted-panel base | `image_treat.py --blur` | `Derived from` row |
  | Palette-harmonized two-tone or receded/monochrome comparison base | `image_treat.py --duotone` / `--desaturate` / `--grayscale` | `Derived from` row |
  | Pre-cropped focus for fixed rectangular banners, strips or slots | `image_treat.py --crop-aspect W:H\|WxH --focal FX,FY` (runs before tone/blur/`--fit`) | `Derived from` row |
  | Clean-backdrop product/artifact subject cutout (transparent PNG) | `image_treat.py --cutout studio --cutout-trim` (fail-closed quality gate; keep original framed if complex scene is rejected) | `Derived from` row (or on-the-fly in Step 6/§3) |
  | Opt-in material texture for explicit picture-filled title/numeral requests | Existing uniform-luminance asset or `image_treat.py` tonal derivative (`stretch`/`tile` fill only; never default on editorial covers or busy scenes) | Placed image row (or `Derived from` child; `Type: Source` only for unplaced parent) for `data-pptx-text-image-fill` |
  | World, city or regional basemap with exact image-space overlay coordinates (proactively consider for multi-city, cross-country, global-footprint, regional, or route stories even when sources supply no map) | `geo_map.py` (unlabeled PNG/SVG with coastlines, city roads and water, or highlighted/filled regions + `--coords-out` JSON for Executor's native SVG pins, arcs and labels; or `--fragment-out fragments/<name>.svg` for individually editable native PowerPoint regional shapes via `svg_components.py`) | Placed `script` row (`Status: Rendered`) or on-the-fly in Step 6/§3 (auto-tracked in `image_sources.json`) + coords JSON under `analysis/` (fragment maps register in `svg_components.json` `"file"`) |
  | Non-chart deterministic visual plate (QR/barcode plate, procedural/geometric reference visual) | Saved reproducible generator in `project/scripts/` emitting one asset into `project/images/` | Placed `script` row (`Status: Rendered`; never a whole slide, value-driven Chart, Table, or multi-photo composite) |
  | Intricate procedural native vector illustrations (isometric stacks, engineering cutaways, architectural cross-sections, multi-part schematics) | `svg_draft.py` via `project/scripts/<name>.py` → `project/fragments/<name>.svg` upfront or on demand | `svg_components.json` `"file"` + optional `svg_draft.py preview` |
  | Shared or cut contours, e.g. notched cards, Venn overlap lenses, punched cutaways, merged silhouettes, segmented rings | Boolean geometry | Optional composition cue only |
  | Familiar contours, e.g. cut corners on related photos, interlocking stages or tapered tiers | Native Office presets | Optional visual cue (§5) |
  | Transparent ornaments, illustrated icons, or exact-string decorative lettering | `Illustration Sheet` (`ai`) + `slice_images.py` | Placed `slice` rows (`images/`, never `icons/`) |
  | Foreground subject crossing native content or layered base + subject | Clean full-canvas base + registered `no-crop` RGBA layers | Matching-frame base + RGBA rows |
  | Real or AI animated loop | Supplied or supported-backend `.gif` (`no-crop`) | Placed `.gif` row |

  **Image-led pages** — Before sourcing or generating, consult [`image-layout-patterns.md`](./image-layout-patterns.md) as needed (90 patterns, §2 situations, §7.1 combinations, §7.2 shared contours, continuous scenes and depth). Choose the job first. P1 single, P2 native overlays (P2-03 mark in place vs P2-04 overview + independent same-source zoom), P3 peers (shaped tiling, arc/fan, curved wall, spanning type, image/text mosaic).

  Layer as useful, without quotas. M1 shaped clips/glyph subtraction/same-source crop windows, M2 soft native scrims/gradients/tone, M3 print frames/contour echoes and C1–C3 continuity reuse assets. Prepare A1 composites, A2-02 transparent breakouts, A2-03 full-canvas registered plates and A3 registered derivatives (including frosted panels) **upfront**.

  At composition, consult [`executor-image.md`](./executor-image.md) §1 for image-first decisions, [`image-layout-spec.md`](./image-layout-spec.md) §4 for `vector`/`shared-baseline`/`curve-spine`/`panel` arrays and [`svg-effects.md`](./svg-effects.md) §6.5 for registered windows as needed.

- **Spot illustrations, illustrated icons & decorative lettering**: default to batching a cohesive family of transparent spot illustrations, illustrated-icon cues or motif accents on one `Illustration Sheet` (`2x3` / `3x3`, `slice_images.py`, [`image-generator.md`](./image-generator.md) §4.3) to elevate points, steps, corners, concepts or pauses beyond monochrome icons — leave it out only for a concrete subject, fidelity or no-image reason (keep documentary photos for real named subjects). Never trim titles to feel wordmark-like; keep a separate native title whenever searchable/outline text is needed; chrome and body stay native.

### 5.2 Chart and Table References

The Chart/Table vocabularies (`chart-vocabulary.md`, `table-vocabulary.md` — loaded on demand during Guided planning when authoring `§VII` and resident before P01) list selectable references (never ranked; custom objects and qualitative visuals stay outside). Pick at most one flexible `family/key` per page (or retain `no-template-match`) and validate before locking:

```bash
python3 "${SKILL_DIR}/scripts/visualization_recall.py" validate <family>/<key> [<family>/<key> ...]
```

**Native-ready boundary**: before deciding, check [`native-data-interface.md`](./native-data-interface.md) §2 (and the selected family in `scripts/docs/native-data.md` where needed). Assign every independent data chart and pure text-grid table a page-local `kebab-case` key and `<key>=yes|no` (`yes` by default; `no` when §2 has no native type — e.g. dumbbell, bullet, gantt, heatmap, sankey, word cloud — OR when its supported native payload cannot express the required data or topology). Qualitative visuals and incidental microvisuals stay unlisted.

## 6. Visual System

One communication `mode` ([`modes/_index.md`](./modes/_index.md)) and one `visual_style` ([`visual-styles/_index.md`](./visual-styles/_index.md)) per deck — preset or `custom` with executable behavior prose. Style carries no color and never restricts carrier eligibility.

### 6.1 Color

Precedence: user/brand → active template → project-specific proposal ([`shared-standards-core.md`](./shared-standards-core.md) §6 for contrast). Industry anchors (`scripts/config.py`) and polarity ramps are recall aids only; brand identities come from a Brand/Deck workspace. Anchor core semantic roles and the reusable status and neutral tiers the style needs, pairing body, secondary, and emphasis colors with each recurring light or dark background so hierarchy and contrast survive polarity shifts. Leave local paint choices to Executor.

### 6.2 Typography

- **Font selection** — Apply [`shared-standards-core.md`](./shared-standards-core.md) §4.1. Lock only requested or confirmed families. Leave open roles to the Executor. For script and tone pairings, use [`executor-base.md`](./executor-base.md) §2. Avoid near-equivalent splits across roles. Keep nonstandard or brand faces as upgrade references until the user confirms installation on the delivery target.
- **Role extensions & size anchors (px only)** — Add recurring snake_case roles as needed (`display`, `annotation`, `data`, `quote`, `code`, `footer`, `footnote`, `emphasis`). `display` falls back to `body_family` unless `display_family` is declared.
- **Scale** — Start from [`canvas-formats.md`](./canvas-formats.md) § Typography Scale Start, calibrated to viewing distance per [`surface-archetypes.md`](./surface-archetypes.md) §2 on non-slide surfaces. Build the hierarchy around body copy, distinguishing lead, subtitle, page and chapter titles through weight and scale. Give hero type room to dominate. Keep translations, annotations and sources legible at the intended distance. For locked anchors and display sizes see [`executor-base.md`](./executor-base.md) §2.

### 6.3 Icons

Single-select base identity (**A** Emoji · **B** Built-in generic SVG library · **C** Custom/template/imported SVG icons · **D** None), not a material whitelist. One primary stylistic library per pool (`stroke_width` ∈ `{1.5, 2, 3}` for `tabler-outline`). When an SVG icon library is active, do not substitute emoji for semantic icons (preserve literal source text). AI illustrated icons are §VIII image slices (`images/`), never `icons/`.

For multiple concepts run `icon_sync.py search-batch` once per library before syncing a curated pool unassigned to pages. See [`../templates/icons/README.md`](../templates/icons/README.md) for drawable-object search and the `simple-icons` brand exception.
