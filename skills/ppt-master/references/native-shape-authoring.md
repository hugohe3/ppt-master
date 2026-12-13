> Machine metadata and validation details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.4–§1.5. Full 187-name preset list: [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) (resident with the core).

# Native Shape Authoring Reference

Author natively editable DrawingML presets and PowerPoint-style Boolean contours via two deterministic fragment helpers. Neither helper writes slide files or shape text (`p:txBody`) — insert returned fragments via normal page edits and keep text in editable `<text>` frames outside atomic presets.

## 1. The Two Fragment Helpers

```bash
# Single native preset (human units deg/%, center --rotate, HEX/url(#grad|#pat) fill, dash, filter)
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py render blockArc \
  --id p03-arc --frame 460 180 360 360 --fill "url(#rampGrad)" --stroke none \
  --adjust "adj1=270deg" --adjust "adj2=30deg" --adjust "adj3=22%" --rotate 15

# Batch multiple presets for one page in a single call
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py render-batch --input -

# Inspect adjustment names, human default units (deg / %), and evaluated text rect
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py describe blockArc --compact

# One-command Boolean contour, batch array, or {shared, items} wrapper (no scratch SVG needed!)
python3 ${SKILL_DIR}/scripts/shape_boolean_svg.py render-spec --input - <<'EOF'
{"operation":"partition","id":"tier","exclude_cutters":true,"fills":["#0D47A1","#1976D2","#42A5F5"],
 "operands":[{"type":"polygon","points":[[420,160],[640,560],[200,560]]},
             {"type":"rect","frame":[160,290,520,10]},{"type":"rect","frame":[160,425,520,10]}]}
EOF

# Emit a DrawingML-safe <clipPath> from any single-contour closed preset or Boolean silhouette
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py render teardrop \
  --id p04-photo-clip --frame 80 120 420 420 --rotate 90 --as-clip-path

# Or run Boolean directly on stdin/file SVG operands (add --as-clip-path for custom photo masks)
python3 ${SKILL_DIR}/scripts/shape_boolean_svg.py render - --operation subtract --source body --source cutout --id result
```

- **Presets (`preset_shape_svg.py`)**: prints one compact atomic `<g data-pptx-authoring="preset">` (or a `<defs>`-ready `<clipPath id="..."><path d="..."/></clipPath>` when `--as-clip-path` / batch `"as_clip_path": true` is set on a single-contour closed preset whose final bounds stay inside its frame; rotation bakes directly into the path before bounds verification, and paint/filter/connector/multi-layer/hole/self-intersecting presets fail closed). Batch ≥2 presets on a page with `render-batch --input -` (JSON array with required `preset`, `id`, `frame` `[x, y, w, h]`; optional `object_kind`, `name`, `fill`, `fill_opacity`, `stroke`, `stroke_dasharray`, `stroke_width`, `stroke_opacity`, `stroke_linecap`, `stroke_linejoin`, `stroke_miterlimit`, `marker_start`, `marker_end`, `filter_id`, `rotate`, `as_clip_path`, `adjustments`). Adjustments accept human units (`<num>deg` = 60000/deg, `<num>%` = 1000/pct, unclamped so e.g. `teardrop` accepts `200%`) as well as raw integers / DrawingML `val` formulas. `--rotate` / `"rotate"` emits center `transform="rotate(deg cx cy)"` (native PowerPoint rotation); never stretch aspect-sensitive presets with non-uniform `scale(sx sy)` — pass the target `--frame`. Fill supports `none`, `#RRGGBB`, or local `url(#id)` gradients/patterns; stroke supports `none`, `#RRGGBB`, local `url(#id)` gradients (presets containing horizontal/vertical single lines require solid HEX stroke), and strict project `stroke-dasharray` (`6,4`, `8,4`). For crisp corners use `--stroke-linejoin miter --stroke-miterlimit 4`. Multi-path gradient presets export `Native-normalized` (`a:prstGeom` + `a:gradFill`). Connector presets require `--object-kind connector`, `--fill none`, and a visible stroke (unconnected `p:cxnSp`).
- **Hard rule — atomic & helper-owned**: never hand-write or hand-edit preset metadata or registry paths (including registry duplicate vertices); rerun the helper on any geometry/paint/filter change. Keep standalone presets top-level without `data-pptx-bounds` (`data-pptx-frame` owns bounds); place labels/siblings beside them in a bounded parent `<g>`. Avoid ancestor paint/opacity overrides.
- **Booleans (`shape_boolean_svg.py`)**: supports `union`, `combine`, `fragment`, `intersect`, `subtract`, and inside-subject `partition`. Prefer `render-spec --input -` (single JSON object, batch array, or `{"shared": {"name": <operand>}, "items": [...]}` wrapper using `{"$ref": "name"}` with optional overrides such as `"rotate"`) with explicit visible `fill`/`fills`/`stroke` (or `"as_clip_path": true` / `--as-clip-path` with no paint fields to emit `<clipPath>` photo masks — rejects holes or disconnected contours) and operands of type `rect` (`frame` or `x/y/width/height`, `rx/ry`), `circle` (`cx/cy/r`), `ellipse`, `polygon` (`points`), `path` (`d`), `preset` (`preset`, `frame`, `adjustments` with `deg`/`%`), or `text` (`text`, `x/y/font_size`, `font_family`, `font_weight`). Every operand accepts center `"rotate"` (mutually exclusive with `"transform"`). `partition` slices only `operands[0]` (dropping protruding cutter tails); add `"exclude_cutters": true` for clean gapped tiers/rings and `"fills": ["#…", …]` on `partition`/`fragment` to color pieces top-to-bottom/left-to-right automatically. Coordinates bake into root space; `fragment`/`partition` emit `<id>-1`, `<id>-2`, … as separate editable paths (or `<clipPath>`s under `--as-clip-path`). **Editability rule**: use `text` operands only when the glyph itself must form a cutout or silhouette; keep semantic copy as native `<text>`. Never run on mirror/preserve source structure.

## 2. Contour Selection & High-Craft Compound Patterns

Choose contours from the full 187-shape vocabulary by communication job, not syntax convenience (`<rect>` / `<circle>` / `<ellipse>` / `<line>` already map natively as primitives; use `preset_shape_svg.py` for every other stock contour; `shape_boolean_svg.py` when shapes must truly merge, notch, cut, or fragment; freeform `<path>`/`<polygon>` last). Respect `literal_only` / `scope` (never misuse `chartX`/`chartStar` as data charts or `actionButton*` as interactive buttons).

### 2.1 Commercial-Grade Compound Shape Patterns

Use macro compound geometry to give pure-vector and mixed slides genuine architectural structure (pick only what clarifies the slide's relationship; open bare typography stays equally valid):

| Architectural pattern | Native 1-command build |
|---|---|
| **3D rising progression** | 3–5 stepped `cube` presets ascending in height with coordinated tint ramp + bare milestone text above |
| **Radial hub & photo orbit** | Circular `<clipPath>` photo or center `<circle>` encircled by alternating `blockArc` wedges + outer directional or dashed `arc` (`--stroke-dasharray "6,4"`) + open corner copy |
| **Reference — honeycomb** | Center a concept in one `hexagon`. Nest six equal hexagons against its six edges for peers with no implied sequence. Keep each label editable. |
| **Notched radial wings** | 4–6 rounded rects subtracting one `"shared"` center circle via `shape_boolean_svg.py render-spec --input -` framing a bold center hub |
| **Petal / diagonal `teardrop` spine** | 3–4 rotated `teardrop` (`"rotate": 0/90/180/270`) petals around a hub, or rotated `teardrop` pins arrayed along a diagonal axis splitting an A/B comparison |
| **Spanning momentum & folded ribbons** | Wide gradient-filled `rightArrow` / `homePlate` banner, opposing `homePlate` signposts on a central post, slanted `trapezoid` headers forming one ascending ramp across columns, or alternating light/dark gradient `parallelogram` strips + `triangle` tip forming a 3D folded upward ribbon |
| **Sliced pyramid / ring tiers** | Triangle, trapezoid, or `donut` sliced by bars via `shape_boolean_svg.py render-spec` (`partition` + `exclude_cutters: true` + `fills` ramp) into clean gapped editable tiers |
| **Pill tabs, braces & callouts** | Full-capsule pills (`<rect rx>` = `h/2`) and single-side rounded card headers (`round2SameRect` with `adj1=50%`, `adj2=0%`) instead of uniform small-radius boxes; `rightBrace` / `leftBrace` collecting a diagram into a summary box; stacked `can` cylinders for data tiers; `wedgeRoundRectCallout` anchored to timeline/Gantt milestones; triple `chevron` (`>>>`) transition dividers |
| **Offset depth & aperture** | Solid offset backplate or L-frame behind a shaped photo, or a faint tinted panel (`fill-opacity` 0.06–0.12) with a crisp 4px edge bar and white pill chips |

### 2.2 Ready-to-Adapt Compound Blueprints

**1) 4-Wing Shared-Hub Architecture** (`shape_boolean_svg.py render-spec --input -`):
```json
{"shared":{"hub":{"type":"circle","cx":640,"cy":370,"r":116}},
 "items":[
  {"operation":"subtract","id":"wing-tl","fill":"#1D4ED8","operands":[{"type":"rect","frame":[150,180,478,178],"rx":14},{"$ref":"hub"}]},
  {"operation":"subtract","id":"wing-tr","fill":"#0284C7","operands":[{"type":"rect","frame":[652,180,478,178],"rx":14},{"$ref":"hub"}]},
  {"operation":"subtract","id":"wing-bl","fill":"#0F766E","operands":[{"type":"rect","frame":[150,382,478,178],"rx":14},{"$ref":"hub"}]},
  {"operation":"subtract","id":"wing-br","fill":"#334155","operands":[{"type":"rect","frame":[652,382,478,178],"rx":14},{"$ref":"hub"}]}
 ]}
```

**2) Segmented Ring Orbit** (`donut` + crossed gap bars → `shape_boolean_svg.py render-spec --input -`):
```json
{"shared":{"gap":{"type":"rect","frame":[430,364,420,12]}},
 "items":[{"operation":"partition","id":"ring","exclude_cutters":true,
           "fills":["#0D47A1","#1976D2","#0F766E","#475569"],
           "operands":[{"type":"preset","preset":"donut","frame":[460,190,360,360],"adjustments":{"adj":"24%"}},
                       {"$ref":"gap"},{"$ref":"gap","rotate":90}]}]}
```

**3) 3D Rising Staircase + Radial Orbit Arcs** (`preset_shape_svg.py render-batch --input -`):
```json
[{"preset":"cube","id":"step-1","frame":[120,440,220,160],"fill":"#93C5FD","adjustments":{"adj":"18%"}},
 {"preset":"cube","id":"step-2","frame":[380,360,220,240],"fill":"#3B82F6","adjustments":{"adj":"18%"}},
 {"preset":"cube","id":"step-3","frame":[640,270,220,330],"fill":"#1D4ED8","adjustments":{"adj":"18%"}},
 {"preset":"blockArc","id":"orbit-a","frame":[920,220,240,240],"fill":"#0F766E","adjustments":{"adj1":"270deg","adj2":"45deg","adj3":"20%"}},
 {"preset":"arc","id":"orbit-dash","frame":[900,200,280,280],"fill":"none","stroke":"#64748B","stroke_width":2,"stroke_dasharray":"6,4","adjustments":{"adj1":"60deg","adj2":"250deg"}}]
```

**4) Consulting Tabs, Signpost & Brace Assembly** (`preset_shape_svg.py render-batch --input -`):
```json
[{"preset":"round2SameRect","id":"col-tab","frame":[100,180,280,44],"fill":"#1E3A5F","adjustments":{"adj1":"50%","adj2":"0%"}},
 {"preset":"homePlate","id":"banner-r","frame":[100,260,360,54],"fill":"#1D4ED8","adjustments":{"adj":"18%"}},
 {"preset":"rightBrace","id":"group-brace","frame":[500,180,36,360],"fill":"none","stroke":"#64748B","stroke_width":2},
 {"preset":"wedgeRoundRectCallout","id":"milestone-note","frame":[580,220,300,110],"fill":"#F8FAFC","stroke":"#1D4ED8","stroke_width":1.5}]
```

## 3–5. Key Boundaries

| Concern | Behavior |
|---|---|
| Shape text | Stays outside atomic preset fragments as editable sibling `<text>` |
| Open strokes | For an unfilled `arc` or connector, add `--marker-start "url(#tip)"` or `--marker-end "url(#tip)"` to the stroked preset. Define the matching marker in page `<defs>` per [`shared-standards-core.md`](./shared-standards-core.md) §1.1. Connectors stay unconnected. |
| Gradient / pattern / dash | Supported directly on `preset_shape_svg.py` (solid/gradient/pattern fill; solid/gradient/dash stroke); exports as native `a:gradFill`, `a:pattFill`, and line dashes |
| Shadows & glows | Pass one page-defined §6.4 filter via `--filter-id` (shape presets only) |
| Booleans in PPTX | Export as editable `a:custGeom` (discarding operand history); keep siblings independent when separate editing or Morphing matters |

## 6. Boolean Materialization Contract

- Replace the consumed source operands with the emitted `<path>` fragment(s) at the primary operand's z-order; never leave original operands behind.
- Coordinates are already baked into root SVG space — never re-apply an ancestor `transform` from the source operands onto the output path(s).
- Structured routes: operand structured identity (`data-pptx-layer`, `data-pptx-placeholder`, `data-pptx-carrier`) never transfers automatically — re-declare `data-pptx-layer="master|layout"` if promoted, and never let multiple `fragment`/`partition` outputs impersonate one single-carrier slot.

---

## 7. Shape-Only Dimensional Modelling Techniques

All built from native geometry + gradients so every technique survives PowerPoint export:

- **7.1 Alternating light/dark gradient = 3D volume**: a 3-stop (`light · dark · light`) or 5-stop single-hue gradient reads as a curved cylinder, metallic band, or folded surface catching light (two-stop ramps read flat). Hold one light direction per page and omit strokes so facets meet cleanly.
- **7.2 Reflection without reflection filter**: duplicate and flip with `transform="translate(0, 2·y_bottom) scale(1, -1)"`, keep the top 10–25%, overlay a fade gradient from transparent to the exact page background hex, and set reflection opacity to 60–70%.
- **7.3 `partition` as layered modelling**: slice one parent triangle, circle, or `donut` with bars via `shape_boolean_svg.py render-spec` (`partition` + optional `exclude_cutters` and `fills`) so every tier inherits exact parent contours without protruding cutter tails.
- **7.4 Soft edges via gradients**: contact shadow = dark-to-transparent `radialGradient` ellipse; spotlight = fading cone/ellipse; dissolving edge = transparent-to-background linear fade rectangle.
- **7.5 Ground plane & staging**: anchor floating heroes, cylinders, or awards with a low-contrast shallow ellipse or receding trapezoid beneath, fading into the background.
