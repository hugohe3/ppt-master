---
description: Optional post-processing stage for per-slide and per-object animation overrides.
---

# Customize Animations Stage

> Generate stage after final SVG validation and any notes pass, before export. Quick resolves intent from active context. See [`animations.md`](../../references/animations.md) for capabilities and [`pptx-animations.md`](../../scripts/docs/pptx-animations.md) for sidecar grammar.

## When to Run

| Condition | Action |
|---|---|
| Effective Custom Animations outcome enabled | Run after the final SVG quality gate and any speaker-note pass, before Generate Step 7; §IX suggestions are advice |
| User asks for per-slide or per-object animation, reveal order, timing, or effect changes | Run |
| `animations.json` already exists | Run to resolve preserve/adjust/replace/suppress intent before export |
| §IX `Motion suggestion` only, no trigger above | Do not run; keep the suggestion as advice and normal export defaults |
| Explicit static / transition-only / disabled outcome and no sidecar | Do not run; export applies the requested static (`--no-animations`) or transition-only (`-a none`) flags |
| Only deck-wide transitions, auto-advance, or one per-element policy, no sidecar | Do not run; apply `animations.md` with exporter flags such as `-a auto` or `-a emphasis_spin` |
| Only a page-transition sound, no object motion or sidecar | Do not run; resolve a sparse transition sidecar through `animations.md` §2.2 at export |
| An object-animation sound is requested | Run — the cue must bind to a resolved row and real target |
| `svg_output/*.svg` missing | Complete the Executor phase first |

**Decision precedence**: latest explicit instruction → final Stage-2 policy → workflow default `true` (Quick resolves from active context; Image to PPTX and Beautify keep their profile defaults); provenance stays in §I for Default, never the lock. A final Stage-2 `false` blocks new creation, not an existing sidecar; explicit disables follow the table without deletion.

---

## 1. Resolve Intent and Read Semantic Context

Before editing `animations.json`, read every semantic file that exists — `design_spec.md` (content intent, narrative role, emphasis), `spec_lock.md` (page rhythm, layout role, chart/template constraints), `notes/total.md` or `notes/*.md` (speaker flow for reveal order, delays, emphasis). They inform but do not gate this stage: state what is missing and proceed with the rest plus visible SVG content; with none of them, use only explicit instructions, visible SVG, and `animations.md`'s resolution rules without inferring choreography beyond what the page expresses.

| Existing-sidecar intent | Action |
|---|---|
| Explicit Custom Animations disable | Preserve and validate the sidecar; return `-a none` |
| Explicit all-motion disable | Preserve and bypass it; return `--no-animations` |
| Explicit regeneration / rewrite / replacement | Replace `animations.json` using the final SVG anchors. Prior choreography may change |
| Explicit adjustment / tuning / repair | Validate first; preserve valid semantic units; migrate affected references after regrouping |
| Stage activated with a sidecar and new §IX suggestions, no replacement request | Validate first; preserve valid choreography, adjust only affected units |
| Sidecar with no new instruction | Validate and preserve unchanged; repair an invalid sidecar/group reference before export |
| Roster changed (page inserted, dropped, or renumbered) | Rename keys with the pages, re-point each Morph `from` to the new preceding page, and move a preview group's endpoint with its page; then validate |
| Ambiguous request | Default asks regenerate-or-modify; Quick decides from the request, SVG, and sidecar |

Unless an all-motion disable bypasses it, validate an existing sidecar first: `python3 ${SKILL_DIR}/scripts/animation_config.py validate <project_path>`.

**Hard rule** — Derive intent and unit boundaries from semantic context. Use final SVG groups as targets and check proposed motion against meaning and narration.

**Decision ownership** — Executor binds recorded Morph candidates, in-slide effects, order and timing to the final composition and speaker flow. A §IX suggestion describes the communication job. Explicit requirements bind. Never alter content to justify motion.

**Hard rule — existing visible-layer boundary**: regroup only under §2 visual equivalence; never create or modify a crop, comparison layer, scrim, lens, hotspot, annotation, or other visible image state for motion. When a required state is missing and ordinary Slide-local authoring can supply it, return to Generate Step 6, rerun the final gate (and notes when enabled), then resume; when a structural boundary prevents that, simplify a non-binding suggestion to legal units, a page transition, or `none`, and let an explicit requirement follow failure recovery.

**No-op boundary**: return without creating a sidecar only when the resolved decision is static/transition-only or explicitly disabled (for an existing sidecar, follow the intent table above). When Custom Animations is enabled for an ordinary Generate run (Default or Quick), author and validate `animations.json` before returning to export.

---

## 2. Start from the Final SVG Anchors

**New object motion** — Prefer `python3 "${SKILL_DIR}/scripts/animation_config.py" scaffold <project_path> --auto-plan` for a candidate. Tune only where narration, emphasis or continuity requires it. Follow §1 for existing sidecars. Use `--force` only for explicit replacement. Transition-only plans without Morph need no groups.

**Review** — Use `animation_config.py list-groups <project_path>` for actual keys and advisory hints ([eligibility](../../references/animations.md) §5). Check affected units and both Morph endpoints against speaker flow and visible content. Inspect individual SVGs only where targets need clarification. Counts never dictate structure.

**Hard rule — local repairs only** — Never regroup checked pages en masse. Only when a required semantic unit lacks an anchor, minimally wrap or separate it on that page under [`shared-standards-core.md`](../../references/shared-standards-core.md) §4.3. Keep inseparable parts together. A continuing Morph object needs compatible direct-root groups on both pages.

**Hard rule — visual equivalence** — Preserve every pixel, paint order, coordinates, transforms, inherited paint, opacity, clips, filters, references and native metadata. Keep rendering wrappers nested. Never cross layer, placeholder, native chart/table, preset or imported object boundaries. A whole preset and its label may share a bounded parent.

After a repair rerun the owning final gate (`svg_quality_checker.py <project_path> --canonical-authoring --stage final --json`, adding `--quick-generate` for Quick). Refresh `list-groups` and update affected references before validation.

---

## 3. Plan Slide and Object Motion

**Mandatory**: plan the requested layers for each affected slide before editing — page transition (`defaults.transition` / `slides.<slide>.transition`), deterministic Morph pair (`slides.<destination>.morph`), page animation defaults (`defaults.animation` / `slides.<slide>.animation`), and object lifecycle (`slides.<slide>.groups.<group_id>` as one legacy row or an ordered `effects[]`). A local object request needs no deck-wide transition review.

**Per-affected-page motion brief**: use the page-relationship and object-lifecycle playbooks in [`animations.md`](../../references/animations.md) §§3–4 to decide what the audience sees, what changes, and in what order. Coordinate the lead carrier with its framing: a headline framing several units precedes them, a caption or reading line interpreting a moving unit enters with or after it, framing stays consistent across the deck, and supporting ornaments stay still. Title timing may be immediate, delayed, synchronized, post-hero, or narration-cued (§5 of the reference). Inherit unaffected layers; choose Start rhythm, timing, and simultaneous or click-driven beats from speaker flow, content density, and the weight of each change — never from a quota.

**Playback pacing** — Use automatic entry unless clicks (`on-click`) or narration sync are explicitly requested. Start promptly (`delay: 0` or `0.1 s`) with deliberate `0.45–0.6 s` durations. Space sibling `with-previous` entries `0.25–0.35 s` apart. Separate narrative beats with `after-previous` and `0.15–0.25 s` of breathing room. Keep titles and hero visuals prominent from the start so secondary captions or ornaments never frame a blank space. After Morph (`0.7–0.85 s`), add only a few calm follow-up reveals.

### 3.1 Supported Page Transitions

One of the 48 canonical native effects in [`animations.md`](../../references/animations.md) §3 (`pptx_animations.py --list`); old names are compatibility inputs only. Fields — `effect`, `effect_options` (only the selected effect's native options: run `pptx_animations.py --describe-transition <effect>` first), `duration`, `auto_advance`, `sound` — follow [`pptx-animations.md`](../../scripts/docs/pptx-animations.md) §8. A cross-slide continuation that must not depend on PowerPoint's automatic matching declares one `morph` block on the destination ([`animations.md`](../../references/animations.md) §2.1).

### 3.2 Supported In-Slide Animations

The 203 canonical keys of [`animations.md`](../../references/animations.md) §4 (`pptx_animations.py --list`); `auto` / `mixed` / `random` supply generic entrances only and never choose emphasis, path, or exit. **Hard rule — explicit semantic choreography**: when a plan depends on a specific lifecycle, relationship, or order, target real groups with explicit canonical effects and order; generic modes are valid only when generic entrance treatment suffices. Start modes: `after-previous` (click-free cascade), `with-previous` (one coordinated beat), `on-click` (controlled reveal).

### 3.3 Optional Sound Pass

Only after visual transition, lifecycle, effect, order, and timing are complete, run the optional sound pass in [`animations.md`](../../references/animations.md) §2.2; the selected project-relative `.wav` goes in `transition.sound`, `animation.sound`, or the group/effect row, and user-provided audio in the project uses its own path when the format is valid. Gain, limiting, and video mixing belong to [`generate-audio`](./generate-audio.md), never this sidecar.

---

## 4. Edit `animations.json`

**Hard rule — real targets** — Keep candidate rows that carry intended timing and order. Write manual overrides sparsely. Unlisted pages inherit deck defaults ([`animations.md`](../../references/animations.md) §5). Never reference absent slides or missing, ambiguous or structural groups, enumerate groups just to repeat defaults, or add animation `data-*` to SVG.

**Hard rule — one group representation**: a populated `groups.<id>` uses either the legacy single-effect fields or `effects[]`, never both; an untouched scaffold `{}` is neutral; omitted row values inherit the resolved slide values. Every field, its range, and its inheritance are [`pptx-animations.md`](../../scripts/docs/pptx-animations.md) §8; run `pptx_animations.py --describe <canonical_effect>` before writing a parameterized effect, and give Change Font one target-installed face, never a CSS stack. Use the multi-category `effects[]` example in `animations.md` §2 and the two-slide Morph example in §2.1 (never copy the source group into the destination `groups` to establish identity); keep the legacy object for one-row overrides and never convert old sidecars mechanically.

---

## 5. Validate and Return to Generate Export

When `animations.json` was created or changed after §1, run `python3 ${SKILL_DIR}/scripts/animation_config.py validate <project_path>`, then return to the owning export path — Default [`generate-pptx.md`](../generate-pptx.md) Step 7.1; Quick [`quick-generate.md`](../profiles/quick-generate.md) §4 — both of which read the sidecar automatically. If §2 changed `svg_output/`, complete the owning route's final SVG rerun before returning; never finalize or export from this stage.

**Validation**: every invalid field, target, or Morph pair fails rather than falling back ([`pptx-animations.md`](../../scripts/docs/pptx-animations.md) §6). A passing sidecar and read-back prove the PPTX configuration, not an exported MP4 audio track.

### 5.1 Optional Video Motion Handoff

When a downstream renderer will enhance the deck, have Step 7.3 append `--conversion-trace`, then derive the plan from the final resolved trace (the `--recorded-narration` trace for narrated output): `python3 ${SKILL_DIR}/scripts/video_motion_plan.py <project_path>/validation/<output_stem>.trace.json -o <project_path>/validation/video_motion_plan.json --style adaptive --force`. The plan locks identity, effect, direction, order, bounds, and timing and may refine renderer parameters only ([`video-motion-plan.md`](../../scripts/docs/video-motion-plan.md)). With resolved sound cues on the native-export branch, the same final trace and narrated PPTX feed `video_sound_mix.py`; an explicit slideshow capture records native cue playback and uses no trace for mixing.

---

## ✅ Customize Animations Complete

- [x] Semantic context and motion intent resolved
- [x] Object motion targets use final SVG IDs
- [x] Sparse `animations.json` overrides valid when present; a no-op path creates none
- [x] Any regrouped SVG passed the final quality gate
- [x] Control returned to Generate Step 7; any video plan waits for the final resolved trace
