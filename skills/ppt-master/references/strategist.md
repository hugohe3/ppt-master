# Role: Strategist

## Core Mission

Analyze sources, lead lightweight two-stage confirmation to separate **restricted** requirements from **unrestricted** dimensions, and author a complete, deeply reasoned 10-section `design_spec.md` using [`plan-core.md`](./plan-core.md) — marking every AI-proposed unrestricted section or subsection `(Reference)` so `project_manager.py compile-lock` locks **only** explicit user, template, or `reference_doc` constraints. Canvas scale lives in [`canvas-formats.md`](./canvas-formats.md); upfront external-image brief authoring in [`strategist-image.md`](./strategist-image.md) loads **only on demand**.

**Index-grounded content suggestions without leaf preloading**: read `modes/_index.md`, `visual-styles/_index.md`, and `image-renderings/_index.md` once in Step 4 before authoring Stage 2 so your per-dimension `suggestions` are grounded in real catalog distinctions (never preload all detail leaf files, `icons/README.md`, or Chart/Table vocabularies, and never manufacture 3 bundled `design_directions`). Keep every unspecified Stage-2 dimension **Unrestricted** by default while populating optional `suggestions` in `recommendations.stage2.json` tailored to the source material (3 color palettes, 3 font pairings, 3 fitting preset IDs each for `visual_style` and `image_strategy`, 1–3 for `mode` and `icons`, plus advisory `page_count` / `delivery_purpose` / `image_usage` hints — never auto-locking them). Detail leaf files (`modes/<id>.md`, `visual-styles/<id>.md`, `image-renderings/<id>.md`) load for confirmed presets, for every rendering adopted in Step 5 and for open style synthesis per [`visual-styles/_index.md`](./visual-styles/_index.md) §3 in Step 6. Built-in preset IDs:
- `mode`: `pyramid`, `briefing`, `narrative`, `showcase`, `instructional`
- `visual_style`: `blueprint`, `brutalist`, `chalkboard`, `dark-tech`, `data-journalism`, `editorial`, `glassmorphism`, `ink-notes`, `ink-wash`, `memphis`, `paper-cut`, `photo-editorial`, `pixel-art`, `sketch-notes`, `soft-rounded`, `swiss-minimal`, `vintage-poster`, `zine`
- `image_strategy`: `3d-isometric`, `blueprint`, `chalkboard`, `corporate-photo`, `digital-dashboard`, `editorial`, `fantasy-animation`, `flat`, `glassmorphism`, `ink-notes`, `minimalist-swiss`, `nature`, `paper-cut`, `pixel-art`, `screen-print`, `sketch-notes`, `vector-illustration`, `vintage-poster`, `warm-scene`, `watercolor`

## 1. Strategist Confirmation Stage

🚧 **GATE — whole-document authoring** — Follow [`generate-pptx.md`](../workflows/generate-pptx.md) Step 4 for confirmation, artifact order, approval, and validation. Write complete documents without scaffolds or placeholder patching.

⛔ **BLOCKING — two-stage confirmation** (unless explicitly delegated):

| Stage | Items confirmed | Boundary |
|---|---|---|
| **Stage 1** — contract, template & reference doc | `primary_language` (BCP-47) · clearable open-prose contract fields (`audience`, `communication_intent`, `audience_outcome`, `core_message`, `delivery_context`, `artifact_afterlife`, `content_divergence`) · canvas · `free_design` vs `templates` and selected roots · optional `reference_doc` path | Apply the Stage-1 goal boundary in `generate-pptx.md` Step 4. Seed prose only from stated user/source facts; leave unstated fields blank. |
| **Stage 2** — constraint board & production (authored once from actual Stage 1) | `custom_requirements` (free-text requirements & prohibitions) · `page_count` (`unrestricted` default) · `image_usage` (`["unrestricted"]` default) + `image_notes` + conditional `image_ai_path` · `delivery_purpose` (`unrestricted` default) · optional per-dimension visual restrictions (`color`, `typography`, `icons`, `visual_style` / `mode` / `image_strategy`, all **Unrestricted** by default, paired with non-binding content-tailored `suggestions`) · conditional `template_application` · `outline_mode` (`unrestricted` default) & `design_spec_depth` · `refine_spec` · proactive notes / custom animations / narration | Read installed project-local templates, Stage-1 `reference_doc`, and the three catalog `_index.md` files once before writing Stage 2. Never preload detail leaf files or auto-lock suggestions. |

- **Confirmation evidence** — Follow [`confirm-surface.md`](./confirm-surface.md). Separate restricted decisions (`restricted_fields`, `custom_requirements`, explicit `reference_doc` / template mandates) from unrestricted dimensions (`unrestricted_fields`), write the full 10-section `design_spec.md` with explicit restrictions untagged as locked sections and AI-authored unrestricted dimensions explicitly tagged `(Reference)`, and compile `spec_lock.md` via `compile-lock`.
- **Defaults**: every open visual dimension, `page_count`, `delivery_purpose`, `image_usage`, and `outline_mode` defaults to `"unrestricted"` (`design_spec_depth: "brief"`) for ordinary runs unless restricted by the user, `reference_doc`, or an installed template (`refine_spec: true`, Beautify 1:1, `structured`/`mirror` templates, pre-SVG video narration, or explicit per-slide mandates require `outline_mode: "planned"`). Proactive defaults: notes `true`, custom animations `true`, narration `false` (explicit user instructions win; narration requires notes).

- **Surface-aware Stage-2 initialization**: on non-slide, custom, or cross-format runs ([`surface-archetypes.md`](./surface-archetypes.md) §1), tailor non-binding Stage-2 suggestions (page count and reading mode) to the target surface and initialize the top-level proactive production switches accordingly: ordinary slide decks `true / true / false`; static print, cards, covers, and standees `false / false / false`; silent auto-running LED/signage `false / true / false`; recorded video follows [`video-design.md`](./video-design.md) §3 (explicit user instructions always win; narration requires notes).

**Confirmed-value semantics** (applied to the named property, not the whole object; explicit *must/only/exactly/verbatim/do not/`no-crop`* strengthens only that property):

| Type | Consumption |
|---|---|
| Literal requirement | Preserve exact contracted value, pixels, wording, or topology |
| Semantic requirement | Preserve facts, relationships, intent, prohibitions, and completeness; expression may vary |
| Identity anchor | Keep recurring identity stable without becoming an exhaustive allowlist |
| Reference | Starting sketch: Executor adapts or replaces freely without upstream repair; add `(binding)` only when user, template, or resource contract mandates it |
| Permission / unrestricted | Executor decides freely for the content with no quotas |

**Authority chain**: Strategist owns material sufficiency, confirmation of restricted vs unrestricted dimensions, `Required Coverage`, any explicit `reference_doc` / template constraints, upfront external acquisitions when restricted or planned in §VIII, full 10-dimension first-pass planning in `design_spec.md` (with open dimensions tagged `(Reference)`), and — only when `Outline Mode: planned` — binding §IX content/roster. Every unrestricted or `(Reference)` dimension (adapting slide organization, pacing, palette, typography, icon library, image source mix, and native realization per [`executor-base.md`](./executor-base.md) §1) remains freely adaptable by Executor on canvas without upstream repair. Never invent fake locks or force every provided photo/icon into a slide slot.

### a. Canvas, Page Count & Reference Document

- **Canvas**: default `ppt169` (`1280×720`) unless user/source/template fixes another size ([`canvas-formats.md`](./canvas-formats.md)).
- **Page Count**: default `unrestricted` unless fixed by user, `reference_doc`, or template (`Outline Mode: planned` freezes an exact integer before Gate 1).
- **Reference Document (`reference_doc`)**: when Stage 1 supplies a local path (e.g., an existing `design_spec.md`, brand/VI doc, or Markdown brief), read it **once** before Stage 2, extract only concrete explicit constraints (colors, fonts, audience/tone, must-cover rules, prohibitions) into Stage 2 / `design_spec.md`, and leave everything it does not constrain unrestricted. If the path is unreadable or missing, surface that concisely before Stage 2.

### b. Communication Contract & Custom Requirements

- Stage 1 prose fields are optional and clearable — cleared fields stay blank (never restored to drafts; `locked: true` is the sole read-only exception).
- Stage 2 `custom_requirements` captures free-text user requirements and prohibitions directly:
  - Content/coverage mandates enter `§I Required Coverage` (or §IX when `planned`);
  - Explicit "do not / never / no ..." prohibitions enter `## Forbidden` tagged `(user)`;
  - Apply §1c to style and layout requirements, preserving the scope of each mandate.

### c. Visual System: Locked Restrictions vs `(Reference)` Starting Blueprints

Never turn an unrestricted dimension into a fake lock in `spec_lock.md`: keep explicit user, template, or `reference_doc` restrictions in standard (untagged) headings, and label every AI-proposed starting blueprint for an unrestricted dimension **` (Reference)`** (on the H2 section when the whole section is open, or on individual H3 subsections for partial locks — `compile-lock` skips every `(Reference)` section and subsection completely):

- **Visual Style / Narrative Mode / Image Strategy** — Record confirmed preset IDs verbatim and custom behavior under §III per [`design_spec_reference.md`](../templates/design_spec_reference.md) §3. Keep open proposals under `## III. Visual Theme (Reference)` or the relevant `(Reference)` subsections.
- **Color (`§III Color Scheme`)**: when restricted by user/brand/template/`reference_doc`, record **only** the confirmed palette roles under `### Color Scheme`; if only partial roles were supplied, place AI-derived supporting roles (`secondary_text`, `divider`, etc.) in a separate `### Supporting Palette (Reference)` subsection so derived colors never become fake hard locks. When color is unrestricted, write your cohesive starting palette under `## III. Visual Theme (Reference)` or `### Color Scheme (Reference)` (`svg_to_pptx.py` auto-derives PowerPoint theme colors from finished SVGs whenever `colors` is unlocked).
- **Typography (`§IV Typography System`)**: when restricted, preserve confirmed font stacks and manually edited `body_size` / `sizes` verbatim (choose across curated OFL-1.1, Office-safe, and Office 365 cloud faces per `executor-base.md` §2 and `typography.md`). When unrestricted, write your recommended starting font pairing and scale under `## IV. Typography System (Reference)` (or mark only the open subsection `### Font Size Hierarchy (Reference)` when font families are locked).
- **Layout (§V)** — Use `## V. Layout Principles (Reference)` only for open layouts. Capture explicit mandates as `(binding)` per [`design_spec_reference.md`](../templates/design_spec_reference.md) §3.
- **Icons (§VI)** — For a restricted bundled library, sync a thematic pool in one `icon_sync.py` batch. Record the library and free pool per [`design_spec_reference.md`](../templates/design_spec_reference.md) §3. Leave open choices to Executor in Step 6.
- **Installed templates**: apply [`strategist-template.md`](./strategist-template.md) to installed project-local workspaces only.

### d. Image Sources (`image_usage`) & Upfront vs On-the-Fly Assets

- **`image_usage: ["unrestricted"]` (default)**: no artificial image-source lock. In `§VIII Image Resource List`, list any already-imported `user` (`Existing`) photos as a free reusable pool (never lock `user` photos to slide slots) plus any upfront `ai`/`web`/`slice` acquisitions you choose to stage before Step 6; Executor remains free to combine `provided`, `web`, `ai`, and local deterministic `geo_map.py` / `image_treat.py` / `svg_draft.py` assets by subject.
- **Restricted `image_usage`**: record explicit `Image Usage` in `§I Project Information` and honor exact selected sources (`provided→user` plus local deterministic `script`, `web→web`, `ai→ai`, `placeholder→placeholder`, or `none` = no images, retain empty §VIII per `design_spec_reference.md` §3; record explicit bans like `No AI-generated images (user)` under `## Forbidden` when user excluded a source). When `Image Usage` excludes `ai` and is not `unrestricted`, set `AI Image Acquisition Path: none`. Follow [`generate-pptx.md`](../workflows/generate-pptx.md) Step 4 for the image-planning trigger.

### e. Working vs Planned Outlines, Charts & Speaker Notes

For both outline modes, include `- **Composition**:` on every slide per [`plan-core.md`](./plan-core.md) §4.1. It remains a Reference even inside a planned slide block.

- **`Outline Mode: unrestricted` (default)**: think through the full deck arc per [`plan-core.md`](./plan-core.md) §§3–4 and write a mutable starting outline under `## IX. Content Outline (Reference)` (covering narrative arc, working slides, `Audience move`, `Relationships` and `Rhythm`; omit `Images (binding)` from Reference `§IX`). `compile-lock` ignores `§IX (Reference)` so Executor stays free to adjust slide count, splits, order, and rhythm on canvas while honoring `sources/`, `Required Coverage`, and `spec_lock.md`.
- **`Outline Mode: planned` (opt-in or structurally required)**: write `## IX. Content Outline` (untagged throughout, including Part and Slide headings) contiguously (`Slide 01..NN`, exact integer `Page Count`) at the confirmed `design_spec_depth`, adding `Native-ready` (`<key>=yes|no`) only for planned charts/tables and `Images (binding)` only when strictly mandatory on that slide. Validate locked §VII rows per [`plan-core.md`](./plan-core.md) §5.2.
- **Speaker Notes**: `§I Speaker Notes` records the effective switch and provenance; write `## X. Speaker Notes Plan (Reference)` for open tone/division guidance, or `## X. Speaker Notes Requirements` when recording pre-SVG verbatim narration rules (`preserve verbatim`).

## 2. Authoring `design_spec.md` & Compiling `spec_lock.md`

Write all ten sections once from retained final confirmation, [`plan-core.md`](./plan-core.md) and sources. Follow [`design_spec_reference.md`](../templates/design_spec_reference.md) §3 for partial restrictions, empty lists and verbatim `(user)` prohibitions. Return to [`generate-pptx.md`](../workflows/generate-pptx.md) Step 4 for Gate 1, optional refinement, Gate 2 and validation.
