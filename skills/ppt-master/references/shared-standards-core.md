# Shared SVG Core Standards

Mandatory PowerPoint-physics and SVG contract for every SVG-authoring route. Machine-enforced grammar, accepted-but-warned spellings, and importer details live in [`svg-contract.md`](../scripts/docs/svg-contract.md); this file keeps the canonical authoring form and boundaries tools cannot enforce.

**Conditional module routing**: Default and Quick Generate load modules via [`executor-base.md`](./executor-base.md). Other SVG routes (Create Template, Edit Native PPTX) load [`svg-effects.md`](./svg-effects.md) for advanced paint, effects, crop wrappers, transforms, or curves, [`native-data-interface.md`](./native-data-interface.md) for preset patterns or native chart/table metadata, and [`pptx-structure-interface.md`](./pptx-structure-interface.md) for Master/Layout/slot authoring.

**Fidelity labels**: `Native-stable` (exact DrawingML property/object), `Native-normalized` (editable DrawingML normalized to freeform/runs/simplified effect), `Approximate` (visual approximation; verify output), `Bake-required` (pre-render as PNG or rebuild with supported geometry).

**Hard rule — fail-closed authoring**: `svg_output/` and template SVGs may use only properties and conditional contracts defined here or in a triggered module. `svg_quality_checker.py` and `svg_to_pptx.py` share one validator.

---

## 1. Required Foundation, Forbidden Features, and Conditional Interfaces

### 1.0 Strict XML & Allowed Styling

- **Typography & symbols** (`—`, `–`, `©`, `®`, `→`, `·`, NBSP, CJK punctuation, emoji): write **raw Unicode characters** directly — never HTML named entities (`&mdash;`, `&nbsp;`, `&rarr;`, etc.).
- **XML reserved characters** (`&`, `<`, `>`, `"`, `'`): escape with XML entities only (`&amp;`, `&lt;`, `&gt;`, `&quot;`, `&apos;`).
- **Globally forbidden**: `mask`, `<style>`, `class`, external CSS, `<foreignObject>`, `textPath`, `@font-face`, `<animate*>` / `<set>`, `<script>` / event attributes, `<iframe>`.
- **Inline `style` allowlist**: paint/line (`fill`, `stroke`, `stroke-width`, `stroke-dasharray`, `stroke-linecap`, `stroke-linejoin`, `stroke-miterlimit`, `fill-opacity`, `stroke-opacity`, `vector-effect`), text (`font-family`, `font-size`, `font-weight`, `font-style`, `text-anchor`, `letter-spacing`, `text-decoration`), alpha/defs (`opacity`, `stop-color`, `stop-opacity`, `flood-color`, `flood-opacity`), supported geometry lengths (§2.1), and preview-only `shape-rendering`. Write `filter`, `clip-path`, `marker-start`/`marker-end`, and `<tspan baseline-shift="super|sub">` as direct XML attributes, never inline `style`.
- **Ordinary paint & text**: solid paint uses uppercase `#RRGGBB`; `fill`/`stroke` may use `none` or local `url(#id)`. Text uses non-empty `font-family`, unitless positive `font-size`, `font-weight` (`normal` / `bold` / integer hundred), `font-style` (`normal` / `italic`), and `text-anchor` (`start` / `middle` / `end` on `<svg>`, `<g>`, or `<text>`, never `<tspan>`). Put shared typography on root `<svg>` (never root paint/effects) and shared group styles on the nearest `<g>`.

### 1.1 Line-end Markers (Conditional)

`marker-start` / `marker-end` on `<line>` and `<path>` reference one local `<defs><marker orient="auto|auto-start-reverse">` with a single DrawingML end child: 3-vertex closed triangle, 4-vertex concave stealth polygon, open 3-vertex arrow path (`fill="none"` + matching stroke), 4-vertex convex diamond, or `<circle>`/`<ellipse>`. Details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.1.

### 1.2 Image Clipping (Conditional)

`clip-path` maps natively only on `<image>`: one local `<defs><clipPath>` containing one `<circle>`, `<ellipse>`, `<rect>` (optional `rx`/`ry`), `<path>`, or `<polygon>`, with no `clip-rule`/`fill-rule` or child `transform`. Full-frame `circle`/`ellipse`/`rect` clips map to native `ellipse`/`roundRect` presets; partial, offset, or non-uniform primitive clips and all `<path>`/`<polygon>` clips map to native `a:custGeom`. Pair ordinary clipped images with `preserveAspectRatio="xMidYMid slice"` (or match the frame to the image's natural ratio) so PowerPoint never stretches the photo. For nested crop wrappers follow [`svg-effects.md`](./svg-effects.md) §6.5. Never apply `clip-path` to shapes, groups, or text. Details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.2.

### 1.3 Static Same-Document `<use>` (Conditional)

Reference local `<symbol>` (finite positive `viewBox`, instance `width`/`height`) or local primitive/`<g>`/`<text>`/`<image>` via `href="#id"`. Export clones referenced primitives into each instance (PowerPoint keeps no symbol graph) and forbids layer, placeholder, or chart/table metadata inside reused subtrees. Details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.3.

### 1.4 Imported Native PowerPoint Shapes (Conditional)

`pptx_to_svg.py` emits rendering-neutral metadata (`data-pptx-object`, `data-pptx-prst`, `data-pptx-frame`, `data-pptx-av-*`, etc.) for lossless import, mirror, and roundtrip routes only; never author these import/canonical attributes by hand (for inline `data-pptx-preset` shorthands prior to `expand`, see [`native-shape-authoring.md`](./native-shape-authoring.md) §1). Details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.4.

### 1.5 Authored Native PowerPoint Presets (Conditional)

Generate compact atomic `<g data-pptx-authoring="preset">` fragments exclusively via `preset_shape_svg.py` (inline `data-pptx-preset` + `expand`, or `render` / `render-batch` per [`native-shape-authoring.md`](./native-shape-authoring.md) §1). Accepts `none`, six-digit solid HEX, or local `url(#id)` paint references (gradients/patterns for fill; solid/gradient for stroke), optional opacity, `stroke-width`, strict project `stroke-dasharray`, cap, join, and one shape-only `--filter-id`. Never hand-write or hand-edit canonical metadata or registry paths — re-expand or rerun the helper on any change. Keep text outside the atomic fragment. Details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.5.

---

## 2. Geometry Lengths & Group Opacity

### 2.1 Literal Geometry Lengths

Use XML attributes as the standard form. Write coordinates, dimensions, radii, offsets, and `stroke-width` as finite unitless decimals in `viewBox` units. Keep sizes and radii non-negative. Inline `style` geometry on `<rect>`, `<circle>`, `<ellipse>`, `<image>`, `<svg>`, and `<use>` requires `px` for non-zero lengths. Keep `<line>` endpoints (`x1`, `y1`, `x2`, `y2`) in XML attributes. See [`svg-contract.md`](../scripts/docs/svg-contract.md) §2.1.

### 2.2 Group Opacity Compatibility

Prefer per-element `fill-opacity` / `stroke-opacity` / `opacity`; `<g opacity>` stays accepted (`Approximate`, multiplied into descendants).

---

## 3. Canvas Format Quick Reference

Use the locked `viewBox="0 0 W H"` from [`canvas-formats.md`](canvas-formats.md) (Quick establishes it on P01); all pages share the exact `viewBox`, optional root `width`/`height` never override it, and root `<svg>` transforms are forbidden (`1 SVG px = 9,525 EMU`).

---

## 4. Page Contract, Text Editability & Grouping

### 4.0 Complete Page-Design Contract

Every `svg_output/<slide>.svg` contains every visible element intended for that slide (external image/icon references allowed). Templates and locks never inject unseen elements at export. Only `data-pptx-native-authority="json"` treats inline JSON as authoritative over its approximate SVG preview. Notes, animations, transitions, and audio keep separate artifacts.

### 4.1 Semantic Markers & Font Portability

- Flat pages set root `data-pptx-page-role` and omit Master/Layout/layer/placeholder markers; structured pages carry root identity, layer atoms, and slots and omit `data-pptx-page-role` ([`semantic-svg.md`](./semantic-svg.md)).
- **Font portability**: resolve an explicit user/template delivery target first, otherwise Windows Microsoft PowerPoint in the deck's language. Exported Latin/CJK faces must exist on that target — never select PPTX faces from the authoring host (`@font-face` forbidden; choice belongs to [`plan-core.md`](plan-core.md) §6.2).
- **Icons**: `<use data-icon="library/name">` per [`../templates/icons/README.md`](../templates/icons/README.md).

### 4.2 Editable Text Frames, Background Promotion & Leading

- **One editable paragraph frame** — Keep each paragraph in one `<text>`. Continuation lines use direct-child `<tspan>` elements repeating the parent `x` with positive relative `dy`. Keep the first line as direct text, or start it with a same-`x` `<tspan dy="0">` when it contains inline runs. Inline emphasis stays non-positional.
- **Leading starting ranges** (author as positive relative `dy`, never CSS `line-height`): multiline titles `1.2–1.3×`, dense body `1.4–1.5×`, ordinary body `1.5–1.6×`, breathing body `1.6–2.0×`.
- **Native background promotion (flat mode)**: make the first visual element a direct full-canvas `<rect>` with solid, gradient, or preset-pattern fill (no transform, filter, clip, rounding, or stroke) → compiles to Slide `p:bg`.

### 4.3 Element Grouping (Mandatory)

- Wrap each logical Slide-local body unit in one descriptive, page-unique top-level `<g id>` with positive root-coordinate `data-pptx-bounds="x y width height"` (including the page title as its own `<g id>`). Standalone compact helper-authored presets stay top-level with `data-pptx-frame` and no bounds. Direct root static framing primitives (background image, full-canvas scrim, free-floating decoration) with a unique `id` and `data-pptx-role` need not wrap in `<g>` — however, **once wrapped in a root `<g>`, every root `<g>` (including `header`, `footer`, `decoration`, `page-number`) MUST declare `data-pptx-bounds`**. Nested edit groups need no bounds and create no animation step.
- **Graphic overlap and text safety** — Root group bounds may overlap freely. Avoid cross-module text collisions and severe same-module collisions. Structural roles, structured slots, unchanged mirror geometry, and staged Morph endpoints have collision exemptions only. Visible text must fit both its module and the root `viewBox`. Only wholly off-canvas Morph endpoints may set `data-pptx-morph-staging="true"`. Their own module bounds still apply. See [`svg-contract.md`](../scripts/docs/svg-contract.md) §4 for tolerances.
- **Forbidden**: one giant `<g>` wrapping the whole slide, ungrouped raw Slide-local atoms, one root `<g>` per individual text line/icon, or anonymous root `<g>` elements.

---

## 5. Workflow Authority

Post-processing and export belong to [`generate-pptx.md`](../workflows/generate-pptx.md) Step 7 and [`quick-generate.md`](../workflows/profiles/quick-generate.md).

---

## 6. Shared Legibility & Localization Baseline

Applies whenever no explicit user, template, or locked visual-style rule overrides it:

- **Contrast & legibility**: keep meaning-bearing text clearly legible against its actual background (≥ 4.5:1 for body copy); never rely on color alone for critical distinctions. Size text for the viewing distance without silently miniaturizing core content to cram a box — reflow, restructure, or expand instead.
- **Natural & multilingual wrapping**: break lines at natural phrase boundaries. Unspaced scripts (Thai, Lao, Khmer, Myanmar) break only at chosen word boundaries (never inserting spaces/ZWSP; keep native table cells single-line) and take upper-band leading alongside stacked-mark scripts (e.g. Vietnamese). Right-to-left lines keep one direction or start and end with RTL letters so preview and PowerPoint order match.
- **Localization**: match digit grouping, decimals, quotation marks, and unit spacing consistently to the deck's content language.
- **Open titles & chrome**: treat titles as active elements of each slide's composition rather than automatic fixed top headers; include running headers, footers, or page numbers only when they perform real navigation or attribution.
