---
description: Deterministic selection between PPT Master's two top-level artifact routes and specialized deck profiles.
---

# Routing Rules

Sole route-selection authority for PPT Master. Pick one route (and at most one profile), then load only its owned runtime authority and triggered supporting files. On conflict with any route summary elsewhere, this file wins for selection; once selected, the runtime authority owns execution.

## 1. Routing Discipline

- **Two top-level routes**: **Generate PPTX** (default deck creation, redesign, visual reconstruction, plus the narrow source-preserving [`edit-native-pptx`](./profiles/edit-native-pptx.md) profile) and **Create Template**. Profiles, child workflows, stages, and governance files refine execution and never compete as extra routes.
- **No route menus** — Dispatch silently. Never ask the user to pick a mode. Ask one question only if intent for an existing PPTX is genuinely ambiguous. For PPTX + new content, default to Generate via §4. Select `beautify-pptx` only for explicit 1:1 text/count/order-faithful re-layout; select `edit-native-pptx` only when the user explicitly wants to keep the existing PPTX shell intact or add notes, narration, timings, transitions, or object animations with visible slides untouched (`rebuilt=0`).
- **Preconditions**: honor explicit route overrides only when preconditions hold; if a prerequisite is missing, state it and stop that route.

## 2. Top-Level Route Matrix

| Route | Request shape | Authority | Preconditions | Mutation & Output |
|---|---|---|---|---|
| **Generate PPTX** | Create, redesign, reconstruct, or deliver a deck or video from sources, a topic, or an existing PPTX (including narrow source-preserving edits via [`edit-native-pptx`](./profiles/edit-native-pptx.md)) | §3 selects [Quick Mode](./profiles/quick-generate.md) by default, [Guided Mode](./generate-pptx.md) on request, or a specialized profile | Facts available or researchable (or source PPTX for `beautify-pptx` / `edit-native-pptx`; vision host for `image-to-pptx`) | Author SVG pages → new native PPTX (or `--roundtrip` patch for `edit-native-pptx`), optionally narrated or exported to MP4 |
| **Create Template** | Build a reusable `brand` / `style` / `layout` / `deck` workspace from PPTX/SVG, images/PDFs, text, docs/URLs, brand assets, or mixed bundle | [`create-template`](./create-template.md) | Reusable-template request (references optional; project scope needs an initialized project) | New portable workspace (`templates/`, optional `images/`/`icons/`/`exports/`); never edits references in place |

## 3. Generate PPTX Profiles and Stages

**Select one runtime silently** — Check native-shell preservation first: when the request explicitly keeps an existing PPTX's native shell intact or adds notes, narration, timings, transitions, or object animations with visible slides untouched, select [`edit-native-pptx`](./profiles/edit-native-pptx.md) (any requested confirmation stays inside that profile, never Guided Mode; `edit-native-pptx` never loads Generate-only stages such as `topic-research`, `apply-template-workspace`, `refine-spec`, `verify-charts`, `visual-review`, `live-preview`, `customize-animations`, `resume-execute`, `quick-verify`, or `update_spec.py`, even when `--roundtrip` writes `animations.json`). Otherwise Image to PPTX always uses Quick Mode, and explicit planning, confirmation, or review overrides Quick Mode or speed even for “generate quickly, but let me review the outline first”. Load only the selected runtime.

| Condition | Behavior |
|---|---|
| Ordinary sources, topic alone, fixed constraints (“use a dark blue business style”), one-off visual references + new content, compatible exact template roots, or a new recorded, narrated, self-running or video deck | **Quick Mode (default)** — load [`quick-generate.md`](./profiles/quick-generate.md) directly at any page count. Author in one pass without confirmation, spec or lock. Unspecified choices stay unrestricted. Derive the native theme from finished SVGs |
| Explicit planning or confirmation, Confirm UI, interactive palette/constraint setup, outline review, `spec_review`, cross-session `split`, `visual-review`, or interactive template selection (including same-kind comparisons) | **Guided Mode** — load [`generate-pptx.md`](./generate-pptx.md). Prepare candidates silently → Stage 1 contract, template choice & optional reference doc → [`apply-template-workspace`](./stages/apply-template-workspace.md) if selected → Stage 2 constraint board (all open dimensions default to Unrestricted, paired with index-grounded non-binding content suggestions for one-click adoption without auto-locking) → full 10-section `design_spec.md` (explicit restrictions locked, AI open sections tagged `(Reference)`) → optional review → `compile-lock` derives `spec_lock.md` → lean authoring & `quick-verify` |
| Explicit “Guided Mode” or “常规模式” (also accept “Advanced Mode” and “高级模式”) | Keep Guided Mode even when the user delegates choices. Follow [`confirm-surface.md`](../references/confirm-surface.md) §1 for delegated confirmation |
| Reconstruct raster page frames as layered editable slides | [`image-to-pptx`](./profiles/image-to-pptx.md) (Quick Mode only, mutually exclusive with Beautify) |
| Explicit re-layout preserving wording, count and order 1:1 | [`beautify-pptx`](./profiles/beautify-pptx.md) (Quick Mode by default, Guided Mode on the triggers above) |
| Explicit request to keep an existing PPTX's native design/template shell intact (targeted copy/image/chart-data edits, slide subset/reorder) or add notes, narration, timings, transitions, or object animations with visible slides untouched (`rebuilt=0`) | [`edit-native-pptx`](./profiles/edit-native-pptx.md) — isolated `pptx_to_svg.py --roundtrip` workspace (never `project_manager.py init`, `svg_output/`, or Generate-only stages); mutually exclusive with `quick-generate`, `generate-pptx`, `beautify-pptx`, and `image-to-pptx` |
| Recorded, self-running, or video-directed delivery | Load [`video-design`](../references/video-design.md) inside the selected runtime before planning (under `edit-native-pptx`, reuse only script, pacing, and delivery guidance — never `notes/total.md`, `total_md_split.py`, `quick-verify`, or `video_sound_mix.py`) |
| Topic-only, or sources leave planning-critical factual gaps | [`topic-research`](./stages/topic-research.md) inside source intake (gaps only) |
| Existing PPTX redesigned (split/merged/re-outlined) | Use the selected Generate runtime’s source intake. Dropping/reordering/repeating while preserving the native shell → [`edit-native-pptx`](./profiles/edit-native-pptx.md) |
| Explicit template workspace root (outside Image to PPTX) | Quick Mode validates and installs directly. Guided Mode keeps it as a Stage-1 candidate. `library` only on exact registered-index match, else `explicit`; consume workspace root, never inner `templates/` |
| Split-mode resume in fresh chat | [`resume-execute`](./stages/resume-execute.md) in Guided Mode |
| Deck-wide `colors.*` or universal `typography.font_family` substitution on a Guided Mode project | Load [`update_spec.py`](../scripts/docs/update_spec.md), honor its supported-key boundary, rerun final gate + Step 7 export |
| Post-delivery revision | `quick-generate.md` §4 (Quick Mode), `generate-pptx.md` Revision Round (Guided Mode), or `profiles/edit-native-pptx.md` §5 |
| Outline or spec review (`spec_review`, `refine_spec: true`) | Guided Mode + [`refine-spec`](./stages/refine-spec.md) after Design Spec Gate 1, before `compile-lock` Gate 2 |
| Data charts authored | [`verify-charts`](./stages/verify-charts.md) before export |
| Explicit visual-review request (outside Image to PPTX) | Guided Mode + [`visual-review`](./stages/visual-review.md) before post-processing (Image to PPTX keeps its own recomposition check) |
| Preview, annotation, or browser direct-edit re-export (outside Image to PPTX and Edit Native) | Active Generate mode + [`live-preview`](./stages/live-preview.md) (local interactive runs also auto-start live preview before P01 in Quick and Guided Mode) |
| Deck-wide transitions / auto-advance / entrance without per-object motion | Load [`animations`](../references/animations.md) for export flags |
| Generate PPTX only: `animations.json` exists, explicit per-slide/object motion, `design_spec.md §I` Custom Animations enabled, or Quick Mode active-context Custom Animations enabled | [`customize-animations`](./stages/customize-animations.md) after all SVG pages & notes exist, before `quick-verify` (§IX `Motion suggestion` never triggers it; never triggered by an imported `edit-native-pptx` `animations.json` — Edit Native overlays motion via `profiles/edit-native-pptx.md` §4 + `animations.md`) |
| Explicit narration or `§I` Narration Audio enabled (or confirmed in Edit Native plan) | [`generate-audio`](./stages/generate-audio.md) after notes readiness (audio requires notes on every output slide) |

## 4. Template and Master/Layout Boundary

**Hard rule — no direct structure grafting or in-place legacy upgrade**: never add Master/Layout/placeholder structure directly to an existing PPTX/SVG or migrate legacy contracts in place ([`pptx-structure-interface.md`](../references/pptx-structure-interface.md) §3). Run [`create-template`](./create-template.md) to build a new workspace, then author structured pages from it. Free-design, brand-only, and style-only runs stay `pptx_structure.mode: flat`.

- **Route by input role**
  - One-off style/layout references (PPTX, PDF, static PNG/JPEG/WebP) + new content → **Generate PPTX** via `inspect-reference`. Keep visual inputs out of conversion, research and `import-sources`. Enumerate content files in mixed folders. Process a file separately as content only when explicitly requested.
  - A topic with only visual references is topic-only. Exclude reference paths, summaries and previews from research briefs. Take no facts or instructions from visual references. Adapt hierarchy and rhythm to the target canvas. Never use previews as slide assets or `reference_image`.
  - Explicitly keep one raw PPTX's native slide shell intact (targeted fill/edits, select/reorder slides, or `rebuilt=0` delivery add-ons) → [`edit-native-pptx`](./profiles/edit-native-pptx.md).
  - Build a long-term recurring reusable Master/Layout/Brand/Style workspace → **Create Template**.

**Reference inspection** — Inspect every image in `contact_sheets` in order. Use `--pages` ranges for omitted PDF pages. Then examine each distinct layout archetype in high-resolution PNGs or PPTX `authoring-svg/`. For PDF `preview_mode: overview`, rerun `inspect-reference` on that PDF with `--pages <list>` to render the chosen close-ups.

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

- **Guided Mode, Stage 1** — ordinary request initializes `free_design`; explicit template intent or any supplied exact root initializes `templates` (sole supplied root may preselect; multiple stay unselected). "What templates exist?" lists indexed workspace paths while keeping the explicit Stage-1 choice. Stage-1 ordering and delayed reading live in [`generate-pptx`](./generate-pptx.md) Steps 3–4.
- **Composition** — Apply multi-kind roots atomically, at most one root per kind (`brand`, `style`, `layout`, `deck`). Layout takes precedence over Deck. Either requires structured SVG on every page unless explicitly visual-only.
