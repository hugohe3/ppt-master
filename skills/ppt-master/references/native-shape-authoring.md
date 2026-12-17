> Machine metadata and validation details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.4–§1.5. Full 187-name preset list: [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) (resident with the core).

# Native Shape Authoring Reference

Author natively editable DrawingML presets and PowerPoint-style Boolean contours. Helpers emit fragments without slide layouts or shape text (`p:txBody`) — keep text in editable `<text>` frames outside atomic presets.

## 1. Inline Preset Shorthand (Default) and Fragment Helpers

**Inline shorthand (zero-Bash default in Generate)** — Write any of the 187 presets, connectors, or single-contour `<clipPath>` silhouettes directly inside `svg_output/*.svg` as an empty shorthand element (Live Preview renders it immediately; expand once before each quality gate):

```xml
<!-- Drawn shape or connector (connector object_kind inferred automatically; omit id to auto-name) -->
<rect id="<id>" data-pptx-preset="<preset>" x="..." y="..." width="..." height="..." fill="<paint>" data-pptx-adj="<guide>=<val>; ..."/>
<!-- Single-contour image clip in <defs> (unique id required; geometry only, no paint/filter) -->
<clipPath id="<clip-id>" data-pptx-preset="<preset>" data-pptx-frame="X Y W H" data-pptx-adj="<guide>=<val>; ..."/>
```

Materialize every shorthand across Generate's `svg_output/` in place into canonical `<g data-pptx-authoring="preset">` and `<clipPath><path/></clipPath>` fragments before the early and final gates (idempotent — safe to re-run; for `Create Template` / `Edit Native PPTX` pass explicit `.svg` or directory paths, or insert `render` / `render-batch` fragments directly):

```bash
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" expand <project_path>
```

Shorthand accepts `x`/`y`/`width`/`height` or `data-pptx-frame="X Y W H"` (not both), `data-pptx-adj="NAME=VAL; ..."` or `data-pptx-av-<guide>`, `data-pptx-rotate="<deg>"`, `data-pptx-shape-name`, `filter="url(#id)"`, template atom attrs (`data-pptx-layer`/`editable`/`carrier`/`role`), and direct SVG paint/stroke/marker presentation attributes (no `rx`/`ry`, `opacity`, `style`, or child nodes). **Ordering & reuse boundaries**: expand before any geometry-reading tool (`shape_boolean_svg.py` rejects unexpanded SVG operands — pass `"type": "preset"` to `render-spec` or expand first) and **before** `stamp_native_fallbacks.py --write` inside SVG-first chart/table fallbacks (or use `render` directly; expanding after stamping invalidates the fallback hash). Never place `data-pptx-preset` inside `icons/` or `<symbol>`/`<g>` subtrees referenced by local `<use>`. Unexpanded shorthands are rejected by `svg_quality_checker.py`, `finalize_svg.py`, and `svg_to_pptx.py`.

**Direct fragment helpers** — Use `describe --compact` to inspect guides or the evaluated text rectangle, `render` / `render-batch` when you need immediate expanded `<path>` markup, and `shape_boolean_svg.py` for Booleans (pass JSON to `--input -` on stdin):

```bash
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" describe <preset> --frame X Y W H --compact
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" render <preset> \
  --id <id> --frame X Y W H --fill "<paint>" --adjust "NAME=FORMULA" --rotate <degrees>
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" render-batch --input -
python3 "${SKILL_DIR}/scripts/preset_shape_svg.py" render <preset> \
  --id <id> --frame X Y W H --as-clip-path
python3 "${SKILL_DIR}/scripts/shape_boolean_svg.py" render-spec --input -
# For existing SVG operands, pass a file path or stdin (-)
python3 "${SKILL_DIR}/scripts/shape_boolean_svg.py" render - --operation subtract --source body --source cutout --id result
```

**Preset adjustments** — Use `describe --compact` for guide names, default units, and the evaluated text rectangle. Repeat `--adjust` as needed. Supply raw integers, DrawingML `val` formulas, or unclamped human units (`<num>deg` × 60000, `<num>%` × 1000). `--rotate` / `rotate` emits native center rotation via `transform="rotate(deg cx cy)"`. Pass the target `--frame` directly to preserve aspect-sensitive geometry.

**Batch** — For multiple presets on one page, pass one JSON array to `render-batch`. Each item uses these fields.

| Fields | Contract |
|---|---|
| `preset`, `id`, `frame` | Required. Use unique IDs and `[x, y, w, h]` |
| `object_kind`, `name`, `rotate`, `as_clip_path`, `adjustments` | Optional. Supply adjustments as a guide map or array of `NAME=FORMULA` strings |
| `fill`, `fill_opacity`, `stroke`, `stroke_width`, `stroke_opacity`, `stroke_dasharray`, `stroke_linecap`, `stroke_linejoin`, `stroke_miterlimit`, `marker_start`, `marker_end`, `filter_id` | Optional paint and effects. Use visible paint for drawn objects. Omit all styling for clips |

**Preset paint** — Follow [`shared-standards-core.md`](./shared-standards-core.md) §1.5. Use solid HEX strokes for horizontal or vertical line components. Multi-path gradient presets export as `Native-normalized` (`a:prstGeom` + `a:gradFill`).

**Connectors** — For `preset_shape_svg.py render`, pass `--object-kind connector --fill none` and a visible stroke. Connectors normally export as unconnected `p:cxnSp`. Bent connectors marked `data-pptx-fixed-route="1"` by `diagram_fragment_svg.py` export as native `p:sp` to preserve the routed bends.

**Line syntax** — `--stroke-dasharray` accepts preset sequences or a custom pair of positive unitless decimals separated by spaces or a single comma. Set an explicit miter limit with `--stroke-linejoin miter --stroke-miterlimit <limit>`.

**Image clips** — `--as-clip-path` or `"as_clip_path": true` emits a geometry-only `<clipPath id="…"><path d="…"/></clipPath>` for `<defs>`. Each result needs one simple closed contour without holes or disconnected parts. For presets omit `name`, paint, and filters. Connectors and multi-layer presets are ineligible. Rotation bakes into the path before the in-frame bounds check.

**Hard rule — atomic presets** — Use `preset_shape_svg.py` (inline `data-pptx-preset` + `expand`, or `render` / `render-batch`) for individual presets and `diagram_fragment_svg.py render` for presets within solved diagrams. Preserve each `<g data-pptx-authoring="preset">` intact, including duplicate registry vertices, per [`shared-standards-core.md`](./shared-standards-core.md) §1.5.

**Placement** — Standalone top-level presets use `data-pptx-frame` without `data-pptx-bounds`. Group labels and sibling objects beside the atom in a bounded parent `<g>`. Avoid ancestor paint or opacity overrides.

**Boolean input** — `render-spec` takes one JSON object, an array, or a `shared`/`items` wrapper (§2). Each item requires `operation` (`union`, `combine`, `fragment`, `intersect`, `subtract`, or `partition`), `id`, and at least two `operands`. Supply visible `fill`, `fills`, or `stroke` unless emitting clips.

| Operand `type` | Geometry |
|---|---|
| `rect` | `frame` or `x`, `y`, `width`, `height`. Optional `rx`, `ry` |
| `circle` / `ellipse` | `cx`, `cy` and `r` or `rx`, `ry` |
| `polygon` / `path` | `points` / `d` |
| `preset` | `preset`, `frame`, optional `adjustments` including `deg`/`%` |
| `text` | `text`, `x`, `y`, `font_size`, `font_family`, `font_weight` |

**Operand transforms** — Use either `rotate` or `transform`. Rotation uses the geometry center or the `text` anchor `(x,y)`. Boolean `text` operands require resolvable horizontal LTR glyphs (pass `--font-dir` or item `font_dirs` when needed) and also accept `font_style`, `text_anchor`, and `letter_spacing`. Reserve glyph operands for actual cutouts or silhouettes. Keep semantic copy as editable `<text>`. Never run Booleans on mirror/preserve source structure.

---

## 2. Contour Selection and Compound Geometry

Choose from the full 187-shape vocabulary by communication job. Use native primitives (`<rect>` / `<circle>` / `<ellipse>` / `<line>`) or the §1 preset helpers for stock contours. Use `shape_boolean_svg.py` when shapes must truly merge, notch, cut, or fragment. Reserve freeform `<path>`/`<polygon>` for bespoke contours. Respect `literal_only` / `scope` (never misuse `chartX`/`chartStar` as data charts or `actionButton*` as interactive buttons).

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

**`partition`** — Split only `operands[0]`. Cutter extensions outside it disappear. Set `exclude_cutters` to remove the cutter regions too. `partition` and `fragment` emit separate editable paths or clips with IDs `<id>-1`, `<id>-2`, etc. For painted pieces, `fills` cycles in top-then-left order.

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
| Open strokes | For an unfilled `arc` or connector, add `--marker-start "url(#tip)"` or `--marker-end "url(#tip)"` to the stroked preset. Define the matching marker in page `<defs>` per [`shared-standards-core.md`](./shared-standards-core.md) §1.1. Connectors stay unconnected. |
| Gradient / pattern / dash | Supported directly on `preset_shape_svg.py` (solid/gradient/pattern fill; solid/gradient/dash stroke); exports as native `a:gradFill`, `a:pattFill`, and line dashes |
| Shadows & glows | Pass one page-defined filter via `--filter-id` (shape presets only, [`svg-effects.md`](./svg-effects.md) §6.4) |
| Booleans in PPTX | Export as editable `a:custGeom` (discarding operand history); keep siblings independent when separate editing or Morphing matters |

## 6. Boolean Materialization Contract

- Replace the consumed source operands with the emitted `<path>` fragment(s) at the primary operand's z-order; never leave original operands behind.
- Coordinates are already baked into root SVG space — never re-apply an ancestor `transform` from the source operands onto the output path(s).
- Structured routes: operand structured identity (`data-pptx-layer`, `data-pptx-placeholder`, `data-pptx-carrier`) never transfers automatically — re-declare `data-pptx-layer="master|layout"` if promoted, and never let multiple `fragment`/`partition` outputs impersonate one single-carrier slot.

---

## 7. Dimensional Geometry

### 7.1 Editable Facets

Keep shared vertices coincident across independently editable faces. Follow [`svg-effects.md`](./svg-effects.md) §6.11 for lighting and layers.
