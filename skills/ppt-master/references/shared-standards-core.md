# Shared SVG Core Standards

Mandatory PowerPoint-physics and SVG contract for every SVG-authoring route. Machine-enforced grammar, accepted-but-warned spellings, and importer details live in [`svg-contract.md`](../scripts/docs/svg-contract.md); this file keeps the canonical authoring form and boundaries tools cannot enforce.

**Conditional module routing**: Both Generate modes load this core in the [Executor Reference Bundle](./executor-base.md#executor-reference-bundle). Other SVG routes (Create Template, Edit Native PPTX) load [`svg-effects.md`](./svg-effects.md) for advanced paint, effects, crop wrappers, transforms, or curves, [`native-data-interface.md`](./native-data-interface.md) for preset patterns or native chart/table metadata, and [`pptx-structure-interface.md`](./pptx-structure-interface.md) for Master/Layout/slot authoring.

**Fidelity labels**: `Native-stable` (exact DrawingML property/object), `Native-normalized` (editable DrawingML normalized to freeform/runs/simplified effect), `Approximate` (visual approximation; verify output), `Bake-required` (pre-render as PNG or rebuild with supported geometry).

**Hard rule — fail-closed authoring**: `svg_output/` and template SVGs may use only properties and conditional contracts defined here or in a triggered module. `svg_quality_checker.py` and `svg_to_pptx.py` share one validator.

---

## 1. Required Foundation, Forbidden Features, and Conditional Interfaces

### 1.0 Strict XML & Allowed Styling

- **Typography & symbols** (`—`, `–`, `©`, `®`, `→`, `·`, NBSP, CJK punctuation, emoji): write **raw Unicode characters** directly — never HTML named entities (`&mdash;`, `&nbsp;`, `&rarr;`, etc.).
- **XML reserved characters** (`&`, `<`, `>`, `"`, `'`): escape with XML entities only (`&amp;`, `&lt;`, `&gt;`, `&quot;`, `&apos;`).
- **Globally forbidden**: `mask`, `<style>`, `class`, external CSS, `<foreignObject>`, `textPath`, `@font-face`, `<animate*>` / `<set>`, `<script>` / event attributes, `<iframe>`.
- **XML attributes first**: write visual properties as direct XML attributes; `filter`, `clip-path`, `marker-start`/`marker-end`, and `<tspan baseline-shift="super|sub">` must always be direct XML attributes (inline `style` allowlist: [`svg-contract.md`](../scripts/docs/svg-contract.md)).
- **Ordinary paint & text**: solid paint uses uppercase `#RRGGBB`; `fill`/`stroke` may use `none` or local `url(#id)`. Text uses non-empty `font-family`, unitless positive `font-size`, `font-weight` (`normal` / `bold` / integer hundred), `font-style` (`normal` / `italic`), and `text-anchor` (`start` / `middle` / `end` on `<svg>`, `<g>`, or `<text>`, never `<tspan>`). Put shared typography on root `<svg>` (never root paint/effects) and shared group styles on the nearest `<g>`.

### 1.1 Line-end Markers (Conditional)

`marker-start` / `marker-end` on `<line>` and `<path>` reference one local `<defs><marker orient="auto|auto-start-reverse">` with a single DrawingML end child: 3-vertex closed triangle, 4-vertex concave stealth polygon, open 3-vertex arrow path (`fill="none"` + matching stroke), 4-vertex convex diamond, or `<circle>`/`<ellipse>`. Details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.1.

### 1.2 Image Clipping (Conditional)

`clip-path` maps natively only on `<image>`: one local `<defs><clipPath>` containing one `<circle>`, `<ellipse>`, `<rect>` (optional `rx`/`ry`), `<path>`, or `<polygon>`, with no `clip-rule`/`fill-rule` or child `transform`. Full-frame `circle`/`ellipse`/`rect` clips map to native `ellipse`/`roundRect` presets; partial, offset, or non-uniform primitive clips and all `<path>`/`<polygon>` clips map to native `a:custGeom`. Pair ordinary clipped images with `preserveAspectRatio="xMidYMid slice"` (or match the frame to the image's natural ratio) so PowerPoint never stretches the photo. For nested crop wrappers follow [`svg-effects.md`](./svg-effects.md) §6.5. Never apply `clip-path` to shapes, groups, or text. Details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.2.

### 1.3 Static Same-Document `<use>` (Conditional)

Reference local `<symbol>` (finite positive `viewBox`, instance `width`/`height`) or local primitive/`<g>`/`<text>`/`<image>` via `href="#id"`. Export clones referenced primitives into each instance (PowerPoint keeps no symbol graph) and forbids layer, placeholder, or chart/table metadata inside reused subtrees. Details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.3.

### 1.4 Imported Native PowerPoint Shapes (Conditional)

`pptx_to_svg.py` emits rendering-neutral metadata (`data-pptx-object`, `data-pptx-prst`, `data-pptx-frame`, `data-pptx-av-*`, etc.) for lossless import, mirror and roundtrip routes. Never hand-write import evidence ([`svg-contract.md`](../scripts/docs/svg-contract.md) §1.4). For new presets see §1.5.

### 1.5 Authored Native PowerPoint Presets (Conditional)

Write the inline `data-pptx-preset` shorthand ([`native-shape-authoring.md`](./native-shape-authoring.md) §1). Generate compact `<g data-pptx-authoring="preset">` atoms only through `preset_shape_svg.py`, `diagram_fragment_svg.py`, `mermaid_to_svg.py`, `Draft.preset()` in `svg_draft.py` or the optional `svg_slide.py` helper. Never hand-write or edit canonical metadata or registry paths, remove duplicate vertices, or add arbitrary attributes. Regenerate the atom for changes. Keep text outside it. For the component metadata allowlist see [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.5.

**Preset paint** — Use `none`, six-digit solid HEX, or local `url(#id)` paint references (gradients/patterns for fill, solid/gradient for stroke), optional opacity, `stroke-width`, strict project `stroke-dasharray`, cap, join, and one local `--filter-id`. See [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.5.

---

## 2. Geometry Lengths & Group Opacity

### 2.1 Literal Geometry Lengths

Write coordinates, dimensions, radii, offsets, and `stroke-width` as finite unitless decimals in `viewBox` units via direct XML attributes (`≥ 0` for sizes/radii). Inline `style` geometry details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §2.1.

### 2.2 Group Opacity Compatibility

Prefer per-element `fill-opacity` / `stroke-opacity` / `opacity`; `<g opacity>` stays accepted (`Approximate`, multiplied into descendants).

---

## 3. Canvas Format Quick Reference

Use the locked `viewBox="0 0 W H"` from [`canvas-formats.md`](canvas-formats.md) (Quick Mode establishes it on P01); all pages share the exact `viewBox`, optional root `width`/`height` never override it, and root `<svg>` transforms are forbidden (`1 SVG px = 9,525 EMU`).

---

## 4. Page Contract, Text Editability & Grouping

### 4.0 Complete Page-Design Contract

Every `svg_output/<slide>.svg` contains every visible element intended for that slide (external image/icon references allowed). Materialize Generate declarations per [`executor-base.md`](./executor-base.md) §3. Templates and locks never inject unseen elements at export. Only `data-pptx-native-authority="json"` treats inline JSON as authoritative over its approximate SVG preview. Notes, animations, transitions, and audio keep separate artifacts.

### 4.1 Semantic Markers & Font Portability

- Flat pages set root `data-pptx-page-role` and omit Master/Layout/layer/placeholder markers; structured pages carry root identity, layer atoms, and slots and omit `data-pptx-page-role` ([`semantic-svg.md`](./semantic-svg.md)).
- **Font portability**: resolve an explicit user/template target first, otherwise Windows PowerPoint in the deck's language; never pick PPTX faces from the authoring host (`@font-face` forbidden in saved SVGs). Curated OFL-1.1 faces ([`typography.md`](./typography.md)) cache outside Git and auto-embed as EOT v2.1 subsets (`--font-embed subset`, default); Office-safe and Office 365 cloud faces export verbatim; platform or brand faces require target confirmation ([`plan-core.md`](plan-core.md) §6.2).
- **Icons**: `<use data-icon="library/name">` per [`../templates/icons/README.md`](../templates/icons/README.md).

### 4.2 Editable Text Frames, Background Promotion & Leading

- **One editable paragraph frame** — Keep each paragraph in one `<text>`. Continuation lines use direct-child `<tspan>` elements repeating the parent `x` with positive relative `dy`. Keep the first line as direct text, or start it with a same-`x` `<tspan dy="0">` when it contains inline runs. Inline emphasis stays non-positional.
- **Leading** — Use positive relative `dy` for line spacing, never CSS `line-height`. Set titles tighter than prose and allow extra space for stacked marks or a more open reading rhythm.
- **Native background promotion (flat mode)**: make the first visual element a direct full-canvas `<rect>` with solid, gradient, or preset-pattern fill (no transform, filter, clip, rounding, or stroke) → compiles to Slide `p:bg`.

### 4.3 Element Grouping (Mandatory)

- **First pass** — Give each Slide-local playback unit a descriptive, page-unique top-level `<g id>`. Separate the title and independently narrated steps, even when they overlap. Keep each unit’s labels, marks and supporting connectors together. Nested edit groups need no bounds and create no playback step.
- **Bounds** — Every root group, including static framing, requires positive root-coordinate `data-pptx-bounds="x y width height"`. Standalone compact helper presets instead use `data-pptx-frame` without bounds. Static root primitives (background, scrim, decoration) with unique `id` and `data-pptx-role` need no wrapper.
- **Graphic overlap and text safety** — Root group bounds may overlap freely. Avoid cross-module text collisions and severe same-module collisions. Header, footer and page-number text counts. Other structural roles, structured slots, unchanged mirror geometry and staged Morph endpoints retain collision exemptions. Visible text must fit both its module and the root `viewBox`. Only wholly off-canvas Morph endpoints may set `data-pptx-morph-staging="true"`. Their own module bounds still apply. See [`svg-contract.md`](../scripts/docs/svg-contract.md) §4 for tolerances.
- **Forbidden**: one giant `<g>` wrapping the whole slide, ungrouped raw Slide-local atoms, one root `<g>` per individual text line/icon, or anonymous root `<g>` elements.

---

## 5. Workflow Authority

Post-processing and export belong to [`generate-pptx.md`](../workflows/generate-pptx.md) Step 7 and [`quick-generate.md`](../workflows/profiles/quick-generate.md).

---

## 6. Shared Legibility & Localization Baseline

Applies whenever no explicit user, template, or locked visual-style rule overrides it:

- **Contrast & legibility** — Keep body contrast ≥ 4.5:1 on the actual background. Never rely on color alone for critical distinctions. Size text for the viewing distance and reflow crowded content.
- **Natural & multilingual wrapping**: break lines at natural phrase boundaries. Unspaced scripts (Thai, Lao, Khmer, Myanmar) break only at chosen word boundaries (never inserting spaces/ZWSP; keep native table cells single-line) and use extra leading alongside stacked-mark scripts (e.g. Vietnamese). Right-to-left lines keep one direction or start and end with RTL letters so preview and PowerPoint order match.
- **Localization**: match digit grouping, decimals, quotation marks, and unit spacing consistently to the deck's content language.
