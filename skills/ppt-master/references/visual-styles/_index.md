# Visual Styles — Index

A **visual style** is how the deck **looks** — surface temperament, shape character, decoration density, whitespace rhythm, typographic character, and texture / elevation. Resolve **one per deck**; Guided Mode locks it only when restricted. Quick Mode keeps it in context. It anchors cross-page visual identity (polarity, surface tone, typographic pairing, whitespace rhythm, structural coherence) while leaving per-page corner geometry, contours, overlays, and image treatments to Executor.

**Hard rule — capability boundary**: A style governs treatment, visual weight,
density, recurrence, and coherence across native contours, clipping, overlays,
and effects. It never decides carrier eligibility or image source, and never
narrows the complete primitive, Office-preset, independent-composition,
Boolean, necessary-freeform, image-treatment, or overlay authoring vocabulary.
Page purpose selects the carriers and construction; the style makes the chosen
forms belong to one visual system.

> **Styles carry NO fixed HEX and define no palette.** In Guided Mode restricted color identity and recurring role behavior live in `design_spec.colors` / `spec_lock.colors` (confirmation `e`); Quick Mode resolves equivalent palette anchors in active context. A visual style describes how those anchors behave in SVG composition and may call for contextual tints, gradients, effects, or material transitions; it does not substitute an unrelated palette. Generated images follow the same anchor model through [`image-renderings/`](../image-renderings/). Independent of [`modes/_index.md`](../modes/_index.md).

---

## 1. Catalog

Each style keeps its own authoritative file (shape & decoration, typography character, color-usage discipline without HEX, texture / elevation, paired rendering). Opt-in loading in Guided Mode confirmation is owned by [`strategist.md`](../strategist.md) §c; selective on-demand absorption for free design is owned by [`quick-generate.md`](../../workflows/profiles/quick-generate.md) §2 and [`generate-pptx.md`](../../workflows/generate-pptx.md) Step 6. The catalog mirrors [`image-renderings`](../image-renderings/_index.md): "Paired rendering" names the illustration family that shares its aesthetic.

> The **`visual_style` value is only ever a first-column `id`** (`swiss-minimal`, `editorial`, …). The "Paired rendering" column lists **image-rendering** names (`flat`, `minimalist-swiss`, `digital-dashboard`, …) — never treat one of those as the `visual_style`. Guided Mode records rendering under confirmation h; Quick Mode keeps the selected rendering only in active context and any required image manifest.
>
> The **`Illus.`** column describes illustration's role only after the resource-need review selects illustration — `core` (illustration may lead the look), `supportive` (illustration may share the composition), or `sparse` (illustration stays selective so the style's lead visual remains clear). It tunes selected illustration's centrality and recurrence; it never recommends adding illustration, selects an AI source or image row, or narrows eligible page types, element scale, or carrier combinations. An explicit user request to use / skip illustrations overrides it either way, and `image_usage: none` always writes no illustration rows. Full per-style rule in each file's §6.
>
> **Typography character applies to editable native text.** Decorative
> lettering is a separate carrier decision; a selected style informs its
> treatment, never its eligibility.

### 1.1 Corporate / product

| Visual style | Character | Paired rendering | Illus. |
|---|---|---|---|
| [`swiss-minimal`](./swiss-minimal.md) | Grid-locked, sharp, aggressive whitespace, near-zero ornament | `minimalist-swiss` | sparse |
| [`soft-rounded`](./soft-rounded.md) | Rounded cards, gentle elevation, approachable | `flat` | supportive |
| [`glassmorphism`](./glassmorphism.md) | Translucent glass panels, gradient light, floating depth | `glassmorphism` | sparse |
| [`dark-tech`](./dark-tech.md) | Dark canvas, glow accents, geometric precision | `digital-dashboard` | sparse |
| [`blueprint`](./blueprint.md) | Schematic line work on dark paper, isometric, annotated | `blueprint` | supportive |

### 1.2 Editorial / publication

| Visual style | Character | Paired rendering | Illus. |
|---|---|---|---|
| [`editorial`](./editorial.md) | Magazine hierarchy, rules & columns, serif/sans interplay | `editorial` | supportive |
| [`photo-editorial`](./photo-editorial.md) | Full-bleed photography dominates, text points & captions | `corporate-photo` | sparse |
| [`data-journalism`](./data-journalism.md) | Multi-column micro-charts, sidebars, source lines, dense | `editorial` | sparse |
| [`brutalist`](./brutalist.md) | Newsprint density, ruled boxes, raw structure, flat | `screen-print` / `editorial` | supportive |

### 1.3 Expressive / print

| Visual style | Character | Paired rendering | Illus. |
|---|---|---|---|
| [`memphis`](./memphis.md) | Clashing color blocks, geometric confetti, bold outlines | `flat` | core |
| [`zine`](./zine.md) | Riso misregistration, halftone, limited palette, print grit | `screen-print` | core |
| [`vintage-poster`](./vintage-poster.md) | Mid-century flat blocks, halftone, retro-geometric warmth | `vintage-poster` | core |
| [`paper-cut`](./paper-cut.md) | Layered cut-paper sheets, soft inter-layer shadow, tactile | `paper-cut` | core |

### 1.4 Hand-drawn / brush

| Visual style | Character | Paired rendering | Illus. |
|---|---|---|---|
| [`sketch-notes`](./sketch-notes.md) | Warm paper, doodle line work, soft pastel blocks | `sketch-notes` | core |
| [`ink-notes`](./ink-notes.md) | Pale field, black hand-ink, sparse semantic accent | `ink-notes` | supportive |
| [`chalkboard`](./chalkboard.md) | Dark slate, chalk strokes, powdery pastel accents | `chalkboard` | core |
| [`ink-wash`](./ink-wash.md) | Rice-paper whitespace, brush marks, seal accent, still | `ink-notes` / `watercolor` | supportive |

### 1.5 Specialty

| Visual style | Character | Paired rendering | Illus. |
|---|---|---|---|
| [`pixel-art`](./pixel-art.md) | Strict pixel grid, blocky forms, limited palette, flat | `pixel-art` | core |

---

## 2. Selection Boundary

**Reference — not a constraint (anti-homogenization owner)**: Resolve the audience task, outcome, delivery
context, required carriers, and artifact afterlife before choosing. Compare the
complete catalog's character, composition language, density, typography, and
texture with the project as a whole — **actively match ground polarity and visual family across all five families** (deep dark-ground `dark-tech`/`blueprint` with chamfered frames for aerospace/hardware/cyber/engineering; crisp `#FFFFFF` architectural `swiss-minimal` for sharp quantitative theses; approachable `soft-rounded`/`chalkboard`/`sketch-notes` for classroom courseware and explainers; atmospheric `photo-editorial`/`glassmorphism` or expressive craft/print `ink-wash`/`paper-cut`/`vintage-poster`/`brutalist`/`memphis` for brand, product, and cultural stories) rather than collapsing different genres into one recurring `#F6F3EB` warm-beige newsprint + teal/orange reflex. A topic, industry, or style keyword never
selects a row; the same subject may support different visual systems when its
communication job changes.

| Decision dimension | Evidence to compare |
|---|---|
| Shape and space | Contour language, grid behavior, whitespace, and boundary strength |
| Information texture | Sparse presence, editorial hierarchy, dense evidence, or hand-made expression |
| Carrier integration | How the system accommodates the page's actual photos, illustrations, charts, tables, and native geometry |
| Typography character | The role editable type plays inside the composition, independent of exact font choice |
| Delivery and afterlife | Viewing distance, projection/print behavior, reuse, and expected editing |

**Default — derive shape language from project fit (may override when a generic
primitive system is itself the clearest identity or communication choice)**:
Before settling on lines, rectangles, circles, or ellipses as the deck's main
shape language, test whether the source material, identity, or communication
job offers a more specific edge, corner, opening, angle, contour, or layering
logic. Retain a primitive-led result when it deliberately fits; do not select
an exact authoring preset here.

> When the deck has AI images, the "Paired rendering" column exposes an
> aesthetically related option. It does not select the rendering or create an
> AI image job; compare it with the actual image roles before using it.
>
> Not every image-rendering becomes its own visual style. A rendering earns a layout twin only when it defines a whole-page layout language (shape, whitespace, composition, texture) — not merely how an inserted image looks. Purely atmospheric renderings (`nature`, `warm-scene`, `fantasy-animation`) stay imagery-only: they pair with whichever layout style fits rather than being one. (Note the distinction `photo-editorial` draws: photography as a *rendering* is image-look, but photo-*led composition* is a real layout language — so the style exists, paired with `corporate-photo`.)

---

## 3. Multi-reference synthesis & editable `custom` projection

When combining a lead style with 1 complementary reference (or a rare 3rd with a genuinely separate job), assign each reference a concrete design role (e.g., `data-journalism` for evidence/micro-charts, `blueprint` for technical schematics, `swiss-minimal` for numeral scale and whitespace) and synthesize **one dominant visual system** — never average references into a bland generic corporate lowest common denominator.

When a user or template restricts visual style under [`strategist.md`](../strategist.md) §c, author concise `custom` aesthetic guidance — surface temperament, composition energy, density, whitespace rhythm, typography character, texture, and structural coherence — never generic filler ("modern/clean/minimal"), avoidance lists, per-page corner-radius/shadow/clipping/overlay bans outside the capability boundary above (prohibitions belong only to explicit user, material, or template constraints), naming only catalog bases actually referenced. Quick Mode and unrestricted Guided Mode synthesize in active context under [`quick-generate.md`](../../workflows/profiles/quick-generate.md) §2 / [`generate-pptx.md`](../../workflows/generate-pptx.md) Step 6 without writing unrequested locks.

---

## 4. How to use

**Resolution scope**: deck-wide (one style per deck); Executor reads the confirmed preset file or exact custom references. It anchors taste as a
**reference**, not a whitelist. Each §1 `Composition geometry` list is
generative vocabulary, not a finite layout menu; pages may synthesize or
deviate when their communication job calls for it.
