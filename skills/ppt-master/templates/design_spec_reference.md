# Design Spec Structure (`design_spec.md`)

Single source of truth for Guided Mode projects (`<!-- ppt-master-schema: design-spec/v1 -->`). [`schemas/design_spec.schema.json`](./schemas/design_spec.schema.json) owns enforced grammar.

**Core principle — write only what is restricted**: confirmation separates **restricted** decisions (explicitly fixed by the user or a hard template/delivery contract) from **unrestricted** dimensions (`unrestricted`). Write **only** the minimal project/canvas/asset baseline plus explicitly restricted sections — **omit every unrestricted section** (`§III`–`§VII`, `§IX`, `§X`) instead of inventing fake locks. Never hand-write `spec_lock.md`: run `python3 ${SKILL_DIR}/scripts/project_manager.py compile-lock <project_path>` after writing (or refining) `design_spec.md` to derive `spec_lock.md` deterministically.

## 1. Two Outline Modes & Partial Restrictions

- **`Outline Mode: unrestricted` (default for ordinary runs)**: omit `§IX Content Outline` (or keep it empty) and let Executor organize slides directly from `sources/` + `Required Coverage`. `Page Count` may be an exact integer (`16`), a range (`14-18`), or `unrestricted`.
- **`Outline Mode: planned` (required for `refine_spec: true`, Beautify 1:1, `structured`/`mirror` templates, pre-SVG video narration, or explicit per-slide mandates)**: write `§IX Content Outline` covering `Slide 01..NN` contiguously (`Page Count` exact integer `N`) at the confirmed `design_spec_depth` (`brief` = compact 4–5 bullets/slide with all facts intact; `complete` = full usable wording).
- **Partial visual restrictions**: if the user chose **Unrestricted** (`unrestricted`) and customized only one dimension (for example, only `Color Scheme`), write only that subsection (`### Color Scheme`) and omit the other unrestricted visual sections (`Mode`, `Visual style`, `§IV Typography`, `§V Layout`, `§VI Icons`). `compile-lock` locks only what is written; `svg_to_pptx.py` auto-derives PowerPoint theme colors and fonts from finished SVGs for any unrestricted visual dimension.

**Mandatory**: first non-empty line is `<!-- ppt-master-schema: design-spec/v1 -->`, then `# <Project Name> - Design Spec`. Never leave `[fill...]` placeholders or patch scaffolds.

## 2. Minimal Unrestricted Example (~30 lines)

```markdown
<!-- ppt-master-schema: design-spec/v1 -->
# <Project Name> - Design Spec

## I. Project Information

| Item | Value |
| --- | --- |
| Project Name | <resolved project name> |
| Canvas Format | PPT 16:9 (1280×720) |
| Outline Mode | unrestricted |
| Page Count | unrestricted |
| Primary Language | zh-CN |
| Target Audience | <confirmed or blank> |
| Communication Intent | <confirmed or blank> |
| Desired Audience Outcome | <confirmed or blank> |
| Core Message / Ask / Action | <confirmed or blank> |
| Reading Mode | unrestricted |
| Image Usage | unrestricted |
| AI Image Acquisition Path | auto |
| Spec Refinement | disabled |
| Speaker Notes | enabled — default |
| Custom Animations | enabled — default |
| Narration Audio | disabled — default |
| Required Coverage | <1–3 concise phrases of must-cover cases, facts, and qualifiers unbound to slides> |

## II. Canvas Specification

| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| viewBox | `0 0 1280 720` |

## VIII. Image Resource List

| Filename | Content | Crop Policy | Acquire Via | Status |
| --- | --- | --- | --- | --- |
| photo_01.png | Waterfront museum facade | adaptive | user | Existing |
```

- When the user provided a reference document in Stage 1 (`reference_doc`), record its concrete constraints inside the relevant §I/§III–§VI/## Forbidden fields (never invent unstated locks); when `image_usage` stayed `unrestricted`, omit artificial source bans and list only supplied `user` files (plus any planned upfront `ai`/`web`/`slice` acquisitions) in `§VIII` so Executor may combine local photos, web images, AI images, and local maps freely.

## 3. Conditional Restricted Sections (Write ONLY When Restricted)

### §III. Visual Theme (omit entirely if unrestricted; write only locked subsections)

```markdown
## III. Visual Theme

### Theme Style
- **Mode**: <preset or custom>
- **Visual style**: <preset or custom>

### Color Scheme
| Role | HEX | Purpose |
| --- | --- | --- |
| Background | #F8F6F1 | Primary canvas |
| Secondary background | #EFECE5 | Secondary surface |
| Primary | #1E2A38 | Main structural color |
| Accent | #B85C38 | Primary highlight |
| Secondary accent | #4A6670 | Secondary highlight |
| Body text | #1D2430 | Primary copy |
| Secondary text | #5B6470 | Captions and annotations |
| Divider | #D7D2C8 | Hairlines and rules |
```

- Custom directions add `Mode References`/`Mode Behavior` or `Visual Style References`/`Visual Style Behavior` (never write geometry or carrier bans).
- Whenever `image_strategy` is restricted (a named preset ID or `custom`, even before §VIII lists `ai` rows) or §VIII has `Acquire Via: ai` with restricted rendering, add `### AI Image Strategy` (`- **Image Rendering**: <preset-id | custom>`, plus `Image Rendering Behavior`/`References` for `custom`).

### §IV. Typography System (omit if unrestricted)

```markdown
## IV. Typography System

- **Title stack**: Cambria, Microsoft YaHei
- **Body stack**: Arial, Microsoft YaHei

| Purpose | Anchor Size (px) |
| --- | ---: |
| Body | 24 |
| Title | 42 |
| Subtitle | 32 |
| Annotation | 18 |
```

### §V. Layout Principles & §VI. Icon Usage Specification (omit if unrestricted)

- **§V**: optional macro hierarchy/spacing posture (no non-binding coordinates or corner radii).
- **§VI**: `- **Primary bundled library**: <lib|none>` (+ `- **Stroke Width**: 1.5|2|3` for `tabler-outline`) and 2-column free pool `| Icon Path | Meaning |` (never assign icons to slide numbers). When §VI is unrestricted, Executor picks one bundled library and syncs a cohesive pool via `icon_sync.py` in Step 6.

### §VII. Visualization Reference List & §VIII. Image Resource List

- **§VII** (omit if empty): `| Page | Family | Template | Usage |` (≤1 `chart|table` ref/page; Executor may also author native charts/tables on the fly).
- **§VIII** (free reusable asset pool; omit if `image_usage: none`): 5-column table `| Filename | Content | Crop Policy | Acquire Via | Status |` — **never lock `user` photos to slides** and **never copy `Dimensions`/`Ratio` from `image_analysis.csv`**. Add `Reference` (self-contained aspect/focal/composition when `Outline Mode: unrestricted`), `Type` (`Source`/`Illustration Sheet`), `page_role`, `text_policy` only when `ai`/`web`/`script`/`slice`/derived rows need them.

### §IX. Content Outline (`Outline Mode: planned` ONLY — omit when `unrestricted`)

One ordered `#### Slide NN - <Title>` block per slide covering `01..Page Count` contiguously (no duplicates):

```markdown
## IX. Content Outline

### Part 1: <Section Title>

#### Slide 01 - <Page Title>

- **Audience move**: <non-empty shift>
- **Relationships**: <non-empty source-stated units/relationship, or none>
- **Rhythm**: <anchor | dense | breathing>
- **Title**: <page title>
- **Core message**: <single takeaway>
- **Content**: <facts, claims, qualifiers; Fact IDs / Data class: scenario when applicable>
```

Optional per-slide fields (only when needed): `Cover impact` (P01), `Prototype` (exact installed template SVG basename for structured `layout`/`mirror` reuse so `compile-lock` projects per-slide prototype mappings deterministically), `Images (binding)` (strictly enforced on that exact slide), `Native-ready` (`<key>=yes|no`), `Hyperlinks`, `Composition` (Reference unless `(binding)`), `Motion suggestion`, `Mathematical content`, `Notes outline`. When using structured templates, also record conditional `Template Reuse Scope` (`style` / `layout` / `mirror`) and `Template Adherence` (`strict` / `adaptive`, plus any adaptive layout mappings per [`spec_lock_reference.md`](./spec_lock_reference.md) §3) so `compile-lock` compiles `spec_lock.md` without manual edits.

### §X. Speaker Notes & `## Forbidden` (optional)

- **§X**: omit unless recording pre-SVG verbatim narration rules (`preserve verbatim`); otherwise `§I` `Speaker Notes` carries the switch.
- **`## Forbidden`**: list any explicit verbatim user prohibitions ending with `(user)` (e.g., `- No drop shadows (user)`); `compile-lock` merges them with the SVG technical baseline into `spec_lock.md`.
