# Visual style: blueprint

Engineering schematic — thin line work on dark blueprint paper, isometric projection, technical-annotation language. Speaks like a drawing hung on a wall, not a marketing slide. For architecture walkthroughs, technical briefings, engineering whitepapers, systems explainers.

---

## 1. Shape & decoration

- Shape language: outline components in thin, uniform strokes with crisp corners. Isometric or axonometric projection can reveal structure.
- Composition geometry: let the schematic be the layout — a full-page annotated drawing as the skeleton with content hung on leader lines; a circular detail blow-up linked to its source; dimension-line brackets framing a hero figure; an isometric exploded stack for structure or sequence; a drawing-sheet title block anchoring one corner.
- Decoration: engineering-drawing vocabulary — dimension lines, leader arrows, component codes, coordinate labels, and an optional wide-spaced, ultra-faint native SVG grid backdrop (avoid dense fine-mesh rasters that compete with labels). Annotation *is* the decoration.
- Whitespace: the grid breathes through; let line work float on the dark field with measured spacing.

## 2. Typography character

- Clean sans for labels and body; monospace for every component name / code / coordinate — mirroring how real technical docs read.
- Small, precise annotation type; wide tracking on coordinate / dimension labels. Restraint over emphasis.

## 3. Using the deck's colors

- Dark paper field; a single line-color carries all the schematic line work (frames, connectors, edges); one spot accent marks the current state / key path / callout — the classic engineering-drawing convention of one highlight color.
- Everything else stays low-key line work. The accent appears at few points, high contrast.

## 4. Texture / elevation

- Flat line work, not material elevation. Depth reads from isometric projection and layered line weights, not shadows. Optional subtle corner vignette / accent glow on the dark paper — keep it faint.

## 5. Paired image-rendering

`blueprint` — one coherence candidate for AI imagery that shares the schematic line-drawing aesthetic; the resolved rendering decision owns the choice.

## 6. Illustration propensity

**supportive** — combine clean engineering schematics with blueprint-rendered AI technical plates or monochrome/duotone-treated real hardware photography (`image_treat.py`) on covers, chapter openers, and physical-system spreads whenever real hardware or depth elevates the drawing beyond flat boxes.
