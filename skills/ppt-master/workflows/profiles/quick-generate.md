---
description: Quick Mode (default for Generate PPTX) — full mental 10-dimension design_spec planning plus single-pass direct authoring without writing spec/lock files or pausing, using unrestricted mutable defaults, on-demand specialist tools, single-command quick-verify, and verified PPTX delivery.
---

# Quick Mode (default)

> **Unified authoring — full 10-dimension mental `design_spec` planning and slide writing happen in one uninterrupted pass** (CLI `--quick-generate`). No Confirm UI, `design_spec.md`, `spec_lock.md`, or full catalog preloading — every unspecified planning choice starts as a mutable Reference in active context that evolves freely on canvas. Flat exports automatically derive native PowerPoint theme colors, theme fonts, and master text sizes from finished SVGs. For interactive upfront confirmation, a written 10-section `design_spec.md`, `spec_review`, or `split` handoff, use [Guided Mode](../generate-pptx.md).

Choose native capabilities by content without quotas ([`executor-base.md`](../../references/executor-base.md) §1.3).

---

## 1. Profile Boundary & Efficiency Discipline

- **Unrestricted by default**: anything the user specifies upfront binds; **everything left unspecified starts unrestricted** so you design directly for the material without pausing (pause only on user interruption or an unresolved hard prerequisite). Decisions stay in active context — never create root `design_spec.md`, `spec_lock.md`, or `confirm_ui/` artifacts. Artifact roles still follow [`artifact-ownership.md`](../../references/artifact-ownership.md).
- **Production defaults** (explicit user instructions always win): Speaker Notes and Custom Animations start **ON** for ordinary decks (Image to PPTX keeps both OFF unless requested; Beautify follows [`beautify-pptx.md`](./beautify-pptx.md) §5 source-matched rules); Narration Audio starts **OFF** (narration requires notes).
- **Stay fast on workflow overhead, never skimp on slide craft**:
  - Batch independent reads and commands. Use the planning references in §2 and the resident bundle in §3. Keep deep specialists, unselected catalog leaves and post-authoring manuals behind their triggers.
  - Use the inline examples and the relevant tool's `describe` or `--help` for syntax. Reserve standalone CLI documentation for unresolved details.
  - For motion: author compatible direct-root `<g id>` Morph endpoints while building slides (`executor-base.md` §1.3), and load `animations.md` + `customize-animations.md` **only in §4 after all slides are authored** (for explicit static requests, skip choreography and pass `--no-animations`; note export still reads a default `animations.json` for `auto_advance`, so a malformed file blocks export).

---

## 2. Source Intake & Light Asset Prep

After intake, apply [`visual-intent.md`](../../references/visual-intent.md) §§1–2, including composition recall, before asset selection even for text-only briefs. Fast local tools (`geo_map.py`, `image_treat.py`, `svg_draft.py`) run on demand during §3 authoring.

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
     This isolates each deck under `analysis/reference_decks/<slug>/` with SVG slides, `summary.json` (canvas, top exact HEX colors, fonts, per-slide structure, reusable images with master/layout tags), `assets_sheet.png` (when raster assets exist), and `preview/contact_sheet.png` (path reported in `contact_sheet`; `null` when LibreOffice is unavailable). Read `summary.json`, inspect `preview/contact_sheet.png` (when non-null) and `assets_sheet.png` on a vision host, and read representative `authoring-svg/` slides to internalize palette, typography, and layout rhythm; copy only genuinely reusable generic background/brand assets into `images/` (and refresh `analyze_images.py`), then continue to §2.4 with the reference aesthetic in hand.
4. **Pre-asset full 10-dimension mental `design_spec` & selective style absorption (think deeply in active context — never write `design_spec.md` or pause)**:
   Load [`plan-core.md`](../../references/plan-core.md), [`visual-intent.md`](../../references/visual-intent.md) and [`canvas-formats.md`](../../references/canvas-formats.md) before sourcing external images or writing P01, and work through all ten `design_spec` dimensions silently in active context so every slide belongs to one deeply reasoned editorial and visual system:
   - **Free design** — Read [`visual-styles/_index.md`](../../references/visual-styles/_index.md) and apply §§2–3 (open exploration of ≥3 relevant leaves, no fixed upper cap). If narrative structure is open, consult [`modes/_index.md`](../../references/modes/_index.md). Retain all adopted leaves and their complementary roles for §3, carrying their shape language and framing (not only palette and typography) into cross-slide motifs.
   - **Editorial rhythm & visual needs** — Apply `plan-core.md` §§2–5 to the opening, the resolution, reading distance, essential evidence, the whole-roster rhythm check and which slides need prepared imagery or maps (including on text-only briefs). Settle visual direction, register and imagery needs before recalling compositions or sourcing assets.
   - **Visual composition recall (before settling §IX compositions)** — Run `composition_recall.py` per [`visual-intent.md`](../../references/visual-intent.md) §2 (matching `--tone` to register, default `--sample` 9 for a 3×3 preview on vision hosts, fresh `--preview "<project_path>/analysis/recall_options.png"` path per call; inspect the rendered silhouettes on vision hosts or `contour`/`tone`/`roles`/`framing`/`cue` on non-vision hosts, and re-query once if nothing fits). **Record each adopted handle (`studio:<page>`, `C<NNN>`, `B<NNN>`) onto its §IX `Composition` entry** (updating handles if §2.5 assets change), check `asset_needs` / `tool_hint` before §2.5 asset prep, and plan arrival or scrolling-strip Morph endpoints per `plan-core.md` §4.1 where motion fits.
   - **Full planning depth, mutable Reference semantics**: synthesize all ten dimensions — communication contract & reading mode (`§I`), canvas (`§II`), concrete visual & spatial identity (`§III` — ground polarity, color roles, surface/framing language, recurring motif), typography and hierarchy (`§IV`), layout/whitespace grammar (`§V`), icon strategy (`§VI`), chart/table/diagram opportunities (`§VII`), scene/photo/illustration kit & cross-slide continuity (`§VIII`), whole-roster arc with `Relationships`, `anchor`/`dense`/`breathing` rhythm, and a bespoke `Composition` for every slide per `plan-core.md` §4.1 (`§IX`), and speaker-notes division (`§X`). Keep explicit choices binding and adapt open proposals on canvas while maintaining one coherent visual identity.
5. **External & local visual assets** — Build the §2.4 planned visual kit before P01 per [`plan-core.md`](../../references/plan-core.md) §§5–5.1. Curate supplied photos first and honor the documentary boundary for real identities, artifacts, specimens and precision macros; then, unless a concrete subject, fidelity or no-image reason rules them out, prepare **reusable exposed canvas grounds** (1–2 low-contrast AI material/light textures or `--blur` photo bases; skip behind full-bleed heroes), a cohesive **spot-illustration `Illustration Sheet`** (`slice_images.py` for recurring accents/concepts), `geo_map.py --svg-out ... --coords-out ...` for geographic stories, and `icon_sync.py`. Never skip sourcing on text-only briefs, and never drop AI grounds, spot illustrations, or planned imagery merely because source photos exist or extra tool calls feel slower.
   - **Image planning** — Use [`image-layout-patterns.md`](../../references/image-layout-patterns.md) §§2, 7 early when subject framing or a cutout changes acquisition. Reuse it in §3.
   - **Web images** → load [`image-base.md`](../../references/image-base.md) + [`image-searcher.md`](../../references/image-searcher.md) (subject-aware hybrid: `--batch` for stock/moods; bounded host search + `--from-url --batch` or `wikimedia` for exact entities; `Needs-Selection` / `Needs-Manual` block export).
   - **AI images & slices** → load [`image-base.md`](../../references/image-base.md) + [`image-generator.md`](../../references/image-generator.md). Apply §§2–3 for every adopted rendering leaf and the cross-scene `reference_image` ban. Follow §4.3 for sheets and §4.4 for registered plates. Use §7 for `auto` fallback and exhausted automation. Replan without AI if exhausted, continue without pausing and disclose the change.
   - **Icons (if needed)** → pick one primary bundled library (`tabler-outline`, `tabler-filled`, `phosphor-duotone`, or `chunk-filled`, plus optional `simple-icons`) and run one `icon_sync.py search-batch --library <lib> <terms...>` + one `icon_sync.py <project_path> <lib/name...>`.
   - After adding new files under `images/` via web/AI/slicing, refresh `python3 "${SKILL_DIR}/scripts/analyze_images.py" "<project_path>/images"` and ensure every file-backed image is terminal (`Existing`, `Generated`, `Sourced`, or `Rendered`).

---

## 3. Unified Design & Direct SVG Authoring

Before P01, load the [Executor Reference Bundle](../../references/executor-base.md#executor-reference-bundle) in one parallel batch, reusing §2 selections. Include the [SVG core](../../references/shared-standards-core.md), [semantic markers](../../references/semantic-svg.md), [image patterns](../../references/image-layout-patterns.md), [preset](../../references/preset-shape-vocabulary.md), [chart](../../templates/charts/chart-vocabulary.md), [table](../../templates/tables/table-vocabulary.md) and [icon](../../templates/icons/README.md) vocabularies plus selected mode/style leaves. Apply its `text_measure.py calibrate` step once with the active `--role` values.

- **Live Preview (default before P01, outside Image to PPTX)**: start `python3 "${SKILL_DIR}/scripts/svg_editor/server.py" "<project_path>" --live --daemon` before P01 without waiting and report its actual URL per [`live-preview`](../stages/live-preview.md) and [`failure-recovery.md`](../governance/failure-recovery.md) §1.

**Flat authoring** — Author each slide serially in `svg_output/` per [`executor-base.md`](../../references/executor-base.md) §1.1: materialize every slide that adopts a §2.4 recalled study handle, overview-to-zoom detail (`g.photo_view(...).detail(...)`) or shaped/curved/multi-window photo layout via `svg_slide.py` (`s.study("<handle>")` / `s.photo_groups(...)`) and hand-write raw native SVG for the remaining pages. Carry the §2.4 mental `Composition` into each page and adapt it to the actual assets without dropping adopted shaped silhouettes back into plain rectangles.

- **On-demand specialist loads (read ONLY when a slide actually uses them)**:
  - Custom native data objects / chart-table validation → [`native-data-interface.md`](../../references/native-data-interface.md) §2 (`visualization_recall.py validate`).
  - Advanced shape adjustments / custom preset raw-SVG authoring → [`native-shape-authoring.md`](../../references/native-shape-authoring.md).
  - Spatial topology → [`executor-structure.md`](../../references/executor-structure.md) + [`topology-assembly.md`](../../references/topology-assembly.md).
  - Advanced image composition → [`executor-image.md`](../../references/executor-image.md) §1 and [`image-layout-spec.md`](../../references/image-layout-spec.md) §4.
  - Structured templates → [`executor-structured.md`](../../references/executor-structured.md) and [`pptx-structure-interface.md`](../../references/pptx-structure-interface.md).
  - Image to PPTX → [`image-to-pptx.md`](./image-to-pptx.md) §§4–7.
- **On-demand assets** — Use the native capabilities in `executor-base.md` §1.3. Run targeted local tools, icon syncs or permitted single image fetches as needed.
- **Canvas & filenames**: shared exact `viewBox` across all pages (`0 0 1280 720` default), `lang="<BCP-47>"` on every root `<svg>`, zero-padded filenames (`01_cover.svg` …) in `svg_output/`. Flat free-design/Brand/Style pages carry root `data-pptx-page-role`; installed Layout/Deck templates emit structured Slide SVGs (omitting `data-pptx-page-role`) unless explicitly visual-only.
- **Early sanity gate (`7+` slides)**: author `P01–P05` first, expand pending declarations per `executor-base.md` §3, and run `python3 "${SKILL_DIR}/scripts/svg_quality_checker.py" "<project_path>" --quick-generate --canonical-authoring --stage early --receipt json`. Review the receipt per `executor-base.md` §3 and resolve systematic issues before `P06`.

---

## 4. Single-Command Verify, Bounded Check & Publish

1. **Charts verification (only if data charts exist)**: run the Quick Mode branch of [`verify-charts`](../stages/verify-charts.md).
2. **Speaker Notes (when enabled)**: load [`executor-notes.md`](../../references/executor-notes.md) and write `<project_path>/notes/total.md` (`# Slide <N>` sections separated by `---`, matching `svg_output/` slide count).
3. **Motion & sound (when custom motion is enabled or `animations.json` exists)**: load [`animations.md`](../../references/animations.md) + [`customize-animations`](../stages/customize-animations.md) after materializing required targets per `executor-base.md` §3 and author `animations.json` (optional post-motion sound per `animations.md` §2.2).
4. **Run single-command `quick-verify`**:
   ```bash
   python3 "${SKILL_DIR}/scripts/project_manager.py" quick-verify "<project_path>" [--native-charts-and-tables] [--with-notes | --no-notes] [--with-animations | --no-animations] [-a none] [--auto-advance <s>] [--kiosk] [--conversion-trace <path>] [--image-sizing display] [--reflow-text | --no-merge] [--json]
   ```
   Pass `--with-notes` and `--with-animations` on ordinary Quick Mode runs when those deliverables are enabled (so missing `notes/total.md` or `animations.json` fails fast instead of silently reporting `absent`), and pass `--native-charts-and-tables` for explicit editable charts/tables or structured `chart`/`table` slots (safe no-op when no native markers exist; if SVG declares native chart/table replacements without that flag, `quick-verify` surfaces a `[NATIVE]`/`native_objects` advisory so you can re-run with `--native-charts-and-tables` when intended). `quick-verify` deterministically runs only needed inline expanders → final `svg_quality_checker` → `total_md_split.py` → `animation_config.py validate` → `svg_to_pptx.py --quick-generate --draft` → `pptx_preview.py --odp --json` (auto-skipped if LibreOffice is unavailable; never install LibreOffice) → `pptx_delivery_check.py`, returning a compact summary (`carriers`, `native_objects`, `typography`, `postflight`, `delivery`, and `contact_sheet.png`).
5. **Bounded visual inspection & publish (`exports/` holds ONLY final deliverables)**:
   - Before revising a flat-looking preview, check the page against `unpreviewed_effects` when present.
   - Apply `executor-base.md` §3 to the receipt and `delivery.wraps`. With vision and `preview_status: passed`, inspect `validation/preview/contact_sheet.png` once and open `png/slide-XX.png` for flagged pages. Never use stale previews.
   - **Publish gate** — Resolve all blockers and clear visual defects. Check audience intent and register fit per `visual-intent.md` §§1–2 (confirm expressive decks preserve distinctive visual identity rather than collapsing into repetitive rectangular cards), wording, caveats, map labels and installed Layout/Deck structure. Allow one dedicated visual repair pass after blockers clear, excluding mechanical export, PDF or glyph retries. Publish immediately on a clean pass.
   - Promote the exact verified draft into `exports/` and snapshot `backup/<timestamp>/svg_output/`:
     ```bash
     python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --publish-draft [--also-pdf]
     ```
     (`--also-pdf` only when PDF was explicitly requested **and** `preview_status: passed`; if LibreOffice is unavailable, report that PDF delivery is blocked without running `--also-pdf`).
6. **Narration audio (if enabled)**: run [`generate-audio`](../stages/generate-audio.md) after validated export.
7. **Post-delivery revision**: revise affected SVG pages per `executor-base.md` §3, notes and `animations.json` (renumbering references if slides are added/removed/moved; never regenerate AI images unprompted), rerun `quick-verify`, verify every revised visual page via step 5's preview inspection, and `--publish-draft` (+ `beautify_inventory.py --verify` per [`beautify-pptx.md`](./beautify-pptx.md) §7 for Beautify).

Report the published PPTX (and any narrated PPTX/MP4), image sources used, material `[POSTFLIGHT]` / delivery advisories, any no-AI replan, and a one-line summary of used vs omitted default capabilities (canvas grounds, spot illustration sheet, recalled compositions, native charts/tables/presets/diagrams/maps/icons) stating the concrete subject, fidelity, or environment reason for each omitted item (honest subject-fit omissions are expected; never force unneeded clutter). On request, archive `analysis/design_spec.as-built.md` with `python3 "${SKILL_DIR}/scripts/project_manager.py" reconstruct-spec "<project_path>" --json`.
