> Machine metadata and validation details: [`svg-contract.md`](../scripts/docs/svg-contract.md) §1.4–§1.5. Full 187-name preset list: [`preset-shape-vocabulary.md`](./preset-shape-vocabulary.md) (resident with the core).

# Native Shape Authoring Reference

Author natively editable DrawingML presets and PowerPoint-style Boolean contours via two deterministic fragment helpers. Neither helper writes slide files or shape text (`p:txBody`) — insert returned fragments via normal page edits and keep text in editable `<text>` frames outside atomic presets.

## 1. The Two Fragment Helpers

```bash
# Single native preset (supports HEX, url(#grad|#pat) fill, url(#grad) stroke, --stroke-dasharray, --filter-id)
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py render rightArrow \
  --id p03-growth-arrow --frame 80 260 1120 80 \
  --fill "url(#rampGrad)" --stroke none --adjust "adj1=val 50000"

# Batch multiple presets for one page in a single call
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py render-batch --input -

# Inspect exact adjustment guides when needed
python3 ${SKILL_DIR}/scripts/preset_shape_svg.py describe chevron --compact

# One-command Boolean contour or batch array (no scratch SVG needed!)
python3 ${SKILL_DIR}/scripts/shape_boolean_svg.py render-spec --input - <<'EOF'
{"operation":"subtract","id":"wing-1","fill":"url(#wingGrad)","stroke":"none",
 "operands":[{"type":"rect","frame":[80,180,480,260],"rx":12},{"type":"circle","cx":560,"cy":310,"r":120}]}
EOF

# Or run Boolean directly on stdin/file SVG operands
python3 ${SKILL_DIR}/scripts/shape_boolean_svg.py render - --operation subtract --source body --source cutout --id result
```

- **Presets (`preset_shape_svg.py`)**: prints one compact atomic `<g data-pptx-authoring="preset">`. Batch ≥2 presets on a page with `render-batch --input -` (JSON array with required `preset`, `id`, `frame` `[x, y, w, h]`; optional `object_kind`, `name`, `fill`, `fill_opacity`, `stroke`, `stroke_dasharray`, `stroke_width`, `stroke_opacity`, `stroke_linecap`, `stroke_linejoin`, `filter_id`, `adjustments`). Fill supports `none`, `#RRGGBB`, or local `url(#id)` gradients/patterns; stroke supports `none`, `#RRGGBB`, local `url(#id)` gradients (presets containing horizontal/vertical single lines require solid HEX stroke), and strict project `stroke-dasharray` (`6,4`, `8,4`). Multi-path gradient presets export `Native-normalized` (`a:prstGeom` + `a:gradFill`). Connector presets require `--object-kind connector`, `--fill none`, and a visible stroke (unconnected `p:cxnSp`).
- **Hard rule — atomic & helper-owned**: never hand-write or hand-edit preset metadata or registry paths (including registry duplicate vertices); rerun the helper on any geometry/paint/filter change. Keep standalone presets top-level without `data-pptx-bounds` (`data-pptx-frame` owns bounds); place labels/siblings beside them in a bounded parent `<g>`. Avoid ancestor paint/opacity overrides.
- **Booleans (`shape_boolean_svg.py`)**: supports `union`, `combine`, `fragment`, `intersect`, and `subtract`. Prefer `render-spec --input -` (single JSON object or batch array) with explicit visible `fill`/`stroke` and operands of type `rect` (`frame` or `x/y/width/height`, `rx/ry`), `circle` (`cx/cy/r`), `ellipse`, `polygon` (`points`), `path` (`d`), `preset` (`preset`, `frame`, `adjustments`), or `text` (`text`, `x/y/font_size`, `font_family`, `font_weight`). Coordinates bake into root space; `fragment` emits `<id>-1`, `<id>-2`, … as separate editable paths. **Editability rule**: use `text` operands only when the glyph itself must form a cutout or silhouette; keep semantic copy as native `<text>`. Never run on mirror/preserve source structure.

## 2. Contour Selection & High-Craft Compound Patterns

Choose contours from the full 187-shape vocabulary by communication job, not syntax convenience (`<rect>` / `<circle>` / `<ellipse>` / `<line>` already map natively as primitives; use `preset_shape_svg.py` for every other stock contour; `shape_boolean_svg.py` when shapes must truly merge, notch, cut, or fragment; freeform `<path>`/`<polygon>` last). Respect `literal_only` / `scope` (never misuse `chartX`/`chartStar` as data charts or `actionButton*` as interactive buttons).

### 2.1 Commercial-Grade Compound Shape Patterns

Use macro compound geometry to give pure-vector and mixed slides genuine architectural structure (pick only what clarifies the slide's relationship; open bare typography stays equally valid):

| Architectural pattern | Native 1-command build |
|---|---|
| **3D rising progression** | 3–5 stepped `cube` presets ascending in height with coordinated tint ramp + bare milestone text above |
| **Radial hub & photo orbit** | Circular `<clipPath>` photo or center `<circle>` encircled by alternating `blockArc` wedges + dashed `arc` (`--stroke-dasharray "6,4"`) + open corner copy |
| **Notched radial wings** | 4–6 rounded rects subtracting a shared center circle via `shape_boolean_svg.py render-spec --input -` (`subtract` batch array) framing a bold center hub |
| **Petal / Venn convergence** | 3–4 rotated `teardrop` or translucent overlapping `<circle>` / `pie` presets radiating from one center |
| **Spanning momentum flow** | Wide gradient-filled `rightArrow` (`--fill "url(#ramp)"`) or `chevron` + 180° `blockArc` S-ribbon sweeping across open borderless columns |
| **Sliced pyramid / ring tiers** | Triangle, trapezoid, or annulus sliced by bars via `shape_boolean_svg.py render-spec` (`fragment`) into separately styled editable tiers |
| **Offset depth & aperture** | Solid offset backplate or L-frame behind a shaped photo or floating white panel overlapping a colored edge band |

## 3–5. Key Boundaries

| Concern | Behavior |
|---|---|
| Shape text | Stays outside atomic preset fragments as editable sibling `<text>` |
| Connectors | `bentConnector*`/`curvedConnector*` export unconnected with no arrowheads; use `<line>` + §1.1 marker for arrowed edges |
| Gradient / pattern / dash | Supported directly on `preset_shape_svg.py` (solid/gradient/pattern fill; solid/gradient/dash stroke); exports as native `a:gradFill`, `a:pattFill`, and line dashes |
| Shadows & glows | Pass one page-defined §6.4 filter via `--filter-id` (shape presets only) |
| Booleans in PPTX | Export as editable `a:custGeom` (discarding operand history); keep siblings independent when separate editing or Morphing matters |

## 6. Boolean Materialization Contract

- Replace the consumed source operands with the emitted `<path>` fragment(s) at the primary operand's z-order; never leave original operands behind.
- Coordinates are already baked into root SVG space — never re-apply an ancestor `transform` from the source operands onto the output path(s).
- Structured routes: operand structured identity (`data-pptx-layer`, `data-pptx-placeholder`, `data-pptx-carrier`) never transfers automatically — re-declare `data-pptx-layer="master|layout"` if promoted, and never let multiple `fragment` outputs impersonate one single-carrier slot.

---

## 7. Shape-Only Dimensional Modelling Techniques

All built from native geometry + gradients so every technique survives PowerPoint export:

- **7.1 Alternating light/dark gradient = 3D volume**: a 3-stop (`light · dark · light`) or 5-stop single-hue gradient reads as a curved cylinder, metallic band, or folded surface catching light (two-stop ramps read flat). Hold one light direction per page and omit strokes so facets meet cleanly.
- **7.2 Reflection without reflection filter**: duplicate and flip with `transform="translate(0, 2·y_bottom) scale(1, -1)"`, keep the top 10–25%, overlay a fade gradient from transparent to the exact page background hex, and set reflection opacity to 60–70%.
- **7.3 `fragment` as layered modelling**: slice one parent triangle, circle, or annulus with bars via `shape_boolean_svg.py render-spec` (`fragment`) so every tier inherits exact parent contours.
- **7.4 Soft edges via gradients**: contact shadow = dark-to-transparent `radialGradient` ellipse; spotlight = fading cone/ellipse; dissolving edge = transparent-to-background linear fade rectangle.
- **7.5 Ground plane & staging**: anchor floating heroes, cylinders, or awards with a low-contrast shallow ellipse or receding trapezoid beneath, fading into the background.
