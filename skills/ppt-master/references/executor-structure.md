> See [`executor-base.md`](./executor-base.md) for shared authoring and [`executor-chart.md`](./executor-chart.md) / [`executor-table.md`](./executor-table.md) for other information models.

# Executor Shape Composition Grammar

Runtime grammar for Slide-local qualitative relationships built from native editable shapes (not a diagram catalog and unrelated to `pptx_structure.mode: structured`). Consult on demand alongside [`topology-assembly.md`](./topology-assembly.md) whenever spatial geometry carries `Relationships` (`topology=yes`, decided jointly with composition under [`executor-base.md`](./executor-base.md) §1.2).

- **No Structure catalog**: never look up `structure/<key>`; derive geometry from content, `Relationships` in §IX or active context, and the active visual system.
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
- **Construction gate** — Decide per role whether direct content, implicit relationships or drawn geometry serves best. Follow [`executor-base.md`](./executor-base.md) §1.3 for `diagram_fragment_svg.py` and native contours.
- **Mechanism diagrams** — Editable schematics can reveal airflow, structural force paths, circulation or optical flow. Distinguish the relevant forces or paths with legible strokes, dashed axes and selective fills. Keep real subjects recognizable and authoring terms off slides. See [`executor-base.md`](./executor-base.md) §1.3 for drafting, placement or prepared custom icons.

## 3. Construction Order

Plan contacts in reading order, for example **`spine` → `nodes` → `connectors` → `labels` → `garnish`**. Establish topology before styling. When units share a parent silhouette, radial hub, or cut seam, lock the shared contour, contact geometry, gap/cutout, and z-order before placing copy or garnish.
- `spine`: give primary directional scaffolds, cycles and hierarchies solid visual mass (filled block/circular arrows, thick bands, interlocking stages or shaped regions) so the structure reads with weight at presentation scale rather than as a bare wireframe of thin lines (without defaulting to generic rectangular card boxes).
- `nodes`: clear home and visual weight per unit.
- `connectors`: reserve thin edges for secondary links and callouts that alignment, containment or a solid spine cannot carry.
- `labels`: unambiguously attached to their owner with clear descending text hierarchy.
- `garnish`: removing it leaves all meaning intact.

## 4. Validation

Verify before leaving the page: (1) every authoritative atom is visible and none invented; (2) reading path and endpoint are unambiguous; (3) nodes/edges have clear duties and labels attach unmistakably; (4) removing color/effects/garnish still communicates the relationship; (5) all qualifiers and values survive intact.
