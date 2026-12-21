---
description: Standard Mode (default Generate PPTX profile) for direct one-pass authoring with unrestricted defaults, signature native PowerPoint capabilities, automatic theme derivation, and verified PPTX delivery.
---

# Standard Mode (Default Generate Profile)

> **Default Generate PPTX runtime** (CLI compatibility flag `--quick-generate`): completes one uninterrupted run without Strategist, Confirm UI, `design_spec.md`, or `spec_lock.md`. Removing upfront bureaucracy never compromises source fidelity, visual craft, or native PowerPoint quality — flat exports automatically derive native PowerPoint theme colors, theme fonts, and master text sizes from your authored SVGs, and `project_manager.py reconstruct-spec` can archive an as-built `design_spec.as-built.md` anytime after delivery. For interactive confirmation, custom palette selection via UI, `spec_review`, or `split` handoff, use **Advanced Mode** ([`generate-pptx.md`](../generate-pptx.md)).

## Signature Capabilities Spotlight (PPT Master's Edge — Use Freely Where Content Invites Them)

Standard Mode puts PPT Master's full PowerPoint-native toolkit directly in your hands via `svg_slide.py` (no quotas — activate what genuinely elevates clarity and editorial impact):

- **Bespoke per-slide composition & shaped photography**: continuous focal framing + shaped clips (`arch`, `snip1Rect`, `ellipse`, polygons) + automatic shadowed clipped frames (`g.photo(..., clip=..., filter=shadow)`) + silky 7-stop `s.scrim()` over full-bleed hero/chapter/closing spreads.
- **Native DrawingML effects**: soft `s.glow()` & `s.drop_shadow()`, 54 native vector `s.pattern()` fills (`smGrid`, `dotGrid`, `ltUpDiag`, `diagCross`, `pct10`, `weave`, `plaid`, ...), preset dashes (`dash="dash"|"dot"|"dashDot"|"lgDash"`) & native arrow/dot markers (`marker_end="arrow"|"stealth"|"dot"`), precision `g.ring()` / `g.arc()` radial gauges, and enhanced `g.text()` (gradient fills, solid strokes, rotation, and native `sup`/`sub` spans instead of missing Unicode subscript glyphs).
- **Offline real maps, native charts & tables**: `geo_map.py` Natural Earth maps with exact JSON overlay coordinates (or `--fragment-out` editable native regions); `data_visual_svg.py` / `s.chart()` / `s.table()` compiling real embedded Excel workbooks and editable PowerPoint tables (`--native-charts-and-tables`), plus bespoke chart templates via `visualization_recall.py`.
- **Office presets, Booleans, diagrams & icons**: 187 adjustable `g.preset()` contours, true `g.boolean("subtract"|"intersect"|"union", ...)` cutouts, 11 structural/flow diagram families (`s.diagram()` via `diagram_fragment_svg.py`), `s.mermaid()`, `svg_draft.py` procedural cutaways, 5 bundled vector icon libraries (`icon_sync.py`), always-native OMML math (`s.formula()`), and Morph continuity + native transitions/animations.

---

## 1. Profile Boundary

- **Authority & unrestricted default**: anything the user specifies upfront is a binding constraint; **everything left unspecified starts unrestricted** so the main agent designs freely for the content without artificial locks or pausing (pause only on user interruption or an unresolved hard prerequisite). Decisions live in active context only — no root `design_spec.md`, `spec_lock.md`, or `confirm_ui/` artifacts (losing context restarts a clean Quick run). Artifact roles still follow [`artifact-ownership.md`](../../references/artifact-ownership.md).
- **Optional production defaults** (explicit user instructions always win): Speaker Notes and Custom Animations start ON for ordinary Quick (Image to PPTX keeps both OFF unless requested; Beautify Quick follows [`beautify-pptx.md`](./beautify-pptx.md) §5 source-preserving decisions); Narration Audio starts OFF (narration requires notes).
- **Pre-P01 motion discovery**: evaluate once before P01 and carry the decision into §4:
  - Default ordinary Quick (and Quick video per [`video-design.md`](../../references/video-design.md)): load [`animations.md`](../../references/animations.md) before SVG, author compatible Morph endpoints with recorded partner IDs whenever adjacent beats share one mental map with a legible delta, and run [`customize-animations`](../stages/customize-animations.md) after final checker and notes.
  - Explicit deck-wide entrance or transition-only request → skip custom stage; load `animations.md` before export for exporter flags (`-a auto` / `-a <effect>`, or `-a none` with `-t <effect>` for transition-only, overriding any existing sidecar).
  - Explicit all-motion-off / static request → load nothing; export with `--no-animations` (bypasses any existing sidecar).
  - Image to PPTX or Beautify Quick without a motion request → follow the profile's decision (no unrequested sidecar; keep default `fade` / `none`, or `--no-animations` when static).

---

## 2. Source and Resource Preparation

1. **Source intake**:
   - Topic-only / critical factual gaps → [`topic-research`](../stages/topic-research.md) (gaps only; facts JSON is the sole URL authority; closed/Image-to-PPTX corpora stay within source material).
   - Image to PPTX frames → skip `source_to_md.py`; normalize ordered frame roster and write `analysis/reconstruction_inventory.json`.
   - PDF / Office / XLSX / PPTX / EPUB / HTML / URL → `python3 ${SKILL_DIR}/scripts/source_to_md.py <inputs...>` (orientation review per [`conversion.md`](../../scripts/docs/conversion.md) when sideways). CSV/TSV/Markdown → read directly (read only relevant sections of book-length conversions).
   - Load `video-design.md` now if delivery is recorded/self-running/video or a final/literal narration script is supplied.
2. **Template branch** (Image to PPTX always uses free design):
   - **Exact workspace root(s) supplied** (≤1 per kind): load [`apply-template-workspace`](../stages/apply-template-workspace.md), run read-only preflight (never scan library or fuzzy-match bare names), pass structure owner's exact registered canvas (Layout before Deck; explicit user canvas wins) to `init --format` only when it matches a registered format.
   - **No exact root**: free design (bare template/brand/style names are brief input only).
3. **Initialize & import**:
   ```bash
   python3 ${SKILL_DIR}/scripts/project_manager.py init <project_name> --quick-generate
   python3 ${SKILL_DIR}/scripts/project_manager.py import-sources <project_path> <sources...> [research_pair...]
   ```
   Pass `--format <registered_format>` only for an exact registered canvas (otherwise first SVG's viewBox is authoritative). Check `import-sources` `skipped` reasons and treat failed/missing inputs as absent. Keep EMF/WMF vectors native (never PNG); see [`project.md`](../../scripts/docs/project.md).
4. **Install templates (if supplied)**: run `apply-template-workspace`, read each installed `templates/design_spec.<kind>.<id>.md` and every Layout/Deck SVG prototype once, and freeze one **Template Application paragraph** in context (which prototypes to use/skip/repeat/adapt, and for `replication_mode: mirror`, whether to preserve topology literally or redesign). If `images/` is non-empty after import or template installation, run `python3 "${SKILL_DIR}/scripts/analyze_images.py" <project_path>/images` and read `analysis/image_analysis.csv` before step 6.
5. **Load planning-capability batch once**:
   ```
   Read ${SKILL_DIR}/references/plan-core.md
   Read ${SKILL_DIR}/references/canvas-formats.md
   Read ${SKILL_DIR}/references/modes/_index.md
   Read ${SKILL_DIR}/references/visual-styles/_index.md
   Read ${SKILL_DIR}/references/image-renderings/_index.md
   Read ${SKILL_DIR}/templates/icons/README.md
   Read ${SKILL_DIR}/templates/charts/chart-vocabulary.md
   Read ${SKILL_DIR}/templates/tables/table-vocabulary.md
   ```
6. **Resolve one complete solution in context** (never three candidates): select bases from the three indexes only (never glob their directories or read unselected siblings), freeze mode/style/rendering IDs, read once only those exact detail files (novel custom reads none), apply [`visual-styles/_index.md`](../../references/visual-styles/_index.md) §2's subject-derived shape-language check, and articulate positive cross-page visual identity per [`visual-styles/_index.md`](../../references/visual-styles/_index.md) §3 and its capability boundary. Resolve: beats & cross-slide continuity / Morph states (`plan-core.md` §4), production outcomes, exact slide roster + core messages + varied per-page macro composition across roles, canvas + BCP-47 `lang` (written on every root `<svg>` — Quick's sole language channel; the first slide also informs theme font derivation when declared), reading mode & typography anchors (`canvas-formats.md` § Typography Scale Start + `shared-standards-core.md` §4.1), semantic color roles paired per recurring light/dark surface, per-page density (`anchor`/`dense`/`breathing`), per-page `Relationships`, optional motif, `plan-core.md` §4 whole-roster rhythm / cover impact / closing impact check, and resource needs (`plan-core.md` §§5, 5.1, 5.2 — including each image's intended visual role, any evidence it must support, its crop policy, and any pre-authoring derivatives/textures/layers from the §5.1 capability table needed before §3; validate Chart/Table refs via `visualization_recall.py validate` and decide per-object `Native-ready` against `native-data-interface.md` §2). Segment any final/literal narration script into `notes/total.md` (`# Slide <N>`, `---`) verbatim before P01.
7. **Prepare needed project-local resources before §3**:
   - **Supplied/extracted images**: copy to `images/` and preserve licence terms in `image_sources.json` (`image-base.md` §4).
   - **Icons**: use `icon_sync.py search-batch --library <lib> <term1> <term2> ...` for multiple concepts (`search` for one, never shell loops). Sync one primary stylistic library plus optional `simple-icons` brands via `icon_sync.py` (`templates/icons/README.md`). Prepare reusable drawings directly under `icons/custom/` before §3.
   - **AI images & slices**: `image-base.md` + `image-generator.md` (chosen rendering bases only), `image_prompts.json` + sidecar; run `slice_images.py --trim --alpha --strict-alpha` (`--bg KEY_HEX` for chroma-key) and verify every `slice_names` PNG exists.
   - **Quick exhausted-automation no-AI replan**: follow [`image-generator.md`](../../references/image-generator.md) §7 without pausing or entering manual fallback; disclose in the final report.
   - **Web images**: `image-base.md` + `image-searcher.md` (`Needs-Selection` / `Needs-Manual` block; vision fetches one adopted-page package only after search exhausts).
   - **Scripted visual assets (`script`)**: follow [`plan-core.md`](../../references/plan-core.md) §5.1 and [`image-base.md`](../../references/image-base.md) §1 (`geo_map.py` basemaps + `--coords-out` JSON under `analysis/`, or saved `project/scripts/` visual-plate generators) before §3.
   - **Pre-built procedural SVG fragments** ([`plan-core.md`](../../references/plan-core.md) §5.1) — `svg_draft.py describe` → `project/scripts/<name>.py` → `project/fragments/<name>.svg` + `svg_components.json` `"file"` (optional `svg_draft.py preview`). §3 also permits on-demand drafting (`executor-base.md` §3).
   - **Prepared derivatives** — Prepare planned derivatives upfront (such as focal crops via `image_treat.py --crop-aspect --focal`), or create deterministic `image_treat.py` pixel derivatives on the fly during §3 authoring and §4 post-preview polish (`plan-core.md` §5.1; `no-crop` still forbids `--crop-aspect`). Follow [`image-base.md`](../../references/image-base.md) §§1–2 after the source is usable.
   - **Formulas & hyperlinks**: keep exact LaTeX / URI / `#slide-N` in context (no manifest).
   - Run `python3 ${SKILL_DIR}/scripts/analyze_images.py <project_path>/images` after `images/` changes. Verify every file-backed image is terminal (`Existing`, `Generated`, `Sourced`, or `Rendered` per [`svg-image-embedding.md`](../../references/svg-image-embedding.md)).

---

## 3. Direct SVG Authoring

Load the compact resident Executor authority before P01 and inspect the Python slide-composer API once:
- **Always resident before P01**: [`executor-base.md`](../../references/executor-base.md) plus `python3 "${SKILL_DIR}/scripts/svg_slide.py" describe`.
- **When Speaker Notes are enabled**: load [`executor-notes.md`](../../references/executor-notes.md) when validating or authoring `notes/total.md`.
- **Conditional routes & on-demand lookups only** (do not preload before P01):
  - Installed Layout/Deck structure (unless an explicit visual-only instruction keeps pages flat per [`apply-template-workspace.md`](../stages/apply-template-workspace.md) §4): load `executor-structured.md`, [`pptx-structure-interface.md`](../../references/pptx-structure-interface.md), [`shared-standards-core.md`](../../references/shared-standards-core.md), and [`semantic-svg.md`](../../references/semantic-svg.md).
  - `Image to PPTX` OCR hand-finishing or hand-written raw SVG: load [`shared-standards-core.md`](../../references/shared-standards-core.md) and [`semantic-svg.md`](../../references/semantic-svg.md).
  - Deep raw-SVG lookup only if needed beyond `svg_slide.py describe` and tool `describe`: [`preset-shape-vocabulary.md`](../../references/preset-shape-vocabulary.md), [`native-shape-authoring.md`](../../references/native-shape-authoring.md), and the remaining specialist manuals indexed in `executor-base.md` (plus any resolved Chart/Table catalog leaf via `executor-visualization.md`).

**Binding**: `executor-base.md` binds Quick identically to Default except `Default only` lock/export handoffs (replaced by §2 context anchors and §4). All slide authoring stays in the current main agent ([`executor-base.md`](../../references/executor-base.md) §3).

- **Canvas & filenames**: exact viewBox shared across all pages (`0 0 1280 720` default); zero-padded filenames (`01_cover.svg` …) in a clean `svg_output/`.
- **PPTX structure**: free design / Brand / Style-only → flat Slide-local SVG with root `data-pptx-page-role`. Installed Layout or Deck → complete all-or-none structured Slide SVG (preserving/adapting prototype root Master/Layout/slots, omitting `data-pptx-page-role`), staying flat only under an explicit visual-only instruction (`apply-template-workspace.md` §4).
- **Typography calibration**: use target-installed/approved fonts (`shared-standards-core.md` §4.1), never host fonts. For `svg_slide.py` flat decks, `g.text()` measures and wraps directly through `text_measure.py` at compose time (no separate calibration call needed). For hand-authored raw SVG, structured prototypes, or `Image to PPTX`, run once before P01:
  ```bash
  python3 ${SKILL_DIR}/scripts/text_measure.py calibrate <project_path> --role <name>:<family>:<size> [...]
  ```
  (Add `--sample "<line>"` for non-CJK/Latin scripts.) Estimate all pages from this table; never call `text_measure.py measure` phrase-by-phrase or trim wording to satisfy an estimate.
- **Authoring stack** — For ordinary flat Quick and Beautify Quick decks, write `<project_path>/scripts/build_slides.py` using `svg_slide.py` with **one bespoke composition function per slide** (`slide_01_*()` … `slide_N_*()`), applying the native capability menu and visual craft in `executor-base.md` (never a single generic template loop). Image to PPTX follows its own [reconstruction stack](./image-to-pptx.md) §§4–7.
- **Cadence**: compose flat decks via `build_slides.py` (or hand-author raw SVG / structured prototypes in ordered batches of up to **5 parallel file writes per turn** without stopping). On rosters of **7+ pages**, author `P01–P05` first, complete inline expansion per `executor-base.md` §3, and run the §4 checker with `--stage early --receipt json`. Emit `gate-signal: method=<rule or none> | page-local=<count> | not-exercised=<list>`, resolve method-level issues before P06, and fix page-local bugs in one consolidated pass (`≤6` pages skip early gate). Every checker call must follow a gate point or one consolidated repair pass.

---

## 4. Export

1. **Expansion and charts** — Complete inline expansion per `executor-base.md` §3. If data-driven charts exist, run the Quick branch of [`verify-charts`](../stages/verify-charts.md).
2. **Lockless final check (Mandatory)** — Expand any new inline declarations from repairs, then run
   ```bash
   python3 "${SKILL_DIR}/scripts/svg_quality_checker.py" "<project_path>" --quick-generate --canonical-authoring --stage final --receipt json
   ```
   The checker saves the export report (`--json` alone keeps text stdout) and reports a non-blocking `typography` distribution summary. Review `carriers` per `executor-base.md` §3 `[CARRIERS]`. Fix all `blocking` errors and any review issues in one pass and re-verify once.
3. **Notes (when §1 active-context notes are enabled)**: follow [`executor-notes.md`](../../references/executor-notes.md) to validate frozen `notes/total.md` or generate from final SVGs, then split and verify every slide has a note file:
   ```bash
   python3 ${SKILL_DIR}/scripts/total_md_split.py <project_path>
   ```
4. **Motion & sound (when §1 resolved custom motion)**: run [`customize-animations`](../stages/customize-animations.md) after notes; optional post-motion sound per `animations.md` §2.2.
5. **Stage draft, verify, and publish native PPTX** (skip `finalize_svg.py`), applying §1's motion and notes decisions. `exports/` holds **only** user-requested final deliverables (one canonical PPTX per delivery; `--also-pdf` only when PDF was requested; never place `preview/`, intermediate drafts, or unsolicited `.zip` bundles in `exports/`):
   ```bash
   python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --quick-generate --draft                 # embeds notes & animations.json when present
   python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --quick-generate --draft --no-notes      # notes disabled
   python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --quick-generate --draft -a none         # transition-only (suppresses object builds)
   python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --quick-generate --draft --no-animations # explicit static (no transitions or builds)
   ```
   Append `--native-charts-and-tables` for explicit editable charts/tables or structured `chart`/`table` slots (safe no-op without `_native_charts_tables` tag when no slide declares native chart/table markers); `--image-sizing display` if oversized images reported; `--reflow-text` or `--no-merge` only on explicit text-flow or per-line requests (no multiline slots); deck-wide motion flags per `animations.md`. Draft staging verifies the matching `final` quality report fingerprint automatically and writes `validation/preview/draft.pptx` without touching `exports/` or `backup/`.
   - When LibreOffice (`soffice`/`libreoffice`) is already installed (never install it if unavailable), render the in-place preview bundle and visually inspect `validation/preview/contact_sheet.png` plus any dense/complex `png/slide-XX.png` pages on a vision host:
     ```bash
     python3 "${SKILL_DIR}/scripts/pptx_preview.py" "<project_path>/validation/preview/draft.pptx" --odp --json
     ```
   - Run delivery verification and write the receipt (omit `--pdf` and `--odp` when LibreOffice was unavailable):
     ```bash
     python3 "${SKILL_DIR}/scripts/pptx_delivery_check.py" "<project_path>/validation/preview/draft.pptx" \
       --pdf "<project_path>/validation/preview/draft.pdf" \
       --odp "<project_path>/validation/preview/draft.odp" \
       --receipt-out "<project_path>/validation/preview/delivery_receipt.json" --json
     ```
   - If visual inspection or delivery verification finds defects, repair the owning SVG/resource (including on-the-fly `image_treat.py` derivatives if needed), rerun the final checker, and loop over the fixed `validation/preview/draft.*` files (never create a spec/lock).
   - Once clean, promote the exact verified bytes into `exports/` and snapshot `backup/<timestamp>/svg_output/`:
     ```bash
     python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --publish-draft [--also-pdf]
     ```
6. **Narration audio (if enabled)**: run [`generate-audio`](../stages/generate-audio.md) after validated export.
7. **Post-delivery revision**: edit affected SVGs, `notes/total.md`, and `animations.json` directly (renumbering files/footers/TOC/notes/sidecars/hyperlinks/Morph `from` when adding/removing/moving slides; report AI images baked with old accents rather than regenerating unprompted), then re-run final checker, notes split (if changed), `animation_config.py validate`, and §4.5 (plus `beautify_inventory.py --verify` per [`beautify-pptx.md`](./beautify-pptx.md) §7 for Beautify projects).

Report the exported PPTX (and any narrated PPTX/MP4), resolved mode/style/image sources, material `[POSTFLIGHT]` and delivery warnings, and any Quick no-AI replan disclosures.
