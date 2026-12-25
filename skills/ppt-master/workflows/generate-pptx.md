---
description: Guided Mode (opt-in Generate PPTX authority) — lightweight constraint-first two-stage confirmation defaulting every dimension to Unrestricted, single-source design_spec.md, deterministic compile-lock, lean unified authoring, single-command quick-verify, and verified native PPTX export.
---

# Generate PPTX Route — Guided Mode

> Enter only on the planning, confirmation, or review triggers in [`routing.md`](./routing.md) §3. Delegated confirmation stays in Guided Mode. Other Generate PPTX requests default to [Quick Mode](./profiles/quick-generate.md).

**Pipeline**: `Sources → [Topic Research] → Init → Template Prep → Stage-1 Confirm (contract / template / optional reference_doc) → [Install Template / Read reference_doc] → Stage-2 Constraint Board (Unrestricted by default) → design_spec.md → [refine-spec] → compile-lock → [Upfront External Images] → Lean Executor → quick-verify → Publish`

- Page SVG authoring stays with the current main agent ([`executor-base.md`](../references/executor-base.md) §3). Gate checklists are internal: emit at most one compact status line on pass, or only blocking items on failure.
- **SVG page-design boundary**: `svg_output/` is the sole visible slide source ([`shared-standards-core.md`](../references/shared-standards-core.md) §4.0). Export compiles only the route's explicit structure contract (`flat` vs `structured`) and never reads `svg_final/`.
- **Cross-cutting authorities**: [`artifact-ownership.md`](../references/artifact-ownership.md) (fact channels & regeneration) · [`failure-recovery.md`](./governance/failure-recovery.md) (stop/resume) · [`confirm-surface.md`](../references/confirm-surface.md) & [`confirm_ui.md`](../scripts/docs/confirm_ui.md) (confirmation UI & payloads) · [`apply-template-workspace.md`](./stages/apply-template-workspace.md) (template validation/installation).

---

## Workflow

### Step 1: Source Content Processing

🚧 **GATE**: user supplied a topic/goal and any initial material.

| Input | Action |
|---|---|
| PDF / Office / XLSX / PPTX / EPUB / HTML / LaTeX / RST / URL | `python3 ${SKILL_DIR}/scripts/source_to_md.py <file_or_URL_or_dir> [...]` (`-t` only if ambiguous; `-o` only if required) |
| CSV / TSV / wide public dataset | Read plain text directly; slice wide datasets/workbooks with a short read-only Python snippet instead of reading whole |
| Markdown / chat text | Read directly |
| Topic only | Run [`topic-research`](stages/topic-research.md) first; Step 2 imports its pair without expanding facts URLs |

Backend & orientation-review details live in [`conversion.md`](../scripts/docs/conversion.md). After reading all sources, run `topic-research` **only** for factual gaps where the requested outcome would otherwise invent or omit externally verifiable claims (closed corpora stay inside supplied material). Embedded Office **EMF/WMF** vectors land in `images/` as first-class assets — never convert them to PNG (blank browser preview is expected).

---

### Step 2: Project Initialization

🚧 **GATE**: Step 1 complete.

```bash
python3 ${SKILL_DIR}/scripts/project_manager.py init <project_name>
# Run import-sources only when files, directories, URLs, or research pairs exist (skip for pure chat text):
python3 ${SKILL_DIR}/scripts/project_manager.py import-sources <project_path> [<source_files_or_dirs...>] [<research_slug>.md <research_slug>.facts.json]
```

- **Truthful canvas token**: pass `--format <registered_format>` only when an explicit user/source fact fixes an exact registered canvas ([`canvas-formats.md`](../references/canvas-formats.md)); otherwise confirm canvas in Stage 1.
- **Auto image staging**: `import-sources` automatically copies supplied local images into `images/`, populates baseline `images/image_sources.json`, and generates `analysis/image_analysis.csv` — do **not** hand-write `image_sources.json` for already-imported files. Keep original sources and Step 1 Markdown sidecars (including both locations when `-o` wrote elsewhere) plus any `topic-research` pair; check `skipped` reasons ([`project.md`](../scripts/docs/project.md)).
- **One-off visual reference PPTX(s)**: keep reference-only style/layout PPTXs out of `sources/` (so old facts never mix with content sources) and inspect them with `python3 ${SKILL_DIR}/scripts/project_manager.py inspect-reference <project_path> <ref1.pptx> [ref2.pptx ...] --json`. Review `analysis/reference_decks/<slug>/summary.json`, representative `authoring-svg/` files, `assets_sheet.png` (when present), and `preview/contact_sheet.png` (from the receipt's `contact_sheet` field; skip when `null`) to inform Stage 2 constraints and copy any reusable generic background/brand asset into `images/` before refreshing `analyze_images.py`.
- **Workflow log**: `init` creates cold audit log `<project_path>/validation/workflow.log` (tools append automatically; use `workflow_log.py` only for material handoffs/manual recovery; never read during generation).

---

### Step 3: Template Candidate Preparation

Silent internal prep (no UI, question, receipt, or installation; read only frontmatter needed for kind/canvas of an exact supplied root). Candidates follow [`routing.md`](./routing.md) §7 (raw PPTX is source, not a template workspace).

- Resolve surface under [`confirm-surface.md`](../references/confirm-surface.md).
- **UI branch**: embed `template_options` in `recommendations.stage1.json` (`schema_version: 1`, `phase: "template"`, UI `lang`, `explicit_workspace_roots`, `default_mode`: `templates` if explicit template intent or supplied root, else `free_design`; preselect only a sole supplied root). Do not launch yet.
- **Chat / delegated branch**: retain the same candidate boundary in context; create no UI artifact.

---

### Step 4: Constraint-First Confirmation & Spec Compilation (MANDATORY)

🚧 **GATE**: Steps 1–3 complete.

**Hard rule — a template never rewrites the goal**: audience, intent, outcome, core message, delivery context, and afterlife come strictly from user request, sources, and project init — never bent by candidate summaries or prototypes.

Load the confirmation core and the three lightweight catalog indexes in one batch so Stage-2 recommendations are grounded in real catalog distinctions (do **not** preload detail leaf files, `plan-core.md`, `strategist-image.md`, `icons/README.md`, `chart-vocabulary.md`, or `table-vocabulary.md`):

```
Read ${SKILL_DIR}/references/strategist.md
Read ${SKILL_DIR}/references/confirm-surface.md
Read ${SKILL_DIR}/references/canvas-formats.md
Read ${SKILL_DIR}/references/modes/_index.md
Read ${SKILL_DIR}/references/visual-styles/_index.md
Read ${SKILL_DIR}/references/image-renderings/_index.md
```

- Read `analysis/image_analysis.csv` when `images/` is non-empty (already generated by `import-sources`; run `analyze_images.py` only if images were added outside `import-sources`). Read `analysis/source_profile.json` digests only when present (content comes from `sources/`, never digests — see `artifact-ownership.md` §§1–2).
- If confirmed `delivery_context` is recorded/self-running/video or input is a final/literal narration script, load [`video-design.md`](../references/video-design.md) before Stage 2.

⛔ **BLOCKING — two-stage confirmation** (unless explicitly delegated; only the user confirms — never fabricate receipts or auto-submit):

1. **Stage 1 (UI branch)**: write `recommendations.stage1.json` (with `template_options` and optional `reference_doc`) without opening candidate specs/prototypes; launch daemon, post the `confirm-surface.md` localized URL + summary handoff, then wait:
   ```bash
   python3 ${SKILL_DIR}/scripts/confirm_ui/server.py <project_path> --daemon
   python3 ${SKILL_DIR}/scripts/confirm_ui/server.py <project_path> --wait-only --wait-stage stage1
   ```
   **Hard rule — Stage 1 is intermediate**: exit `0` means continue immediately (never end turn). Read `result.json` + `template_selection.json` once.
2. **Template installation & optional `reference_doc` read**:
   - For `templates`, run [`apply-template-workspace.md`](./stages/apply-template-workspace.md) on every confirmed root, then load [`strategist-template.md`](../references/strategist-template.md) (and refresh `analyze_images.py` if installation added images); for `free_design`, skip.
   - If Stage 1 supplied a non-empty `reference_doc` path, read ONLY that file once to extract explicit user constraints for Stage 2.
3. **Stage 2 constraint board (index-grounded, non-binding content suggestions)**: write lean `recommendations.stage2.json` (`stage: "stage2"`, `selection_sha256` from server receipt, omitting `design_directions` so every open dimension — including `page_count`, `delivery_purpose`, `image_usage`, visual styling, and `outline_mode` — starts **Unrestricted** unless fixed by user, `reference_doc`, or installed template, while using the loaded `_index.md` catalogs and source material to attach grounded, content-tailored `suggestions` per `confirm-surface.md` §3 for one-click adoption without auto-locking). Wait, read final `result.json` **once** (`stage: final`, `status: confirmed`), then always shut down:
   ```bash
   python3 ${SKILL_DIR}/scripts/confirm_ui/server.py <project_path> --wait-only
   python3 ${SKILL_DIR}/scripts/confirm_ui/server.py <project_path> --shutdown
   ```
   On UI→chat switch or launch failure, follow `confirm-surface.md` §1. Chat/delegated branches preserve the exact same Stage-1 → install/`reference_doc` → Stage-2 state without UI files.

**Production outcomes** — Resolve Speaker Notes, Custom Animations, and Narration Audio from the latest explicit instruction, then final Stage-2 proactive values, then defaults `true / true / false`. Retain raw fields as evidence. Record effective outcomes and provenance only in `design_spec.md` §I, never in the lock.

⛔ **BLOCKING — narration dependency** — If narration is on and the user explicitly disabled notes, stop before writing either row. Ask one question in the user's language — disable narration too, or keep the notes required for narration? Wait for the answer. If narration is on and notes are off only by default or proactive choice, enable notes and record `Narration Audio dependency` as their provenance.

⛔ **GATE — single-source `design_spec.md` → optional refine → deterministic `compile-lock`**

**Core confirmation principle**: write ONLY explicitly restricted items (`restricted_fields`, `custom_requirements`, explicit `reference_doc` / template rules, plus `§IX` only when `Outline Mode: planned`) into `design_spec.md`. Never invent fake locks for dimensions the user left unrestricted; think through the full remaining `design_spec` (visual identity, copy-trimming boundaries, per-slide rhythm, and asset plan) in active context before Step 5/Step 6 so execution stays decisive without polluting `spec_lock.md`.

Before writing the spec, apply [`visual-intent.md`](../references/visual-intent.md) §§1–2 to open decisions, including when the outline is unrestricted. Use the retained Stage 1 answers. Let the key scenes drive Step 5, even with no source images. With unrestricted image sources, favor supplied or verified web photos for named subjects. Consider one illustration sheet for recurring figures.

1. Read `${SKILL_DIR}/templates/design_spec_reference.md` (plus [`plan-core.md`](../references/plan-core.md) only if `Outline Mode: planned`, and [`strategist-image.md`](../references/strategist-image.md) only if staging explicit upfront `ai`/`web`/`slice` briefs) and write `design_spec.md` once from retained confirmation and sources ([`strategist.md`](../references/strategist.md) §2). Never reopen `result.json` and **never hand-write `spec_lock.md`**:
   - Always write `§I Project Information` (`Outline Mode: unrestricted | planned`, `Page Count`, `Primary Language`, deliverables, explicit `Image Usage` whenever restricted, `AI Image Acquisition Path` — `none` only when `Image Usage` excludes `ai` and is not `unrestricted`, and 1–3 concise `Required Coverage` obligations) and `§II Canvas Specification`.
   - Write `§VIII Image Resource List` (free 5-column pool) when images exist or are planned, and omit `§VIII` when `Image Usage: none`. Write `§III`–`§VII`, `§IX`, `§X`, and `## Forbidden` **only** for explicitly restricted dimensions — omit every unrestricted section (and omit `§IX` whenever `Outline Mode: unrestricted`). When Stage 2 explicitly selected a built-in `mode`, `visual_style`, or `image_strategy.rendering` preset ID, record that exact ID verbatim in `§III` (`Mode` / `Visual style` / `Image Rendering`, even if §VIII has no upfront `ai` rows yet).
   - If §VI icons are restricted to a bundled library, sync the curated pool in one batch with `icon_sync.py`; if §VI is unrestricted, Executor picks one primary bundled library and syncs freely in Step 6.
2. Audit every restricted decision in `design_spec.md` against retained confirmation (**Gate 1**).
3. If `refine_spec: true` (always `Outline Mode: planned`), run [`refine-spec`](stages/refine-spec.md) on `design_spec.md` and wait for explicit chat approval before compiling the lock.
4. Compile `spec_lock.md` deterministically from `design_spec.md` (**Gate 2** — never hand-author `spec_lock.md` or read `spec_lock_reference.md`):
   ```bash
   python3 ${SKILL_DIR}/scripts/project_manager.py compile-lock <project_path>
   python3 ${SKILL_DIR}/scripts/project_manager.py validate <project_path>
   ```
5. After Gate 2, write any [`video-design.md`](../references/video-design.md) §3 pre-SVG narration (supplied literal script verbatim, or Guided Mode self-authored recorded/self-running narration; always `Outline Mode: planned`) to `notes/total.md` once before Step 5.
6. **Explicit split handoff**: if the user explicitly requested a split/cross-session handoff, stop after Gate 2 (and any pre-SVG narration) before Step 6 and report the project path for [`resume-execute`](stages/resume-execute.md).

---

### Step 5: External Asset Prep (Conditional — Skip Straight to Step 6 If None Needed)

🚧 **GATE**: `design_spec.md` and `spec_lock.md` exist. **Trigger**: §VIII declares upfront `ai`, `web`, `slice`, `script`, or pending `Derived from` rows, or `image_usage` is unrestricted and the subject needs external real-world/AI photos before coding. Fast local tools (`geo_map.py`, `image_treat.py`, `svg_draft.py`) run on demand during Step 6 authoring.

Load `${SKILL_DIR}/references/image-base.md` plus ONLY the triggered module(s):

| Preparation | Reference | Command / Rule |
|---|---|---|
| `ai` | `image-generator.md` | Resolve rendering by reading the locked or selected `image-renderings/<id>.md` leaf(s) (§2), design a cohesive visual kit (hero + `reference_image`-chained scenes and/or transparent sheet), resolve path under §7 (§I wins over `IMAGE_BACKEND`: `auto` = API first, host-native fallback), write `images/image_prompts.json`, run `image_gen.py --render-md images/image_prompts.json`, then execute (`--manifest` for Path A, host tool for Path B, stop for `manual`) |
| `web` | `image-searcher.md` §§2, 5 | Subject-aware hybrid: `--batch images/image_queries.json` for stock/moods; bounded host search + `--from-url --batch` (with verified license/author) or `wikimedia` for exact real-world entities. With vision on `--batch`, inspect candidates via [`web-image-review`](stages/web-image-review.md) before `--promote-batch`. `slide` is optional when `Outline Mode: unrestricted` |
| `slice` | `image-generator.md` §4.3 | After parent sheet is `Generated`: `slice_images.py <sheet>.png --grid RxC --names ... --trim --alpha --strict-alpha` (never `--trim` full-canvas registered plates §4.4) |
| `script` / Derivative | `image-base.md` §1 | `geo_map.py`, `image_treat.py` (`no-crop` still forbids `--crop-aspect`), or `svg_draft.py` — may run here or on the fly in Step 6 |

🚧 **Exhausted-automation GATE**: `auto` tries Path A then Path B and never silently drops to Offline Manual. If automation stays unavailable after retry, ask user whether to retry, generate manually (`Needs-Manual`), or drop affected AI rows and repair the plan. Web exhaustion marks `Needs-Manual`, reports, and continues (`image-base.md` §3).

After adding new files under `images/`, verify every §VIII row is terminal (no `Pending`, `Failed`, or `Needs-Selection`; local on-the-fly `geo_map`/`image_treat`/`svg_draft` assets created during Step 6 do not need upfront §VIII pre-declaration, while any new external `ai`/`web` file added after Step 5 updates §VIII and re-runs `compile-lock` before `quick-verify`) and run `python3 ${SKILL_DIR}/scripts/analyze_images.py <project_path>/images`.

---

### Step 6: Lean Unified Authoring (Executor Phase)

🚧 **GATE**: Step 4 (and Step 5 if triggered) complete. If the user resumes authoring later in a fresh session, follow [`resume-execute`](stages/resume-execute.md).

Before P01, load the compact authoring core, the four lightweight capability menus, and the Python slide composer once in parallel (do **not** preload unselected catalog leaf files, raw-SVG deep manuals, or `animations.md`):

```
Read ${SKILL_DIR}/references/executor-base.md
Read ${SKILL_DIR}/references/preset-shape-vocabulary.md
Read ${SKILL_DIR}/templates/charts/chart-vocabulary.md
Read ${SKILL_DIR}/templates/tables/table-vocabulary.md
Read ${SKILL_DIR}/templates/icons/README.md
```

```bash
python3 "${SKILL_DIR}/scripts/svg_slide.py" describe
```

- **On-demand specialist loads (read ONLY when a slide or restriction actually uses them)**:
  - Explicit catalog ID locked in `spec_lock.md` → read only that exact `modes/<id>.md`, `visual-styles/<id>.md`, or `image-renderings/<id>.md` leaf directly (never reopen `_index.md` or siblings).
  - Unrestricted visual style / mode (free design after Step 4 confirmation, before P01) → unrestricted means creative freedom to commit to **one strong, stable aesthetic preference** (following [`visual-styles/_index.md`](../references/visual-styles/_index.md) §§2–3 anti-homogenization), whereas any locked choice binds strictly. If no brand, template, or reference deck fixes the aesthetic, use the already-loaded `visual-styles/_index.md` (and [`modes/_index.md`](../references/modes/_index.md) if open; reload only on resumed/compacted sessions), pick 1 lead style + at most 1 complementary reference fitting the subject's authentic world, read only those exact 1–2 leaf files, and complete your mental `design_spec` (visual identity, per-slide copy-trimming & readable body-size boundary, `anchor`/`dense`/`breathing` rhythm, and varied macro compositions) in active context without adding unrequested locks to `design_spec.md` or `spec_lock.md`.
  - Custom native data objects / chart-table validation → [`native-data-interface.md`](../references/native-data-interface.md) §2.
  - Advanced shape adjustments / custom preset raw-SVG authoring → [`native-shape-authoring.md`](../references/native-shape-authoring.md).
  - Spatial topology → [`executor-structure.md`](../references/executor-structure.md) + [`topology-assembly.md`](../references/topology-assembly.md).
  - Image-bearing decks (whenever `images/` contains photos or AI visuals) → read [`image-layout-patterns.md`](../references/image-layout-patterns.md) (§2, §7) before placing imagery (plus [`executor-image.md`](../references/executor-image.md) §1 / [`image-layout-spec.md`](../references/image-layout-spec.md) §4 for complex arrays) rather than pasting every photo as a plain rectangle.
  - Structured templates (`pptx_structure.mode: structured`) → [`executor-structured.md`](../references/executor-structured.md) + [`pptx-structure-interface.md`](../references/pptx-structure-interface.md) + [`shared-standards-core.md`](../references/shared-standards-core.md) + [`semantic-svg.md`](../references/semantic-svg.md).
  - Raw SVG authoring → [`shared-standards-core.md`](../references/shared-standards-core.md) + [`semantic-svg.md`](../references/semantic-svg.md) (run `text_measure.py calibrate <project_path> --outline` once before P01 when typography is locked, or pass `--role NAME:FAMILY:SIZE [...]` from active typography when typography is unrestricted — `svg_slide.py` measures directly so no calibration call is needed).
- **Context & lock discipline**: honor every restricted item in retained `design_spec.md` and `spec_lock.md`; on fresh or compacted context reload both once (`failure-recovery.md`). Re-read `spec_lock.md` once silently after P05, P10, P15, … when more pages follow.
  - **`Outline Mode: unrestricted`**: design and author contiguous `01..N` slides directly from `sources/`, `Required Coverage`, and `spec_lock.md` while deciding every omitted visual dimension freely (`svg_to_pptx.py` auto-derives PowerPoint theme colors and fonts for unrestricted dimensions).
  - **`Outline Mode: planned`**: preserve `§IX` exact ordered roster and `(binding)` directives; trust latest `analysis/image_analysis.csv`.
- **Live Preview (when requested or interactive browser review is active)**: start `python3 ${SKILL_DIR}/scripts/svg_editor/server.py <project_path> --live --daemon` without waiting (skip on headless/non-interactive runs unless `live-preview` was requested).
- **Authoring & Early Sanity Gate**:
  - **Flat routes (primary)**: author under `<project_path>/scripts/` with `svg_slide.py` per [`executor-base.md`](../references/executor-base.md) §1.1; proactively use the strongest native carrier per slide (`s.chart()`'s 22 generators, `s.diagram()`, `s.mermaid()`, `g.preset()`/`g.connector()`, `g.boolean()`, `geo_map.py`, `image_treat.py`, `svg_draft.py`, and targeted `icon_sync.py`) on demand during authoring rather than defaulting every page to plain rectangle cards.
  - **Early gate (`≥7` slides, after P05 before P06)**: author `P01–P05` first (in `slide_01.py`–`slide_05.py` per `executor-base.md` §1.1), expand inline markers used so far, and run:
    ```bash
    python3 "${SKILL_DIR}/scripts/svg_quality_checker.py" "<project_path>" --canonical-authoring --stage early --receipt json
    ```
    Resolve systematic issues — including repeated `readability_small_text_ratio` warnings or undersized shared body helpers — and briefly check visual-identity, copy-density, and layout-variety trajectory before P06 (`≤6` slides skip early gate).

---

### Step 7: Single-Command Verify, Bounded Check & Publish

🚧 **Image readiness GATE**: if any required §VIII row is `Needs-Manual`, pause and list exact missing files — never ship placeholders. Once supplied, rerun `analyze_images.py`, replace placeholders, and proceed.

1. **Charts verification (only if data charts exist)**: run [`verify-charts`](stages/verify-charts.md).
2. **Speaker Notes (when §I Speaker Notes is enabled)**: load [`executor-notes.md`](../references/executor-notes.md) to validate frozen `notes/total.md` or author `<project_path>/notes/total.md` (`# Slide <N>` sections separated by `---`).
3. **Visual review (opt-in only)**: if explicitly requested, run inline expansion + `svg_quality_checker.py "<project_path>" --canonical-authoring --stage final --receipt json`, then [`visual-review`](stages/visual-review.md) before step 4.
4. **Motion & sound (when custom motion is enabled or `animations.json` exists)**: load [`animations.md`](../references/animations.md) + [`customize-animations`](stages/customize-animations.md) **now** and author `animations.json` (optional post-motion sound per `animations.md` §2.2; for explicit static requests pass `--no-animations`).
5. **Run single-command `quick-verify` (auto-detects `spec_lock.md` as Guided Mode)**:
   ```bash
   python3 "${SKILL_DIR}/scripts/project_manager.py" quick-verify "<project_path>" [--native-charts-and-tables] [--no-notes] [--no-animations] [-a none] [--auto-advance <s>] [--kiosk] [--conversion-trace <path>] [--image-sizing display] [--reflow-text] [--no-merge] [--json]
   ```
   Pass `--native-charts-and-tables` for explicit editable charts/tables or structured `chart`/`table` slots (safe no-op when no native markers exist). `quick-verify` deterministically runs only needed inline expanders → canonical final `svg_quality_checker` (enforcing `spec_lock.md` and projection freshness) → `total_md_split.py` → `animation_config.py validate` → `finalize_svg.py` (`svg_final/`) → `svg_to_pptx.py --draft` → `pptx_preview.py --odp --json` (auto-skipped if LibreOffice is unavailable; never install LibreOffice) → `pptx_delivery_check.py`, returning a compact summary (`carriers`, `typography`, `delivery`, and `contact_sheet.png`).
6. **Bounded visual inspection & publish (`exports/` holds ONLY final deliverables)**:
   - Cross-check suspected missing effects against `unpreviewed_effects` when present.
   - Review `[CARRIERS]`, `checker.typography`, and `checker.warning_summary` per `executor-base.md` §3. When `preview_status: passed`, visually inspect `validation/preview/contact_sheet.png` **once** on a vision host and open individual `png/slide-XX.png` only for visually flagged pages or reported `text_container_overflow` / `image_over_text` / `crowded_sibling_panels` / `rule_crosses_text` / `smallest_slides` / `readability_body_too_small` / `readability_body_small_text` / `readability_small_text_ratio` outliers; when LibreOffice was unavailable (`preview_status: skipped_no_libreoffice`), skip contact-sheet inspection and never read stale previews.
   - Fix **only real blockers or clear visual defects** (overlap, clipping, broken image, low contrast, undersized body copy, hollow dead-void cards, or over-stuffed/boxed covers, dividers, `presentation`/narrated slides, and poster/editorial/artistic spreads whose frames or chrome break the active style's breathing room or ground polarity) in **at most ONE repair pass (≤2 `quick-verify` runs)** per `executor-base.md` §3; on clean pass publish immediately without chasing sub-pixel tweaks or `smallest_slides`.
   - Promote the exact verified draft bytes into `exports/` and snapshot `backup/<timestamp>/svg_output/`:
     ```bash
     python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --publish-draft [--also-pdf]
     ```
     (`--also-pdf` only when PDF was explicitly requested **and** `preview_status: passed`; if LibreOffice is unavailable, report that PDF delivery is blocked without running `--also-pdf`). Disclose material warnings and report the published path(s). If §I Narration Audio is enabled, proceed to [`generate-audio`](stages/generate-audio.md).

### Revision Round (Delivered Project)

Stay in this route; act at the owning layer without restarting planning. Wording/content edits update affected slide functions per `executor-base.md` §3, `design_spec.md` (and §IX if `planned`), `notes/total.md`, and any repeating page. Any change to `design_spec.md` constraints or slide count re-runs `project_manager.py compile-lock <project_path>` to refresh `spec_lock.md` deterministically. Adding/dropping/moving slides renumbers files, footers, TOC, §IX (if present), `animations.json`, `notes/total.md`, hyperlinks, and Morph `from` links, and clears stale per-slide `notes/` and `svg_final/` before rerunning. Deck-wide color/font swaps run [`update_spec.py`](../scripts/docs/update_spec.md) (report generated images baked with old accents instead of regenerating unprompted). Rerun `quick-verify` and `--publish-draft` (plus `beautify_inventory.py --verify` per [`beautify-pptx.md`](profiles/beautify-pptx.md) §7 for Beautify projects).
