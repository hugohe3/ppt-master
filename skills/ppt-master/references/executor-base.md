# Executor Flat and Shared Core

Quick Mode takes constraints from the request and active context. Guided Mode uses `design_spec.md` and its compiled `spec_lock.md`. Executor owns canvas decisions and every unrestricted dimension (§2).

## Executor Reference Bundle

Before P01, load the resident bundle in **one parallel batch**. Reuse files already in active context.

| Scope | Read |
|---|---|
| Page contract | `executor-base.md`, [`shared-standards-core.md`](./shared-standards-core.md), [`semantic-svg.md`](./semantic-svg.md), [`image-layout-patterns.md`](./image-layout-patterns.md) |
| Native vocabulary | [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md), [`chart-vocabulary.md`](../templates/charts/chart-vocabulary.md), [`table-vocabulary.md`](../templates/tables/table-vocabulary.md), [`icons/README.md`](../templates/icons/README.md) |
| Selected leaves | Confirmed or selected `modes/<id>.md` and `visual-styles/<id>.md`, including exact custom references. Apply [open exploration](./visual-styles/_index.md) §3 when style is free. |

Add [`executor-structured.md`](./executor-structured.md) and [`pptx-structure-interface.md`](./pptx-structure-interface.md) for structured pages. Load [`executor-notes.md`](./executor-notes.md) when authoring or validating enabled notes. Consult specialists under §1.3 on demand.

**Calibration** — Run `python3 "${SKILL_DIR}/scripts/text_measure.py" calibrate "<project_path>" --role "NAME:FAMILY:SIZE" [...]` once before P01, repeating `--role` for the active type scale. Use `--outline` instead when Guided Mode locks both families and sizes. Estimate by role thereafter. Never measure per page or phrase or trim wording to satisfy an estimate.

---

## 1. Page Expression Core

### 1.1 Direct Native SVG

**Serial main-agent authoring** — Author every slide serially in presentation order into `<project_path>/svg_output/` (`01_*.svg` … `NN_*.svg`), starting from its own [`Composition`](./plan-core.md) §4.1, comparing it with the preceding slide and adapting it to the actual evidence. Hand-write raw native SVG for typographic, diagram and simple-frame pages. Never delegate slide authoring to parallel subagents or generate pages with a generic template loop. Structured templates and Image to PPTX retain their own fidelity contracts.

**Recalled studies & shaped photo spreads (`svg_slide.py`)** — Whenever a cover, section divider or photo-led page adopts a recalled composition study (`s.study()`) or a shaped/curved/multi-window photo arrangement (`s.photo_groups(...)`: `wall`, `fan`, `bow`, `seam`, `slant`, `poster`, shared-curve clips), or needs scripted multi-node connector snapping, materialize it directly via a short per-page `svg_slide.py` script rather than simplifying the chosen silhouette back into hand-drawn rectangles (or copy exact `clips` paths from `composition_recall.py --catalog ... --page N --frame ...`). Run `python3 "${SKILL_DIR}/scripts/svg_slide.py" describe` and `describe photo` once before the first scripted slide, keep one bespoke function per scripted page, and preserve any existing script structure:

```python
study = s.study("<handle>")  # accepts preview handles ("studio:<page>", "C<NNN>", "B<NNN>") or (catalog, page=N, frame=box)
study.photos("hero.jpg", group="views", focal=(0.5, 0.5))  # or files, ids=[...], focals=[...], morph_staging=True
# study.texts / study.pictures expose the study's reading-order boxes for placing native copy
# Overview -> zoom callout on one source: view = g.photo_view(box, "hero.jpg"); view.detail(g2, inset, region, max_upscale=2.5)
# Device mockup & bindable connectors: g.device_frame(x, y, w, h, "ui.png", kind="laptop|browser|phone|tablet"); g.connect("src", "dst", style="elbow")
```

### 1.2 Visual Craft & Editorial Discipline

- **Composition** — Give balanced and presentation pages one primary claim. Show mechanisms for explanations, options and trade-offs for decisions, worked examples for teaching. What can viewers infer at first glance? Follow the subject, sight line or comparison axis with type, texture and labels. Where geometry clarifies `order`, `link`, `parent`, `membership`, `contrast` or `overlap`, consult [`executor-structure.md`](./executor-structure.md) and [`topology-assembly.md`](./topology-assembly.md). Otherwise use alignment, sequence or prose.
- **Titles and rhythm** — Place the title where the eye needs it, including within headerless spreads. Keep running headers, footers and page numbers for navigation or attribution. Give covers and section dividers unmistakable visual impact through full-bleed imagery, multi-window panoramas, oversized numerals or glyph cutouts (`#M1-05`), sweeping photo walls or tactile carriers rather than falling back to repetitive side-by-side splits. Reset the scene at chapter changes, connect cases with synthesis and keep meaningful comparison axes. Derive contours and layers from the visual identity. Use shared rules, proximity or a boundary to clarify grouping.
- **Narrative pivots** — A reversal, turning point or reveal can earn a dark, tonal or atmospheric content page mid-deck. Carry the identity through type, accents and recurring motifs. Pair every ink with its actual ground and recheck labels, rules and secondary copy after the shift.
- **Photo and type** — Let strong photography carry primary scale through edge bleed, shaped contours (`clip-path`), shared curves or recalled study silhouettes instead of shrinking every spread into boxed rectangular cards beside dense copy. When a study or metaphor uses a tangible `object` carrier (such as a perforated filmstrip, ring binding or print mount), draw its defining carrier geometry (e.g. dark film ribbon and evenly spaced sprocket holes moving with the frames) alongside the photos rather than leaving bare tiles. Set concise prose on a quiet ground; keep decisive figures, dates, comparisons and caveats visible on screen while moving extended spoken narrative to enabled speaker notes. Place any reusable static backdrop `<image data-pptx-role="background" …/>` directly above the solid fallback `<rect>` and behind all slide content, verifying contrast against the rendered composite ground. On full bleeds, keep the picture replaceable and place a short native claim in a quiet region. Tune a broad translucent gradient scrim to the crop, protecting every label while keeping the subject visible. Pixel `--edge-fade` and `--canvas-extend` remain opt-in.
- **Reading mode** — Make `text` pages self-contained. Pair claims with evidence on `balanced` pages. Let visuals lead in `presentation`, moving spoken detail to enabled notes. Keep essential qualifications visible. Use prose for connected reasoning and bullets for parallel or ordered items.
- **Scale and fit** — Size the hierarchy from [`canvas-formats.md`](./canvas-formats.md) § Typography Scale Start, [`plan-core.md`](./plan-core.md) §6.2 and [`shared-standards-core.md`](./shared-standards-core.md) §6 for the viewing distance and reading mode; prefer `presentation`-scale legibility on visual talks and showcase decks with speaker notes. When a rich case or photo spread crowds readable type, split across slides or move extended detail into enabled speaker notes rather than shrinking body copy or captions toward readability warning floors. Reflow at phrase boundaries to avoid stranded words. Preserve fixed copy and page counts.
- **Spacing** — Reuse margins and gutters, align peer baselines and keep related items closer together. Adapt the spacing to dense layouts, joined structures and deliberate bleed.
- **Leading** — Apply [`shared-standards-core.md`](./shared-standards-core.md) §4.2. Fit geometry to readable type. Check the fullest and shortest peers for clipping or wasted height.
- **Editorial space** — Preserve asymmetry that frames a silhouette, follows a gaze or isolates a claim. Repair accidental crowding, missed baselines or an oversized empty container by moving the affected objects or resizing the container. Leave deliberate voids open.
- **Text stacks and rules** — Allow for descenders and separate paragraphs more than wrapped lines. Align dividers to the deepest peer and accent bars to the full text stack. Leave room above and below ledger rows and tall figures.
- **Display type** — Default to solid text. Reserve picture fills for explicit requests with uniform-luminance textures.

### 1.3 Native Capabilities

Choose from the resident vocabularies by the relationship viewers need to see. Match measured objects to the deck's font stacks, sizes and palette.

**Reference** — Before P01, revisit the roster with these vocabularies. Where does the lead visual leave a comparison or mechanism implicit? Consider giving decisive evidence buried in prose or notes its own visual role. Preserve deliberate pauses and fidelity constraints.

| Communication job | Editable construction |
|---|---|
| Standard structures | Run `diagram_fragment_svg.py recall --tag <concept>` then `describe <kind>` across `sequence`, `hierarchy`, `swimlane`, `cycle`, `quadrant`, `pyramid`, `compare`, `relation`, `grid`, `columns` and `wordcloud`. Pick a matching variant and item style. Word clouds retain term weights and plot area. |
| Branches, messages or transitions | `mermaid_to_svg.py describe` for supported flowcharts, sequence diagrams and state machines. Use a swimlane for explicit lanes. |
| Custom topology or shapes | Give primary diagram spines, flows, cycles and directional structures real visual mass using solid Office presets (block/circular arrows, thick arcs, interlocking stages, tapered tiers) or `diagram_fragment_svg.py` rather than propping up a whole diagram with bare thin lines. When a contour matches one of the 187 Office presets, declare it inline with `<g data-pptx-preset="…" data-pptx-frame="…" …/>` (`quick-verify` expands it automatically) instead of hand-writing `<polygon>` or a stroked `<path>` plus triangle — hand-drawn substitutes degrade into handle-less `custGeom` or split pieces in PowerPoint. Reserve `<g data-pptx-connect="a -> b" data-pptx-style="straight\|elbow\|curved" stroke="…" marker-end="arrow"/>` (or `g.connect("a", "b")`) and fine strokes for secondary edges and leader callouts. Use `preset_shape_svg.py describe <preset> --compact` and [`native-shape-authoring.md`](./native-shape-authoring.md) §1 for adjustment guides, text insets and bound endpoints. |
| Overlaps, shared contours or glyph cutouts | [Boolean operands](./native-shape-authoring.md) §2 support `union`, `subtract`, `intersect`, `combine` (XOR), `fragment` and `partition`. Subtract text outlines for a true aperture. |
| Isometric cutaways, silhouettes, technical or radial drawings | Draw layered native vector paths — or use `svg_draft.py describe` for repeated projections, shared geometric parameters or multi-part precision under `fragments/` (register in `svg_components.json`). Never substitute a crude few-stroke outline for a depicted object: defining parts, proportions and connections must remain legible at presentation size, or acquire prepared imagery per `plan-core.md` §5.1 instead. |
| Values determining geometry | Choose by relationship from the resident chart vocabulary. Use a waterfall for variance, dumbbells for gaps, a bubble plot for three variables a Sankey for flow, or stacked, grouped or horizontal bars and radar charts for comparisons. Follow [`executor-chart.md`](./executor-chart.md) §1. |
| Row and column lookup | Choose among six table references per [`executor-table.md`](./executor-table.md) §2. Use `ppt-master.semantic-table.v2` for merges, diagonal rules or multi-paragraph rich runs. |
| Real places, editorial scenes or cutouts | Place prepared photos, illustrations, transparent slices or registered plates per [`executor-image.md`](./executor-image.md) §1. Follow [file status](./svg-image-embedding.md) and [web credits](./executor-web-image.md). |

**Inline declarations** — Use unique IDs, XML-escape JSON and reserve the actual frame. `quick-verify` auto-expands `data-pptx-component`, `data-pptx-boolean`, `data-pptx-preset`, `data-pptx-connect`, `data-pptx-mermaid`, `data-pptx-diagram` and `data-pptx-visual-spec` in §3 order (`seal` needs a registered component; `data-pptx-connect` binds two existing targets such as `stage` and `next-box`). Formula and `data-icon` elements resolve directly during export.

```xml
<g id="mark" data-pptx-bounds="0 0 80 80" data-pptx-component="seal"/>
<g id="cut" data-pptx-bounds="80 80 240 180" data-pptx-boolean='{"operation":"subtract","fill":"#2166A0","operands":[{"type":"rect","frame":[80,80,240,180]},{"type":"circle","cx":200,"cy":170,"r":60}]}'/>
<g id="stage" data-pptx-preset="homePlate" data-pptx-frame="80 200 240 72" data-pptx-adj="adj=28%" fill="#2166A0"/>
<g id="wire" data-pptx-connect="stage -> next-box" data-pptx-style="elbow" stroke="#2166A0" stroke-width="2" marker-end="arrow"/>
<g id="pipe" data-pptx-mermaid="1"><metadata type="application/json">{"frame":[80,180,800,240],"code":"flowchart LR\nA --> B"}</metadata></g>
<g id="flow" data-pptx-diagram="1"><metadata type="application/json">{"kind":"sequence","frame":[80,180,800,240],"theme":{"font_family":"Arial","title_size":24,"body_size":18,"accent":"#2166A0","bg":"#FFFFFF","text":"#112233","secondary_text":"#445566","border":"#8899AA"},"item_style":"pill","nodes":[{"id":"a","title":"Test"},{"id":"b","title":"Ship"}]}</metadata></g>
<g id="sales" data-pptx-visual-spec="1"><metadata type="application/json">{"type":"line_chart","frame":{"x":80,"y":180,"width":800,"height":400},"categories":["Q1","Q2"],"series":[{"name":"Sales","values":[1,2]}]}</metadata></g>
<g id="ratio" data-pptx-replace-with="formula" data-pptx-x="100" data-pptx-y="100" data-pptx-width="200" data-pptx-height="100" data-pptx-bounds="100 100 200 100"><metadata type="application/json">{"latex":"\\frac{a}{b}","display":"block","font_size":28,"color":"#112233","align":"left"}</metadata><text x="100" y="160" font-size="28" fill="#112233">a/b</text></g>
<g id="home" data-pptx-bounds="100 200 48 48"><use data-icon="chunk-filled/home" x="100" y="200" width="48" height="48" fill="#0076A8"/></g>
```

- **Charts and tables** — Use `data_visual_svg.py describe <type>` for 22 chart generators (17 native-ready and 5 measured SVG-only) and three table generators (`record_table`, `comparison_matrix`, `hierarchical_table`). Add data-coordinate `reference_lines`, `highlight_bands` and `callouts` on cartesian specs (exported natively alongside `<p:graphicFrame>`) when thresholds, target zones or inflection points carry the takeaway. Resolve specialist references with `visualization_recall.py validate` per [`executor-visualization.md`](./executor-visualization.md), read the selected template once and adapt it to the data. Keep series colors stable across plots, legends and commentary.
- **Native replacements** — Follow [`native-data-interface.md`](./native-data-interface.md) §2 for all 22 Excel chart types and native tables. Pair custom inline payloads with matching visible SVG fallbacks and stamp SVG-first baselines as specified there. Honor `<key>=no`. Activate eligible replacements with `--native-charts-and-tables`.
- **Math and links** — Use [`native-formula.md`](./native-formula.md) §2 for editable OMML blocks and inline `<tspan data-pptx-inline-formula="…">`. Link whole groups or individual runs with `<a href="…">` per [`native-hyperlinks.md`](./native-hyperlinks.md). Check absolute URIs and `#slide-N` jumps after reordering. Keep `dx` outside linked and formula runs.
- **Photo framing** — Inspect the subject before cropping. For `no-crop` keep a complete `meet` placement on the slide and zoom only in an additional picture. When focus is uncertain keep the original intact. Transcribe small evidence into native text or tables. Use [`image-layout-patterns.md`](./image-layout-patterns.md) §§2, 7 for relationships and shared contours, [`image-layout-spec.md`](./image-layout-spec.md) §4 for arrays and [`svg-effects.md`](./svg-effects.md) §6.5 for nested crops and registered windows.
- **Paint, geometry and type** — Use solid, gradient or pattern backgrounds, independent channel opacity, custom dashes, line-end markers, rotation, shadow and glow. See [`native-data-interface.md`](./native-data-interface.md) §1 for 54 patterns and [`svg-effects.md`](./svg-effects.md) for rich runs, editable bullets, gradient and picture fills, text outlines, transforms and static reuse. Check flat preview fidelity before removing native camera, reflection, bevel, soft-edge or warp effects.
- **Offline maps** — Assess `geo_map.py` for multi-city, country or route stories even without a source map. Use `--source natural-earth --svg-out images/world_map.svg --coords-out analysis/world_coords.json` for an offline base and `geo_map.py project --coords analysis/world_coords.json --frame X,Y,W,H` for exact slide coordinates. Place native pins, arcs, leaders and labels at verified coordinates. Trace each label to its pin, use insets for clusters and keep aggregates in the key. For individually editable regions register `--fragment-out` as a component with `china-admin`, `geojson`, `gbopen` or `ne-admin`, without `--bounds`.
- **Icons** — Use the selected icon pool for small semantic cues (never improvise crude few-stroke pictograms). Confirm bundled names via `icon_sync.py search-batch` and sync the selected pool into project `icons/`. Use case-sensitive `library/name`, explicit monochrome fill and the selected outline stroke width per [`icons/README.md`](../templates/icons/README.md). Prepared `custom/` icons can preserve original color. Export resolves project-local icons including those inside diagrams. No manual embedding pass.
- **Continuity** — Group independent reveals separately, reserve click targets and travel bounds, and author compatible direct-root `<g id>` Morph endpoints for meaningful shared subjects through clear state changes even with motion disabled. Record partner IDs via `workflow_log.py`. Bind effects only in [`customize-animations`](../workflows/stages/customize-animations.md) per [`animations.md`](./animations.md) and validate `animations.json` with `animation_config.py validate`.

---

## 2. Binding, Content Fidelity & Asset Pools

Honor canvas, `Primary Language`, `Page Count`, `Required Coverage`, crop policy, prepared assets, template structure and restricted visual anchors. With `Outline Mode: planned`, preserve §IX roster, rhythm, `Audience move`, `Relationships`, `Images (binding)` and `<key>=yes`/`=no` native declarations. Adapt References freely without upstream repair. Follow `(binding)` literally, including §V layout instructions read directly from `design_spec.md` in either outline mode ([`design_spec_reference.md`](../templates/design_spec_reference.md) §3).

- **Content fidelity** — Preserve claims, figures, units, definitions, polarity, attribution and caveats. Never invent facts or add unrequested recommendations. In Quick Mode and unrestricted outlines, build a contiguous `01..N` arc from `sources/` covering all required material. Keep planned content on its assigned slide. Resolve `Fact ID` from `sources/*.facts.json` to human-readable attribution and visibly label `Data class: scenario` as `Scenario data`.
- **After context compaction** — Recover the active brief and Guided specs, inspect `svg_output/` and reconcile outstanding coverage and required assets.
- **Free asset pools**: treat `§VIII` `user` (`Existing`) photos and `icons/` synced icons as **reusable pools** — reuse strong photographs across cover, dividers, case slides, and synthesis, leave redundant `user` pool photos unused if unneeded, and honor `Images (binding)` strictly on its declared slide in `planned` mode. When `## icons` is unrestricted in `spec_lock.md`, pick one primary bundled library (`tabler-outline`, `tabler-filled`, `phosphor-duotone`, or `chunk-filled`) and sync a cohesive thematic pool via `icon_sync.py` before P01. Missing external `ai`/`web`/`Needs-Manual` files still return upstream — never substitute unapproved external assets.
- **Typography & colors** — Honor locked `## colors` and `## typography` in `spec_lock.md`. Apply open palette and type roles consistently in the SVGs. `svg_to_pptx.py` derives the PowerPoint theme from the finished SVGs.
- **Palette** — Define `background`, `secondary_bg`, `primary`, `accent`, `secondary_accent`, `body_text`, `secondary_text` and `divider`. Balance accent weight against each ground. Recheck contrast after crops and scrims per [`shared-standards-core.md`](./shared-standards-core.md) §6.
- **Type roles** — Follow [`shared-standards-core.md`](./shared-standards-core.md) §4.1 for the delivery target. Set concrete `font-family` stacks, Latin first with a CJK face where needed. Use scale, color and spacing alongside PowerPoint's `normal` and `bold`. Keep structural text within ±2 px of its locked role anchor. Size display numerals freely and use lining figures for data.

Choose by tone and target script. Slashes separate alternatives. Check glyph coverage on the delivery target.

| Latin / Cyrl / Grek | Heading | Body and details |
|---|---|---|
| Business / product | Calibri / Segoe UI | Segoe UI / Calibri |
| Swiss minimal / technology | Arial / Segoe UI | Arial / Segoe UI, Consolas for code |
| Editorial / magazine | Cambria / Georgia | Calibri / Arial, Cambria for figures |
| Classical / humanities | Garamond / Times New Roman | Calibri |
| Poster / brutalist | Arial Black | Georgia / Calibri, Consolas for data |

- **zh-CN** — Business/data `Arial, Microsoft YaHei` or `Calibri, Microsoft YaHei` · modern design/architecture `Calibri, DengXian` · editorial headings/lining figures `Cambria, Microsoft YaHei` or `Cambria, DengXian` · engineering/code `Consolas` · literary/heritage quotes `Cambria, SimSun`, FangSong or KaiTi. For mixed Chinese headings, use bold Arial or Cambria with Microsoft YaHei. Keep Arial Black for standalone Latin words or numerals, away from regular SimHei.
- **Modern sans → editorial/classical serif** — ja Yu Gothic / Meiryo → Yu Mincho · ko Malgun Gothic → Batang · zh-TW Microsoft JhengHei → PMingLiU (DFKai-SB for calligraphy).
- **Other scripts** — Arab Segoe UI / Tahoma / Times New Roman · Hebr Segoe UI / Arial / David · Deva Nirmala UI / Mangal · Thai Leelawadee UI / Tahoma. For Thai, Lao, Khmer, Burmese, RTL and stacked diacritics see [`shared-standards-core.md`](./shared-standards-core.md) §6.

---

## 3. Technical Contract & Checkpoints

- **Page source** — Edit `svg_output/` per [`shared-standards-core.md`](./shared-standards-core.md) §4.0. Keep page IDs, visible geometry and playback groups together. Never edit regenerated previews.
- **Local assets** — On-demand `image_treat.py` derivatives and `geo_map.py` basemaps follow [`plan-core.md`](./plan-core.md) §5.1, including during post-preview polish. Preserve originals and provenance. Never use `--crop-aspect` on `no-crop` sources.
- **Expansion order** — `quick-verify` runs only needed expanders automatically. Before an earlier consumer needs materialized geometry (P05 checker, preview, chart verification or motion targeting), run each pending `python3 "${SKILL_DIR}/scripts/<tool>.py" expand "<project_path>"` once in this order. `svg_components` → `shape_boolean_svg` → `preset_shape_svg` → `mermaid_to_svg` → `diagram_fragment_svg` → `data_visual_svg`.
- **Revisions** — When a revision shifts visual style, aesthetic register, or layout constraints, re-run `composition_recall.py` per [`visual-intent.md`](./visual-intent.md) §2 before redrawing pages. Edit the affected SVG in place. Preserve unchanged geometry, curvature and relationships the user did not ask to alter (e.g. upgrade thin curved arrows to native curved/circular block arrows rather than straightening them). Regenerate a changed native atom or replace its group with a revised declaration and expand it. For an opt-in Python page, edit its owning function and rebuild only that page. Trusted expanders and controlled `update_spec.py` edits refresh matching hashes in `validation/svg_slide_hashes.json`. Reconcile external edits before rebuilding and exclude hand-finished pages from regeneration. Treat every user-named visual revision page as flagged during the pre-publish preview check.
- **Gates** — Follow the active route’s early check and final `quick-verify`. Review reported issues, typography (including `readability_body_small_text` warnings) and wrapping. Check page numbers and credits against captions at the slide edges. Consolidate repairs and re-verify once. Never `cat` a passing report.
- **Composition review** — At either gate, glance at `[CARRIERS]` framing when available. As the viewing task changes, does anything change besides the subject or crop? Can viewers locate the evidence for the claim? Counts are informational, with no warnings or quotas.
- **Audience review** — In the same inspection, hide the cover mentally. Can viewers see the decisive contrast or follow the mechanism? Check the ending against the opening and later use. Trace dates, status qualifiers, units, measurement endpoints and legend colors to their evidence. Keep case IDs stable across reordered views. Repair concrete misses (wrong emphasis, lost or crude unrecognized subject per §1.3, visually thin or repetitive open-design pages, label collisions, unclear attribution or unsupported visual implication) within the existing pass. Preserve reference-only and 1:1 boundaries.
