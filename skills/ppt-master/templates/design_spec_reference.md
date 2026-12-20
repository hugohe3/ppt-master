# Design Spec Structure

Authoring structure for project-level `design_spec.md` (English headings). [`schemas/design_spec.schema.json`](./schemas/design_spec.schema.json) lints sections and page projection; Strategist audits confirmed fields here, then projects `spec_lock.md` without reopening `result.json`.

## 1. Author the Complete Artifact

Compose the entire document in context and write `<project_path>/design_spec.md` once (schema marker through §X) at the confirmed `design_spec_depth`:
- **`brief` (default for continuous runs)**: keep every required heading and machine-read field; §I records mechanics concisely, §VI scenario column may be empty, §IX `Content` uses compact bullets (complete facts/claims/qualifiers, not full copy), `Composition` is optional; `Relationships` is always required.
- **`complete`** (required for `split`, `refine_spec: true`, preservation profiles): full usable wording and layout prose.

**Mandatory**: first non-empty line is `<!-- ppt-master-schema: design-spec/v1 -->`, then `# <Project Name> - Design Spec`. Never leave `[fill...]` placeholders or patch scaffolds (`scaffold-spec` is troubleshooting-only). Drop §VII entirely (heading included) when no page has a catalog reference; always keep §VIII heading even with zero rows.

## 2. Exact Document Contract

### 2.1 Header and Project Contract

```markdown
<!-- ppt-master-schema: design-spec/v1 -->
# <Project Name> - Design Spec

## I. Project Information

| Item | Value |
| --- | --- |
| Project Name | <resolved project name> |
| Canvas Format | <canonical format and dimensions> |
| Page Count | <exact final count matching §IX> |
| Primary Language | <confirmed canonical BCP-47 tag> |
| Target Audience | <confirmed audience> |
| Communication Intent | <confirmed intent with priority/sequence> |
| Desired Audience Outcome | <confirmed observable outcome> |
| Core Message / Ask / Action | <confirmed core message or ask> |
| Delivery Context | <confirmed delivery context> |
| Artifact Afterlife | <confirmed afterlife> |
| Reading Mode | <text, balanced, presentation, or non-PPT equivalent> |
| Content Strategy | <confirmed content_divergence prose or balanced default> |
| Design Style | <resolved design direction> |
| AI Image Acquisition Path | <confirmed path or not applicable> |
| Generation Mode | <continuous or split> |
| Spec Refinement | <enabled or disabled> |
| Speaker Notes | <enabled or disabled> — <provenance> |
| Custom Animations | <enabled or disabled> — <provenance> |
| Narration Audio | <enabled or disabled> — <provenance> |
| Created Date | <YYYY-MM-DD> |

## II. Canvas Specification

| Property | Value |
| --- | --- |
| Format | <canonical format name> |
| Dimensions | <width × height> |
| viewBox | `<exact viewBox>` |
| Margins | <safe margins> |
| Content Area | <usable bounds> |
```

With an active template workspace, append `- **Template Application**: <plan>` immediately after the §I table (no internal reuse/adherence IDs); omit for free design.

### 2.2 Visual, Typography, Layout, and Icons

```markdown
## III. Visual Theme

### Theme Style

- **Mode**: <confirmed preset or custom>
- **Visual style**: <confirmed preset or custom>
- **Theme**: <resolved identity direction>
- **Tone**: <resolved tone>

### Color Scheme

| Role | HEX | Purpose |
| --- | --- | --- |
| Background | <HEX> | <semantic use> |
| Secondary background | <HEX> | <semantic use> |
| Primary | <HEX> | <semantic use> |
| Accent | <HEX> | <semantic use> |
| Secondary accent | <HEX> | <semantic use> |
| Body text | <HEX> | <semantic use> |
| Secondary text | <HEX> | <captions, annotations, footnotes> |
| Divider | <HEX> | <rules, borders, hairlines> |

## IV. Typography System

### Font Plan

| Role | Character (Reference) | Primary | English if non-English | Fallback tail |
| --- | --- | --- | --- | --- |
| Title | <category/modifier> | <family> | <family> | <fallback> |
| Body | <category/modifier> | <family> | <family> | <fallback> |

- **Typography upgrade (Reference)**: <optional target upgrade; omit if none>
- **Title stack**: <complete ordered stack>
- **Body stack**: <complete ordered stack>

### Font Size Hierarchy

| Purpose | Anchor Size (px) |
| --- | ---: |
| Body | <confirmed value> |
| Title | <confirmed value> |
| Subtitle | <confirmed value> |
| Annotation | <confirmed value> |

## V. Layout Principles

### Deck-wide Direction

- **Hierarchy direction**: <how attention moves across a typical page>
- **Composition tendency**: <non-binding macro direction; no coordinates>
- **Cross-page continuity**: <what recurs or varies across the roster>
- **Spacing posture**: <dense, open, or variable by page rhythm>
- **Spacing anchors**: <page margin, block gap, column gutter, body leading in px — omit per-page corner radius unless fixed by user/brand/template>

## VI. Icon Usage Specification

- **Primary bundled library**: <chunk-filled / tabler-filled / tabler-outline / phosphor-duotone / none>
- **Brand-logo library**: <simple-icons when needed; omit otherwise>

| Icon Path | Suitable Scenarios |
| --- | --- |
```

- Custom directions add `Mode References`, `Mode Behavior`, `Visual Style References`, `Visual Style Behavior` under Theme Style as applicable.
- Recurring family overrides (e.g. `Display`, `Data`, `Quote`, `Code`, `Footer`, `Footnote`, `Annotation`) add rows to Font Plan + `- **<Role> stack**:` (+ optional `Role rationale`); name every recurring size role in Font Size Hierarchy ([`executor-base.md`](../references/executor-base.md) §2.1).
- Record the chosen base icon identity (bundled library, emoji, custom/template/imported, or none) under §VI and add `Stroke Width` only for `tabler-outline`; §VI records the synced pool (`icons/README.md`), never page assignments (illustrated icons belong in §VIII).
- Whenever §VIII has any `Acquire Via: ai` row, add under §III:

```markdown
### AI Image Strategy

- **Image Rendering**: <confirmed preset or custom>
- **Visual**: <confirmed visual treatment>
- **Mood**: <confirmed mood and analogy>
```

(Add `Image Rendering Behavior` and, when catalog bases are used, `Image Rendering References` for `custom`; never write a separate image palette.)

### 2.3 Visualization and Image Resources

```markdown
## VII. Visualization Reference List

| Page | Family | Template | Usage |
| --- | --- | --- | --- |

## VIII. Image Resource List

| Filename | Dimensions | Ratio | Purpose | Type | Image pattern | Crop Policy | Acquire Via | Status | Reference | text_policy | page_role |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
```

- **§VII**: ≤1 `chart|table` reference per page (drop §VII if empty). Declare independent objects in §IX (§2.4).
- **§VIII**: every planned/required image (`Image pattern` optional non-binding visual-role hint; `Reference` carries grounded subject/evidence/focal notes, script specification, or derivative lineage; `Crop Policy` `adaptive|no-crop`; `Acquire Via` `ai|web|user|script|placeholder|slice`; `Type` `Source` for unplaced derivative parent, `Illustration Sheet` for slice parent; keep unresolved required assets `Pending` / `Needs-Manual`).

### 2.4 Complete Page Roster and Notes

One ordered Slide block per page matching §I `Page Count`:

```markdown
## IX. Content Outline

### Part 1: <section name>

#### Slide 01 - <page name>

- **Audience move**: <audience state before → after>
- **Relationships**: <semantic units and source-stated order/link/parent/membership/contrast/overlap, or none; no shapes/carriers>
- **Composition**: <Reference — macro focus or reading priority only; omit non-binding pixel widths, corner radii, or repeating column/box templates unless required by a `(binding)` contract; optional at brief depth>
- **Title**: <preferred page title>
- **Core message**: <one governing assertion>
- **Content**: <complete copy at complete depth; compact block list at brief depth>

## X. Speaker Notes Requirements

- **Generation**: <enabled or disabled>
- **Filename**: match each SVG filename under `notes/`
- **Content**: <notes content and source-handling policy>
- **Total duration**: <resolved duration>
- **Notes style**: <formal, conversational, interactive, or equivalent>
- **Presentation purpose**: <confirmed communication intent from §I>
```

- When Speaker Notes is disabled, §X keeps only `- **Generation**: disabled`. For a final/literal narration script, state `preserve verbatim` in §X `Content` (`notes/total.md`).
- Optional Slide lines (add only when active, never blank/`none`): `Mathematical content` (delimiter-free LaTeX, [`native-formula.md`](../references/native-formula.md)), `Visualization` + `Native-ready`, `Images`, `Motion suggestion` (purpose/Morph partner only — never triggers execution), `Hyperlinks` (linked item + exact URI or `#slide-N`), `Fact IDs`, `Data class: scenario`, `Cover impact` / `Closing impact` (binding hook/takeaway + Reference composition).
- Roster, order, content, and `Relationships` bind; layout/composition/pattern suggestions are References ([`strategist.md`](../references/strategist.md) §1) unless marked `(binding)` after the field label (e.g. `- **Composition (binding)**:`). Never put element coordinates in free-design `Composition`.

For data charts and tables use these sibling bullets in the Slide block. Separate independent objects with semicolons using page-local `kebab-case` keys.

```markdown
- **Visualization**: <family/key or no-template-match>
- **Native-ready**: <object-key>=yes|no
```

## 3. Machine Validation

`python3 skills/ppt-master/scripts/project_manager.py validate <project_path>` checks section order I–X, placeholders, per-slide `Audience move`, `Relationships` and chart/table `Native-ready` maps, and required §III `AI Image Strategy`. Schema validity does not replace Gate 1/2 semantic audits.
