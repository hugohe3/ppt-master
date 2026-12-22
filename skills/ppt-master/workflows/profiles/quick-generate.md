---
description: Quick Mode (default for Generate PPTX) — unified single-pass authoring without a standalone planning stage, using unrestricted defaults, on-demand specialist tools, single-command quick-verify, and verified PPTX delivery.
---

# Quick Mode (default)

> **Unified authoring — planning and writing slides are one act** (CLI `--quick-generate`). No Strategist, Confirm UI, `design_spec.md`, `spec_lock.md`, or upfront style-catalog browsing. Flat exports automatically derive native PowerPoint theme colors, theme fonts, and master text sizes from finished SVGs. For interactive upfront confirmation of constraints, `spec_review`, or `split` handoff, use [Guided Mode](../generate-pptx.md).

Choose native capabilities by content without quotas ([`executor-base.md`](../../references/executor-base.md) §1.3). The 187 Office presets cover 176 shapes via `preset()` and 11 bindable connectors via `connector()`.

---

## 1. Profile Boundary & Efficiency Discipline

- **Unrestricted by default**: anything the user specifies upfront binds; **everything left unspecified starts unrestricted** so you design directly for the material without pausing (pause only on user interruption or an unresolved hard prerequisite). Decisions stay in active context — never create root `design_spec.md`, `spec_lock.md`, or `confirm_ui/` artifacts. Artifact roles still follow [`artifact-ownership.md`](../../references/artifact-ownership.md).
- **Production defaults** (explicit user instructions always win): Speaker Notes and Custom Animations start **ON** for ordinary decks (Image to PPTX keeps both OFF unless requested; Beautify follows [`beautify-pptx.md`](./beautify-pptx.md) §5 source-matched rules); Narration Audio starts **OFF** (narration requires notes).
- **Stay fast on workflow overhead, never skimp on slide craft**:
  - Do **not** preload planning catalogs (`plan-core.md`, `modes/`, `visual-styles/`, `image-renderings/`, `icons/README.md`, `chart-vocabulary.md`, `table-vocabulary.md`, or `animations.md`) before P01; load a specialist reference **only** when a slide actually uses it.
  - Batch independent file reads and shell commands; do not read `scripts/docs/` or inspect Python source when `svg_slide.py describe` already covers the API. Invest your saved turns into strong visual craft (bespoke cover/closing anchors, icons, diagrams, maps, and clean typography).
  - For motion: author compatible direct-root `<g id>` Morph endpoints while building slides (`executor-base.md` §1.3), and load `animations.md` + `customize-animations.md` **only in §4 after all slides are authored** (for explicit static requests, skip choreography and pass `--no-animations`; note export still reads a default `animations.json` for `auto_advance`, so a malformed file blocks export).

---

## 2. Source Intake & Light Asset Prep

Let the audience, intended outcome, setting and later use guide evidence selection. Prepare only external assets that must exist on disk before coding. Fast local tools (`geo_map.py`, `image_treat.py`, `svg_draft.py`) run on demand during §3 authoring.

1. **Source intake**:
   - Topic-only or critical factual gaps → [`topic-research`](../stages/topic-research.md) (gaps only; facts JSON is the sole URL authority; closed/Image-to-PPTX corpora stay within source material).
   - Image to PPTX frames → skip `source_to_md.py`; normalize ordered frame roster and write `analysis/reconstruction_inventory.json`.
   - PDF / Office / XLSX / PPTX / EPUB / HTML / URL → `python3 "${SKILL_DIR}/scripts/source_to_md.py" <inputs...>` (orientation check per [`conversion.md`](../../scripts/docs/conversion.md) if sideways). CSV/TSV/Markdown → read directly (read only relevant sections of book-length conversions).
   - Load [`video-design.md`](../../references/video-design.md) now if delivery is recorded, self-running, video-directed, or carries a literal narration script.
2. **Template branch** (Image to PPTX stays free design):
   - **Exact workspace root(s) supplied** (≤1 per kind): load [`apply-template-workspace`](../stages/apply-template-workspace.md), run read-only preflight (never scan library or fuzzy-match bare names), and pass structure owner's exact registered canvas (Layout before Deck; explicit user canvas wins) to `init --format` only when registered.
   - **No exact root**: free design (bare style/template words are brief cues only).
3. **Initialize & import**:
   ```bash
   python3 "${SKILL_DIR}/scripts/project_manager.py" init <project_name> --quick-generate [--format <registered_format>]
   # Run import-sources only when files, directories, URLs, or research pairs exist (skip for pure chat text):
   python3 "${SKILL_DIR}/scripts/project_manager.py" import-sources <project_path> <sources...> [research_pair...]
   ```
   `import-sources` automatically stages supplied local images into `images/`, populates baseline `images/image_sources.json`, and generates `analysis/image_analysis.csv` — do **not** hand-write `image_sources.json` for already-imported files. Check `skipped` reasons, keep EMF/WMF native, and drop trailing ads/QR promos/book boilerplate when curating extracted webpage images. Install supplied templates now (`apply-template-workspace`), read each installed template spec and Layout/Deck prototype once, and segment any literal narration script into `notes/total.md` (`# Slide <N>`, `---`) verbatim before P01.
   - **One-off visual reference PPTX(s) (style/layout inspiration — NOT content)**: never pass reference-only PPTXs to `import-sources` (keep `sources/` strictly for content files so old numbers never leak into the new deck). Instead run:
     ```bash
     python3 "${SKILL_DIR}/scripts/project_manager.py" inspect-reference "<project_path>" <ref1.pptx> [ref2.pptx ...] --json
     ```
     This isolates each deck under `analysis/reference_decks/<slug>/` with SVG slides, `summary.json` (canvas, top exact HEX colors, fonts, per-slide structure, reusable images with master/layout tags), `assets_sheet.png` (when raster assets exist), and `preview/contact_sheet.png` (path reported in `contact_sheet`; `null` when LibreOffice is unavailable). Read `summary.json`, inspect `preview/contact_sheet.png` (when non-null) and `assets_sheet.png` on a vision host, and read representative `authoring-svg/` slides to internalize palette, typography, and layout rhythm; copy only genuinely reusable generic background/brand assets into `images/` (and refresh `analyze_images.py`), then proceed straight to §3.
4. **External & local visual assets (build real visual authority upfront — never default to bare text/boxes on text-only decks)**:
   - When sources provide real photos, curate and lead with them. When sources are pure text/topic briefs, **proactively build a cohesive visual asset kit before P01**: (a) check whether an image backend is available for 1–2 editorial hero visuals (`image_gen.py` for cover/closing/conceptual anchors, or web photography for real named places/buildings/products — never fabricate documentary subjects with AI), and if no image backend is used, plan bespoke `svg_draft.py` technical/isometric vector schematics or rich data/geometric cover visuals; (b) sync one cohesive bundled icon pool (`icon_sync.py`, e.g. `tabler-outline` or `phosphor-duotone`) for multi-pillar, mechanism, risk, and milestone slides; and (c) generate `geo_map.py --svg-out ... --coords-out ...` whenever content spans multiple countries/regions (reading the saved projected coordinates to place labeled callout tags directly on the map rather than unlabeled dots). Label invented/illustrative numbers visibly as `Scenario data`.
   - For image-led decks needing upfront cutouts, full-canvas registered plates, or registered derivatives (A1–A3), consult [`image-layout-patterns.md`](../../references/image-layout-patterns.md) (§2, §7.1–7.2) before sourcing or generating.
   - **Web images** → load [`image-base.md`](../../references/image-base.md) + [`image-searcher.md`](../../references/image-searcher.md) (subject-aware hybrid: `--batch` for stock/moods; bounded host search + `--from-url --batch` or `wikimedia` for exact entities; `Needs-Selection` / `Needs-Manual` block export).
   - **AI images & slices** → load [`image-base.md`](../../references/image-base.md) + [`image-generator.md`](../../references/image-generator.md) (`auto`: API first, host-native fallback; run `slice_images.py --trim --alpha --strict-alpha` for sheets, **never `--trim`** full-canvas registered plates §4.4; on exhausted automation follow §7 no-AI replan without pausing and disclose in the final report).
   - **Icons (if needed)** → pick one primary bundled library (`tabler-outline`, `tabler-filled`, `phosphor-duotone`, or `chunk-filled`, plus optional `simple-icons`) and run one `icon_sync.py search-batch --library <lib> <terms...>` + one `icon_sync.py <project_path> <lib/name...>` (load `templates/icons/README.md` only if needed).
   - After adding new files under `images/` via web/AI/slicing, refresh `python3 "${SKILL_DIR}/scripts/analyze_images.py" "<project_path>/images"` and ensure every file-backed image is terminal (`Existing`, `Generated`, `Sourced`, or `Rendered`).

---

## 3. Unified Design & Direct SVG Authoring

Load the compact authoring core and inspect the Python composer once before P01:

- Read [`executor-base.md`](../../references/executor-base.md)
- Run `python3 "${SKILL_DIR}/scripts/svg_slide.py" describe`

Design the narrative arc, cohesive palette, PPT-safe typography, reading mode (`balanced` default), canvas (`1280×720` default; read [`canvas-formats.md`](../../references/canvas-formats.md) only for non-16:9 canvases), and per-slide layout variety directly while authoring under `<project_path>/scripts/` per [`executor-base.md`](../../references/executor-base.md) §1.1.

- **On-demand specialist loads (read ONLY when a slide actually uses them)**:
  - Data charts or tables → [`chart-vocabulary.md`](../../templates/charts/chart-vocabulary.md) + [`table-vocabulary.md`](../../templates/tables/table-vocabulary.md) + [`native-data-interface.md`](../../references/native-data-interface.md) §2 (`visualization_recall.py validate`).
  - Custom contours / flowcharts / shaped frames → [`preset-shape-vocabulary.md`](../../references/preset-shape-vocabulary.md) / [`native-shape-authoring.md`](../../references/native-shape-authoring.md).
  - Spatial topology → [`executor-structure.md`](../../references/executor-structure.md) + [`topology-assembly.md`](../../references/topology-assembly.md).
  - Image-led advanced composition → [`image-layout-patterns.md`](../../references/image-layout-patterns.md) / [`executor-image.md`](../../references/executor-image.md) §1 / [`image-layout-spec.md`](../../references/image-layout-spec.md) §4.
  - Structured templates (`pptx_structure.mode: structured`) → [`executor-structured.md`](../../references/executor-structured.md) + [`pptx-structure-interface.md`](../../references/pptx-structure-interface.md) + [`shared-standards-core.md`](../../references/shared-standards-core.md) + [`semantic-svg.md`](../../references/semantic-svg.md).
  - Raw SVG or Image to PPTX → [`shared-standards-core.md`](../../references/shared-standards-core.md) + [`semantic-svg.md`](../../references/semantic-svg.md) (and [`image-to-pptx.md`](./image-to-pptx.md) §§4–7; run `text_measure.py calibrate <project_path> --role NAME:FAMILY:SIZE [...]` once before P01 from active typography when hand-authoring raw SVG — `svg_slide.py` measures directly so no calibration call is needed).
- **On-the-fly local assets & expressive carriers**: choose the strongest visual carrier per slide per `executor-base.md` §§1.2–1.3 — reach for all 22 `s.chart()` generators (`waterfall_chart`, `funnel_chart`, `radar_chart`, `treemap_chart`, `bubble_chart`, `pareto_chart`, `bullet_chart`, `dumbbell_chart`, `heatmap_chart`, `gantt_chart`, `sankey_chart`, plus the 11 classic `*_chart` types), `s.diagram()` (11 measured structures), `s.mermaid()` (flows/sequences/states), `g.preset()`/`g.connector()`, `g.boolean()`, `geo_map.py --svg-out` (for multi-region/country market spreads instead of gray tables), `image_treat.py`, `svg_draft.py`, and targeted extra `icon_sync.py` or single image fetches directly during authoring, keeping full-page `record_table` slides to at most 1–2 per briefing rather than defaulting to repeated text tables or plain rectangle cards.
- **Canvas & filenames**: shared exact `viewBox` across all pages (`0 0 1280 720` default), `lang="<BCP-47>"` on every root `<svg>`, zero-padded filenames (`01_cover.svg` …) in `svg_output/`. Flat free-design/Brand/Style pages carry root `data-pptx-page-role`; installed Layout/Deck templates emit structured Slide SVGs (omitting `data-pptx-page-role`) unless explicitly visual-only.
- **Early sanity gate (`7+` slides)**: author `P01–P05` first (in `slides_01_05.py`), expand any inline markers used so far, and run `python3 "${SKILL_DIR}/scripts/svg_quality_checker.py" "<project_path>" --quick-generate --canonical-authoring --stage early --receipt json`. Resolve systematic issues — including repeated `readability_small_text_ratio` warnings or undersized shared body helpers — before `P06` (`≤6` slides skip early gate).

---

## 4. Single-Command Verify, Bounded Check & Publish

1. **Charts verification (only if data charts exist)**: run the Quick Mode branch of [`verify-charts`](../stages/verify-charts.md).
2. **Speaker Notes (when enabled)**: load [`executor-notes.md`](../../references/executor-notes.md) and write `<project_path>/notes/total.md` (`# Slide <N>` sections separated by `---`, matching `svg_output/` slide count).
3. **Motion & sound (when custom motion is enabled or `animations.json` exists)**: load [`animations.md`](../../references/animations.md) + [`customize-animations`](../stages/customize-animations.md) **now** and author `animations.json` (optional post-motion sound per `animations.md` §2.2).
4. **Run single-command `quick-verify`**:
   ```bash
   python3 "${SKILL_DIR}/scripts/project_manager.py" quick-verify "<project_path>" [--native-charts-and-tables] [--with-notes | --no-notes] [--with-animations | --no-animations] [-a none] [--auto-advance <s>] [--kiosk] [--conversion-trace <path>] [--image-sizing display] [--reflow-text] [--no-merge] [--json]
   ```
   Pass `--with-notes` and `--with-animations` on ordinary Quick Mode runs when those deliverables are enabled (so missing `notes/total.md` or `animations.json` fails fast instead of silently reporting `absent`), and pass `--native-charts-and-tables` for explicit editable charts/tables or structured `chart`/`table` slots (safe no-op when no native markers exist). `quick-verify` deterministically runs only needed inline expanders → final `svg_quality_checker` → `total_md_split.py` → `animation_config.py validate` → `svg_to_pptx.py --quick-generate --draft` → `pptx_preview.py --odp --json` (auto-skipped if LibreOffice is unavailable; never install LibreOffice) → `pptx_delivery_check.py`, returning a compact summary (`carriers`, `typography`, `postflight`, `delivery`, and `contact_sheet.png`).
5. **Bounded visual inspection & publish (`exports/` holds ONLY final deliverables)**:
   - Review `[CARRIERS]`, `checker.typography`, and `checker.warning_summary` per `executor-base.md` §3. When `preview_status: passed`, visually inspect `validation/preview/contact_sheet.png` **once** on a vision host and open individual `png/slide-XX.png` for visually flagged pages or reported `text_container_overflow` / `crowded_sibling_panels` / `cjk_orphan_wrap` / `deck_table_overuse` / `deck_flat_visual_craft` / `smallest_slides` / `readability_small_text_ratio` outliers; when LibreOffice was unavailable (`preview_status: skipped_no_libreoffice`), skip contact-sheet inspection and never read stale previews.
   - **Aesthetic & technical veto gate**: fix every real blocker **and** clear visual-craft defect on affected slide functions before publishing — allow **at most ONE dedicated visual-polish repair pass** after technical/delivery blockers clear (retries caused solely by mechanical export/PDF/glyph blockers do **not** consume your visual-polish pass). Specifically reject and upgrade before publishing if the preview shows: (a) overlap, clipping, broken image, illegible contrast, or undersized main body copy; (b) a bare/empty cover or missing true `role="closing"` slide lacking surface depth or visual anchor; (c) `3+` full-page spreadsheet-like table slides where a map, diagram, or chart fits better (`deck_table_overuse` / `deck_flat_visual_craft`); or (d) unresolved `cjk_orphan_wrap` warnings, bare unlabeled map dots, razor-sharp `rx=0` SmartArt-like boxes, repeated identical header skeletons with dead white voids, or unbalanced half-empty cards. If `quick-verify` passes with 0 errors, 0 warnings, and strong editorial visuals, publish immediately — never loop chasing sub-pixel tweaks or eliminating `smallest_slides`.
   - Promote the exact verified draft into `exports/` and snapshot `backup/<timestamp>/svg_output/`:
     ```bash
     python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --publish-draft [--also-pdf]
     ```
     (`--also-pdf` only when PDF was explicitly requested **and** `preview_status: passed`; if LibreOffice is unavailable, report that PDF delivery is blocked without running `--also-pdf`).
6. **Narration audio (if enabled)**: run [`generate-audio`](../stages/generate-audio.md) after validated export.
7. **Post-delivery revision**: revise affected slide functions/notes/`animations.json` (renumbering references if slides are added/removed/moved; never regenerate AI images unprompted), rerun `quick-verify`, and `--publish-draft` (+ `beautify_inventory.py --verify` per [`beautify-pptx.md`](./beautify-pptx.md) §7 for Beautify).

Report the published PPTX (and any narrated PPTX/MP4), image sources used, material `[POSTFLIGHT]` / delivery advisories, and any no-AI replan. On request, archive `analysis/design_spec.as-built.md` with `python3 "${SKILL_DIR}/scripts/project_manager.py" reconstruct-spec "<project_path>" --json`.
