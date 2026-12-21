---
description: Create Style child workflow for a reusable communication method and visual-default workspace without page prototypes.
---

# Create Style Workflow

Enter only after [`Create Template`](../create-template.md) dispatches `kind: style`. Create Template owns dispatch, scope, the confirmation gate, collision preflight, registration, completion, and the Generate handoff; Create Style owns the reusable communication method, page-role vocabulary, evidence discipline, visual-system defaults, image/icon direction, review focus, and the roster-free spec.

**Hard rule — child workflow, not a top-level route**: executes only inside Create Template under its single shared gate.

**Hard rule — method and defaults only**: a Style owns a reusable way to argue, express evidence, and coordinate non-binding design defaults — no current-project communication contract, brand identity, page geometry, canvas, SVG prototype, Master/Layout graph, placeholder contract, application contract, asset inventory, carrier eligibility, image source, or capability whitelist.

**Hard rule — no page prototypes**: Style contributes only its Design Spec — no SVGs, review PPTX, or empty `images/` / `icons/` / `exports/`; files another kind owns in a shared project workspace are left untouched.

**Invocation**: §1–2 feed Create Template Steps 2–3; after Step 4 resolves `<template_workspace>` / `<design_spec_path>`, §3 materializes; §4 returns evidence to Steps 5, 7, and 8; the structured-preview step is always skipped.

## 1. Style Input Interpretation

| Evidence | May inform | Must not become |
|---|---|---|
| Direct brief, text, document, or website | Argument flow, claim discipline, page-role vocabulary, data-expression rules, review focus | The current project's audience, objective, outline, page count, or claims |
| PPTX, PDF, image, or SVG reference | Visual-system tendencies, density, decoration, image and icon treatment | A copied roster, canvas, Master/Layout graph, or fixed geometry |
| Brand or organization material | A lower-priority fallback direction when the user wants it generalized | Official identity truth, logos, proprietary palettes, voice, trademarked rules |
| Existing mode / visual-style / image-rendering catalog entry | A preferred seed plus a concise Style-owned overlay | A duplicated catalog file |

**Mandatory — series-aware PPTX analysis**: before inferring cross-page cadence from a composite reference, distinguish coherent finished-deck series from page/layout libraries; infer cadence only within a series and treat library pages as independent composition evidence. Preserve provenance in `Style Overview`; keep user-authored decisions distinct from AI defaults; reject organization-confidential examples and never generalize proprietary frameworks. **Guidance — not unsolicited catalog locks**: Style supplies reusable communication and visual defaults in natural language (optional catalog seeds are never required); omitted sections stay **unrestricted** downstream and never bypass confirmation.

## 2. Style Brief and Schema (Lock Only What Matters)

Add to Create Template Step 2: Style ID (filesystem-safe portable slug), display name, best fit, and reusable intent (required), plus **only the direction dimensions that genuinely belong in this Style** (at least one substantive section among `II`–`VI`; omit any dimension left unrestricted downstream instead of filling boilerplate or forcing catalog seeds):
- `II. Communication Method` (optional: argument flow, page-message discipline, claim/evidence treatment; optional `Preferred Mode` only when intentionally naming a catalog ID);
- `III. Page Role Vocabulary` (optional: roles, jobs, evidence obligations, composition tendencies — no order or inclusion policy);
- `IV. Evidence & Data Expression` (optional: chart, table, source, editability guidance without numeric quotas);
- `V. Visual System Defaults` (optional: composition, density, decoration, color behavior, native-text character; optional `Fallback Color Scheme` / `Fallback Typography` or catalog seed only when needed);
- `VI. Image & Icon Direction` (optional: rendering, framing, treatment defaults without source restrictions, inventory, or page mapping);
- `VII. Review Focus` (optional: checks applied only if the user explicitly activates visual review).

```markdown
---
style_id: <confirmed slug>
kind: style
summary: <one-line reusable method and design-default fit>
keywords: [<three-to-five discovery tags>]
---

# <Style Name> — Style Specification

> Method and design defaults only. No project communication contract, brand identity, page structure, or SVG prototypes; omitted sections stay unrestricted downstream.

## I. Style Overview
| Property | Value |
|---|---|
| Style Name | <display name> |
| Best Fit | <reusable selection context> |
| Reusable Intent | <stable method/design outcome> |
| Sources | <URLs, references, or user brief; date/version when known> |

## II. Communication Method   # optional — include relevant bullets only
- **Argument Flow**: <prose>
- **Page Message Discipline**: <prose>
- **Claim Discipline**: <prose>

## III. Page Role Vocabulary   # optional — omit if unrestricted
| Role | Communication Job | Evidence Obligation | Composition Tendency |
|---|---|---|---|

## IV. Evidence & Data Expression   # optional — include relevant bullets only
- **Charts**: <prose>
- **Tables**: <prose>
- **Sources**: <prose>

## V. Visual System Defaults   # optional — include relevant bullets only
- **Composition**: <prose; no identity claim>
- **Density**: <prose>
- **Decoration**: <prose>
- **Color Behavior**: <prose>
- **Typography Character**: <prose>

### Fallback Color Scheme   # optional — omit when unrestricted
| Role | HEX | Purpose |
|---|---|---|

### Fallback Typography   # optional — omit when unrestricted
| Role | Primary | Fallback Tail | Character |
|---|---|---|---|

## VI. Image & Icon Direction   # optional — include relevant bullets only
- **Image Usage**: <prose>
- **Image Treatment**: <prose>
- **Icon Treatment**: <prose; library and inventory stay downstream decisions>

## VII. Review Focus   # optional — omit unless defining explicit review checks
<!-- visual-review-trigger: explicit-user-only -->
> Apply only after the user explicitly activates visual review. It never triggers that stage.
- <style-specific check>
```

Keep `### Fallback Color Scheme` / `### Fallback Typography` headings exact when present (omit either subsection when no literal values exist); exact colors use `#RRGGBB`. A supplied Brand or Deck identity replaces overlapping fallback colors, fonts, voice, and icon identity as one decision without erasing the method. Optional catalog seeds (`Preferred Mode`, `Preferred Visual Style`, `Preferred Image Rendering`) are never required; when written, a preset must resolve to a real catalog ID and `custom` carries behavior prose plus only actually used catalog references. **Hard rule — Style never becomes a capability policy**: it may tune treatment, weight, density, recurrence, and coherence but never bans or requires a carrier, selects image source, or narrows primitives, presets, composition, Boolean, or freeform. `Page Role Vocabulary` is a vocabulary, not a roster: no order, status, count, filenames, identities, slots, or content policy.

## 3. Materialize the Confirmed Style

Write only `templates/design_spec.md` (project: `design_spec.style.<style_id>.md`); create or adopt no images, icons, SVGs, payloads, or exports — references stay textual provenance.

## 4. Style Validation

Return to Create Template: non-empty `style_id`, `kind: style`, `summary`, and three-to-five `keywords` with no other frontmatter field; `style_id` matches the library workspace ID; `I. Style Overview` and at least one substantive direction section (`II`–`VI`) exist (each present section carrying non-empty guidance, with any optional catalog seed resolving to a real ID and custom seeds carrying behavior prose); no `*.svg`, asset directory, export, or payload; no `primary_color`, canvas, page-count/type, replication, structure, Master/Layout, placeholder, Page Roster, or Signature Design Elements; no current-project audience, objective, delivery context, afterlife, outline, page assignment, icon inventory, or image mapping; Brand-only and Deck-only sections absent, fallback subsections keeping their exact names; if `VII. Review Focus` is present, it carries exactly one `<!-- visual-review-trigger: explicit-user-only -->` marker and cannot activate the stage.

Validation, library `--kind style --dry-run` / registration, and downstream handoff follow [`Create Template`](../create-template.md) Steps 5, 7, and 8 (project scope skips registration; a bare Style name never activates it).
