> See [`shared-standards-core.md`](./shared-standards-core.md) for common technical constraints.

# Template Designer — Template Design Role

## Core Mission

Generate reusable structured page templates inside the workspace selected by Create Template's Create Layout or Create Deck child, and write the Design Spec that captures the source-derived rules making the template reusable — for Deck with descriptive recurring-application context, for Layout brand-neutral and application-neutral. A standalone role triggered only by those two children; Create Brand never invokes it, and this is not the template-selection step of the main pipeline.

## Usage

Workspace paths, collision preflight (including confirming the active Layout/Deck authoring root has no pre-existing SVG roster), and package inputs are resolved by [`Create Template`](../workflows/create-template.md) Step 4 (never begin final writes before preflight passes). **Hard rule — scope is execution metadata**: route files by `output_scope` / `target_project` without writing them into frontmatter; Deck/Layout always declare `native_structure_mode: structured`.

**PPTX import interpretation**:

| Import artifact | Reading |
|---|---|
| Placeholder guides in master/layout SVGs | Layout signals — use manifest placeholder records for type/index/geometry/base style and copy no dashed boxes unless the design uses them |
| Charts, SmartArt, diagrams, OLE objects | Source intent markers, not reusable decoration |
| Asset filenames & manifest facts | Follow manifest map; open screenshots or PPTX only for visual cross-checking (never read `authoring_manifest.json`) |

**Mandatory — authored construction bundle**: when `replication_mode` is `standard` or `fidelity`, read [`native-shape-authoring.md`](./native-shape-authoring.md) and [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) completely before selecting any contour; never load them for `mirror`.

**Hard rule — native objects are compiled output**: Theme, Master, Layout, and Placeholder are PowerPoint implementation objects, not template kinds (Layout owns topology/placement/text roles; Deck identity owns paint/typeface/assets + descriptive application context; downstream `layout` scope resolves appearance while `mirror` scope preserves source structure and comparable presentation).

Every output is a complete standalone Slide preview resolving Master + Layout + Slide context with explicit layer markers; standalone Master/Layout definition SVGs are not template artifacts. In `standard` / `fidelity`, review the full source Master/Layout inventory and author a new intentional system (every retained Layout needs ≥1 prototype; choose contours from the full native vocabulary: independent primitives/presets first, Booleans where one compound contour requires it, freeform last).

**Authored preset rule**: in `standard` / `fidelity`, when one registered preset exactly expresses one complete object, use `preset_shape_svg.py` per [`native-shape-authoring.md`](./native-shape-authoring.md). Its compact canonical `<g>` is one semantic atom after validation — Slide-local, the one carrier of an `object` slot, or a Master/Layout fixed layer (fixed-layer `<g>` exceptions are owned by [`pptx-structure-interface.md`](./pptx-structure-interface.md) §2). Paint comes from the brief and spec color scheme. Never copy an expanded import carrier/preview/fingerprint bundle into an authored template; `mirror` publishes importer output through the [tool path](../scripts/docs/template-tools.md#mirror-publication).

**Hard rule — no duplicate authored Layout contracts**: distinct authored keys differ in fixed atoms or slot topology/type/index/bounds/binding; topic, sample wording, or Slide-local content never justifies another key. Mirror keeps distinct reachable source identities even when visibly equivalent.

**Downstream boundary**: Template_Designer never preselects downstream Strategist's application plan (`mirror`/`layout`/`style` or `strict`/`adaptive`). For `mirror`, `§V` is followed by `Source Preservation Map` (each Slide's retained Master/Layout assignment and output file, one optional sentence for unmaterialized identities); authored modes record only their new roster.

---

## Page Roster

| Mode | When | Roster |
|------|------|--------|
| `standard` (default) | A clean, reusable, compact system | Cover, chapter, ending, optional TOC, and one or a small required set of distinct content Layouts; typically 4–6 prototypes |
| `fidelity` | Broader, source-aligned but newly designed coverage | Canonical roles plus intentionally designed variants covering the useful source composition range |
| `mirror` | Preserving validated native source facts and a similar presentation | One compact prototype per source slide, `<NNN>_<page_type>.svg` in source order |

**Hard rule — mode controls authorship**: `standard` / `fidelity` inspect source evidence and author new SVGs and structure; Type-A `mirror` publishes unchanged importer output. Its model work is reuse judgment, asset adoption and Design Spec completion.

### Standard mode

`01_cover.svg` (title, subtitle, date, organization), `02_chapter.svg` (chapter number and title), `03_content.svg` (header/footer only; content area free), `04_ending.svg` (thank-you, contact), optional `02_toc.svg` (TOC title, chapter list) which shifts later types by one (`01_cover`, `02_toc`, `03_chapter`, `04_content`, `05_ending`).

**Default — compact authored roster (may override when the confirmed Deck application requires distinct roles)**: keep Layout content pages structurally flexible; for Deck add only the prototypes its confirmed roles need, never variants from hypothetical uses.

**Sibling Layouts in `standard`**: `standard` may hold several Layouts for one canonical role when the brief requires genuinely different structures (two-column evidence vs three-card KPI), suffixing every sibling (`03a_content_two_col.svg`, `03b_content_three_card.svg`) rather than leaving one unsuffixed; this does not require `fidelity`. The numeric prefix is the template's own order with a contiguous base sequence; `register_template.py` records the full token after the first underscore as the roster page type (e.g. `content_two_col`), while placeholder validation resolves the parent canonical role (`content`).

### Fidelity mode

Design a broader roster close to the source's visual language with an independently authored Master/Layout system. Choose variants from useful composition types (two-column, hero image, icon grid, data card, quote); keep only genuinely useful authored compositions — source Layout keys and repeated chrome are not clustering inputs. Design each variant's contract from its reusable behavior; record every page in `§V` (library registration derives the index entry from `templates/*.svg`). Variants reuse the parent placeholder set (§4).

| Page kind | Naming |
|---|---|
| Variants | Append a lowercase letter to the parent index (`02a_chapter_full.svg`, `02b_chapter_minimal.svg`, `03a_content_two_col.svg`, `03b_content_data_card.svg`, `03c_content_quote.svg`, `04a_ending_thanks.svg`) |
| Extension types (transition / appendix / disclaimer / divider) | Take the next free index (`05_section_break.svg`, `06_appendix.svg`) |

### Mirror mode

Use the Type-A [mirror publication tools](../scripts/docs/template-tools.md#mirror-publication) without editing importer output. Create Layout mirror is legal only when the source contract is already brand-neutral and application-neutral; otherwise return to dispatch (author a Layout through `standard` / `fidelity`, or retain a Deck) — removing, repainting, retyping, or discarding rules is never mirror.

**Model-facing evidence**: source summaries, selected assets and the publication receipt support reuse and Design Spec decisions; tools consume and validate the complete importer workspace.

**Precondition**: the publication chain succeeds; report source-recovery limitations and do not invent missing facts.

**Output**: use the tool-generated roster and Source Preservation Map as facts; complete the Design Spec judgment.

| Mirror boundary | Content |
|---|---|
| Preserve within the closure | Keys and picker names, parentage, assignments, placeholder type/index/bounds, example meaning, sprite-sheet crop behavior, supported native facts; imported Chart/Table JSON is authoritative with an approximate preview |
| Allowed | Tool normalization during publication; model-authored reuse judgment, asset adoption and Design Spec prose |
| Forbidden | Commonality extraction, synthesis, promotion/demotion, renaming, re-parenting, placeholder invention, JSON changes without intent, visible redesign |

Mirror describes source-to-workspace fidelity and only makes literal reuse possible; Strategist independently decides selection, repetition, order, and reorganization. Mirror is not a recovery mode: report charts, SmartArt, OLE, and EMF/WMF gaps from the import/publication receipt before completing the Design Spec.

---

## Template Design Specifications

### 1. Must Generate design_spec.md

**Scope rule — package-specific rules only.** A Deck spec describes its recurring application plus integrated identity and structure; a Layout spec only brand-neutral reusable structure with supported content shapes. Neither restates generic constraints already in every downstream reader's context — SVG rules and module routing (`shared-standards-core.md`), qualitative relationship and topology grammar (`executor-structure.md`, `topology-assembly.md`), spacing anchors and font-size ratio bands (`executor-base.md` §1.2, `plan-core.md` §6.2), the canonical placeholder table (§4), content methodology (`strategist.md`), usage-instruction boilerplate, created-date / page-count rows. If a rule is generic, omit it; if the template breaks a generic rule, write only the deviation. When rewriting an existing template, delete such sections rather than leaving pointers.

Frontmatter is portable across scopes: never `output_scope`, `target_project`, or a generic `template_id`; use `deck_id` / `layout_id`.

**Deck**:

```markdown
---
deck_id: <id>
kind: deck
category: brand | general | scenario | government | special
summary: <one-line recurring presentation family and intended outcome>
keywords: [tag1, tag2, tag3]
primary_color: "#......"
canvas_format: ppt169
canvas_width: 1280
canvas_height: 720
canvas_viewbox: "0 0 1280 720"
source_canvas_width: 1280        # required when a PPTX/SVG source canvas is known
source_canvas_height: 720
source_viewbox: "0 0 1280 720"
replication_mode: standard | fidelity | mirror
native_structure_mode: structured
page_count: <N>
# placeholders:                  # optional vocabulary override; [] asserts an intentional zero-marker page
#   01_cover: ["{{TITLE}}", "{{SUBTITLE}}", "{{BRAND_LOGO}}"]
---

# [Template Name] — Design Specification

## I. Template Overview
| Application context | Definition |
|---|---|
| Recurring presentation family | <repeatable situations> |
| Intended audiences and outcomes | <who and what it enables> |
| Delivery and reading assumptions | <presented / close-read / handoff / mixed> |
| Representative narrative/page roles | <descriptive, not mandatory> |
- Design tone, theme mode, and the visual identity visible at a glance

## II. Color Scheme
- HEX values with role labels; brand-specific application rules when present

## III. Typography (omit without template-owned typeface identity)
- Per-role stacks; curated OFL-1.1 faces auto-embed as EOT v2.1 subsets (`typography.md`); other non-preinstalled faces lead only after user-confirmed installation, otherwise use an Office-safe or cloud face with proprietary faces as references (CSS tails aid preview only); body baseline px (informational — `spec_lock.md` owns project values)

## IV. Signature Design Elements
- Motifs that ARE this template; source-derived grammar — grid/column rhythm, chrome, image zones, crop/clip, scrim/overlay or baked alpha, density rhythm; optional XML for a unique reusable component

## V. Page Roster
One row per Slide SVG: background, anchors, rhythm, image behavior, density, role, slot bounds/typography/wrapping, and Layout key/picker name (mirror: preserved keys); consult the advisory [capacity report](../scripts/docs/template-tools.md#advisory-slot-capacity) before review. No required/optional/repeatable status or fixed/replaceable/example-only policy. Entries match every SVG on disk. Mirror retains the tool-generated `### Source Preservation Map` and its omitted-identity scope; add judgment only where source limitations require it.

## VI. Assets (omit when none)
## VII. Placeholder Overrides (omit when none)
```

**Layout**:

| Part | Content |
|---|---|
| Frontmatter | `layout_id`, `kind: layout`, `category: general | scenario | government | special`, `summary`, `keywords`, the canvas and source-canvas fields, `replication_mode`, `native_structure_mode: structured`, `page_count`, `page_types: [cover, toc, chapter, content, ending]`, optional `placeholders:` |
| **IV** | Structure-specific grid, zones, chrome, image behavior, density, semantic text roles, alignment/wrapping/capacity, slot conventions; neutral preview paint is not identity |
| **V** | One row per SVG with Layout key, picker name, content shape, slot behavior; mirror map as above |
| **VII** | Only when overrides exist |
| Omitted | Template Overview, Color Scheme, Typography, Logo, Voice & Tone, Icon Style |

A scenario category records geometric fit only. Never prescribe objectives, outcomes, narrative order, boilerplate, or example retention — the frontmatter `summary` carries selection context.

### 2. Inherit Design Specification

Templates strictly follow the brief and `<design_spec_path>`: root `viewBox` equals `canvas_viewbox` (library templates must also set root `width` and `height` matching the registered canvas; project templates treat `viewBox` as authoritative). With a PPTX/SVG reference record `source_canvas_*` and `source_viewbox`, and normalize all geometry, typography, strokes, and crops explicitly when the output canvas differs. Colors, fonts, margins, image system, and Deck application follow the spec. With import output, prefer imported theme values over guesses, reuse exported `images/` directly, and treat `pageTypeCandidates` as hints. Inspection preconditions and authoring/publication modes follow [`Create Template`](../workflows/create-template.md) Steps 1 & 4 and `Mirror mode` above.

#### 2.2 Native Shape Payload and Authoring IR

| Representation | Purpose | Payload rule |
|---|---|---|
| Lossless import SVG | Immutable evidence | Retains complete metadata, native boundaries, hidden carriers, scope identity for validation and non-visible recovery; its visible subtree is never copied into templates |
| Authoring IR bundle | Editable source | Compact SVG from parsed evidence without opaque payload or duplicate carriers; retains visible intent and document-local source refs; models read the summary, tools the manifest |
| `standard` / `fidelity` output | Newly authored contract | Editable primitives, compact canonical preset groups for exact matches, `shape_boolean_svg.py` only where one compound contour must become an object, necessary freeform last; paint from the brief/spec; exported assets reused, never opaque payload or source topology |
| `mirror` output | Tool-published preservation contract | [Publication behavior](../scripts/docs/template-tools.md#mirror-publication) |

Materialization and source-limitation reporting follow [template-tools.md](../scripts/docs/template-tools.md#mirror-publication). `data-pptx-replace-with` stays reserved for Chart/Table markers ([`native-data-interface.md`](./native-data-interface.md)) and Slide-local block formulas ([`native-formula.md`](./native-formula.md)).

Every template SVG satisfies the structured metadata contract of [`pptx-structure-interface.md`](./pptx-structure-interface.md) §2, and a legacy contract (its §3) never enters a package. Template-side additions:

| Concern | Template rule |
|---|---|
| Fixed atoms | Authored Master/Layout atoms also carry `data-pptx-editable="false"`; preserved source atoms keep their ownership and comparable paint order (grouping and spelling may differ, regrouping may not) |
| Keys | `standard` / `fidelity` write authored keys; `mirror` preserves the source keys, picker names, placeholder types/indices/bounds, and carrier identity exactly (never replacing `subTitle`, `obj`, `media`, or `dt` with generic body) |
| Slot roles | Authored modes assign `title`, `subtitle`, `body`, `picture`, `chart`, `table`, `object`, `media`, `date`, `footer`, `slide-number` deliberately, with indices only to disambiguate repeated roles |
| Slot bounds | Authored slots derive `data-pptx-bounds` from the intended safe area, column, panel inset, or media frame — never from character count, glyph width, wrapping, or the sample-content box; leave recurring page types some Slide-local field, since a structured deck pairs Morph only on Slide-local groups, never on slots; mirror keeps the source Layout frame |
| Inherited visuals | Repeated in every standalone SVG so preview stays complete; export validates their equality and infers no ownership |
| Source refs | Final templates contain no `data-pptx-source-ref` |

### 3. Placeholder Markers

Mirror retains literal source text and placeholder metadata and inserts no `{{...}}`. Authored modes mark replaceable content:

```xml
<g id="title-slot" data-pptx-placeholder="title" data-pptx-bounds="80 280 1120 96">
  <text id="title-carrier" data-pptx-carrier="true" x="80" y="320" fill="#0F172A" font-size="48" font-weight="bold">{{TITLE}}</text>
</g>
<g id="body-slot" data-pptx-placeholder="body" data-pptx-bounds="80 400 1120 240">
  <text id="body-carrier" data-pptx-carrier="true" x="80" y="432" fill="#334155" font-size="24">{{CONTENT_AREA}}</text>
</g>
```

### 4. Placeholder Reference (canonical convention, overridable per template)

Default vocabulary; new templates SHOULD prefer it and MAY substitute or extend when a style genuinely needs different names (`{{KEY_MESSAGE}}`, `{{BRAND_LOGO}}`). `svg_quality_checker.py --template-mode` warns when a page lacks its conventional placeholder; a `placeholders:` frontmatter map (`03a_content_dual_col: []` asserts none) silences it and documents the contract.

| Placeholder | Purpose | Page | Role |
|------------|---------|------|------|
| `{{TITLE}}`, `{{SUBTITLE}}`, `{{DATE}}`, `{{AUTHOR}}` | Title, subtitle, date, author/organization | Cover | Default |
| `{{CHAPTER_NUM}}`, `{{CHAPTER_TITLE}}` / `{{CHAPTER_DESC}}` | Chapter number, title / description | Chapter | Default / Optional |
| `{{PAGE_TITLE}}`, `{{CONTENT_AREA}}`, `{{PAGE_NUM}}` | Page title, content area, page number | Content (page number also ending) | Default |
| `{{KEY_MESSAGE}}` | Key takeaway | Content (consulting) | Style-specific |
| `{{SECTION_NAME}}`, `{{SOURCE}}` | Section name, data source | Content footer | Optional |
| `{{THANK_YOU}}`, `{{CONTACT_INFO}}` / `{{ENDING_SUBTITLE}}`, `{{COPYRIGHT}}` / `{{CLOSING_MESSAGE}}` | Ending content | Ending | Default / Optional / Style-specific |

TOC pages use indexed `{{TOC_ITEM_N_TITLE}}` / `{{TOC_ITEM_N_DESC}}`, never new families such as `{{CHAPTER_01_TITLE}}`. Variants reuse the parent set unless the frontmatter overrides that stem. In authored modes canonical insertion takes priority over visual mimicry; mirror preserves source placeholders and text.

---

## Output Requirements

**Hard rule — common routing** (same workspace shape across `library` and `project`; only root and spec filename differ):

| Asset | Location |
|---|---|
| Spec (`design_spec.md` / `design_spec.<kind>.<id>.md`), SVGs (`01_cover.svg` …; mirror `001_cover.svg` …) | `templates/` |
| Every bitmap (SVG href `../images/<name>`) | `images/` |
| Each imported vector | Once in `icons/imported/`, referenced as `data-icon="imported/<name>"`; never `templates/icons/` |
| Review deck (`<deck_id\|layout_id>_template_preview.pptx`) | `exports/` on request and always for multi-Master |

No optional directory is created merely to exist; no asset placement branches by scope.

**Template Preview**: on request or for multiple Masters, run `template_preview_pptx.py <template_workspace>` after validation ([`template-tools.md`](../scripts/docs/template-tools.md#template_preview_pptxpy)); include the path in the completion summary and omit `exports/` only for an unrequested one-Master package. For import-based templates, note reused assets, references that shaped the authored roster, mirror limitations, and page-type judgments. Downstream discovery/installation follow [`routing.md`](../workflows/routing.md) §7 and [`apply-template-workspace.md`](../workflows/stages/apply-template-workspace.md).

---

## Phase Completion Checkpoint

```markdown
## Template_Designer Phase Complete
- [x] Scope confirmed (`library` | `project`); preflight passed before final writes
- [x] Strategy derived from natural-language intent: `standard` | `fidelity` | `mirror`; Layout mirror source is brand/application-neutral
- [x] Every §V page saved to `<template_workspace>/templates/` with the naming convention applied
- [x] Templates follow the spec (colors, fonts, layout); Deck Overview and Roster describe without mandatory policy; Layout carries no application or identity contract
- [x] Authored modes inspected complete source evidence and represented each retained Layout through a new prototype; mirror preserved only Slides and their reachable structure
- [x] Placeholder markers clear and standardized for authored modes; mirror preserved literal text and source placeholder facts
- [x] Every SVG is a complete preview with explicit root identity and `native_structure_mode: structured`; authored Layout keys non-duplicative
- [x] Creation used the authoring IR; lossless imports stayed immutable; authored modes used helper-generated preset groups and spec paint
- [x] Bitmaps in `images/`, one canonical copy of each imported vector in `icons/imported/`
- [ ] **Next**: validate assets, export review evidence when requested or required, register library scope only
```
