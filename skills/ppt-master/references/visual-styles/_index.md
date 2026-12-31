# Visual Styles — Index

A **visual style** is how the deck **looks** — surface temperament, shape character, decoration density, whitespace rhythm, typographic character, and texture / elevation. Resolve **one per deck**; Guided Mode locks it only when restricted. Quick Mode keeps it in context. It anchors cross-page visual identity (polarity, surface tone, typographic pairing, whitespace rhythm, structural coherence) while leaving per-page corner geometry, contours, overlays, and image treatments to Executor.

**Hard rule — capability boundary**: A style governs treatment, visual weight,
density, recurrence, and coherence across native contours, clipping, overlays,
and effects. It never decides carrier eligibility or image source, and never
narrows the complete primitive, Office-preset, independent-composition,
Boolean, necessary-freeform, image-treatment, or overlay authoring vocabulary.
Page purpose selects the carriers and construction; the style makes the chosen
forms belong to one visual system.

> **Palette** — Use the project color roles from Guided restrictions or active context. Styles define how those colors interact, including tints, gradients and material transitions. They supply no fixed HEX palette. See [`image-renderings/_index.md`](../image-renderings/_index.md) for AI images.

---

## 1. Catalog

Each leaf describes shape, typography, color use, texture and elevation. For Guided confirmation see [`strategist.md`](../strategist.md) §1c.

> Choose preset `visual_style` IDs from the first column. “Paired rendering” suggests an image medium. Resolve it separately per [`image-renderings/_index.md`](../image-renderings/_index.md) §3.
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

**Reference — project fit** — Compare all five families against the audience, outcome, delivery context, carriers and later use. Derive ground polarity and texture from the subject and available imagery. A shared subject can support different visual systems as the communication job changes.

| Decision dimension | Evidence to compare |
|---|---|
| Shape and space | Contour language, grid behavior, whitespace, and boundary strength |
| Information texture | Sparse presence, editorial hierarchy, dense evidence, or hand-made expression |
| Carrier integration | How the system accommodates the page's actual photos, illustrations, charts, tables, and native geometry |
| Typography character | The role editable type plays inside the composition, independent of exact font choice |
| Delivery and afterlife | Viewing distance, projection/print behavior, reuse, and expected editing |

**Shape language** — Look for a distinctive edge, opening, angle, contour or layering logic in the material. A system of simple primitives can itself express the identity. Leave exact construction to Executor.

A rendering describes inserted imagery. A visual style also shapes the whole page, as photography does in `photo-editorial`.

---

## 3. Multi-reference synthesis & editable `custom` projection

When no user, brand, template or `inspect-reference` input fixes the style, read **at least 3 relevant `visual-styles/<id>.md` leaves** with **no fixed upper cap**. Explore every relevant reference for the subject and page roles. Read every adopted leaf and give each a complementary role, such as grid, typographic hierarchy, schematic detail or evidence display. Synthesize **one dominant visual system**. Exploration does not require adoption.

For `custom` under [`strategist.md`](../strategist.md) §1c, describe surface, energy, density, whitespace, typographic character, texture and structure. Name only adopted bases. Preserve the capability boundary above and any explicit user, material or template restrictions.

---

## 4. How to use

**Resolution scope**: deck-wide (one style per deck); Executor reads the confirmed preset file or exact custom references. It anchors taste as a
**reference**, not a whitelist. Each §1 `Composition geometry` list is
generative vocabulary, not a finite layout menu; pages may synthesize or
deviate when their communication job calls for it.
