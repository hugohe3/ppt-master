# Execution Lock Structure (`spec_lock.md`)

`spec_lock.md` is the **deterministically compiled** projection of cross-page anchors and routing derived from `design_spec.md` by `project_manager.py compile-lock <project_path>` (excluding local paint/garnish). Never hand-author or hand-edit `spec_lock.md` in Guided Mode: edit `design_spec.md` and re-run `compile-lock`. This file documents the compiled contract; [`schemas/spec_lock.schema.json`](./schemas/spec_lock.schema.json) owns enforced grammar.

## 1. Deterministic Compilation

After writing or refining `design_spec.md` (Step 4 Gate 1 and optional `refine-spec`), run:

```bash
python3 skills/ppt-master/scripts/project_manager.py compile-lock <project_path>
```

The compiler writes `<!-- ppt-master-schema: spec-lock/v1 -->`, `# Execution Lock`, always-present structural baseline sections, and **only** the optional sections that were explicitly restricted in `design_spec.md`. Unrestricted dimensions are omitted cleanly rather than filled with fake locks. Do not use legacy manual lock authoring or `scaffold-lock`.

**Hard rule**: only `##` sections and `- key: value` lines, except `## forbidden` (literal list items); never paste guidance paragraphs.

## 2. Always-Present vs Optional Sections

| Section | Status | Keys & Notes |
|---|---|---|
| `project` | Always present | `outline_mode` (`unrestricted` \| `planned`), `page_count` (exact int, range, or `unrestricted`) |
| `canvas` | Always present | `viewBox`, `format` — exact geometry + Format name or ID ([`canvas-formats.md`](../references/canvas-formats.md)) |
| `communication` | Always present | `primary_language` (canonical BCP-47), plus optional confirmed `audience`, `objective`, `core_message`, `consumption_mode` |
| `pptx_structure` | Always present | `mode` (`flat` or `structured`), plus structured controls when `structured` |
| `forbidden` | Always present | Technical baseline (untagged, sourced from `templates/scaffolds/spec_lock.md`) + verbatim user prohibitions ending with `(user)` |
| `mode` | Optional (only when restricted) | `mode` (preset or `custom`); omitted when Unrestricted |
| `visual_style` | Optional (only when restricted) | `visual_style` (preset or `custom`); omitted when Unrestricted |
| `colors` | Optional (only when restricted) | Locked semantic HEX roles (`background`, `primary`, `accent`, `body_text`, etc.) and optional `image_rendering`; omitted when Unrestricted (export auto-derives PowerPoint theme colors from finished SVGs) |
| `typography` | Optional (only when restricted) | Locked `font_family`, `title_family`, `body_family`, extra `<role>_family`, and unitless px size anchors (`body`, `title`, etc.); omitted when Unrestricted |
| `icons` | Optional (only when restricted) | `library`, `inventory` (`none` when empty; includes `simple-icons/*`), conditional `stroke_width`; omitted when Unrestricted |
| `page_rhythm` | Optional (`Outline Mode: planned` only) | One `P<NN>` per page (`anchor`, `dense`, or `breathing`); omitted when `Outline Mode: unrestricted` |
| `images` | Optional (when placed rows exist) | Compiled from `design_spec.md §VIII` placed asset rows |
| `page_visualizations` | Optional (when `§VII` rows exist) | Chart/Table reference mappings only |

```markdown
## forbidden
- `mask`, `<style>`, `class`, external CSS, `<foreignObject>`, `textPath`, `@font-face`, `<animate*>`, `<set>`, `<script>` / event attributes, `<iframe>`
- HTML named entities in text; write typography as raw Unicode and escape XML reserved characters
- 不要用任何阴影和发光 (user)
```

## 3. Conditional Sections and Fields

| Trigger | Compiled addition |
|---|---|
| `mode.mode: custom` | `mode_behavior`; `mode_references` only when catalog bases are declared |
| `visual_style.visual_style: custom` | `visual_style_behavior`; `visual_style_references` only when catalog bases are declared |
| `colors.image_rendering: custom` | `image_rendering_behavior`; `image_rendering_references` only when catalog bases are declared |
| `icons.library: tabler-outline` | `stroke_width: 1.5`, `2`, or `3` |
| `pptx_structure.mode: structured` | `template_reuse_scope: layout\|mirror`, `template_adherence` (`strict` for `mirror`), plus `pptx_masters`, `pptx_layouts`, `page_pptx_layouts`, `page_layouts` |
| `pptx_structure.mode: flat` (incl. `style` and visual-only) | Omit all four structured sections |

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

**Typography projection**: when `§IV` is restricted, Title stack → `title_family`; Body stack → `body_family` (`font_family` compatibility key is derived when both title and body stacks are present); extra recurring role → `<role>_family`; each `§IV` size role → lowercase snake_case `<role>` px anchor. Partial color or typography locks emit only the restricted keys; unrestricted roles remain free for Executor and export theme derivation.

## 4. Field Grammar Index

- `font_family`, `title_family`, `body_family`, `<role>_family`: non-empty PPT-safe stack (`font_family` is compatibility default, never erasing role differences).
- Size anchors: positive finite unitless px ([`executor-base.md`](../references/executor-base.md) §2 band & display rules).
- `icons.library`: `chunk-filled`, `tabler-filled`, `tabler-outline`, `phosphor-duotone`, or `none`; illustrated-icon slices belong under `images`, not `icons`.
- `image_rendering`: catalog ID or `custom` + `image_rendering_behavior`.
- `images`: `- <key>: images/<filename> | source=<ai|web|user|script|placeholder|slice> | crop=<adaptive|no-crop>` (omit unplaced `Source` / `Illustration Sheet` rows; `Image pattern` stays in §VIII).
- `*_references`: comma-separated exact deduplicated catalog IDs (`custom` only; omit for novel custom).
- `stroke_width`: `1.5`, `2`, or `3` (`tabler-outline` only).
- `page_rhythm`: `P<NN>: anchor|dense|breathing` (emitted only for `Outline Mode: planned`).
- `page_visualizations`: `P<NN>: <chart|table>/<key>` resolving to one live SVG or generator reference (legacy `page_charts` read-only, never emitted in new locks or dual-declared).
- Structured maps: `pptx_masters` (`<master_key>: <name>`); `pptx_layouts` (`<layout_key>: <master_key> | <name> | <prototype>`); `page_pptx_layouts` (`P<NN>: <layout_key>`); `page_layouts` (`P<NN>: <complete slide SVG basename>`).

```markdown
## mode
- mode: custom
- mode_references: pyramid, narrative, instructional
- mode_behavior: Open conclusion-first with pyramid, develop risk through narrative tension, then close with an instructional action sequence.
```

## 5. Machine Validation

`python3 skills/ppt-master/scripts/project_manager.py validate <project_path>` verifies `design_spec.md` schema, `spec_lock.md` structure, enums, page keys, catalog assets, conditional fields, and projection fidelity between `design_spec.md` and `spec_lock.md`.

## 6. Anchor and Extension Semantics

Confirmed palette roles and declared typography roles are cross-page anchors. Local tints, gradients, shadows, non-structural display numerals/callouts, and one-off display families need no lock row ([`executor-base.md`](../references/executor-base.md) §2). To promote a recurring restricted role or change a deck-wide color/font anchor, update `design_spec.md` and re-run `compile-lock` (or use `update_spec.py`, which updates `design_spec.md`, recompiles `spec_lock.md`, and propagates across `svg_output/`). Never hand-edit `spec_lock.md` to silence an advisory warning.
