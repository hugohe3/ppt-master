# Execution Lock Structure

`spec_lock.md` projects cross-page anchors and routing from the audited `design_spec.md` and context (excluding local paint/garnish). This file owns structure; [`schemas/spec_lock.schema.json`](./schemas/spec_lock.schema.json) owns grammar.

## 1. Author the Complete Artifact

After Step 4 Gate 1 (and optional `refine-spec`), write `<project_path>/spec_lock.md` once from the approved Design Spec + context without reopening `result.json`. First non-empty line: `<!-- ppt-master-schema: spec-lock/v1 -->`, then `# Execution Lock`. Write only active sections and final values (no placeholders or `scaffold-lock`).

**Hard rule**: only `##` sections and `- key: value` lines, except `## forbidden` (literal list items); never paste guidance paragraphs.

## 2. Base Sections

| Section | Required keys | Notes |
|---|---|---|
| `canvas` | `viewBox`, `format` | Exact geometry + Format name or ID ([`canvas-formats.md`](../references/canvas-formats.md)) |
| `communication` | `primary_language`, `audience`, `objective`, `core_message` | Canonical BCP-47; one-sentence `objective` merging intent/outcome; optional `consumption_mode` |
| `mode` | `mode` | Preset or `custom` |
| `visual_style` | `visual_style` | Preset or `custom` |
| `colors` | Stable semantic roles | Core roles + `secondary_text`, `divider`, recurring neutral/polarity tiers; optional `image_rendering` (AI only) |
| `typography` | `font_family`, `body`, `title` | New locks also write `title_family` + `body_family` + any `<role>_family`; unitless px sizes |
| `icons` | `library`, `inventory` | Primary bundled library or `none`; curated synced pool (`none` when empty; includes `simple-icons/*`); conditional `stroke_width` |
| `page_rhythm` | One `P<NN>` per page | `anchor`, `dense`, or `breathing` |
| `pptx_structure` | `mode` | `flat` or `structured` |
| `forbidden` | Literal rules | Technical baseline (untagged) + verbatim user prohibitions ending with `(user)` only — never project `visual_style_behavior` or general standards |

Optional data sections: `images`, `page_visualizations` (Chart/Table only; never write legacy `page_charts` in new locks).

```markdown
## forbidden
- `mask`, `<style>`, `class`, external CSS, `<foreignObject>`, `textPath`, `@font-face`, `<animate*>`, `<set>`, `<script>` / event attributes, `<iframe>`
- HTML named entities in text; write typography as raw Unicode and escape XML reserved characters
- 不要用任何阴影和发光 (user)
```

## 3. Conditional Sections and Fields

| Trigger | Required addition |
|---|---|
| `mode.mode: custom` | `mode_behavior`; `mode_references` only when catalog bases are used |
| `visual_style.visual_style: custom` | `visual_style_behavior`; `visual_style_references` only when catalog bases are used |
| `colors.image_rendering: custom` | `image_rendering_behavior`; `image_rendering_references` only when catalog bases are used |
| `icons.library: tabler-outline` | `stroke_width: 1.5`, `2`, or `3` |
| `pptx_structure.mode: structured` | `template_reuse_scope: layout\|mirror`, `template_adherence` (`strict` for `mirror`), plus `pptx_masters`, `pptx_layouts`, `page_pptx_layouts`, `page_layouts` |
| `pptx_structure.mode: flat` (incl. `style`) | Omit all four structured sections |

```markdown
## pptx_masters
- master-default: Default Master

## pptx_layouts
- content-two-column: master-default | Two Column | template:03_content

## page_pptx_layouts
- P01: content-two-column

## page_layouts
- P01: 03_content

## page_visualizations
- P03: chart/line_chart
- P09: table/record_table
```

**Typography projection**: Title stack → `title_family`; Body stack → `body_family` + compatibility `font_family`; extra recurring role → `<role>_family`; each §IV size role → lowercase snake_case `<role>` px anchor. Always write both `title_family` and `body_family` in new locks.

## 4. Field Grammar Index

- `font_family`, `title_family`, `body_family`, `<role>_family`: non-empty PPT-safe stack (`font_family` is compatibility default, never erasing role differences).
- Size anchors: positive finite unitless px ([`executor-base.md`](../references/executor-base.md) §2.1 band & display rules).
- `icons.library`: `chunk-filled`, `tabler-filled`, `tabler-outline`, `phosphor-duotone`, or `none`; illustrated-icon slices belong under `images`, not `icons`.
- `image_rendering`: catalog ID or `custom` + `image_rendering_behavior`.
- `images`: `- <key>: images/<filename> | source=<ai|web|user|script|placeholder|slice> | crop=<adaptive|no-crop>` (omit unplaced `Source` / `Illustration Sheet` rows; `Image pattern` stays in §VIII).
- `*_references`: comma-separated exact deduplicated catalog IDs (`custom` only; omit for novel custom).
- `stroke_width`: `1.5`, `2`, or `3` (`tabler-outline` only).
- `page_rhythm`: `P<NN>: anchor|dense|breathing`.
- `page_visualizations`: `P<NN>: <chart|table>/<key>` resolving to one live SVG or generator reference (legacy `page_charts` read-only, never in new locks or dual-declared).
- Structured maps: `pptx_masters` (`<master_key>: <name>`); `pptx_layouts` (`<layout_key>: <master_key> | <name> | <prototype>`); `page_pptx_layouts` (`P<NN>: <layout_key>`); `page_layouts` (`P<NN>: <complete slide SVG basename>` — `layout_*` definition-only files are obsolete).

```markdown
## mode
- mode: custom
- mode_references: pyramid, narrative, instructional
- mode_behavior: Open conclusion-first with pyramid, develop risk through narrative tension, then close with an instructional action sequence.
```

## 5. Machine Validation

`python3 skills/ppt-master/scripts/project_manager.py validate <project_path>` checks structure, enums, page keys, catalog assets, and conditional fields; Gate 2 checks semantic fidelity against `design_spec.md`.

## 6. Anchor and Extension Semantics

Confirmed palette roles and declared typography roles are cross-page anchors. Local tints, gradients, shadows, non-structural display numerals/callouts, and one-off display families need no lock row ([`executor-base.md`](../references/executor-base.md) §2.1). Add a new lock row only when a choice becomes a recurring structural role across pages — never to silence an advisory warning.
