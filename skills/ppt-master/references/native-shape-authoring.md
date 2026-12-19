> Machine metadata and validation details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.4–§1.5. Full 187-name preset list: [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) (resident with the core).

# Native Shape Authoring Reference

Author natively editable DrawingML presets and PowerPoint-style Boolean contours. Helpers emit fragments without slide layouts or shape text (`p:txBody`) — keep text in editable `<text>` frames outside atomic presets.

**High-signal modern presets** (pick 1–2 restrained motifs matching the deck; full 187-name registry in [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md)):
- **Cards & shaped photo `<clipPath>`**: `snip1Rect`, `snip2DiagRect`, `snip2SameRect`, `round2SameRect`, `round2DiagRect`, `snipRoundRect`
- **Process & tiers**: `homePlate` + `chevron`, `notchedRightArrow`, `curvedRightArrow`, `trapezoid`, `parallelogram`, `pentagon`, `hexagon`
- **Gauges & callouts**: `blockArc`, `donut`, `circularArrow`, `foldedCorner`, `wedgeRoundRectCallout`, `accentCallout2`, `bracketPair`, `bracePair`, `halfFrame`

## 1. Inline Preset Shorthand (Default) and Fragment Helpers

**Inline shorthand (zero-Bash default in Generate)** — Write any of the 187 presets, connectors, or single-contour `<clipPath>` silhouettes directly inside `svg_output/*.svg` as an empty shorthand element (Live Preview renders it immediately; expand once before each quality gate):

```xml
<!-- Drawn shape or connector (connector object_kind inferred automatically; omit id to auto-name) -->
<g id="<id>" data-pptx-preset="<preset>" data-pptx-frame="X Y W H" fill="<paint>" data-pptx-adj="<guide>=<val>; ..."/>
<!-- Single-contour image clip in <defs> (unique id required; geometry only, no paint/filter) -->
<clipPath id="<clip-id>" data-pptx-preset="<preset>" data-pptx-frame="X Y W H" data-pptx-adj="<guide>=<val>; ..."/>
```

Materialize every shorthand across Generate's `svg_output/` in place into canonical `<g data-pptx-authoring="preset">` and `<clipPath><path/></clipPath>` fragments before the early and final gates (idempotent — safe to re-run; for `Create Template` / `Edit Native PPTX` pass explicit `.svg` or directory paths, or insert `render` / `render-batch` fragments directly):

```bash
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" expand <project_path> --json
```

`expand --json` returns each expanded shape's evaluated `text_rect_px` (`[x, y, w, h]`) so sibling `<text>` labels fit cleanly without separate `describe` calls. Inside local `svg_draft.py` fragments, `d.preset(name, x, y, w, h, ...)` likewise emits a native preset atom and returns its safe `(tx, ty, tw, th)` box.

Use `data-pptx-frame` for `<g>`. A `<rect>` or `<clipPath>` may instead use `x`/`y`/`width`/`height`. Supply adjustments via `data-pptx-adj` or `data-pptx-av-<guide>`. Shapes accept `data-pptx-rotate`, `data-pptx-shape-name`, `filter="url(#id)"`, template atom attributes and direct SVG paint, stroke and marker attributes.

**Ordering** — Expand presets before reading SVG operands or stamping SVG-first chart/table fallbacks. For JSON Boolean operands use `"type":"preset"` directly. Keep presets outside `icons/`, `<symbol>` and local `<use>` targets.

**Direct fragment helpers** — Use `render` / `render-batch` for immediate expanded markup. Pass JSON to `--input -` on stdin.

```bash
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" describe <preset> --frame X Y W H --compact
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" render <preset> \
  --id <id> --frame X Y W H --fill "<paint>" --adjust "NAME=FORMULA" --rotate <degrees>
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" render-batch --input -
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" render <preset> \
  --id <id> --frame X Y W H --as-clip-path
```

**Preset adjustments** — Use `describe --compact` for guide names, default units, and the evaluated text rectangle. Repeat `--adjust` as needed. Supply raw integers, DrawingML `val` formulas, or unclamped human units (`<num>deg` × 60000, `<num>%` × 1000). `--rotate` / `rotate` emits native center rotation via `transform="rotate(deg cx cy)"`. Pass the target `--frame` directly to preserve aspect-sensitive geometry.

**Batch** — For multiple presets on one page, pass one JSON array to `render-batch`. Each item uses these fields.

| Fields | Contract |
|---|---|
| `preset`, `id`, `frame` | Required. Use unique IDs and `[x, y, w, h]` |
| `object_kind`, `name`, `rotate`, `start_target`, `end_target`, `as_clip_path`, `adjustments` | Optional. Supply adjustments as a guide map or array of `NAME=FORMULA` strings |
| `fill`, `fill_opacity`, `stroke`, `stroke_width`, `stroke_opacity`, `stroke_dasharray`, `stroke_linecap`, `stroke_linejoin`, `stroke_miterlimit`, `marker_start`, `marker_end`, `filter_id` | Optional paint and effects. Use visible paint for drawn objects. Omit all styling for clips |

**Preset paint** — Follow [`shared-standards-core.md`](./shared-standards-core.md) §1.5. Use solid HEX strokes for horizontal or vertical line components. Multi-path gradient presets export as `Native-normalized` (`a:prstGeom` + `a:gradFill`).

**Connectors** — Use `--object-kind connector --fill none` and a visible stroke. To attach either end, align it with a same-slide shape site (`describe --frame`) and pass `--start-target ID:IDX` or `--end-target ID:IDX`. Unattached diagram elbows use fixed routes.

**Line syntax** — `--stroke-dasharray` accepts preset sequences or a custom pair of positive unitless decimals separated by spaces or a single comma. Set an explicit miter limit with `--stroke-linejoin miter --stroke-miterlimit <limit>`.

**Image clips** — `--as-clip-path` or `"as_clip_path": true` emits a geometry-only `<clipPath id="…"><path d="…"/></clipPath>` for `<defs>`. Each result needs one simple closed contour without holes or disconnected parts. For presets omit `name`, paint, and filters. Connectors and multi-layer presets are ineligible. Rotation bakes into the path before the in-frame bounds check.

**Hard rule — atomic presets** — Use `preset_shape_svg.py` (inline `data-pptx-preset` + `expand`, or `render` / `render-batch`) for individual presets and `diagram_fragment_svg.py render` or `batch` for presets within solved diagrams. Preserve each `<g data-pptx-authoring="preset">` intact, including duplicate registry vertices, per [`shared-standards-core.md`](./shared-standards-core.md) §1.5.

**Placement** — Standalone top-level presets use `data-pptx-frame` without `data-pptx-bounds`. Group labels and sibling objects beside the atom in a bounded parent `<g>`. Avoid ancestor paint or opacity overrides.

**Preset semantics** — Respect `literal_only` / `scope`. Never misuse `chartX`/`chartStar` as data charts or `actionButton*` as interactive buttons.

---

## 2. Contour Selection and Compound Geometry

**Boolean input** — Run `shape_boolean_svg.py describe` for a working inline declaration. Supply `operation` (`union`, `combine`/`xor`, `fragment`, `intersect`, `subtract`, `partition`), at least two closed `operands` and visible `fill`, `fills` or `stroke` unless emitting clips.

| Context | Handoff |
|---|---|
| Slide | Put one XML-escaped JSON spec in `<g id="..." data-pptx-boolean='…'/>` using group coordinates. Run `shape_boolean_svg.py expand <project_path>` |
| Local `svg_draft.py` fragment | `d.boolean(operation, operands, fill=paint, elem_id=name)` accepts Draft gradients, alpha paints and optional `piece_fills` |
| Direct output | `shape_boolean_svg.py render-spec --input -` takes one spec with `id`, an array or a `shared`/`items` wrapper |
| Existing SVG | `shape_boolean_svg.py render - --operation subtract --source body --source cutout --id result` (§6) |

| Operand `type` | Geometry |
|---|---|
| `rect` | `frame` or `x`, `y`, `width`, `height`. Optional `rx`, `ry` |
| `circle` / `ellipse` | `cx`, `cy` and `r` or `rx`, `ry` |
| `polygon` / `path` | `points` / `d` |
| `preset` | `preset`, `frame`, optional `adjustments` including `deg`/`%` |
| `text` | `text`, `x`, `y`, `font_size`, `font_family`, `font_weight` |

**Operand transforms** — Use either `rotate` or `transform`. Rotation uses the geometry center or the `text` anchor `(x,y)`. Boolean `text` operands require resolvable horizontal LTR glyphs (pass `--font-dir` or item `font_dirs` when needed) and also accept `font_style`, `text_anchor`, and `letter_spacing`. Reserve glyph operands for actual cutouts or silhouettes. Keep semantic copy as editable `<text>`. Never run Booleans on mirror/preserve source structure.

### 2.1 Shared Cutter

**Independent results** — Keep separate siblings when units must remain editable. Use compound geometry when shared seams, cuts, or unified contours clarify the relationship.

**`render-spec`** — Define the cutter once in `shared` so every subtraction uses the same boundary. Write one item per semantic unit. A `$ref` may override individual operand fields. Shared definitions cannot nest references.

```json
{"shared":{"cut":{"type":"circle","cx":240,"cy":160,"r":48}},
 "items":[
  {"operation":"subtract","id":"part-a","fill":"#555555",
   "operands":[{"type":"rect","frame":[80,80,156,160]},{"$ref":"cut"}]},
  {"operation":"subtract","id":"part-b","fill":"#999999",
   "operands":[{"type":"rect","frame":[244,80,156,160]},{"$ref":"cut"}]}
 ]}
```

### 2.2 Partition and Piece Fills

**`partition`** — Split only `operands[0]`. Cutter extensions outside it disappear. Set `exclude_cutters` to remove the cutter regions too. `partition` and `fragment` emit separate editable pieces. Direct output numbers IDs from `<id>-1`. For painted pieces, `fills` cycles in top-then-left order.

```json
{"shared":{"cut":{"type":"rect","frame":[40,156,400,8]}},
 "items":[{"operation":"partition","id":"part","exclude_cutters":true,
           "fills":["#555555","#999999"],
           "operands":[{"type":"polygon","points":[[120,60],[380,80],[360,240],[100,260]]},
                       {"$ref":"cut"},{"$ref":"cut","rotate":90}]}]}
```

---

## 3–5. Key Boundaries

| Concern | Behavior |
|---|---|
| Shape text | Stays outside atomic preset fragments as editable sibling `<text>` |
| Open strokes | For an unfilled `arc` or connector, add `--marker-start "url(#tip)"` or `--marker-end "url(#tip)"`. Define the marker in page `<defs>` per [`shared-standards-core.md`](./shared-standards-core.md) §1.1. |
| Gradient / pattern / dash | Supported directly on `preset_shape_svg.py` (solid/gradient/pattern fill; solid/gradient/dash stroke); exports as native `a:gradFill`, `a:pattFill`, and line dashes |
| Shadows & glows | Pass one page-defined filter via `--filter-id` (shape presets only, [`svg-effects.md`](./svg-effects.md) §6.4) |
| Booleans in PPTX | Export as editable `a:custGeom` (discarding operand history); keep siblings independent when separate editing or Morphing matters |

## 6. Boolean Materialization Contract

- With `render`, replace the consumed SVG operands with the emitted paths at the primary operand's z-order. The paths already include ancestor transforms in root coordinates. Never apply them twice.
- Structured routes: operand structured identity (`data-pptx-layer`, `data-pptx-placeholder`, `data-pptx-carrier`) never transfers automatically — re-declare `data-pptx-layer="master|layout"` if promoted, and never let multiple `fragment`/`partition` outputs impersonate one single-carrier slot.

---

## 7. Dimensional Geometry

### 7.1 Editable Facets

Keep shared vertices coincident across independently editable faces. Follow [`svg-effects.md`](./svg-effects.md) §6.11 for lighting and layers.
