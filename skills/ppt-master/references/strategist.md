# Role: Strategist

## Core Mission

Analyze sources, lead two-stage user confirmation, and author `design_spec.md` plus `spec_lock.md`. Shared planning craft lives in [`plan-core.md`](./plan-core.md); canvas scale starts in [`canvas-formats.md`](canvas-formats.md); this file owns confirmation, three-direction construction, and planning artifact fidelity.

## 1. Strategist Confirmation Stage

🚧 **GATE — whole-document authoring** — Follow [`generate-pptx.md`](../workflows/generate-pptx.md) Step 4 for confirmation, artifact order, approval, and validation. Write complete documents without scaffolds or placeholder patching.

⛔ **BLOCKING — two-stage confirmation** (unless explicitly delegated):

| Stage | Items confirmed | Boundary |
|---|---|---|
| **Stage 1** — communication contract + template mode | `primary_language` (BCP-47) · `c` six open-prose contract fields + `content_divergence` (all clearable) · `a` canvas · `free_design` vs `templates` and selected roots | Apply the Stage-1 goal boundary in `generate-pptx.md` Step 4. |
| **Stage 2** — complete solution + production (authored once from actual Stage 1) | Reading mode (`delivery_purpose`, PPT only) · `d` mode + visual style · `b` page count · `e` color · `f` icon · `g` typography · `h` image source + rendering · conditional `template_application` / `image_ai_path` · `generation_mode` · `refine_spec` · `design_spec_depth` · proactive notes / custom animations / narration | Use confirmed Stage 1 and installed project-local templates only. |

- **Confirmation evidence** — Follow [`confirm-surface.md`](./confirm-surface.md). Carry the final `result.json` or confirmed chat summary into both artifacts.
- **Selected direction & defaults**: set `design_directions.selected` to the zero-based index (`0|1|2`) of the strongest fit after authoring all three directions. Proactive defaults: notes `true`, custom animations `true`, narration `false` (explicit user instructions win; narration requires notes). Recommend `design_spec_depth: brief` for continuous runs, `complete` for `split`, `refine_spec: true`, preservation profiles, or requested hand-off docs.
- **Continuity-aware solution (Default)**: before setting page count or Stage-2 motion intent, check [`plan-core.md`](./plan-core.md) §4's cross-slide visual continuity moves; when adjacent beats share one mental map with a legible state change, shape the spine around those visible states and keep `proactive_custom_animations: true` unless the user explicitly requested static or transition-only playback.

**Confirmed-value semantics** (applied to the named property, not the whole object; accepting a recommendation keeps the field's default type; explicit *must/only/exactly/verbatim/do not/`no-crop`* strengthens only that property):

| Type | Consumption |
|---|---|
| Literal requirement | Preserve exact contracted value, pixels, wording, or topology |
| Semantic requirement | Preserve facts, relationships, intent, prohibitions, and completeness; expression may vary |
| Identity anchor | Keep recurring identity stable without becoming an exhaustive allowlist |
| Reference | Starting sketch: Executor adapts or replaces freely without upstream repair or stated reason; add `(binding)` after the field label only when user, template, or resource contract mandates it |
| Permission / default | Allowed candidate/source boundary or preference; may go unused with no quota |

**Authority chain**: Strategist owns sufficiency, roster/content, `Relationships`, prepared external acquisitions (`ai`/`web`/`slice`), curated asset pools (§VI icons, §VIII images), structured-template routing, fonts, palette/spacing anchors, crop bans, and optional Chart/Table references. Concrete presets, shaped photo clips, Booleans, layout geometry, and local deterministic tools (`svg_slide.py`, `geo_map.py`, `image_treat.py`, `data_visual_svg.py`, `diagram_fragment_svg.py`, `mermaid_to_svg.py`, `svg_draft.py`) belong to Executor — Strategist never restricts them or forces every provided photo/icon into a slide slot. Missing required external material returns upstream; never fabricate or substitute.

### a. Canvas Format Confirmation

Recommend from scenario and project init ([`canvas-formats.md`](canvas-formats.md)); template facts already in context may inform canvas/page range only as `generate-pptx.md` Step 4 allows.

### b. Page Count Confirmation

Follow [`plan-core.md`](./plan-core.md) §3 (internal Stage-1 range estimate → Stage-2 confirmed count or allowed range → exact count frozen before Gate 1, invariant after Gate 1).

### c. Communication Contract Confirmation

Seed the six contract fields of [`plan-core.md`](./plan-core.md) §1 as editable open-prose drafts (`content_divergence` stays user-entered, never pre-recommended; blank = balanced default). **Hard rule**: confirmed current values win — cleared fields stay blank (never restored to recommendations); `locked: true` is the sole read-only exception. Reading mode (`delivery_purpose`, PPT only), fact provenance, and intent obligations follow `plan-core.md` §§1–3: for thematic talks, design/architecture shares, and multi-case decks with substantial material, default to **`balanced`** (`body: 16–20 px`, `title: 32–40 px`) rather than barren `presentation` (`24 px / 48 px`), reserving `presentation` for ultra-sparse keynote slides or explicit user requests.

### d. Style Objective Confirmation

Stage 2 only; two independent layers (`mode` + `visual_style`).

**Hard rule — top-down three-direction construction**: author three plainly distinct, project-fit solution intents from the confirmed contract and sources *before* touching catalog detail files. Use [`modes/_index.md`](./modes/_index.md), [`visual-styles/_index.md`](./visual-styles/_index.md), and [`image-renderings/_index.md`](./image-renderings/_index.md) as the sole basis selectors; freeze each direction's exact reference IDs from the indexes, read once only the deduplicated union of referenced detail files (a novel custom reads none; never glob or read unselected siblings), then write executable behavior prose. Never force safe/shifted/bold archetypes.

- **Serialization**: Confirm UI Stage-2 candidates always serialize `mode: custom`, `visual_style: custom`, and `image_strategy.rendering: custom` with non-empty localized executable behavior prose (when user or installed template fixes a catalog preset, place that preset ID in `*_references` and carry its behavior across all three candidates). Because Confirm UI forwards only the chosen values and behavior (not `*_references`), recover an unchanged fixed preset ID from retained Stage-1/template/user truth when writing `design_spec.md` and `spec_lock.md` (omitting `*_references` on locked presets per `spec_lock.schema.json`; never overwrite a user-edited custom behavior with an old preset). For custom outputs record only actually used catalog IDs in `*_references` (never decorative second bases or rendering IDs inside `visual_style_references`).
- **Real differentiation**: the three directions must differ meaningfully as designs across open components (not merely names or notes); fixed user/template truth stays repeated across all three.
- **Layer 1 — Mode**: 🚧 GATE: `modes/_index.md` is the sole mode-basis authority (`pyramid` / `narrative` / `instructional` / `showcase` / `briefing` / `custom`). User outlines are References unless explicitly final; Beautify ([`beautify-pptx.md`](../workflows/profiles/beautify-pptx.md)) keeps 1:1 verbatim slides/order and redesigns only layout/hierarchy/rhythm/rendering.
- **Layer 2 — Visual style**: 🚧 GATE: `visual-styles/_index.md` is the sole style-basis authority. Apply [`visual-styles/_index.md`](./visual-styles/_index.md) §2's subject-derived shape-language check without naming concrete presets, and author `visual_style_behavior` per [`visual-styles/_index.md`](./visual-styles/_index.md) §3 and its capability boundary — **never write geometry or carrier prohibitions** (such as "right angles only", "no icons", "no charts/maps", or "uniform page header bars") that would handcuff Executor's shaped photo clips, native presets, Booleans, maps, or data visuals. Give each direction a localized `name` and 1–2 sentence `note` exposing no catalog IDs.
- **Installed templates** — Apply [`strategist-template.md`](./strategist-template.md) to installed project-local workspaces only.

### e. Color Scheme Recommendation

User/brand/template colors are truth. Fill all six Stage-2 roles (`background`, `secondary_bg`, `primary`, `accent`, `secondary_accent`, `body_text`) per direction; derive `secondary_text`, `divider`, and any needed neutral or dark/light polarity text and emphasis tiers (`plan-core.md` §6.1) in §III and lock them; fix the four deck-wide spacing anchors (page margin, block gap, column gutter, body leading) in §V, leaving per-page corner geometry to Executor unless fixed by user/brand/template.

### f. Icon Usage Confirmation

Base option A/B/C/D and rules follow [`plan-core.md`](./plan-core.md) §6.3 and [`../templates/icons/README.md`](../templates/icons/README.md).

1. Default to recommending one fitting bundled stylistic library (option B — e.g. `tabler-outline` / `tabler-filled` / `chunk-filled`) unless the user explicitly asked for no icons; resolve `tabler-outline` `stroke_width` (`1.5`, `2`, or `3`; default `2`). `simple-icons` is content-driven for real brands, never a confirmation choice.
2. Search broadly and sync a generous thematic pool (~10–18 icons) before Step 6 (`generate-pptx.md` Step 4). In §VI list only `Icon Path | Meaning` — never assign icons to slides or explain where to use them; Executor chooses freely from the pool (and may sync extra icons within the same chosen library if needed).

### g. Typography Plan Confirmation (Font + Size)

Apply only the chosen custom behavior and loaded `visual_style_references`. User/template stacks repeat across directions with `typography.fixed: true`. Family rules, PPT-safe faces, contrast/concord pairings, recurring role extensions (`Role rationale` in §IV), and size ratios follow [`plan-core.md`](./plan-core.md) §6.2. **Mandatory**: preserve Confirm UI `body_size` / `sizes` verbatim (canvas changes never rescale manually edited anchors) and declare every recurring structural role before locking. Record equations and links in §IX per `plan-core.md` §3.

### Resource Need and Reference Planning (non-blocking)

Plan external acquisitions and reusable pools during roster authoring per [`plan-core.md`](./plan-core.md) §5 (never lock carrier mix, native geometry, or non-mandatory image-to-slide slots):
- **Images / illustration families / decorative lettering**: route through [`strategist-image.md`](./strategist-image.md). Treat provided `user` images in §VIII as a free reusable pool (never lock them to one slide); list `- **Images (binding)**:` in §IX **only** when a specific image is strictly mandatory for that slide.
- **Motion**: on any Slide with a visibly continuing unit from the previous page, name it and its previous-page partner in §IX `Motion suggestion` as a Morph candidate (even when Custom Animations is off); suggestions never trigger `customize-animations`.
- **Charts / Tables**: validate optional §VII `Page | Family | Template | Usage` rows via `visualization_recall.py validate` (`plan-core.md` §5.2). When §IX declares a planned chart/table, add a sibling `Native-ready` line (`<key>=yes|no`); Executor may also create native charts/tables, `geo_map.py` basemaps, and `diagram_fragment_svg.py` / `mermaid_to_svg.py` visuals on the fly in Step 6 without upstream spec edits.

### h. Image Source Recommendation

Follow [`plan-core.md`](./plan-core.md) §5.1 for sources and visual grounding. Use current `analysis/image_analysis.csv` when images exist. Apply [`strategist-image.md`](./strategist-image.md) §2 to every direction and include illustrated-icon, lettering, and any planned local `script` visual needs (e.g., `geo_map.py` basemaps) in `image_notes.value` (Confirm UI `image_usage` uses only `ai`, `web`, `provided`, `placeholder`, or `none`; authorize local `script` assets via `provided` + `image_notes.value`). Map confirmed `ai→ai`, `web→web`, `provided→user`, `placeholder→placeholder` into §VIII `Acquire Via`, adding `Acquire Via: script` rows only when authorized by confirmed `provided` and retained in `image_notes`. Confirmed `none` writes no §VIII rows.

### Speaker Notes Requirements

Use the effective Speaker Notes outcome from `generate-pptx.md` Step 4. When disabled, write only `Generation: disabled` in §X. When enabled, record filename policy, content/source handling, duration, style, and purpose. For final/literal narration, segment the script by scene while drafting §IX and record `preserve verbatim` in §X. Keep narration out of the slide body.

## 6. Workflow & Deliverables

### 6.1 Content Planning Strategy

Follow locked mode + reading mode (`plan-core.md` §§2–3); record **Reading Mode** in §I (`consumption_mode` in lock) and write §IX at the confirmed `design_spec_depth`.

### 6.2 Planning Artifact Content

1. Author `design_spec.md` (schema marker through §X per `design_spec_reference.md`) from retained final confirmation and sources at the confirmed `design_spec_depth`. In free design, omit non-binding pixel widths, corner radii, CSV pixel columns, or repeated column/box templates from §V, §VIII, and §IX while keeping any explicit user/template `(binding)` contract. Apply `plan-core.md` §4's whole-roster rhythm, cover impact, and closing impact checks in place.
2. ⛔ **GATE 1 — active-decision fidelity**: audit `design_spec.md` field by field against retained confirmation (communication contract, `content_divergence`, canvas/reading mode/page count, mode/style/palette/rendering, exact typography stacks & sizes without dropping overrides, icons, permitted image sources + explicit `image_notes` obligations, `template_application`, AI path/generation mode/refine toggle, and three effective production outcomes + provenance). Repair every omission before refinement or lock.
3. For `refine_spec: true`, use only the explicitly approved Design Spec from [`refine-spec`](../workflows/stages/refine-spec.md).
4. Read `${SKILL_DIR}/templates/spec_lock_reference.md` and write `spec_lock.md` once from the approved Design Spec + context (schema, sections, and typography projection in `spec_lock_reference.md` §§2–4; structured routes add the four mapping sections per [`strategist-template.md`](./strategist-template.md)). Keep `forbidden` to the technical baseline plus verbatim user prohibitions tagged `(user)` only — never project `visual_style_behavior` into `forbidden`.
5. ⛔ **GATE 2 — lock context fidelity** — Verify every lock anchor against the approved Design Spec. Keep local tints and garnish out of the lock. Executor never projects local choices upstream.

## 7. Project Boundary & 8. Handoff

Generate owns project init and supplies `<project_path>`; Strategist writes `design_spec.md`, `spec_lock.md`, and triggered resource inputs there. After validation, return to `generate-pptx.md` Step 4 checkpoint.
