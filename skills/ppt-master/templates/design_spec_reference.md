# Design Spec Structure (`design_spec.md`)

Single source of truth for Guided Mode projects (`<!-- ppt-master-schema: design-spec/v1 -->`). [`schemas/design_spec.schema.json`](./schemas/design_spec.schema.json) owns enforced grammar.

**Full planning, selective locks** — Write all ten sections in new Guided projects. Keep explicit mandates in untagged headings. Mark open proposals per §3. Keep §I, §II, §VIII, §XI, `## Forbidden` and planned §IX free of `(Reference)` at every heading level. Legacy specs may omit open sections. Compile the lock per [`generate-pptx.md`](../workflows/generate-pptx.md) Step 4.

## 1. Two Outline Modes, `(Reference)` Sections & Partial Restrictions

- **`Outline Mode: unrestricted` (default for ordinary runs)**: write a mutable working outline under `## IX. Content Outline (Reference)` (never include `Images (binding)` inside Reference `§IX`; omitting `§IX` remains compatibility-valid for minimal specs) so Strategist thinks through narrative arc, rhythm, and macro compositions without locking the roster — Executor adapts slide count, splits, order, and compositions freely on canvas from `sources/` + `Required Coverage`. `Page Count` may be an exact integer (`16`), a range (`14-18`), or `unrestricted`. Bare `## IX. Content Outline` (without `(Reference)`) with Slide blocks is rejected under `Outline Mode: unrestricted`.
- **`Outline Mode: planned` (required for `refine_spec: true`, Beautify 1:1, `structured`/`mirror` templates, pre-SVG video narration, or explicit per-slide mandates)**: write `## IX. Content Outline` covering `Slide 01..NN` contiguously (`Page Count` exact integer `N`) at the confirmed `design_spec_depth` (`brief` = compact content bullets with all facts intact; `complete` = full usable wording).
- **Partial visual restrictions & mixed `(Reference)` subsections**: when the user left most visual dimensions **Unrestricted** (`unrestricted`) and restricted only one (for example, `Color Scheme`), write the full section under `## III. Visual Theme` with `### Color Scheme` untagged (confirmed roles only) and `### Theme Style (Reference)` + `### Supporting Palette (Reference)` + `### AI Image Strategy (Reference)` tagged `(Reference)`. `svg_to_pptx.py` auto-derives PowerPoint theme colors and fonts from finished SVGs for any unlocked dimension.

**Mandatory**: first non-empty line is `<!-- ppt-master-schema: design-spec/v1 -->`, then `# <Project Name> - Design Spec`. Never leave `[fill...]` placeholders or patch scaffolds.

## 2. Unrestricted Example (Baseline Excerpt)

For new Guided plans, complete the remaining sections per §3, including the working outline.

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

## 3. Sections `§III`–`§X` & `## Forbidden` (Locked vs `(Reference)`)

Append ` (Reference)` to open sections (§III–§VII, unrestricted §IX, §X) or open H3–H6 subsections within partially restricted §III–§VII. `compile-lock` skips those subtrees.

### §III. Visual Theme [or `## III. Visual Theme (Reference)`]

```markdown
## III. Visual Theme

### Theme Style (Reference)
- **Mode**: <preset or custom>
- **Visual style**: <preset or custom>

### Color Scheme
| Role | HEX | Purpose |
| --- | --- | --- |
| Background | <confirmed HEX> | Primary canvas |
| Secondary background | <confirmed HEX> | Secondary surface |
| Primary | <confirmed HEX> | Main structural color |
| Accent | <confirmed HEX> | Primary highlight |
| Secondary accent | <confirmed HEX> | Secondary highlight |
| Body text | <confirmed HEX> | Primary copy |
| Secondary text | <confirmed HEX> | Captions and annotations |
| Divider | <confirmed HEX> | Hairlines and rules |
```

- Supply actual `#RRGGBB` values.
- Custom directions add `Mode Behavior` or `Visual Style Behavior`, with `Mode References` or `Visual Style References` for adopted catalog bases. Record only requested restrictions.
- Put restricted `image_strategy` under `### AI Image Strategy` even without planned AI rows. Write `- **Image Rendering**: <preset-id | custom>`, adding `Image Rendering Behavior` for `custom` and `Image Rendering References` for adopted bases. Use `### AI Image Strategy (Reference)` for an open proposal.

### §IV. Typography System [or `## IV. Typography System (Reference)`]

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

### §V. Layout Principles & §VI. Icon Usage Specification [or `(Reference)`]

- **§V** — For open layouts, describe spatial hierarchy and whitespace under `## V. Layout Principles (Reference)`. For explicit requirements, use `## V. Layout Principles` with a `(binding)` line for each mandate, e.g. `- **Layout (binding)**: Use two columns on every content slide.` Put open suggestions in a separate `(Reference)` subsection. Executor reads the mandates directly from `design_spec.md` in both outline modes. §V has no `spec_lock.md` projection.
- **§VI**: `- **Primary bundled library**: <lib|none>` (+ `- **Stroke Width**: 1.5|2|3` for `tabler-outline`) and 2-column free pool `| Icon Path | Meaning |` (never assign icons to slide numbers). Mark `## VI. Icon Usage Specification (Reference)` when unrestricted so Executor may adopt or adapt the library and sync via `icon_sync.py` in Step 6.

### §VII. Visualization Reference List & §VIII. Image Resource List

- **§VII** — Mark `(Reference)` unless restricted. Use `| Page | Family | Template | Usage |` for at most one flexible chart or table reference per page. Executor can also author native charts and tables on demand.
- **§VIII** — Keep the reusable pool untagged. Use `| Filename | Content | Crop Policy | Acquire Via | Status |`. Never assign `user` photos to slide slots or copy `Dimensions`/`Ratio` from `image_analysis.csv`. Include `Reference` per [`image-base.md`](../references/image-base.md) §1, with self-contained aspect, focal and composition needs for unrestricted outlines. For `Type`, `page_role` and `text_policy` see [`strategist-image.md`](../references/strategist-image.md) §§1–3.
- **Empty lists** — Retain `## VII. Visualization Reference List (Reference)` and `## VIII. Image Resource List` when empty, including §VIII with `Image Usage: none`. Write `None planned.` in each empty list without placeholder rows.

### §IX. Content Outline (`planned`) or `## IX. Content Outline (Reference)` (`unrestricted`)

Under `Outline Mode: planned`, use `## IX. Content Outline` with one ordered `#### Slide NN - <Title>` block per slide covering `01..Page Count` contiguously (no duplicates, no nested `(Reference)` subheadings). Under `Outline Mode: unrestricted`, write `## IX. Content Outline (Reference)` for a mutable starting slide blueprint (without `Images (binding)`):

```markdown
## IX. Content Outline

### Part 1: <Section Title>

#### Slide 01 - <Page Title>

- **Audience move**: <non-empty shift>
- **Relationships**: <non-empty source-stated units/relationship, or none>
- **Rhythm**: <anchor | dense | breathing>
- **Composition**: <subject-derived visual metaphor, focal evidence, reading path and quiet space>
- **Title**: <page title>
- **Core message**: <single takeaway>
- **Content**: <facts, claims, qualifiers; Fact IDs / Data class: scenario when applicable>
```

Use the same `Composition` field for both outlines. It carries a mutable Reference per [`plan-core.md`](../references/plan-core.md) §4.1 even when the planned roster binds.

Optional per-slide fields (only when needed): `Cover impact` (P01), `Prototype` (exact installed template SVG basename for structured `layout`/`mirror` reuse so `compile-lock` projects per-slide prototype mappings deterministically), `Images (binding)` (strictly enforced on that exact slide), `Native-ready` (`<key>=yes|no`), `Hyperlinks`, `Motion suggestion`, `Mathematical content`, `Notes outline`. When using structured templates, also record conditional `Template Reuse Scope` (`style` / `layout` / `mirror`) and `Template Adherence` (`strict` / `adaptive`, plus any adaptive layout mappings per [`spec_lock_reference.md`](./spec_lock_reference.md) §3) so `compile-lock` compiles `spec_lock.md` without manual edits.

### §X. Speaker Notes and optional `## Forbidden`

- **§X**: use `## X. Speaker Notes Plan (Reference)` for open tone/division guidance, or `## X. Speaker Notes Requirements` when recording pre-SVG verbatim narration rules (`preserve verbatim`). Record the switch in §I. If disabled, retain §X with `None planned.`
- **`## Forbidden`**: list any explicit verbatim user prohibitions ending with `(user)` (e.g., `- No drop shadows (user)`); `compile-lock` merges them with the SVG technical baseline into `spec_lock.md`.
