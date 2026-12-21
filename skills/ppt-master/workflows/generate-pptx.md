---
description: Advanced Mode (opt-in guided Generate PPTX authority) for interactive confirmation, single-source design_spec.md, deterministic compile-lock, spec_review, split handoff, and verified native PPTX export.
---

# Generate PPTX Route — Advanced Mode (Guided)

> Opt-in guided runtime selected by [`routing.md`](./routing.md) when the user asks for interactive confirmation / Confirm UI, style/palette selection before authoring, outline review (`refine_spec`), `split` handoff, `visual-review`, or `live-preview` annotation. Ordinary Generate PPTX requests default to **Standard Mode** ([`quick-generate.md`](./profiles/quick-generate.md)).

**Pipeline**: `Sources → [Topic Research] → Init → Template Prep → Stage-1 Confirm → [Install Template] → Stage-2 Solution → [Image Acquisition / Vector Prep] → Executor + Live Preview → Quality Check → Post-processing → Export`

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
python3 ${SKILL_DIR}/scripts/project_manager.py import-sources <project_path> [<source_files_or_dirs...>] [<research_slug>.md <research_slug>.facts.json]
```

- **Truthful canvas token**: pass `--format <registered_format>` only when an explicit user/source fact fixes an exact registered canvas ([`canvas-formats.md`](../references/canvas-formats.md)); otherwise confirm canvas in Stage 1.
- **Import** — Keep the original sources and Step 1 Markdown sidecars, including both locations when `-o` wrote elsewhere. When `topic-research` runs, append its Markdown and facts JSON to the same import without fetching facts URLs. Read both imported research files fully before planning.
- **Verification** — `import-sources` exits `0` if any input converts. Check `skipped` reasons and treat skipped inputs as absent ([`project.md`](../scripts/docs/project.md)).
- **Workflow log**: `init` creates cold audit log `<project_path>/validation/workflow.log` (tools append automatically; use `workflow_log.py` only for material handoffs/manual recovery; never read during generation).

---

### Step 3: Template Candidate Preparation

Silent internal prep (no UI, question, receipt, or installation; read only frontmatter needed for kind/canvas of an exact supplied root). Candidates follow [`routing.md`](./routing.md) §7 (raw PPTX is source, not a template workspace).

- Resolve surface under [`confirm-surface.md`](../references/confirm-surface.md).
- **UI branch**: embed `template_options` in `recommendations.stage1.json` (`schema_version: 1`, `phase: "template"`, UI `lang`, `explicit_workspace_roots`, `default_mode`: `templates` if explicit template intent or supplied root, else `free_design`; preselect only a sole supplied root). Do not launch yet.
- **Chat / delegated branch**: retain the same candidate boundary in context; create no UI artifact.

---

### Step 4: Strategist Phase (MANDATORY)

🚧 **GATE**: Steps 1–3 complete.

**Hard rule — a template never rewrites the goal**: audience, intent, outcome, core message, delivery context, and afterlife come strictly from user request, sources, and project init — never bent by candidate summaries or prototypes. Template facts already in context may inform only recommended canvas and page range.

Load planning core in one batch (plus `analysis/source_profile.json` digests; content comes from `sources/`, never digests — see `artifact-ownership.md` §§1–2):

```
Read ${SKILL_DIR}/references/strategist.md
Read ${SKILL_DIR}/references/plan-core.md
Read ${SKILL_DIR}/references/canvas-formats.md
```

- If `images/` is non-empty, run `python3 ${SKILL_DIR}/scripts/analyze_images.py <project_path>/images` and read `analysis/image_analysis.csv` before planning.
- If confirmed `delivery_context` is recorded/self-running/video or input is a final/literal narration script, load [`video-design.md`](../references/video-design.md) before Stage 2 and roster authoring.

⛔ **BLOCKING — two-stage confirmation** (unless explicitly delegated; only the user confirms — never fabricate receipts or auto-submit):

1. **Stage 1 (UI branch)**: write `recommendations.stage1.json` (with `template_options`) without opening candidate specs/prototypes; launch daemon, post the `confirm-surface.md` localized URL + summary handoff, then wait:
   ```bash
   python3 ${SKILL_DIR}/scripts/confirm_ui/server.py <project_path> --daemon
   python3 ${SKILL_DIR}/scripts/confirm_ui/server.py <project_path> --wait-only --wait-stage stage1
   ```
   **Hard rule — Stage 1 is intermediate**: exit `0` means continue immediately (never end turn). Read `result.json` + `template_selection.json` once.
2. **Template installation**: for `templates`, run [`apply-template-workspace.md`](./stages/apply-template-workspace.md) on every confirmed root, then load [`strategist-template.md`](../references/strategist-template.md); for `free_design`, skip.
3. **Stage 2 capability batch** — If installation changed `images/`, refresh the image analysis before recommendations. When building concrete Confirm UI Stage-2 candidates (or when the user requested a concrete catalog style/rendering), load the compact planning capability batch together before constructing recommendations under [`strategist.md`](../references/strategist.md) §d:
   ```
   Read ${SKILL_DIR}/references/strategist-image.md
   Read ${SKILL_DIR}/references/modes/_index.md
   Read ${SKILL_DIR}/references/visual-styles/_index.md
   Read ${SKILL_DIR}/references/image-renderings/_index.md
   Read ${SKILL_DIR}/templates/icons/README.md
   Read ${SKILL_DIR}/templates/charts/chart-vocabulary.md
   Read ${SKILL_DIR}/templates/tables/table-vocabulary.md
   ```
   (On delegated or chat runs where the user left design direction and outline **Unrestricted**, skip reading catalog detail leaves and write only restricted fields into `design_spec.md`.)
4. **Stage 2 wait & shutdown**: write `recommendations.stage2.json` (`stage: "stage2"`, `selection_sha256` from server receipt) without modifying Stage 1, wait, read final `result.json` **once** (`stage: final`, `status: confirmed`), then always shut down:
   ```bash
   python3 ${SKILL_DIR}/scripts/confirm_ui/server.py <project_path> --wait-only
   python3 ${SKILL_DIR}/scripts/confirm_ui/server.py <project_path> --shutdown
   ```
   On UI→chat switch or launch failure, follow `confirm-surface.md` §1. Chat/delegated branches preserve the exact same Stage-1 → install → Stage-2 state without UI files.

**Production outcomes** — Resolve Speaker Notes, Custom Animations, and Narration Audio from the latest explicit instruction, then final Stage-2 proactive values, then defaults `true / true / false`. Retain raw fields as evidence. Record effective outcomes and provenance only in `design_spec.md` §I, never in the lock.

⛔ **BLOCKING — narration dependency** — If narration is on and the user explicitly disabled notes, stop before writing either row. Ask one question in the user's language — disable narration too, or keep the notes required for narration? Wait for the answer. If narration is on and notes are off only by default or proactive choice, enable notes and record `Narration Audio dependency` as their provenance.

⛔ **GATE — final confirmation → single-source `design_spec.md` → optional refine → deterministic `compile-lock`**

**Core confirmation principle**: confirmation separates **restricted** items (explicitly chosen/customized by the user or required by a template/delivery contract) from **unrestricted** (`unrestricted`) dimensions. Never invent fake locks for dimensions the user left unrestricted.

1. Read `${SKILL_DIR}/templates/design_spec_reference.md` and write `design_spec.md` once from retained confirmation and sources ([`strategist.md`](../references/strategist.md) §§1, 6.2). Never reopen `result.json` and **never hand-write `spec_lock.md`**:
   - Always write `§I Project Information` (including `Outline Mode: unrestricted | planned`, `Page Count`, `Primary Language`, deliverables, `AI Image Acquisition Path`, and 1–3 concise `Required Coverage` obligations), `§II Canvas Specification`, and `§VIII Image Resource List` (when images exist, as a free 5-column pool).
   - Write `§III`–`§VII`, `§IX`, `§X`, and `## Forbidden` **only** for explicitly restricted dimensions — omit every unrestricted section (and omit `§IX` whenever `Outline Mode: unrestricted`).
   - If §VI icons are restricted to a bundled library, sync the curated pool in one batch with `icon_sync.py`; if §VI is unrestricted, Executor may pick one primary bundled library and sync freely in Step 6.
2. Audit every restricted decision in `design_spec.md` against retained confirmation (**Gate 1**).
3. If `refine_spec: true` (always `Outline Mode: planned`), run [`refine-spec`](stages/refine-spec.md) on `design_spec.md` and wait for explicit chat approval before compiling the lock.
4. Compile `spec_lock.md` deterministically from `design_spec.md` (**Gate 2** — never hand-author `spec_lock.md` or read `spec_lock_reference.md`):
   ```bash
   python3 ${SKILL_DIR}/scripts/project_manager.py compile-lock <project_path>
   python3 ${SKILL_DIR}/scripts/project_manager.py validate <project_path>
   ```
5. After Gate 2, write any [`video-design.md`](../references/video-design.md) §3 pre-SVG narration (supplied final/literal script verbatim, or Advanced Mode self-authored recorded/self-running narration; always `Outline Mode: planned`) to `notes/total.md` once before Step 5. Split only in Step 7.1.

- **Confirmation 💡 notes** (in user's language): always surface the **Unrestricted** option (default: no artificial design/outline locks unless customized) alongside concrete directions and opt-in `refine_spec`; add a split-mode handoff note (`resume-execute`) only when `split` is selected or the session is genuinely heavy.

---

### Step 5: Image Acquisition and Vector Preparation (Conditional)

🚧 **GATE**: `design_spec.md` and `spec_lock.md` exist. **Trigger**: §IX plans pre-built SVG fragments or §VIII has an `ai`, `web`, `slice`, `script` or pending `Derived from` row.

For image acquisition, read `${SKILL_DIR}/references/image-base.md` plus only the triggered modules.

| Preparation | Reference | Command / Rule |
|---|---|---|
| `ai` | `image-generator.md` | Resolve path under §7 (§I wins over `IMAGE_BACKEND`), write `images/image_prompts.json`, run `image_gen.py --render-md images/image_prompts.json`, then execute (`--manifest` for Path A, host tool for Path B, stop for `manual`) |
| `web` | `image-searcher.md` | `image_search.py` (`--batch images/image_queries.json` for ≥2 rows). With vision, pass `--save-candidates` + `query_variants` and run [`web-image-review`](stages/web-image-review.md) before `--promote` / `--promote-batch` (`slide` is optional when `Outline Mode: unrestricted`; fetch one [`topic-research`](stages/topic-research.md) `source_url` package only after normal search exhausts). Without vision, metadata-ranked best-only or `Needs-Manual` |
| `slice` | `image-generator.md` §4.3 | After parent sheet is `Generated`: `slice_images.py <sheet>.png --grid RxC --names ... --trim --alpha --strict-alpha` (add `--bg KEY_HEX` for chroma-key) |
| `script` | `image-base.md` §1 | Run `geo_map.py` (unlabeled basemap + image-space `--coords-out` JSON under `analysis/`) or a saved `project/scripts/<name>.py` emitting one asset into `project/images/`, verify all outputs, then set `Status: Rendered` |
| **Pre-built procedural SVG fragments** | [`plan-core.md`](../references/plan-core.md) §5.1 | `svg_draft.py describe` → `project/scripts/<name>.py` → `project/fragments/<name>.svg` + `svg_components.json` `"file"` (optional `svg_draft.py preview`). Executor can also draft on demand in Step 6 (`executor-base.md` §1.3) |
| Derivative | `image-generator.md` §4.4 (layers only) | After canonical source is terminal: `image_treat.py` (upfront or on the fly in Step 6 / Step 7.3 polish per `plan-core.md` §5.1; `no-crop` still forbids `--crop-aspect`) or §4.4 registered layers |

🚧 **Exhausted-automation GATE**: `auto` tries Path A then Path B and never silently drops to Offline Manual. If automation stays unavailable after retry, ask user whether to retry, generate manually (`Needs-Manual`), or drop affected AI rows and repair the plan. Web exhaustion marks `Needs-Manual`, reports, and continues (`image-base.md` §3).

For image acquisition, verify every §VIII row is terminal (no `Pending`, `Failed`, or `Needs-Selection`), then run `python3 ${SKILL_DIR}/scripts/analyze_images.py <project_path>/images`. Auto-proceed to Step 6 — stop here **only** when `generation_mode: split` (print a localized handoff naming `projects/<project_name>` and [`resume-execute`](stages/resume-execute.md)).

---

### Step 6: Executor Phase

🚧 **GATE**: Step 4 (and Step 5 if triggered) complete.

Before P01, ensure the compact resident [Executor Reference Bundle](../references/executor-base.md) and exact locked mode/style files are in context, and inspect the Python slide-composer API once:

```
Read ${SKILL_DIR}/references/executor-base.md

# Fresh, split, or compacted sessions only — continuous sessions with intact context
# already hold locked mode/style leaves from Step 4 (do not re-read):
  ${SKILL_DIR}/references/modes/<locked-id>.md
  ${SKILL_DIR}/references/visual-styles/<locked-id>.md   # preset or each *_references id
```

```bash
python3 "${SKILL_DIR}/scripts/svg_slide.py" describe
```

Load conditional specialist references **only** when needed (do not preload the remaining raw-SVG manuals before P01): [`executor-notes.md`](../references/executor-notes.md) when Speaker Notes is enabled; [`executor-structured.md`](../references/executor-structured.md) + [`pptx-structure-interface.md`](../references/pptx-structure-interface.md) (+ [`shared-standards-core.md`](../references/shared-standards-core.md) and [`semantic-svg.md`](../references/semantic-svg.md) for prototype edits) only for `pptx_structure.mode: structured`; and any Chart/Table catalog leaf or deep syntax lookup listed in `executor-base.md` on demand only. Never reopen indexes or read unselected siblings.

- **Context & roster discipline**: reuse retained `design_spec.md` and compiled `spec_lock.md` while context is intact; on fresh/compacted context reload once (`failure-recovery.md`). Re-read `spec_lock.md` once silently after P05, P10, P15, … when more pages follow.
  - **`Outline Mode: unrestricted`**: Executor organizes slides directly from `sources/`, `design_spec.md` (`Required Coverage`, `§VIII`), and `spec_lock.md` (honoring every restricted anchor while deciding any omitted visual dimension — cohesive deck palette, PPT-safe typography, one bundled icon library synced via `icon_sync.py` if `## icons` is omitted — freely for the content; `svg_to_pptx.py` auto-derives PowerPoint theme colors and fonts for unrestricted dimensions). Deliver contiguous SVGs `01..N` matching `Page Count` (exact, within range, or `≥1` when `unrestricted`). On context compaction, re-read `design_spec.md` + `spec_lock.md` and inspect existing `scripts/build_slides.py` and `svg_output/` to reconcile remaining coverage and unconsumed required external assets.
  - **`Outline Mode: planned`**: §IX is the exact ordered roster (count/order invariant without upstream repair against confirmed scope). Trust latest `analysis/image_analysis.csv`.
- **Calibration & Live Preview (Mandatory before P01)**:
  1. For `svg_slide.py` flat decks, `g.text()` measures and wraps directly through `text_measure.py` at compose time (no separate calibration call needed). For hand-written raw SVG or structured prototype routes, run `python3 ${SKILL_DIR}/scripts/text_measure.py calibrate <project_path> --outline` once and estimate from `validation/text_calibration.json` (never call `text_measure.py measure` phrase-by-phrase or trim copy to satisfy an estimate).
  2. Start live preview (unless forbidden by run instructions) and keep it running through Step 7 without waiting (expand before preview per `executor-base.md` §3):
     ```bash
     python3 ${SKILL_DIR}/scripts/svg_editor/server.py <project_path> --live --daemon
     ```
  3. Post one compact Design Parameter Confirmation (objective, canvas, body size, palette HEX, font plan, and preview URL or failure/disabled note).
- **Authoring & Cadence (Mandatory)**:
  - **Flat routes (primary)**: write `<project_path>/scripts/build_slides.py` using `svg_slide.py` (`Grid`, `Rect`, `Slide`) with **one bespoke composition function per slide** (`slide_01_*()` … `slide_N_*()`) — never collapse pages into a single generic card-template loop (`executor-base.md` Page Expression Core & §3). On rosters of 7+ pages, generate `P01–P05` first → run the early gate → complete the remaining slide functions → run inline expansion and the final gate.
  - **Structured routes & raw SVG**: structured routes start from each page's locked prototype SVG per `executor-structured.md`; hand-written raw SVG pages follow `executor-base.md` + `shared-standards-core.md` + `semantic-svg.md` in ordered batches of up to **5 parallel file writes per turn** (`P01–P05 → early gate → remaining pages → final gate`). Every checker call must follow a gate point or one consolidated repair pass — never run per-page or on individual fixes.
- **Early gate (rosters ≥7 pages, after P05 before P06)** — Complete inline expansion per `executor-base.md` §3, then run
  ```bash
  python3 "${SKILL_DIR}/scripts/svg_quality_checker.py" "<project_path>" --canonical-authoring --stage early --receipt json
  ```
  Emit one diagnostic line `gate-signal: method=<rule or none> | page-local=<count> | not-exercised=<list>`: resolve repeated/method-level issues (or recalibrate missing roles) before P06; fix page-local bugs in one consolidated pass.
- **Final Quality Gate (after all SVGs exist, before notes)** — Complete inline expansion per `executor-base.md` §3, then run
  ```bash
  python3 "${SKILL_DIR}/scripts/svg_quality_checker.py" "<project_path>" --canonical-authoring --stage final --receipt json
  ```
  The receipt writes the required `validation/svg_quality_report.json` (`--json` alone keeps text stdout) and includes a non-blocking `typography` distribution summary (`p10_pt` / `p50_pt` / `p90_pt`, `smallest_slides`, `densest_slides`). Use `blocking` for repairs and `carriers` for the `[CARRIERS]` review in `executor-base.md` §3. For truncated failures read only error diagnostics from `report_path`. Ensure every `Native-ready` `=yes` object has its marker/JSON (and stamped `data-pptx-fallback-sha256` for SVG-first). Consolidate fixes per `executor-base.md` §3 and re-verify once.
- **Conditional late stages (before Step 7)**:
  - **Speaker Notes**: if §I Speaker Notes is enabled, follow [`executor-notes.md`](../references/executor-notes.md) to validate frozen `notes/total.md` or author it from final SVGs.
  - **Charts**: if data charts exist, run [`verify-charts`](stages/verify-charts.md).
  - **Visual review (opt-in only)**: run [`visual-review`](stages/visual-review.md) only on explicit user request.
  - **Motion**: if `animations.json` exists, explicit per-slide/object motion was requested, or §I Custom Animations is enabled, run [`customize-animations`](stages/customize-animations.md) after notes; for deck-wide flags only, load [`animations.md`](../references/animations.md); otherwise keep `fade` / `none`. Sound follows `animations.md` §2.2 after motion is final.

---

### Step 7: Post-processing & Export

🚧 **GATE**: final checker 0 errors; `notes/total.md` ready if enabled; conditional gates passed.

🚧 **Image readiness GATE**: if any required §VIII row is `Needs-Manual`, pause and list exact missing files — never ship placeholders. Once supplied, rerun `analyze_images.py`, replace placeholders, reconcile `no-crop` ratios, and rerun the final checker.

**Hard rule — strict serial commands**: run one command at a time. Continue only after exit 0 and the success criterion holds.

#### Step 7.1 — Split Speaker Notes (only when enabled)

```bash
python3 ${SKILL_DIR}/scripts/total_md_split.py <project_path>
```

Success: per-slide files in `notes/` cover every slide. Skip to 7.2 if disabled.

#### Step 7.2 — Self-Contained SVG Preview

```bash
python3 ${SKILL_DIR}/scripts/finalize_svg.py <project_path>
```

Success: `svg_final/` populated (absence never blocks 7.3).

#### Step 7.3 — Stage Draft, Visual & Delivery Verification, and Formal Publish

**Clean-export boundary**: `exports/` holds **only** user-requested final deliverables (one canonical PPTX per delivery; add `--also-pdf` only when PDF is explicitly requested; never place `preview/`, intermediate drafts, or unsolicited `.zip` bundles in `exports/`). Internal polish loops overwrite fixed staging files under `validation/preview/`; user-requested revisions publish a new timestamped version preserving prior deliveries.

1. **Stage draft PPTX** (writes `validation/preview/draft.pptx`, `draft.report.json`, and `draft_meta.json` without touching `exports/` or `backup/`):
   ```bash
   python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --draft              # Speaker Notes enabled
   python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --draft --no-notes   # Speaker Notes disabled
   ```
   Conditional flags:
   - `--native-charts-and-tables`: explicit editable Chart/Table delivery or structured `chart`/`table` placeholder slot (safe no-op without `_native_charts_tables` tag when no slide declares native chart/table markers; formulas are always native).
   - `--image-sizing display`: when final checker reports oversized images.
   - `--reflow-text` / `--no-merge`: only on explicit requests for PowerPoint paragraph reflow or one shape per visual line (no multiline slots).
   - Motion: `animations.json` auto-loads; deck-wide flags per `animations.md`; explicit object-motion disable → `-a none`; explicit all-motion disable → `--no-animations`.
   - `--conversion-trace <path>`: opt-in only (keep under `validation/`, outside `exports/` and `backup/`).

   Read only the compact `[POSTFLIGHT]` receipt on success (`passed` or `passed-with-warnings`).
2. **Render preview and visually inspect** (when LibreOffice `soffice`/`libreoffice` is already installed; never install LibreOffice if unavailable):
   ```bash
   python3 "${SKILL_DIR}/scripts/pptx_preview.py" "<project_path>/validation/preview/draft.pptx" --odp --json
   ```
   Defaults in place to `validation/preview/` (`draft.pdf`, `draft.odp`, `contact_sheet.png`, `png/slide-XX.png`) and prunes stale `slide-*.png` files when slide count decreases. On a vision host, inspect `contact_sheet.png` and any dense, chart-heavy, or complex `png/slide-XX.png` pages for clipping, overlap, low contrast, or awkward spacing.
3. **Run delivery verification and write receipt**:
   ```bash
   python3 "${SKILL_DIR}/scripts/pptx_delivery_check.py" "<project_path>/validation/preview/draft.pptx" \
     --pdf "<project_path>/validation/preview/draft.pdf" \
     --odp "<project_path>/validation/preview/draft.odp" \
     --receipt-out "<project_path>/validation/preview/delivery_receipt.json" --json
   ```
   Omit `--pdf` and `--odp` when LibreOffice was unavailable in step 2. Review `blocking_count`, material warnings, and the non-blocking `typography` distribution. If visual inspection or delivery checks find defects, repair affected pages per `executor-base.md` §3 (including on-the-fly `image_treat.py` derivatives if needed), rerun Step 6's final checker (plus Step 7.2), and repeat steps 1–3 overwriting the fixed `validation/preview/draft.*` files.
4. **Publish the exact verified bytes** (copies verified `draft.pptx` into `exports/<project_name>_<timestamp>[_tags].pptx`, pairs `validation/<stem>.report.json`, and snapshots `backup/<timestamp>/svg_output/`):
   ```bash
   python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --publish-draft              # PPTX only (default)
   python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "<project_path>" --publish-draft --also-pdf   # only when user requested PDF
   ```
   Disclose material warnings and report the published path(s). If §I Narration Audio is enabled, proceed to [`generate-audio`](stages/generate-audio.md).

### Revision Round (Delivered Project)

Stay in this route; act at the owning layer without restarting planning. Wording/content edits update the affected pages per `executor-base.md` §3, `design_spec.md` (and §IX if `planned`), `notes/total.md`, and any repeating page. Any change to `design_spec.md` constraints or slide count re-runs `project_manager.py compile-lock <project_path>` to refresh `spec_lock.md` deterministically. Adding/dropping/moving slides renumbers files, footers, TOC, §IX (if present), `animations.json`, `notes/total.md`, hyperlinks, and Morph `from` links, and clears stale per-slide `notes/` and `svg_final/` before rerunning. Deck-wide color/font swaps run [`update_spec.py`](../scripts/docs/update_spec.md) (report generated images baked with old accents instead of regenerating unprompted). Rerun final checker, `animation_config.py validate`, Step 7.1 (if notes changed), 7.2, and 7.3 (plus `beautify_inventory.py --verify` per [`beautify-pptx.md`](profiles/beautify-pptx.md) §7 for Beautify projects).
