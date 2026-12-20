# Renderings — Index

A **rendering** is a deck-wide medium and visual-treatment family: mark/edge quality, surface texture, depth, material, and lighting mood. Lock one rendering per deck so every AI image belongs to the same series, while leaving camera angle, framing, focal scale, and composition to each image's own job.

> **HEX values are not in renderings.** Rendering describes how the image is drawn. The new flow starts from the deck's core color anchors in `spec_lock.md colors` and interprets them with the Design Spec/image context; it does not ask for or author a separate image palette. See [`image-generator.md`](../image-generator.md) §2.

> **Core deck identity has precedence.** Any sample HEX inside an individual rendering file is illustrative legacy prose. Prompt assembly replaces identity roles with the current deck anchors, then may derive coherent tints, light/shadow transitions, material colors, and atmospheric hues from the rendering and image context. Do not replace the deck identity with an unrelated palette. When one derived tone becomes a reusable semantic role across images/pages, promote it to a named lock row.

---

## 1. Catalog (20 renderings)

Each rendering keeps its own authoritative file with: a concise 30–50-word medium & material anchor, line / texture / depth notes, deck HEX usage, and a clean example prompt. Read this index alone while choosing a direction. Only after a preset or custom bases are fixed may the active role read the selected sibling files: one file for a preset, every exact `image_rendering_references` file for a catalog-based custom, and none for a novel custom. Never glob the directory or read an unselected sibling. Whether AI imagery is recommended remains a separate source decision; Image_Generator follows the same selected-only rule.

### 1.1 Modern / commercial

| Rendering | Medium & visual character |
|---|---|
| [`vector-illustration`](./vector-illustration.md) | Clean flat vector art with crisp outlines and solid fills |
| [`flat`](./flat.md) | Bold modern geometric silhouettes and clean color zones |
| [`minimalist-swiss`](./minimalist-swiss.md) | Bauhaus / Swiss geometric austerity and crisp 2D color planes |
| [`glassmorphism`](./glassmorphism.md) | Translucent frosted-glass panels with refractive edge light |
| [`3d-isometric`](./3d-isometric.md) | True 30°/30°/30° orthographic isometric volumes with tonal shading |
| [`digital-dashboard`](./digital-dashboard.md) | Clean UI surfaces and stylized data-interface forms |
| [`corporate-photo`](./corporate-photo.md) | Authentic editorial photography with palette-matched color grading |
| [`blueprint`](./blueprint.md) | Crisp technical schematic linework and engineering precision |
| [`editorial`](./editorial.md) | Refined magazine illustration with confident ink/gouache poise and restrained palette |

### 1.2 Hand-drawn / tactile

| Rendering | Medium & visual character |
|---|---|
| [`sketch-notes`](./sketch-notes.md) | Warm paper, hand-drawn ink lines, soft pastel washes |
| [`ink-notes`](./ink-notes.md) | Crisp light paper, confident dark ink, sparse semantic accents |
| [`chalkboard`](./chalkboard.md) | Dark slate surface with dry powdery chalk strokes |
| [`paper-cut`](./paper-cut.md) | Layered matte construction paper with scissor-cut edges and tactile depth |

### 1.3 Narrative / atmospheric

| Rendering | Medium & visual character |
|---|---|
| [`watercolor`](./watercolor.md) | Painterly pigment washes, soft edges, wet-on-wet color bleeding |
| [`warm-scene`](./warm-scene.md) | Golden-hour cinematic illustration with directional light and atmospheric depth |
| [`screen-print`](./screen-print.md) | Bold silkscreen poster art with flat ink blocks, halftone, and slight misregistration |
| [`vintage-poster`](./vintage-poster.md) | Mid-century printed poster art with warm grain and stylized silhouettes |

### 1.4 Specialty

| Rendering | Medium & visual character |
|---|---|
| [`fantasy-animation`](./fantasy-animation.md) | Hand-painted storybook animation warmth and atmospheric softness |
| [`pixel-art`](./pixel-art.md) | Crisp 8-bit / 16-bit pixel grid with limited retro palette |
| [`nature`](./nature.md) | Organic botanical illustration with tactile natural textures |

### 1.5 Editable `custom` projection

Every coordinated Stage-2 direction carries one complete `rendering: custom` candidate even when `recommend.image_usage` does not include `ai`. The UI keeps rendering controls hidden until the current source selection includes AI, then exposes the three already-authored project candidates without another backend recommendation. `custom` is not constrained by its relationship to the catalog: it may use catalog material in any way or none, including carrying one fitting preset treatment unchanged. The three complete directions are plainly different designs, but no single component is required to carry that difference: rendering treatments and bases may coincide when other components express it, while a different name, note, or reference count alone is never a difference. The 20 fixed renderings remain lower-level single-select alternatives. A template-backed proposal must honor inherited identity and the confirmed template-application plan.

**Hard rule — `rendering_behavior` prose**:

| Rule | Value |
|---|---|
| Length | 1–3 crisp sentences (~30–50 words) |
| Axes covered | medium / mark quality / texture / depth / material / lighting mood (never slide-layout metaphors or per-image camera prescriptions) |
| Catalog basis | Only the ids actually used, each owning a distinct contribution (selection per [`strategist.md`](../strategist.md) §d or [`quick-generate.md`](../../workflows/profiles/quick-generate.md) §2) |

```yaml
- image_rendering: custom
- image_rendering_behavior: "Hand-screened silkscreen print on warm matte paper — flat ink fields with tactile halftone dot transitions, crisp stencil-cut silhouettes, subtle layer misregistration, and restrained print grain."
```

Candidate authoring, the three-per-direction rule, and `image_rendering_references` projection are owned by [`strategist-image.md`](../strategist-image.md) §2.

---

## 2. Selection Boundary

**Reference — not a constraint**: Resolve the intended image jobs and visual
style before choosing. Compare every catalog row through the image's required
line quality, texture, depth, material, mood, documentary identity, and role in
the page. A topic or industry keyword never selects the deck-wide rendering or
turns a named real-world subject into an AI row. A paired visual-style
rendering is one coherence candidate, not a default answer. When no preset
describes the intended treatment, use `custom` per §1.5.

| Decision dimension | Evidence to compare |
|---|---|
| Subject identity | Documentary likeness, invented expression, metaphor, atmosphere, or abstract structure |
| Mark language | Photographic detail, vector edges, hand-drawn line, halftone, pixel grid, or material contour |
| Depth and material | Flat fields, layered paper, glass, isometric volume, wash, grain, or natural light |
| Page role | Full composition, local illustration, reusable transparent element, or supporting visual cue |
| Deck coherence | Fit with the resolved visual system and color roles without replacing the page's actual communication job |

---

## 3. How to use

1. Read the resolved visual system and the deck's intended AI image jobs.
2. Compare the complete catalog and choose the strongest whole-deck fit, or use a warranted `custom` treatment.
3. For a preset, read `image-renderings/<chosen>.md`. For `custom`, read every file named in `image_rendering_references`: apply one basis under the confirmed behavior, or synthesize several by their stated contributions. With no references, use the behavior directly. Apply the result when assembling prompts per [`image-generator.md`](../image-generator.md) §4.

**Lock medium & color discipline for the whole deck.** Keep the 30–50-word medium/material anchor consistent across images while letting camera angle, lighting, and framing follow each image's own job.
