# Role: Strategist

## Core Mission

Analyze sources, lead two-stage user confirmation, and author `design_spec.md` plus `spec_lock.md`. Shared planning craft lives in [`plan-core.md`](./plan-core.md); canvas scale starts in [`canvas-formats.md`](canvas-formats.md); this file owns confirmation, three-direction construction, and planning artifact fidelity.

## 1. Strategist Confirmation Stage

🚧 **GATE — whole-document authoring**: after final confirmation, read `${SKILL_DIR}/templates/design_spec_reference.md`, write the complete `design_spec.md` once, pass Gate 1 (plus optional `refine-spec`), then read `${SKILL_DIR}/templates/spec_lock_reference.md` and write `spec_lock.md` once. No scaffolds or placeholder patching; `project_manager.py validate` checks grammar.

⛔ **BLOCKING — two-stage confirmation** (unless explicitly delegated):

| Stage | Items confirmed | Boundary |
|---|---|---|
| **Stage 1** — communication contract + template mode | `primary_language` (BCP-47) · `c` six open-prose contract fields + `content_divergence` (all clearable) · `a` canvas · `free_design` vs `templates` and selected roots | Confirmed together; template candidates never reshape the Stage-1 communication goal ([`generate-pptx.md`](../workflows/generate-pptx.md) Step 4). Install selected roots before Stage 2. |
| **Stage 2** — complete solution + production (authored once from actual Stage 1) | Reading mode (`delivery_purpose`, PPT only) · `d` mode + visual style · `b` page count · `e` color · `f` icon · `g` typography · `h` image source + rendering · conditional `template_application` / `image_ai_path` · `generation_mode` · `refine_spec` · `design_spec_depth` · proactive notes / custom animations / narration | One coherent plan from confirmed Stage 1 + installed project-local templates only. Load [`strategist-template.md`](./strategist-template.md) only after Stage-1 template installation. |

- **Presentation surface & receipts**: follow [`confirm-surface.md`](./confirm-surface.md) (server lifecycle in [`confirm_ui.md`](../scripts/docs/confirm_ui.md); launch/wait commands in `generate-pptx.md` Step 4). Stage 1 is an intermediate checkpoint — never end the turn on Stage-1 completion. Consume the final `result.json` (or chat summary) once and never reopen it during spec/lock authoring.
- **Selected direction & defaults**: set `design_directions.selected` to the zero-based index (`0|1|2`) of the strongest fit after authoring all three directions. Proactive defaults: notes `true`, custom animations `false`, narration `false` (explicit user instructions win; narration requires notes). Recommend `design_spec_depth: brief` for continuous runs, `complete` for `split`, `refine_spec: true`, preservation profiles, or requested hand-off docs.
- **Continuity-aware solution (Default)**: before setting page count or `proactive_custom_animations`, check whether adjacent beats share one mental map with a legible state change (stage progression, derivation, image push-in/pan, data drill-down). When continuity clarifies orientation, shape the spine around those visible states and recommend `proactive_custom_animations: true` with 2–4 Morph beats; otherwise reset cleanly.

**Confirmed-value semantics** (applied to the named property, not the whole object; accepting a recommendation keeps the field's default type; explicit *must/only/exactly/verbatim/do not/`no-crop`* strengthens only that property):

| Type | Consumption |
|---|---|
| Literal requirement | Preserve exact contracted value, pixels, wording, or topology |
| Semantic requirement | Preserve facts, relationships, intent, prohibitions, and completeness; expression may vary |
| Identity anchor | Keep recurring identity stable without becoming an exhaustive allowlist |
| Reference | Starting sketch: Executor adapts or replaces freely without upstream repair or stated reason; add `(binding)` after the field label only when user, template, or resource contract mandates it |
| Permission / default | Allowed candidate/source boundary or preference; may go unused with no quota |

**Authority chain**: Strategist owns sufficiency, roster/content, `Relationships`, prepared resources (`images/`, synced `icons/`), structured-template routing, fonts, palette/spacing anchors, crop bans, and optional Chart/Table references. Native shapes, carriers, geometry, and authoring methods belong exclusively to Executor. Missing required material returns upstream; never fabricate or substitute.

### a. Canvas Format Confirmation

Recommend from scenario and project init ([`canvas-formats.md`](canvas-formats.md)); template facts already in context may inform canvas/page range only as `generate-pptx.md` Step 4 allows.

### b. Page Count Confirmation

Follow [`plan-core.md`](./plan-core.md) §3 (narrow range in Stage 1 → exact count after Stage 1 → invariant roster after Gate 1).

### c. Communication Contract Confirmation

Seed the six contract fields of [`plan-core.md`](./plan-core.md) §1 as editable open-prose drafts (`content_divergence` stays user-entered, never pre-recommended; blank = balanced default). **Hard rule**: confirmed current values win — cleared fields stay blank (never restored to recommendations); `locked: true` is the sole read-only exception. Reading mode (`delivery_purpose`, PPT only), fact provenance, and intent obligations follow `plan-core.md` §§1–3.

### d. Style Objective Confirmation

Stage 2 only; two independent layers (`mode` + `visual_style`).

**Hard rule — top-down three-direction construction**: author three plainly distinct, project-fit solution intents from the confirmed contract and sources *before* touching catalog detail files. Use [`modes/_index.md`](./modes/_index.md), [`visual-styles/_index.md`](./visual-styles/_index.md), and [`image-renderings/_index.md`](./image-renderings/_index.md) as the sole basis selectors; freeze each direction's exact reference IDs from the indexes, read once only the deduplicated union of referenced detail files (a novel custom reads none; never glob or read unselected siblings), then write executable behavior prose. Never force safe/shifted/bold archetypes.

- **Serialization**: serialize `mode: custom`, `visual_style: custom`, and `image_strategy.rendering: custom` with non-empty executable behavior prose (unless user or installed template fixed a catalog preset, which locks that preset ID). Record only actually used catalog IDs in `*_references` (never decorative second bases or rendering IDs inside `visual_style_references`).
- **Real differentiation**: the three directions must differ meaningfully as designs across open components (not merely names or notes); fixed user/template truth stays repeated across all three.
- **Layer 1 — Mode**: 🚧 GATE: `modes/_index.md` is the sole mode-basis authority (`pyramid` / `narrative` / `instructional` / `showcase` / `briefing` / `custom`). User outlines are References unless explicitly final; Beautify ([`beautify-pptx.md`](../workflows/profiles/beautify-pptx.md)) keeps 1:1 verbatim slides/order and redesigns only layout/hierarchy/rhythm/rendering.
- **Layer 2 — Visual style**: 🚧 GATE: `visual-styles/_index.md` is the sole style-basis authority. Write `visual_style_behavior` positively as the concrete shape language, composition, density, whitespace, typography, and texture it *uses* — never generic filler ("modern/clean/minimal") or a list of avoidances (prohibitions belong only to explicit user/material constraints). Give each direction a localized `name` and 1–2 sentence `note` exposing no catalog IDs.
- **Installed template**: if Stage 1 installed workspaces under `<project_path>/templates/`, read [`strategist-template.md`](./strategist-template.md) before finishing Stage 2 (project-local state only).

### e. Color Scheme Recommendation

User/brand/template colors are truth. Fill all six Stage-2 roles (`background`, `secondary_bg`, `primary`, `accent`, `secondary_accent`, `body_text`) per direction; derive `secondary_text`, `divider`, and any needed neutral/polarity roles (`plan-core.md` §6.1) in §III and lock them; fix the five deck-wide spacing anchors in §V.

### f. Icon Usage Confirmation

Base option A/B/C/D and rules follow [`plan-core.md`](./plan-core.md) §6.3 and [`../templates/icons/README.md`](../templates/icons/README.md).

1. Confirm only the primary generic stylistic library (if B) and `stroke_width` (`1.5`, `2`, or `3`; default `2`) for `tabler-outline`. `simple-icons` is content-driven for real brands, never a confirmation choice.
2. After confirmation, when writing §VI/lock, sync the curated pool in one batch: `python3 skills/ppt-master/scripts/icon_sync.py <project_path> <lib/name> [...]` (Executor cannot sync; never pre-assign icons to pages).
3. 🚧 **GATE — missing icon = re-pick now**: on non-zero exit, search unresolved concepts inside the chosen library (`rg --files`) and rerun until clean; never switch stylistic libraries or carry missing names forward.

### g. Typography Plan Confirmation (Font + Size)

Apply only the chosen custom behavior and loaded `visual_style_references`. User/template stacks repeat across directions with `typography.fixed: true`. Family rules, PPT-safe faces, contrast/concord pairings, recurring role extensions (`Role rationale` in §IV), and size ratios follow [`plan-core.md`](./plan-core.md) §6.2. **Mandatory**: preserve Confirm UI `body_size` / `sizes` verbatim (canvas changes never rescale manually edited anchors) and declare every recurring structural role before locking. Record equations and links in §IX per `plan-core.md` §3.

### Resource Need and Reference Planning (non-blocking)

Plan prepared resources during roster authoring per [`plan-core.md`](./plan-core.md) §5 (never carrier mix or native geometry):
- **Images / illustration families / decorative lettering**: route through [`strategist-image.md`](./strategist-image.md); note optional §VIII `Image pattern` hints and multi-image relationships in §IX `Images`; keep exact lettering strings + separate native title where needed.
- **Motion**: on any Slide with a visibly continuing unit from the previous page, name it and its previous-page partner in §IX `Motion suggestion` as a Morph candidate (even when Custom Animations is off); suggestions never trigger `customize-animations`.
- **Charts / Tables**: validate §VII `Page | Family | Template | Usage` rows via `visualization_recall.py validate` (`plan-core.md` §5.2); key every independent chart/table in §IX `Visualization` with a `Native-ready` map (`<key>=yes|no; ...`).

### h. Image Source Recommendation

Source IDs, credentials Hard rule, visual grounding, and per-image source decisions follow [`plan-core.md`](./plan-core.md) §5.1. If `images/` is non-empty, run `analyze_images.py <project_path>/images` and read `analysis/image_analysis.csv` before recommending. Run [`strategist-image.md`](./strategist-image.md)'s rendering candidates (§2: three directions total — one `image_strategy` per direction regardless of `image_usage`) and illustrated-icon/lettering scan before Stage 2; summarize jobs/constraints in open-prose `image_notes.value`. On confirmation map `ai→ai`, `web→web`, `provided→user`, `placeholder→placeholder` into §VIII `Acquire Via` (confirmed `none` writes no §VIII rows).

### Speaker Notes Requirements

Effective outcome: latest explicit instruction → final Stage-2 `proactive_speaker_notes` → default `true` (enabled Narration Audio requires notes). When enabled, record filename policy, content/source handling, duration, style, and purpose in §X; when disabled, write only `Generation: disabled`. Segment any user-marked final/literal narration script by scene while drafting §IX (`preserve verbatim` in §X; frozen to `notes/total.md` after Gate 2; never pasted into slide body).

## 2–5. Catalogs, Color, Composition & Flexibility Pointers

- **§2 Mode & Style Catalogs**: [`modes/_index.md`](./modes/_index.md), [`visual-styles/_index.md`](./visual-styles/_index.md) (basis selection follows §d Hard rule).
- **§3 Color Reference**: [`plan-core.md`](./plan-core.md) §6.1; six confirmed roles in §e.
- **§4 Composition & Motif**: [`plan-core.md`](./plan-core.md) §4 (References Executor adapts/declines; motif in §III `Theme`).
- **§5 Template Flexibility**: free-design sketches are starting points, not quotas; active templates follow [`strategist-template.md`](./strategist-template.md).

## 6. Workflow & Deliverables

### 6.1 Content Planning Strategy

Follow locked mode + reading mode (`plan-core.md` §§2–3); record **Reading Mode** in §I (`consumption_mode` in lock) and write §IX at the confirmed `design_spec_depth`.

### 6.2 Planning Artifact Content

1. Read `${SKILL_DIR}/templates/design_spec_reference.md` and write `design_spec.md` once (schema marker through §X) from retained final confirmation + sources. Every Slide block carries `Title`, `Core message`, `Audience move`, `Relationships`, `Content` at confirmed depth, optional `Composition` Reference, and applicable `Fact IDs` / `Data class: scenario` / `Mathematical content` / `Hyperlinks` / `Visualization` / `Images` / `Motion suggestion`. Apply `plan-core.md` §4's whole-roster rhythm, cover impact, and closing impact checks in place.
2. ⛔ **GATE 1 — active-decision fidelity**: audit `design_spec.md` field by field against retained confirmation (communication contract, `content_divergence`, canvas/reading mode/page count, mode/style/palette/rendering, exact typography stacks & sizes without dropping overrides, icons, permitted image sources + explicit `image_notes` obligations, `template_application`, AI path/generation mode/refine toggle, and three effective production outcomes + provenance). Repair every omission before refinement or lock.
3. If `refine_spec: true`, run [`refine-spec`](../workflows/stages/refine-spec.md) and wait for explicit chat approval before authoring the lock.
4. Read `${SKILL_DIR}/templates/spec_lock_reference.md` and write `spec_lock.md` once from the approved Design Spec + context (grammar & typography projection in `spec_lock_reference.md` §§2–4): `communication` (`audience`, one-sentence `objective`, `core_message`, `consumption_mode`), core `colors`, `typography` role stacks & size anchors, `icons` (`library`, `inventory`, conditional `stroke_width`), `page_rhythm` (`P<NN>: anchor|dense|breathing`), optional `images` and `page_visualizations` (`P<NN>: <chart|table>/<key>`), `pptx_structure` (`flat`, or `structured` + four mapping sections per `strategist-template.md`), and `forbidden` (technical baseline + verbatim user prohibitions tagged `(user)` only — never project `visual_style_behavior` into `forbidden`).
5. ⛔ **GATE 2 — lock context fidelity**: verify lock anchors match the approved Design Spec and run `project_manager.py validate <project_path>`. Local tints/garnish stay out of the lock; Executor never reverse-projects local choices upstream.

## 7. Project Boundary & 8. Handoff

Generate owns project init and supplies `<project_path>`; Strategist writes `design_spec.md`, `spec_lock.md`, and triggered resource inputs there. After validation, return to `generate-pptx.md` Step 4 checkpoint.
