---
description: Create Brand workflow for an identity-only reusable workspace without an SVG page roster.
---

# Create Brand Workflow

Enter only after [`Create Template`](../create-template.md) dispatches `kind: brand`. Create Template owns dispatch, scope, the confirmation gate, collision preflight, registration, completion, and the Generate handoff; Create Brand owns brand analysis, the identity brief, the identity-only spec, adopted assets, and brand validation.

**Hard rule — child workflow, not a top-level route**: executes only inside Create Template under its single shared gate; never a competing entry or second confirmation.

**Hard rule — identity only**: a brand owns color, typography, logo, voice, and icon style — no canvas, spacing system, page roster, SVG prototype, Master/Layout graph, placeholder contract, or preview PPTX.

**Invocation**: §1–2 feed Create Template Steps 2–3; after Step 4 resolves and preflights `<template_workspace>` / `<design_spec_path>`, §3 materializes; §4 returns evidence to Steps 5, 7, and 8; Step 6 is always skipped.

## 1. Brand Input Analysis

| Input | Read path | Facts it may support |
|---|---|---|
| SVG logo | Inspect literal `fill` / `stroke` | Logo asset and literal colors |
| PNG/JPG logo | Inspect visually | Logo asset and approximate colors |
| Official brand site or manual | Convert/read | Published colors, fonts, voice, usage restrictions |
| Branded PPTX/PDF | Source converters and theme/package facts | Observed colors, typography, logo assets, tone |
| Pasted text, Markdown, or document | Direct text or the parent's converted output | Explicit identity values, usage rules, voice, restrictions |
| Verbal brief | The user's words | Any explicitly supplied field |
| Mixed bundle | Every applicable row with per-source provenance | Combined evidence; conflicts go to the shared gate |
| No reference | None | Empty skeleton only when explicitly requested |

Brand spec Color Scheme provenance labels (distinct from Create Template Step 2's brief-proposal labels): `fact` (literal value from an official asset or manual), `user` (explicitly authored by the user in any carrier), `approx` (visual estimate or observed pattern). **Hard rule — no inferred brand truth**: never promote an estimate, presentation convention, or observed neutral into an official fact, and never invent semantic success/warning/error colors.

## 2. Identity Brief Fields (Lock Only What Matters)

Surface through Create Template's Step 2–3 gate: brand display name and use cases (required), plus **only the identity dimensions to lock** (≥1 locked section required; leave unstated dimensions **unrestricted** rather than inventing fake locks):
- **Color Scheme** (optional: primary `#RRGGBB` matching frontmatter `primary_color`, plus confirmed secondary/accent/text/background roles with provenance);
- **Typography** (optional: title/body stacks, provenance in prose when unofficial);
- **Logo** (optional: default entity, file, usage rule, trademark restriction);
- **Voice & Tone** (optional: formality, person, emoji, abbreviations);
- **Icon Style** (optional: `linear`, `filled`, `duotone`, or custom);
- **Adopted assets** (optional, with included/excluded reasons).

An explicitly requested empty skeleton leaves values as TODO comments, stops after writing, and is reported incomplete and unregistered.

## 3. Materialize the Confirmed Brand

Write `templates/design_spec.md` (project: `design_spec.brand.<brand_id>.md`) plus optional `images/` and `icons/` when adopted (never create empty optional dirs or `exports/`; leave existing project scaffolding untouched; reference via `../images/<name>` / `../icons/<name>`). Write `I. Brand Overview` plus **only locked sections (`II`–`VI`)** — omit unrestricted sections (omit frontmatter `primary_color` only when `II. Color Scheme` is omitted).

```markdown
---
brand_id: <confirmed slug>
kind: brand
summary: <one-line use case>
primary_color: "#XXXXXX"   # required with II. Color Scheme; omit otherwise
---

# <Display Name> Brand Specification

> Identity-only preset. No SVG roster; omitted sections stay unrestricted downstream.

## I. Brand Overview
| Property | Value |
|---|---|
| Brand Name | <display name> |
| Use Cases | <summary> |
| Tone | <one-line tone or unrestricted> |
| Sources | <official URL or bundled asset paths; version/date when known> |

<!-- Optional sections II–VII: include only dimensions this Brand locks; omit unrestricted sections (never append comments to ## headings). -->

## II. Color Scheme
| Role | HEX | Provenance |
|---|---|---|
| primary | #XXXXXX | fact \| approx \| user |
| secondary | #XXXXXX | fact \| approx \| user |
| accent | #XXXXXX | fact \| approx \| user |

## III. Typography
| Role | Family | Weight |
|---|---|---|
| title | <family> | <weight> |
| body | <family> | <weight> |

## IV. Logo
- File: `../images/logo.<ext>` or `none`
- Usage: cover-only \| every-page \| never

## V. Voice & Tone
- Formality: formal \| neutral \| casual
- Person: informal-you \| formal-you \| we \| none
- Emoji: allowed \| forbidden
- Abbreviations: spell-out-first \| common-abbrev-allowed

## VI. Icon Style
- Preference: linear \| filled \| duotone \| <custom>

## VII. Visual Assets
```

A manual's usage rules — color frequency, logo prohibitions, banned words, size scale, photo policy, fixed footer text — belong as bullets under the section they govern. Keep a supplied logo's extension; name one default entity when several lockups exist; create a separate workspace for materially different subsidiary/campaign identities.

## 4. Brand Validation

Confirm the spec carries `brand_id`, `kind: brand`, `summary` (`primary_color` whenever `II. Color Scheme` exists), matching library workspace ID, `I. Brand Overview` plus ≥1 locked section (`II`–`VI`), no Page Roster / Signature Design Elements / `*.svg` / structure / canvas / page-count fields, valid `#RRGGBB` + `fact`/`approx`/`user` colors matching frontmatter `primary_color`, existing asset paths, and no empty optional directories.

Validation, library `--kind brand --dry-run` / registration, and handoff follow [`Create Template`](../create-template.md) Steps 5, 7, and 8 (project scope skips registration; bare brand names never activate it).
