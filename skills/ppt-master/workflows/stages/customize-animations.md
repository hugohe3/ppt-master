---
description: Optional post-processing stage for per-slide and per-object animation overrides.
---

# Customize Animations Stage

> Generate stage after all `svg_output/` pages exist (and any inline expansion + speaker notes are written), right before `project_manager.py quick-verify`. See [`animations.md`](../../references/animations.md) for capabilities and [`pptx-animations.md`](../../scripts/docs/pptx-animations.md) for sidecar grammar.

## When to Run

| Condition | Action |
|---|---|
| Effective Custom Animations outcome enabled | Run before export |
| User asks for per-slide or per-object animation, reveal order, timing, or effect changes | Run |
| `animations.json` already exists | Run to resolve preserve/adjust/replace/suppress intent before export |
| §IX `Motion suggestion` only, no trigger above | Do not run; keep the suggestion as advice and normal export defaults |
| Explicit static / transition-only / disabled outcome and no sidecar | Do not run; export applies the requested static (`--no-animations`) or transition-only (`-a none`) flags |
| Only deck-wide transitions, auto-advance, or one per-element policy, no sidecar | Do not run; apply `animations.md` with exporter flags such as `-a auto` or `-a emphasis_spin` |
| Only a page-transition sound, no object motion or sidecar | Do not run; resolve a sparse transition sidecar through `animations.md` §2.2 at export |
| An object-animation sound is requested | Run — the cue must bind to a resolved row and real target |
| `svg_output/*.svg` missing | Complete the Executor phase first |

**Decision precedence** — Latest explicit instruction → Quick Mode context or Guided Mode Stage 2 → [`animations.md`](../../references/animations.md) genre default (`false` on dense reading/reporting decks; `true` otherwise; Image to PPTX and Beautify keep theirs). Guided Mode records provenance only in §I. Stage-2 `false` blocks new creation; preserve existing sidecars on disable.

---

## 1. Resolve Intent and Read Semantic Context

Before editing `animations.json`, read every semantic file that exists — `design_spec.md` (content intent, narrative role, emphasis), `spec_lock.md` (page rhythm, layout role, chart/template constraints), `notes/total.md` or `notes/*.md` (speaker flow for reveal order, delays, emphasis). They inform but do not gate this stage: state what is missing and proceed with the rest plus visible SVG content; with none of them, use only explicit instructions, visible SVG, and `animations.md`'s resolution rules without inferring choreography beyond what the page expresses.

| Existing-sidecar intent | Action |
|---|---|
| Explicit Custom Animations disable | Preserve and validate the sidecar; return `-a none` |
| Explicit all-motion disable | Preserve the sidecar and return `--no-animations` (advance timing still applies, `animations.md` §2) |
| Explicit regeneration / rewrite / replacement | Replace `animations.json` using the final SVG anchors. Prior choreography may change |
| Explicit adjustment / tuning / repair | Validate first; preserve valid semantic units; migrate affected references after regrouping |
| Stage activated with a sidecar and new §IX suggestions, no replacement request | Validate first; preserve valid choreography, adjust only affected units |
| Sidecar with no new instruction | Validate and preserve unchanged; repair an invalid sidecar/group reference before export |
| Roster changed (page inserted, dropped, or renumbered) | Rename keys with the pages, re-point each Morph `from` to the new preceding page, and move a preview group's endpoint with its page; then validate |
| Ambiguous request | Quick Mode decides from the request, SVG and sidecar. Guided Mode asks whether to regenerate or modify |

For requests other than all-motion disable, first validate existing sidecars with `python3 "${SKILL_DIR}/scripts/animation_config.py" validate "<project_path>"`.

**Hard rule** — Derive intent and unit boundaries from semantic context. Use final SVG groups as targets and check proposed motion against meaning and narration.

**Decision ownership** — Executor binds recorded Morph candidates, in-slide effects, order and timing to the final composition and speaker flow. A §IX suggestion describes the communication job. Explicit requirements bind. Never alter content to justify motion.

**Hard rule — existing visible-layer boundary**: regroup only under §2 visual equivalence; never create or modify a crop, comparison layer, scrim, lens, hotspot, annotation, or other visible image state for motion. When a required state is missing and ordinary Slide-local authoring can supply it, return to page authoring, refresh notes when affected, then resume; when a structural boundary prevents that, simplify a non-binding suggestion to legal units, a page transition, or `none`, and let an explicit requirement follow failure recovery.

**No-op boundary** — Apply the [`animations.md` Capability Menu](../../references/animations.md#capability-menu--open-here) before scaffolding or promoting candidates. Skip new sidecars for static, disabled or transition-only playback without Morph. Follow the table above for existing sidecars. Otherwise author and validate `animations.json` before export.

---

## 2. Start from the Final SVG Anchors

**New object motion** — Prefer `python3 "${SKILL_DIR}/scripts/animation_config.py" scaffold <project_path> --auto-plan` for a candidate. Tune only where narration, emphasis or continuity requires it. Follow §1 for existing sidecars. Use `--force` only for explicit replacement.

**Scaffold timing** — `--auto-plan` sets a 0.4s `fade` transition and 0.5s `entrance_fade` rows in SVG order. Their `with-previous` delays start at zero and increase by 0.25s. CLI `--animation-stagger` (default 0.2s) applies only to `after-previous`.

**Review** — Use `animation_config.py list-groups <project_path>` for actual keys, advisory hints ([eligibility](../../references/animations.md) §5) and any `[morph-candidates]` discovered across adjacent slides (also printed by `scaffold`). For selected Morph transitions, promote genuine continuations into destination `transition: {"effect": "morph"}` + `morph.pairs` (and omit redundant `entrance_*` rows on the destination's morphed target so Morph carries its arrival). Check affected units and both Morph endpoints against speaker flow and visible content. Inspect individual SVGs only where targets need clarification. Counts never dictate structure.

**Hard rule — local repairs only** — Never regroup checked pages en masse. Only when a required semantic unit lacks an anchor, minimally wrap or separate it on that page under [`shared-standards-core.md`](../../references/shared-standards-core.md) §4.3. Keep inseparable parts together. A continuing Morph object needs compatible direct-root groups on both pages.

**Hard rule — visual equivalence** — Preserve every pixel, paint order, coordinates, transforms, inherited paint, opacity, clips, filters, references and native metadata. Keep rendering wrappers nested. Never cross layer, placeholder, native chart/table, preset or imported object boundaries. A whole preset and its label may share a bounded parent.

After a repair, re-run any needed inline expansion, refresh `list-groups`, and update affected references before `quick-verify` runs final validation.

---

## 3. Plan Slide and Object Motion

**Mandatory**: plan the requested layers for each affected slide before editing — page transition (`defaults.transition` / `slides.<slide>.transition`), deterministic Morph pair (`slides.<destination>.morph`), page animation defaults (`defaults.animation` / `slides.<slide>.animation`), and object lifecycle (`slides.<slide>.groups.<group_id>` as one legacy row or an ordered `effects[]`). A local object request needs no deck-wide transition review.

**Per-affected-page motion brief**: use the page-relationship and object-lifecycle playbooks in [`animations.md`](../../references/animations.md) §§3–4 to decide what the audience sees, what changes, and in what order. Coordinate the lead carrier with its framing: a headline framing several units precedes them, a caption or reading line interpreting a moving unit enters with or after it, framing stays consistent across the deck, and supporting ornaments stay still. Title timing may be immediate, delayed, synchronized, post-hero, or narration-cued ([`generate-audio.md`](./generate-audio.md)). Inherit unaffected layers; choose Start rhythm, timing, and simultaneous or click-driven beats from speaker flow, content density, and the weight of each change — never from a quota.

**Playback pacing** — Use automatic entry unless clicks (`on-click`) or narration sync are explicitly requested. Start promptly (`delay: 0` or `0.1 s`) with deliberate `0.45–0.6 s` durations. Space sibling `with-previous` entries `0.25–0.35 s` apart. Separate narrative beats with `after-previous` and `0.15–0.25 s` of breathing room. Keep titles and hero visuals prominent from the start so secondary captions or ornaments never frame a blank space. Keep any reveals after Morph (`0.7–0.85 s`) few and calm.

### 3.1 Supported Page Transitions

One of the 48 canonical native effects in [`animations.md`](../../references/animations.md) §3 (`pptx_animations.py --list`). Run `pptx_animations.py --describe-transition <effect>` before writing `effect_options`; fields and inheritance follow [`pptx-animations.md`](../../scripts/docs/pptx-animations.md) §8. A cross-slide continuation that must not depend on PowerPoint's automatic matching declares one `morph` block on the destination ([`animations.md`](../../references/animations.md) §2.1).

### 3.2 Supported In-Slide Animations

The 203 canonical keys of [`animations.md`](../../references/animations.md) §4 (`pptx_animations.py --list`); generic modes (`auto` / `mixed` / `random`) and Start modes follow `animations.md` §4. **Hard rule — explicit semantic choreography**: when a plan depends on a specific lifecycle, relationship, or order, target real groups with explicit canonical effects and order; generic modes are valid only when generic entrance treatment suffices. When tuning `scaffold --auto-plan`, avoid leaving an entire deck on uniform `entrance_fade` where beats differ — keep titles and copy calm (`entrance_fade` / `entrance_rise_up`), use directional `entrance_wipe` or `entrance_fly` for timelines, progress tracks, or edge-entering panels, and reserve subtle `emphasis_*` or `after_effect` dim for genuine focal callouts.

### 3.3 Optional Sound Pass

Only after visual transition, lifecycle, effect, order, and timing are complete, run the optional sound pass in [`animations.md`](../../references/animations.md) §2.2; the selected project-relative `.wav` goes in `transition.sound`, `animation.sound`, or the group/effect row, and user-provided audio in the project uses its own path when the format is valid. Gain, limiting, and video mixing belong to [`generate-audio`](./generate-audio.md), never this sidecar.

---

## 4. Edit `animations.json`

**Hard rule — real targets** — Keep candidate rows that carry intended timing and order. Write manual overrides sparsely. Unlisted pages inherit deck defaults ([`animations.md`](../../references/animations.md) §2). Never reference absent slides or missing, ambiguous or structural groups, enumerate groups just to repeat defaults, or add animation `data-*` to SVG.

**Hard rule — one group representation**: a populated `groups.<id>` uses either the legacy single-effect fields or `effects[]`, never both; an untouched scaffold `{}` is neutral; omitted row values inherit the resolved slide values. Every field, its range, and its inheritance are [`pptx-animations.md`](../../scripts/docs/pptx-animations.md) §8; run `pptx_animations.py --describe <canonical_effect>` before writing a parameterized effect, and give Change Font one target-installed face, never a CSS stack. Use the multi-category `effects[]` example in `animations.md` §2 and the two-slide Morph example in §2.1 (never copy the source group into the destination `groups` to establish identity); keep the legacy object for one-row overrides and never convert old sidecars mechanically.

---

## 5. Validate and Return to Generate Export

Validate a new or changed `animations.json` with the §1 command (or let `quick-verify` validate it in the composite pipeline). Return to Quick Mode ([`quick-generate.md`](../profiles/quick-generate.md) §4) or Guided Mode ([`generate-pptx.md`](../generate-pptx.md) Step 7) to run `project_manager.py quick-verify` and `--publish-draft`. Both read the sidecar automatically. Never finalize or export here.

**Validation**: every invalid field, target, or Morph pair fails rather than falling back ([`pptx-animations.md`](../../scripts/docs/pptx-animations.md) §6). A passing sidecar and read-back prove the PPTX configuration, not an exported MP4 audio track.

### 5.1 Optional Video Motion Handoff

When a downstream renderer will enhance the deck, append `--conversion-trace validation/<output_stem>.trace.json` to the draft command, then derive the plan from the final resolved trace (the `--recorded-narration` trace for narrated output): `python3 ${SKILL_DIR}/scripts/video_motion_plan.py <project_path>/validation/<output_stem>.trace.json -o <project_path>/validation/video_motion_plan.json --style adaptive --force`. The plan locks identity, effect, direction, order, bounds, and timing and may refine renderer parameters only ([`video-motion-plan.md`](../../scripts/docs/video-motion-plan.md)). With resolved sound cues on the native-export branch, the same final trace and narrated PPTX feed `video_sound_mix.py`; an explicit slideshow capture records native cue playback and uses no trace for mixing.

---

## ✅ Customize Animations Complete

- [x] Semantic context and motion intent resolved
- [x] Object motion targets use final SVG IDs
- [x] Sparse `animations.json` overrides valid when present; a no-op path creates none
- [x] Any regrouped SVG passed the final quality gate
- [x] Control returned to the owning export step; any video plan waits for the final resolved trace
