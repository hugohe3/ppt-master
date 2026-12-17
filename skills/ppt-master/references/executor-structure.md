> See [`executor-base.md`](./executor-base.md) for shared authoring and [`executor-chart.md`](./executor-chart.md) / [`executor-table.md`](./executor-table.md) for other information models.

# Executor Shape Composition Grammar

Runtime grammar for Slide-local qualitative relationships built from native editable shapes (not a diagram catalog and unrelated to `pptx_structure.mode: structured`). Loaded in the Executor bundle; apply alongside [`topology-assembly.md`](./topology-assembly.md) whenever spatial geometry carries `Relationships` (`topology=yes`, decided jointly with composition under [`executor-base.md`](./executor-base.md) §2.2).

- **No Structure catalog**: never look up `structure/<key>`; derive geometry from content, §IX `Relationships`, and the active visual system.
- **Model boundary**: value-driven geometry (including date/duration Gantt bars) routes to `executor-chart.md`; row × column grids route to `executor-table.md`.

## 1. Relationship Atoms

Resolve topology from active atoms **before** choosing contours:

| Atom | Meaning | Visual encoding | Topology variables |
|---|---|---|---|
| `order` | Sequence, progression, rank | Position, numbering, direction, shared path | Open/closed; straight/bent/stepped/switchback/coiled; rising/falling/level; turns & milestones |
| `link` | Dependency, exchange, influence | Proximity/alignment when obvious, else edge | Direct, hub, chain, split, merge, exchange, feedback — fewest needed edges |
| `parent` | Governance, decomposition | Branching, indentation, nesting, scale | Root, depth, sibling fan-out and weight |
| `membership` | Group, lane, stage, region | Containment, shared field, band, repetition | Enclose, band, lane, cluster, nest; content sets occupancy |
| `contrast` | Peers, options, before/after | Shared baseline, opposing/parallel fields | Semantic axes/baselines, counterweight, divergence, state boundary |
| `overlap` | Shared subset or duty | Intersecting regions + clear common area | Paired/chained/layered intersections with legible owners and common area |

When multiple atoms combine, decide how their topologies interact (shared field, nesting, parallel runs, orthogonal overlay, or intersection) preserving each atom's ownership and reading direction. Never invent equal shapes, mirroring, radial symmetry, or closure solely for balance.

## 2. Shape Roles and Operations

- **Roles**: `field` (operating region) · `node` (semantic unit/stop/junction) · `spine` (directional scaffold) · `edge` (needed semantic connector) · `label` (attached copy/evidence) · `garnish` (removable accent).
- **Operations**: `repeat` (matching peers) · `arrange` (order/alignment/rank) · `transform` (meaningful scale/rotation/fill/port change) · `connect` (edge when layout alone is insufficient) · `region` (partition/contain/intersect) · `attach` (bind labels/evidence).
- **Construction gate**: decide per role whether direct/implicit content or drawn geometry serves best; materialize every drawn shape via [`native-shape-authoring.md`](./native-shape-authoring.md) §§1–2.1 (exact native primitive/preset → compound siblings → Boolean → necessary freeform). For dense `sequence` (`horizontal`/`vertical`/`switchback`/interlocking `chevron` or `homePlate`), `swimlane`, `cycle`, `quadrant`, `pyramid`, or asymmetric `hierarchy` / branch-and-merge topologies, Executor may optionally solve exact text-driven coordinates and ports via `diagram_fragment_svg.py` ([`executor-base.md`](./executor-base.md) Page Expression Core) and insert the returned `<g>` fragment cleanly into the hand-authored page.
- **Schematic mechanism diagrams (sparingly)**: draw a minimalist native editable vector diagram only when a page explains an invisible mechanism that photography cannot show directly (such as airflow/ventilation, structural force paths, internal section circulation, or optical/signal flow) — never redraw an already-visible exterior silhouette as a crude sketch, never repeat a diagram box across peer slides by habit (typically 0–2 well-earned diagrams per deck), and never print internal authoring terms on the slide. Author inline as a grouped `<g>` of clean native primitives (`<path>` / `<line>` / `<rect>` / `<circle>` / `<polygon>`) with restrained strokes, dashed axes, and minimal fills, or reference an already-prepared `<project>/icons/custom/<name>.svg` (`data-icon-style="preserve-color"`; see [`executor-base.md`](./executor-base.md) §4). Every element exports as native PowerPoint geometry (`<a:custGeom>` / `<a:prstGeom>`) and complements — never replaces — 187 Office presets, Boolean contours, and subject-matched non-rectangular image clips (`M1`).

## 3. Construction Order

Build strictly in order: **`spine` → `nodes` → `connectors` → `labels` → `garnish`** — establish topology and contacts before styling, palette, or containers. When units share a parent silhouette, radial hub, or cut seam, lock the shared contour, contact geometry, gap/cutout, and z-order before placing copy or garnish.
- `spine`: clear entry, direction, and path bends/cycles.
- `nodes`: clear home and visual weight per unit.
- `connectors`: draw edges only for links alignment/containment cannot carry.
- `labels`: unambiguously attached to their owner with clear descending text hierarchy.
- `garnish`: removing it leaves all meaning intact.

## 4. Validation

Verify before leaving the page: (1) every authoritative atom is visible and none invented; (2) reading path and endpoint are unambiguous; (3) nodes/edges have clear duties and labels attach unmistakably; (4) removing color/effects/garnish still communicates the relationship; (5) all qualifiers and values survive intact.
