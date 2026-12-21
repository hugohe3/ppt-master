---
description: Standard Mode (default Generate PPTX profile) for direct one-pass authoring with unrestricted defaults, signature native PowerPoint capabilities, automatic theme derivation, and verified PPTX delivery.
---

# Standard Mode (default)

> Run once without Strategist, Confirm UI, `design_spec.md` or `spec_lock.md` (CLI `--quick-generate`). Flat exports derive PowerPoint theme colors, fonts and master text sizes from finished SVGs. For interactive planning, `spec_review` or `split` see [Advanced Mode](../generate-pptx.md).

Choose native capabilities by content without quotas ([`executor-base.md`](../../references/executor-base.md) §1.3). The 187 Office presets include 176 shapes via `preset()` and 11 bindable connectors via `connector()`.

---

## 1. Profile Boundary

- **Authority & unrestricted default**: anything the user specifies upfront is a binding constraint; **everything left unspecified starts unrestricted** so the main agent designs freely for the content without artificial locks or pausing (pause only on user interruption or an unresolved hard prerequisite). Decisions live in active context only — no root `design_spec.md`, `spec_lock.md`, or `confirm_ui/` artifacts (losing context restarts a clean Standard Mode run). Artifact roles still follow [`artifact-ownership.md`](../../references/artifact-ownership.md).
- **Optional production defaults** (explicit user instructions always win): Speaker Notes and Custom Animations start ON for ordinary decks (Image to PPTX keeps both OFF unless requested; Beautify follows [`beautify-pptx.md`](./beautify-pptx.md) §5 source-preserving decisions); Narration Audio starts OFF (narration requires notes).
- **Pre-P01 motion discovery** — Resolve once and carry the decision into §4. With an existing `animations.json`, always resolve intent through [`customize-animations`](../stages/customize-animations.md) §1 before export.
  - Ordinary decks (including video per [`video-design.md`](../../references/video-design.md)): load [`animations.md`](../../references/animations.md) before SVG, plan shared states per `plan-core.md` §4, and run [`customize-animations`](../stages/customize-animations.md) after final checker and notes.
  - Deck-wide entrance or transition only, no sidecar → skip the custom stage. Use `animations.md` at export for `-a auto` / `-a <effect>` or `-a none -t <effect>` for transition only.
  - Explicit static request → skip new choreography. `--no-animations` disables visual transitions and object effects. Export still reads the default `animations.json` for `auto_advance`, so a malformed file blocks export.
  - Image to PPTX or Beautify without a motion request → follow the profile's decision without creating an unrequested sidecar.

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
6. **Resolve one complete solution in context** (never three candidates): select bases from the three indexes only (never glob their directories or read unselected siblings), freeze mode/style/rendering IDs, read once only those exact detail files (novel custom reads none), apply [`visual-styles/_index.md`](../../references/visual-styles/_index.md) §2's subject-derived shape-language check, and articulate positive cross-page visual identity per [`visual-styles/_index.md`](../../references/visual-styles/_index.md) §3 and its capability boundary. Resolve: beats & cross-slide continuity / Morph states (`plan-core.md` §4), production outcomes, exact slide roster + core messages + varied per-page macro composition across roles, canvas + BCP-47 `lang` (written on every root `<svg>` — the sole Standard Mode language channel; the first slide also informs theme font derivation when declared), reading mode & typography anchors (`canvas-formats.md` § Typography Scale Start + `shared-standards-core.md` §4.1), semantic color roles paired per recurring light/dark surface, per-page density (`anchor`/`dense`/`breathing`), per-page `Relationships`, optional motif, `plan-core.md` §4 whole-roster rhythm / cover impact / closing impact check, and resource needs (`plan-core.md` §§5, 5.1, 5.2 — including each image's intended visual role, any evidence it must support, its crop policy, and any pre-authoring derivatives/textures/layers from the §5.1 capability table needed before §3; validate Chart/Table refs via `visualization_recall.py validate` and decide per-object `Native-ready` against `native-data-interface.md` §2). Segment any final/literal narration script into `notes/total.md` (`# Slide <N>`, `---`) verbatim before P01.
7. **Prepare needed project-local resources before §3**:
   - **Supplied/extracted images**: copy to `images/` and preserve licence terms in `image_sources.json` (`image-base.md` §4).
   - **Icons**: use `icon_sync.py search-batch --library <lib> <term1> <term2> ...` for multiple concepts (`search` for one, never shell loops). Sync one primary stylistic library plus optional `simple-icons` brands via `icon_sync.py` (`templates/icons/README.md`). Prepare reusable drawings directly under `icons/custom/` before §3.
   - **AI images & slices**: `image-base.md` + `image-generator.md` (chosen rendering bases only), `image_prompts.json` + sidecar; run `slice_images.py --trim --alpha --strict-alpha` (`--bg KEY_HEX` for chroma-key) and verify every `slice_names` PNG exists. Full-canvas registered layers ([`image-generator.md`](../../references/image-generator.md) §4.4) must retain original canvas dimensions. Never use `--trim` on them.
   - **No-AI replan after automation fails**: follow [`image-generator.md`](../../references/image-generator.md) §7 without pausing or entering manual fallback; disclose in the final report.
   - **Web images**: `image-base.md` + `image-searcher.md` (`Needs-Selection` / `Needs-Manual` block; vision fetches one adopted-page package only after search exhausts).
   - **Scripted assets and derivatives** — Follow [`plan-core.md`](../../references/plan-core.md) §5.1 and [`image-base.md`](../../references/image-base.md) §§1–2. Prepare custom plates, planned fragments and registered layers upfront. Local maps, pixel treatments and `svg_draft.py` fragments may also run on demand under `executor-base.md` §§1.3, 3.
   - **Formulas & hyperlinks**: keep exact LaTeX / URI / `#slide-N` in context (no manifest).
   - Run `python3 ${SKILL_DIR}/scripts/analyze_images.py <project_path>/images` after `images/` changes. Verify every file-backed image is terminal (`Existing`, `Generated`, `Sourced`, or `Rendered` per [`svg-image-embedding.md`](../../references/svg-image-embedding.md)).

---

## 3. Direct SVG Authoring

Before P01 load [`executor-base.md`](../../references/executor-base.md) and run `python3 "${SKILL_DIR}/scripts/svg_slide.py" describe` once. Use this profile’s §2 context in place of Advanced Mode spec and lock fields and return here for §4 delivery. Follow the Executor Reference Bundle for conditional loads only.

- Structured pages → `executor-structured.md` + [`pptx-structure-interface.md`](../../references/pptx-structure-interface.md). For these, raw SVG or OCR finishing include [`shared-standards-core.md`](../../references/shared-standards-core.md) + [`semantic-svg.md`](../../references/semantic-svg.md).
- For contour selection and construction consult [`preset-shape-vocabulary.md`](../../references/preset-shape-vocabulary.md) and [`native-shape-authoring.md`](../../references/native-shape-authoring.md) as needed.

- **Canvas & filenames**: exact viewBox shared across all pages (`0 0 1280 720` default); zero-padded filenames (`01_cover.svg` …) in a clean `svg_output/`.
- **PPTX structure**: free design / Brand / Style-only → flat Slide-local SVG with root `data-pptx-page-role`. Installed Layout or Deck → complete all-or-none structured Slide SVG (preserving/adapting prototype root Master/Layout/slots, omitting `data-pptx-page-role`), staying flat only under an explicit visual-only instruction (`apply-template-workspace.md` §4).
- **Typography calibration**: use target-installed/approved fonts (`shared-standards-core.md` §4.1), never host fonts. For `svg_slide.py` flat decks, `g.text()` measures and wraps directly through `text_measure.py` at compose time (no separate calibration call needed). For hand-authored raw SVG, structured prototypes, or `Image to PPTX`, run once before P01:
  ```bash
  python3 ${SKILL_DIR}/scripts/text_measure.py calibrate <project_path> --role <name>:<family>:<size> [...]
  ```
  (Add `--sample "<line>"` for non-CJK/Latin scripts.) Estimate all pages from this table; never call `text_measure.py measure` phrase-by-phrase or trim wording to satisfy an estimate.
- **Authoring** — Follow `executor-base.md` §§1, 3 for per-slide functions, main-agent ownership and revision safety. Image to PPTX follows its [reconstruction stack](./image-to-pptx.md) §§4–7.
- **Cadence**: compose flat decks via `build_slides.py` (or hand-author raw SVG / structured prototypes in ordered batches of up to **5 parallel file writes per turn** without stopping). On rosters of **7+ pages**, author `P01–P05` first, complete inline expansion per `executor-base.md` §3, and run the §4 checker with `--stage early --receipt json`. Emit `gate-signal: method=<rule or none> | page-local=<count> | not-exercised=<list>`, resolve method-level issues before P06, and fix page-local bugs in one consolidated pass (`≤6` pages skip early gate). Every checker call must follow a gate point or one consolidated repair pass.

---

## 4. Export

1. **Expansion and charts** — Complete inline expansion per `executor-base.md` §3. If data-driven charts exist, run the Standard Mode branch of [`verify-charts`](../stages/verify-charts.md).
2. **Lockless final check (Mandatory)** — Expand any new inline declarations from repairs, then run
   ```bash
   python3 "${SKILL_DIR}/scripts/svg_quality_checker.py" "<project_path>" --quick-generate --canonical-authoring --stage final --receipt json
   ```
   The checker saves the export report (`--json` alone keeps text stdout) and reports a non-blocking `typography` distribution summary. Review `carriers` per `executor-base.md` §3 `[CARRIERS]`. Fix all `blocking` errors and any review issues in one pass and re-verify once.
3. **Notes (when §1 active-context notes are enabled)**: follow [`executor-notes.md`](../../references/executor-notes.md) to validate frozen `notes/total.md` or generate from final SVGs, then split and verify every slide has a note file:
   ```bash
   python3 ${SKILL_DIR}/scripts/total_md_split.py <project_path>
   ```
4. **Motion & sound (for custom motion or an existing sidecar)**: run [`customize-animations`](../stages/customize-animations.md) after notes; optional post-motion sound per `animations.md` §2.2.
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
   - If visual inspection or delivery verification finds defects, repair the affected page per `executor-base.md` §3 or its resource (including on-the-fly `image_treat.py` derivatives if needed), rerun the final checker, and loop over the fixed `validation/preview/draft.*` files (never create a spec/lock).
   - Once clean, promote the exact verified bytes into `exports/` and snapshot `backup/<timestamp>/svg_output/`:
     ```bash
     python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --publish-draft [--also-pdf]
     ```
6. **Narration audio (if enabled)**: run [`generate-audio`](../stages/generate-audio.md) after validated export.
7. **Post-delivery revision**: revise affected pages per `executor-base.md` §3 and update `notes/total.md` and `animations.json` as applicable (renumbering files/footers/TOC/notes/sidecars/hyperlinks/Morph `from` when adding/removing/moving slides; report AI images baked with old accents rather than regenerating unprompted), then re-run final checker, notes split (if changed), `animation_config.py validate`, and §4.5 (plus `beautify_inventory.py --verify` per [`beautify-pptx.md`](./beautify-pptx.md) §7 for Beautify projects).

Report the exported PPTX (and any narrated PPTX/MP4), resolved mode/style/image sources, material `[POSTFLIGHT]` and delivery warnings, and any no-AI replan.

On request, reconstruct `analysis/design_spec.as-built.md` after delivery with `python3 "${SKILL_DIR}/scripts/project_manager.py" reconstruct-spec "<project_path>" --json`.
