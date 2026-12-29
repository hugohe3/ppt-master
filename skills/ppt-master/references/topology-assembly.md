> See [`executor-structure.md`](./executor-structure.md) §1 for relationship → topology and [`native-shape-authoring.md`](./native-shape-authoring.md) §§1–2.1 for contour selection and materialization.

# Topology Assembly Reference

Generative guide for turning a resolved qualitative topology into cleanly registered native-shape components before assigning coordinates. Consult on demand alongside `executor-structure.md` on `topology=yes` pages.

- **Two-step assembly test**: (1) split every piece that needs independent editing, paint, contour identity, movement, animation, or reuse; (2) select the minimal native construction (purposeful contour siblings, seamed/overlapping shapes, shared dividers, or Boolean `fragment` regions) that makes the relationship unmistakable from geometry without relying on body prose alone.
- **Registration closure**: align every contact, seam, shared datum/center/taper, nesting margin, and full-crossing cutter so individual shapes read as one unified construct.
- **Semantic counts only**: derive piece counts, extents, taper, and gaps purely from actual units and meaning (never copy a pattern below mechanically or force equal sizes/symmetry). Value-driven geometry stays Chart; row×column facts stay Table.

## 1. `order`

- **Directional stages**: `chevron` siblings with tips nested cleanly into the next notch for continuous handoff, or clear gap for a semantic pause/reset; body widths follow content weight.
- **Wrap / return path**: `rightArrow` (forward), `leftArrow` (return), `downArrow` (turn), `roundRect` (independent stops) on parallel baselines, with turn entries/exits aligned to run ends.
- **Cycle with independent stages**: concentric `circularArrow` (or `leftCircularArrow`) siblings sharing one square frame with offset `adj4`/`adj3` spans and tip clearance when directional flow drives the loop (e.g. a flywheel); concentric `blockArc` siblings sharing one center and inner/outer radii for non-directional segmented rings (gap = reset); one `circularArrow` for a single indivisible loop.

## 2. `link`

- **Split / merge**: `roundRect` sources/targets + `line` edges + optional `ellipse` junction (only when independently editable/animatable); edges terminate cleanly on boundaries, non-joining crossings stay visibly distinct.
- **Two-way exchange**: one `leftRightArrow` for a single unified exchange, or parallel `rightArrow` + `leftArrow` siblings on separate ports when directions need distinct paint/animation.

## 3. `parent`

- **Nested enclosure**: `ellipse` siblings (never unioned), each child fully inside its immediate parent with clear nesting margin and disjoint sibling interiors unless `overlap` is active.
- **Indented decomposition**: depth-aligned `roundRect` nodes + `leftBrace` per grouped parent spanning only its children (open side facing children, never crossing a node).

## 4. `membership`

- **Owned lanes or regions**: parallel lane siblings (shared seam if continuous, gap if separate) enclosing members inside their lane (crossing a seam only for shared ownership/handoff), or distinct zone contours when lanes have asymmetric roles.
- **Light grouping**: mark each group's extent with clear ownership and clearance.

## 5. `contrast`

- **Opposing fields**: opposing or diverging carriers on a shared baseline separated by a semantic gap, rule, or counterpoint contour (no accidental offset that implies rank).
- **Tapered rank / pyramid**: stacked `trapezoid` siblings sharing one continuous outer taper and full-width seams for independent tiers; one `triangle` + full-width `line` dividers for a single-duty stack; or `triangle` + full-crossing `rect` strips → Boolean `fragment` when one outer silhouette AND independent regions are both needed.

## 6. `overlap`

- **Shared area untreated**: overlapping `ellipse` siblings (no Boolean) with every boundary and common zone legible and no accidental full containment or micro-slivers.
- **Independent exclusive + shared regions**: register overlapping `ellipse` contours cleanly, then run Boolean `fragment` (not `intersect`) and retain only the semantically required regions.

## 7. Combined Atoms

Generate each active atom's topology from its own duties, then resolve how they share a field, nest, run parallel, cross orthogonally, or intersect (re-running the two-step test at every contact/crossing):
- **`order` across `membership` lanes**: parallel lanes + orthogonal process axis; transitions end on unit boundaries, phase dividers span the full field.
- **Two orthogonal `contrast` dimensions**: one `rect` + two full-crossing orthogonal axes intersecting at semantic thresholds (not forced center), or four seam-tiled `rect` siblings when quadrants need independent paint/animation.
- **Radial `parent` + `link`**: concentric depth rings around the real root with `ellipse` nodes and boundary-to-boundary `line` edges (no forced symmetry or equal fan-out unless meaningful).
