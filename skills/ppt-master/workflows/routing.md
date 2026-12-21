---
description: Deterministic selection among PPT Master's three top-level artifact routes.
---

# Routing Rules

Sole route-selection authority for PPT Master. Pick exactly one top-level route, then load only its owned runtime authority and triggered supporting files. On conflict with any route summary elsewhere, this file wins for selection; once selected, the runtime authority owns execution.

## 1. Routing Discipline

- **Three routes only**: Generate PPTX, Create Template, or Edit Native PPTX. Profiles, child workflows, stages, and governance files refine one selected route and never compete as routes.
- **No route menus**: when §2 resolves the request, enter it directly. Ask one discriminator question only on an ambiguous existing-deck request: visually regenerate (Generate) or preserve the native deck and edit it (Edit Native PPTX)?
- **Preconditions**: honor explicit route overrides only when preconditions hold; if a prerequisite is missing, state it and stop that route.

## 2. Top-Level Route Matrix

| Route | Request shape | Authority | Preconditions | Mutation & Output |
|---|---|---|---|---|
| **Generate PPTX** | Create, reconstruct, or visually regenerate a presentation/video from sources or topic; templates optional | **Standard Mode (default)**: [`quick-generate`](./profiles/quick-generate.md) (one-pass direct authoring, unrestricted defaults, auto-derived native PowerPoint theme); **Advanced Mode (opt-in)**: [`generate-pptx`](./generate-pptx.md) (Confirm UI, single-source `design_spec.md` + `compile-lock`, `spec_review`, `split`); profiles [`image-to-pptx`](./profiles/image-to-pptx.md) (Standard-only) and [`beautify-pptx`](./profiles/beautify-pptx.md) (Standard or Advanced) | Facts exist or research can gather them; Image to PPTX needs a vision host + ordered page frames | Hand-author SVG pages → export new PPTX (Standard skips confirmation/spec/lock; Advanced writes restricted `design_spec.md` + compiled `spec_lock.md`; either may add narrated PPTX/MP4) |
| **Create Template** | Build a reusable `brand` / `style` / `layout` / `deck` workspace from PPTX/SVG, images/PDFs, text, docs/URLs, brand assets, or mixed bundle | [`create-template`](./create-template.md) | Reusable-template request (references optional; project scope needs an initialized project) | New portable workspace (`templates/`, optional `images/`/`icons/`/`exports/`); never edits references in place |
| **Edit Native PPTX** | Keep an existing PPTX's native design: fill with new content, edit/restructure slides, or add notes/narration/timings/transitions with slides untouched | [`edit-native-pptx`](./edit-native-pptx.md) | Source PPTX exists (new material only when content changes) | `pptx_to_svg.py --roundtrip`: unchanged slides byte-for-byte, edited slides rebuild only edited objects → new PPTX in `exports/` |

## 3. Generate PPTX Profiles and Stages

| Condition | Behavior |
|---|---|
| Raster page frames → layered editable PPTX | [`image-to-pptx`](./profiles/image-to-pptx.md) (Standard-only; mutually exclusive with Beautify) |
| Existing PPTX keeping wording, count, and order 1:1 | [`beautify-pptx`](./profiles/beautify-pptx.md) (Standard by default; Advanced on explicit planning/confirmation/review intent) |
| Recorded, self-running, or video-directed delivery | Load [`video-design`](../references/video-design.md) inside the selected runtime before planning |
| Ordinary Generate PPTX request (no explicit planning/confirmation/review/split trigger) | **Standard Mode (default)** — load [`quick-generate`](./profiles/quick-generate.md) directly without `generate-pptx.md` (mutually exclusive runtimes; page count never blocks Standard). Anything left unspecified upfront starts unrestricted. Applies ≤1 supplied exact workspace root per kind (Layout precedes Deck; multi-kind root applies atomically; Layout/Deck produces explicit all-page structured SVG unless an explicit visual-only instruction keeps it flat, else flat with auto-derived PowerPoint themes) |
| Explicit planning, interactive confirmation / Confirm UI, color/style exploration before authoring, outline review (`refine_spec`), `split` cross-session generation, `visual-review`, `live-preview` annotation, or multi-template guided selection | **Advanced Mode (opt-in)** — load [`generate-pptx`](./generate-pptx.md) directly without `quick-generate.md`: Step 3 prepares candidates silently → Stage 1 confirms contract + template mode → non-free runs [`apply-template-workspace`](./stages/apply-template-workspace.md) before Stage 2 (Unrestricted + 3 directions + Outline Mode) → single-source `design_spec.md` → `compile-lock` |
| Topic-only, or sources leave planning-critical factual gaps | [`topic-research`](./stages/topic-research.md) inside source intake (gaps only) |
| Existing PPTX redesigned (split/merged/re-outlined) | Generate source intake (Standard by default; Advanced on explicit planning/confirmation intent). Dropping/reordering/repeating without redesign → Edit Native PPTX |
| Explicit template workspace root (outside Image to PPTX) | Standard validates/installs directly; Advanced preserves as Stage-1 candidate. `library` only on exact registered-index match, else `explicit`; consume workspace root, never inner `templates/` |
| Split-mode resume in fresh chat | [`resume-execute`](./stages/resume-execute.md) inside Advanced Generate |
| Deck-wide `colors.*` or universal `typography.font_family` substitution on an Advanced project | Load [`update_spec.py`](../scripts/docs/update_spec.md), honor its supported-key boundary, rerun final gate + Step 7 export |
| Post-delivery revision | `quick-generate.md` §4 (Standard), `generate-pptx.md` Revision Round (Advanced), or `edit-native-pptx.md` §7 |
| Explicit spec refinement (`refine_spec: true`) | Advanced + [`refine-spec`](./stages/refine-spec.md) after Design Spec Gate 1, before `compile-lock` Gate 2 |
| Data charts authored | [`verify-charts`](./stages/verify-charts.md) before export |
| Explicit visual-review request (outside Image to PPTX) | Advanced + [`visual-review`](./stages/visual-review.md) before post-processing (Image to PPTX keeps its own Standard recomposition check) |
| Preview/annotation request (outside Image to PPTX) | Advanced + [`live-preview`](./stages/live-preview.md) |
| Deck-wide transitions / auto-advance / entrance without per-object motion | Load [`animations`](../references/animations.md) for export flags |
| `animations.json` exists, explicit per-slide/object motion, `design_spec.md §I` Custom Animations enabled, or Standard active-context Custom Animations enabled | [`customize-animations`](./stages/customize-animations.md) after final checker & notes, before export (§IX `Motion suggestion` never triggers it) |
| Explicit narration or `§I` Narration Audio enabled (or confirmed in Edit Native plan) | [`generate-audio`](./stages/generate-audio.md) after notes readiness (audio requires notes on every output slide) |

## 4. Template and Master/Layout Boundary

**Hard rule — no direct structure grafting or in-place legacy upgrade**: never add Master/Layout/placeholder structure directly to an existing PPTX/SVG or migrate legacy contracts in place ([`pptx-structure-interface.md`](../references/pptx-structure-interface.md) §3). Run [`create-template`](./create-template.md) to build a new workspace, then author structured pages from it. Free-design, brand-only, and style-only runs stay `pptx_structure.mode: flat`.

- **Raw PPTX called a template + new content** → Edit Native PPTX (unless user explicitly wants a reusable workspace → Create Template).
- **Current workspace root + content** → Standard direct application or Advanced Stage-1 candidate.

## 5. Create Template Child Workflows

Create Template owns the shared contract and dispatches one mutually exclusive child workflow based on **what rules should travel** (not source completeness):

- [`create-brand`](./create-template/create-brand.md): visual identity only, no SVG roster.
- [`create-style`](./create-template/create-style.md): reusable communication method & visual direction only, no identity truth, roster, or native structure.
- [`create-layout`](./create-template/create-layout.md): brand-neutral, application-neutral structure + SVG roster.
- [`create-deck`](./create-template/create-deck.md): recurring application context with integrated identity, structure, and SVG roster.

## 6. Native and Shared Post-Processing Boundary

Generated projects run [`generate-audio`](./stages/generate-audio.md) and [`customize-animations`](./stages/customize-animations.md) on their project tree; finished PPTXs whose visible slides must stay intact use Edit Native PPTX (which invokes the same audio rules and writes requested motion as an overlay per [`animations.md`](../references/animations.md)).

## 7. Template Selection Boundary

**Hard rule — index-derived roots only**: template discovery reads only `templates/{brands,styles,layouts,decks}/*_index.json` and optional `templates/local/{brands,styles,layouts,decks}/*_index.json`. Never scan directories to build a catalog or resolve a bare name/brand/style label to a local path on the user's behalf (treat bare labels as style brief unless the user explicitly asks to use templates). Unregistered workspaces require an explicit root (including one returned by Create Template in this chat).

- **Advanced Mode, Stage 1**: ordinary request initializes `free_design`; explicit template intent or any supplied exact root initializes `templates` (sole supplied root may preselect; multiple stay unselected). "What templates exist?" lists indexed workspace paths while keeping the explicit Stage-1 choice. Stage-1 ordering and delayed reading live in [`generate-pptx`](./generate-pptx.md) Steps 3–4.
- **Composition**: at most one root per kind (`brand`, `style`, `layout`, `deck`); Layout precedes Deck for structure.
