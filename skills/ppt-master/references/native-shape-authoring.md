> See [`shared-standards-core.md`](./shared-standards-core.md) §1.5 for the authored-preset contract and [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.4–§1.5 for the machine metadata.

# Native Shape Authoring Reference

Use during Executor SVG construction or canonical template maintenance whenever a native contour or a supported shape/text operand can express the intended object: choose the contour from the page job, then the simplest exact authoring form; keep atoms independent unless one contour is required; materialize that contour as a PowerPoint-style Boolean result; hand-author freeform last. Neither helper writes a page or a shape's `p:txBody` — visible text stays outside the atomic fragment.

**Contract — the two helpers** (`${SKILL_DIR}` is the retained absolute Skill root; invoke each command once per argument set, read stdout directly, never change CWD, loop, encode the executable or flag list in a scalar shell string, merge stderr, or add a downstream parser when `--compact` exists; `list --search <term>` and `list --grouped --search <term>` are optional spelling/location helpers):

```bash
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py render rightArrow \
  --id p03-growth-arrow --frame 80 260 1120 80 \
  --fill "url(#rampGrad)" --stroke none --adjust "adj1=val 50000"  # supports HEX, url(#grad|#pat), --stroke-dasharray "6,4", --filter-id softShadow
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py render bentConnector3 \
  --id p03-flow-connector --object-kind connector \
  --frame 420 180 220 140 --fill none --stroke "#475569" --stroke-width 2
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py render-batch --input -      # JSON array of preset items in one call
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py describe chevron --compact  # objective geometry/adjustment facts when needed
python3 ${SKILL_DIR}/scripts/shape_boolean_svg.py render-spec --input -      # one-command JSON object or batch array (rect/circle/ellipse/polygon/path/preset/text)
python3 ${SKILL_DIR}/scripts/shape_boolean_svg.py render - \
  --operation subtract --source body --source cutout --id result             # or pass an existing SVG file path
```

- `render` / `render-batch --input -`: emit compact atomic `<g data-pptx-authoring="preset">` fragments with preset, frame, adjustments, and paint written once plus registry-generated paths. When emitting two or more presets for one page, batch them in a single `render-batch --input -` call. `--frame x y w h` uses the coordinate space where the fragment is inserted. Insert unchanged via normal page edit; never redirect helper output into `svg_output/`.
- Paint accepted on presets: fill supports `none`, six-digit solid HEX, or local `url(#id)` gradients and patterns; stroke supports `none`, six-digit solid HEX, local `url(#id)` gradients (presets containing horizontal/vertical single-line segments require a solid HEX stroke), strict project `stroke-dasharray` (`6,4`, `8,4`, etc.), cap, join, channel opacity, and one shape-only `--filter-id`. Multi-path presets with gradient fills export as `Native-normalized` (`a:prstGeom` + `a:gradFill`). Connector-family presets require `--object-kind connector`, `--fill none`, and a visible stroke, exporting as unconnected `p:cxnSp`.
- **Hard rule — atomic and helper-owned**: never hand-write or hand-edit preset metadata or registry paths (including duplicate vertices from the registry); rerun the helper if geometry, paint, or filter changes. Keep standalone fragments top-level without `data-pptx-bounds`; place labels or sibling decorations beside them in a bounded parent group. Avoid ancestor paint/opacity overrides.
- `shape_boolean_svg.py`: supports `union`, `combine`, `fragment`, `intersect`, and `subtract` over closed SVG shapes, authored presets, or resolvable `<text>` outlines (`--font-dir` adds font roots). Prefer `render-spec --input -` with compact inline JSON (or a JSON array for multi-wing sets) so no scratch SVG file is needed:
  ```json
  {"operation":"subtract","id":"wing-1","fill":"url(#wingGrad)","stroke":"none",
   "operands":[{"type":"rect","frame":[80,180,480,260],"rx":12},{"type":"circle","cx":560,"cy":310,"r":120}]}
  ```
  Supported operand types: `rect` (`frame` or `x/y/width/height`, `rx/ry`), `circle` (`cx/cy/r`), `ellipse`, `polygon` (`points`), `path` (`d`), `preset` (`preset`, `frame`, `adjustments`), and `text` (`text`, `x/y/font_size`, `font_family`, `font_weight`). Specify explicit visible `fill` and/or `stroke` on every `render-spec` item. Use text outlines only when the glyph itself must form a cutout or contour; keep semantic copy as native `<text>`. Coordinates bake into root space; `fragment` emits `<id>-1`, `<id>-2`, … as separate editable paths. Never run on mirror/preserve source structure.

**Mandatory — complete vocabulary before contour selection**: [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) is read completely before contour work (Generate: with the executor core before the first page; Create Template: as soon as `replication_mode` resolves to `standard` or `fidelity`; never for `mirror`); a filtered lookup cannot replace it. Reread only after context invalidation or a known file change.

## 1. Contour Selection and Materialization Gate

**Hard rule — contour before encoding**: choose the page-fit contour from the intended job and active visual system across the full vocabulary before any syntax. Rectangle, rounded rectangle, circle, and ellipse are not an earlier tier because SVG spells them short; easier syntax never selects a contour.

**Default — shape as spatial architecture, not corner garnish**: use purposeful macro-shapes to carry structure, progression, hierarchy, and focus rather than scattering tiny decorative badges or swapping plain rectangles for tiny `snip1Rect` tags. Plain open typography with generous negative space is equally valid when it gives the strongest clarity.

**Hard rule — style does not narrow capability**: the visual system guides paint, contrast, texture, and density; it never locks out presets, compound assemblies, Boolean silhouettes, or gradient-filled shapes.

| Selected result | Authoring form |
|---|---|
| Mirror/preserve input already owns native-shape metadata | Keep the object and metadata; never reselect its preset |
| One exact non-Connector stock contour | Ordinary SVG primitive only when the exporter maps it to that same contour; otherwise `render` and insert the fragment |
| A stock `bentConnector*` / `curvedConnector*` contour expresses a bend or curve with no endpoint attachment | `render --object-kind connector`; an unconnected native Connector with no line-end markers (the fragment accepts none), so an arrowed edge stays a `<line>` with a §1.1 marker |
| A straight relationship, divider, or leader | `<line>`, with a §1.1 marker only when direction is meaningful |
| A boundary that needs no filled surface | The exact form with `fill="none"` and a visible stroke; content stays an independent sibling |
| Two or more native contours form the construction without needing one contour | Independent siblings in one semantic group, composed under §2.1 |
| Operands require Union, Combine, Fragment, Intersect, or Subtract | `shape_boolean_svg.py`; replace the operands with its paths (editable custom geometry) |
| Nothing above expresses the meaning or contour faithfully | Ordinary `<path>` / `<polygon>` (editable custom geometry) |
| The shape only resembles a preset | Never infer a preset; continue to the Boolean gate, then freeform only if no faithful construction exists |

---

## 2. Vocabulary-Guided Preset Selection

[`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) follows the Office gallery taxonomy (Lines, Rectangles, Basic Shapes, Block Arrows, Equation Shapes, Flowchart, Stars and Banners, Callouts, Action Buttons); its families and objective identities expose what exists without deciding page use.

| Pass | Action | Result |
|---|---|---|
| Job | State what the object must do for the reader before naming a shape | Page role plus any real relationship, direction, aspect, text load, or literal scope |
| Browse | Compare that job against the complete vocabulary: category → family → exact name | A small candidate set chosen by meaning |
| Inspect | `describe --compact` only when exact facts could change the decision | Objective geometry evidence |
| Select | The contour whose inference and character fit the page | One contour; no syntax yet |
| Encode | §1's materialization gate | Primitive, helper preset, Boolean result, or necessary freeform |

**Hard rule — semantic fit, not name association**: a preset name, topic word, or metaphor is not evidence of use; respect `literal_only` and `scope`. A scroll is not a generic playbook carrier, a lightning bolt is not price tension, `chartX` / `chartStar` / `chartPlus` are partition symbols not charts, a flowchart symbol belongs only in an actual flowchart, an `actionButton*` creates no action or link, and logos, icon glyphs, illustrations, brand contours, and data marks are never presets. The vocabulary exposes contours; Executor chooses them; §1 chooses syntax. Export never scans or upgrades existing geometry.

**Shape-first diagram rule**: `<line>` for a straight thin relationship; an exact connector preset for a stock bend or curve; a block-arrow or chevron preset for a solid direction; an open freeform only when none of those expresses the relationship, data geometry, or a locked hand-drawn / organic style. Imported Connector topology stays under the preserve/mirror contract.

### 2.1 High-craft compound shape patterns

Use compound native geometry to turn pure-vector and mixed slides into memorable visual architecture (no quota — pick the pattern that makes the slide's structure obvious at a glance):

| Architectural pattern | How to build it natively (1 command) |
|---|---|
| **3D rising progression** | 3–5 stepped `cube` presets ascending in height with coordinated tint ramp + bare milestone text above each step |
| **Radial hub & photo orbit** | Circular `<clipPath>` photo or central `<circle>` encircled by alternating `blockArc` wedges + dashed `arc` (`--stroke-dasharray "6,4"`) + open corner copy |
| **Notched radial wings** | 4–6 rounded rects subtracting one shared center circle via `shape_boolean_svg.py render-spec --input -` (`subtract` batch array), framing a bold center hub |
| **Petal / Venn convergence** | 3–4 rotated `teardrop` or translucent overlapping `<circle>` / `pie` presets radiating from a shared center |
| **Spanning momentum flow** | One wide gradient-filled `rightArrow` (`--fill "url(#ramp)"`) or `chevron` + 180° `blockArc` S-ribbon sweeping across open borderless columns |
| **Sliced pyramid / ring tiers** | One triangle, trapezoid, or annulus sliced by horizontal/radial bars via `shape_boolean_svg.py render-spec` (`fragment`) into separately colored editable tiers |
| **Offset depth & aperture** | Solid offset backplate or L-frame behind a shaped photo or floating white panel overlapping a colored edge band |

**Boolean decision guide**: keep overlapping objects as separate siblings when each needs independent editing or Morphing; reach for `shape_boolean_svg.py render-spec --input -` whenever a true notch (`subtract`), merged silhouette (`union`), intersection (`intersect`), or registered multi-piece slice (`fragment`) creates a cleaner contour.

| SVG authoring form | Native PPTX result |
|---|---|
| Ordinary `<rect>`, rounded `<rect>`, `<circle>`, `<ellipse>`, `<line>` | Matching editable preset geometry / line |
| Complete `preset_shape_svg.py` fragment | One exact `a:prstGeom` shape (with solid, gradient, pattern, or dashed paint), or `p:cxnSp` connector |
| `shape_boolean_svg.py` result path | Editable `a:custGeom` contour |
| Semantic group of independent atoms and content | Grouped construction whose children stay separately editable |

---

## 3. Fragment Generation

`render` emits one object; `render-batch --input -` emits several already-selected objects for one page or template construction from a JSON array with the `render` fields (required `preset`, `id`, `frame` `[x, y, w, h]`; optional `object_kind`, `name`, `fill`, `fill_opacity`, `stroke`, `stroke_dasharray`, `stroke_width`, `stroke_opacity`, `stroke_linecap`, `stroke_linejoin`, `filter_id`, `adjustments` such as `{"adj": "val 42000"}` — the object form of `render --adjust NAME=FORMULA`, keyed by guide name; a list of `NAME=FORMULA` strings is accepted too). Paint comes from the page context with `spec_lock.md` roles as anchors (create-template: from the confirmed brief and template Design Spec); mirror/preserve input keeps source paint. The batch is transient input, never a project resource or multi-page plan, and never chooses layout.

---

## 4. Atomic Fragment Contract

The logical `<g data-pptx-authoring="preset">` owns id, object kind, preset, frame, adjustments, base paint, and the optional filter reference; its direct `<path>` children are ordered registry layers with only the per-path override a preset requires. No hidden carrier, preview wrapper, `data-pptx-part`, or fingerprint belongs in project-authored SVG. On a structured template the validated group is one semantic atom — Slide-local, the single carrier of an `object` slot, or a direct Master/Layout fixed atom — and the template workflow may add only registered ownership attributes. A canonical template may keep the fragment as an executable exemplar; a page adaptation copies it unchanged only when every field matches, otherwise regenerates it. Full machine contract and validation: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.5.

---

## 5. Boundaries

| Concern | Behavior |
|---|---|
| Shape text | Stays outside the fragment; editable, but may export as a grouped text box rather than the preset's own `p:txBody` |
| Connector attachment | v1 authors unconnected `p:cxnSp` and accepts no endpoint/site metadata; imported attachments survive only under preserve/mirror |
| Action buttons | Geometry only; no action, navigation, or hyperlink |
| Gradient/pattern/dash paint | Supported directly on `preset_shape_svg.py` (`--fill "url(#id)"`, `--stroke "url(#id)"`, `--stroke-dasharray "6,4"`) and exports as native `a:gradFill`, `a:pattFill`, and line dashes |
| Shadow/glow | One existing §6.4 filter via `--filter-id`, shape presets only, applied once to the whole shape |
| Multi-path darken/lighten | Registry-derived derivatives of the base color; no lock row |
| Expanded legacy fragments | Readable as Slide-local input with a migration warning; never structured atoms or slot carriers |
| External edits | Any registry-path, style, or semantic mismatch fails quality check and export; regenerate |

---

## 6. Shape Boolean Materialization

**Trigger**: the current construction has two or more supported operands whose faithful result calls for Union, Combine, Fragment, Intersect, or Subtract — decided by Executor from the content and inventory, with no upstream field. Operation semantics match PowerPoint's Merge Shapes: `union` keeps every covered region, `combine` the symmetric difference, `intersect` the common coverage, `subtract` removes later sources from the primary, `fragment` returns each atomic region; the PPTX stores the resulting freeform, not history. Ordinary Slide-local results belong in the applicable untransformed direct-root semantic `<g>` with its normal `id` / `data-pptx-bounds`; Master/Layout results stay direct-root atoms that redeclare `data-pptx-layer`; one non-fragment result may be the `data-pptx-carrier="true"` child of an `object` slot; fragment paths may share a group but never collectively claim one carrier or atom, and helper output inherits no structural role from its operands. In one page edit, remove every operand and insert every returned path at the primary operand's z-order.

---

## 7. Shape-Only Modelling Techniques

Plain geometry plus gradient paint, so all of it survives native export; reachable from any shape-built page, with or without images.

### 7.1 Alternating light/dark gradient = dimensional form

The highest-yield shape technique: a cylinder, metallic band, dimensional numeral, or curved panel comes from one gradient whose stops alternate light · dark · light (three stops) or light · dark · light · dark · light (five). The alternation reads as a curved surface catching light twice; a two-stop ramp always reads flat. Keep every stop on one hue and vary only lightness, hold one light direction per page, and remove strokes so facets meet cleanly. A cylinder takes the ramp across its body and a shallower ramp on its cap ellipse; the same light logic runs across the facets of any folded form.

### 7.2 Reflection without a reflection effect

Native reflection is `Bake-required` (§6.12), so build it: duplicate and flip with `transform="translate(0, 2·y_bottom) scale(1, -1)"`, keep only the top 10–25 % of the copy, lay over it a rectangle whose gradient runs from fully transparent at the object's base to the page background at the cut, and drop the whole reflection to 60–70 % opacity. Seats certificate rows, product shots, logo tiles, and cylinders; no blur.

### 7.3 Fragment as a modelling tool

`fragment` builds registered layered diagrams from one silhouette: a triangle crossed by topology-derived bars gives pyramid tiers, a circle crossed by two bars a quadrant wheel, an annulus sliced radially ring segments — every piece inherits the parent contour, so the assembly stays registered. Derive cutter count, position, and piece size from the resolved topology; use a constant step and one §7.1 gradient family only when equal weight and one-solid reading are semantic.

### 7.4 Soft edges without the soft-edge effect

Feathered edges are `Bake-required`, but their four jobs are gradients:

| Intent | Build instead |
|---|---|
| Contact shadow under an object | Ellipse with a `radialGradient` from dark-transparent at the centre to transparent at the rim |
| Spotlight / stage pool | Cone or ellipse fading to transparent at its far end, low opacity over the scene |
| Object dissolving into the page | A rectangle whose gradient runs from transparent to the exact page background hex |
| Hiding an object while keeping it live | Full transparency, or a background-registered fill ([`image-layout-patterns.md`](./image-layout-patterns.md) `#M1-08`) |

A radial or linear alpha ramp reads as a feathered edge at slide scale and exports intact; never approximate a soft edge with stacked stroked outlines.

### 7.5 Ground plane and staging

An object floating in empty canvas looks pasted on. Give it a wide shallow ellipse or trapezoid beneath, filled with a gradient fading to the background at its edges, optionally with a soft dark ellipse directly under it as contact shadow; a trapezoid narrowing away reads as a receding floor, a cylinder or slab as a pedestal. Keep the plane low-contrast — staging, not content. Two shapes make certificate rows, product heroes, and award pages look composed.
