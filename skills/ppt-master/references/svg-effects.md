> See [`shared-standards-core.md`](./shared-standards-core.md) for the mandatory SVG foundation.

# SVG Effects and Geometry Specification

Authority for advanced paint, effects, transforms, freeform/radial geometry, and constructed visual styles. Load once on the first page reaching beyond `executor-base.md`'s everyday block and retain for the rest of the run. Full checker/exporter grammar for §§6.2–6.10 lives in [`svg-contract.md`](../scripts/docs/svg-contract.md) Part II under matching section numbers.

Unqualified §1, §2, §4 references point to `shared-standards-core.md`; §6 references are local.

## 6. Advanced SVG Effects and Authoring Techniques

Apply advanced effects only when they materially improve hierarchy, legibility, semantics, or style fit — never as a quota.

### 6.1 Availability, Precedence, and Fidelity

Precedence: technical contracts below → locked/Quick project anchors → active `visual_style` → per-page communication job. Keep authoritative text and data native; combine techniques only when they serve distinct jobs; align contour, light, and z-order to one dominant scaffold. Review `Approximate` exports in PowerPoint when the effect carries meaning.

#### Visual Job Router

| Visual job | Technique | Section |
|---|---|---|
| Direction, continuous value, or focus | Linear/radial gradient or channel alpha | §6.2 / §6.3 |
| Card/picture elevation or plane separation | Outer shadow (`feDropShadow`), restrained glow, or hairline | §6.4 |
| Native copy over photography | Directional scrim, bottom fade, vignette/spotlight, wash, faux glass | §6.5 |
| Relationship state, direction, or exact grid | Dash rhythm, markers, gradient stroke, multi-subpath grid | §6.6 / §6.3 |
| Load-bearing inline figure or display text | Nested `<tspan>` fill/weight, underline/strike, `baseline-shift`, tracking, outline, picture fill, glow | §6.7 / §6.3 / §6.4 |
| Tilt, mirror, or repeated geometry | `rotate`, `translate`, `scale`, local `<use>` (never mirror text/logos/directional evidence) | §6.8 |
| Hand-drawn, print, pixel, faceted, ribbon, or paper-cut look | Constructed style recipes | §6.11 |
| Unmatched silhouette, arc/donut/gauge, custom arrowhead | Freeform cubic paths, explicit arcs, calculated polygon arrowhead | §6.9 / §6.10 |
| True blur, dense texture, blend mode, skew | Native-safe alternative or prepared/baked asset | §6.12 |

#### Image-Treatment Map (Reference)

- Scrim / wash / fade / grid (`M2-01/03/04/08/09`): explicit linear/solid overlay rects (§6.5).
- Atmospheric wash / watermark (`M2-06/07`): reduced `<image opacity>` + optional wash (§6.2 / §6.5).
- Vignette / spotlight (`M2-02/05`): radial overlay with `fx/fy` inside focus circle (§6.3 / §6.5).
- Lifted frame / hairline / contour (`M3-01/02/04/05`): shadow on support shape or registered stroke (§6.4 / §6.6).
- Rotation / Riso offset (`M3-03`, `M1-09`): transform + offset duplicate layer (§6.8 / §6.11).
- Cutouts / openings / paper cut (`M1-01..08`): direct `<clipPath>`, Boolean (`native-shape-authoring.md` §6), or layered paths (§6.11) — never `<mask>`.
- True blur / duotone / frost / desaturation (`A1-02..04`, `A3-02/03`): prepared bitmap derivative (`image_treat.py`, §6.12).

Colors in examples below demonstrate syntax only; real slides derive paint from active deck anchors and contextual tints.

---

### 6.2 Color, Alpha, and Opacity

Write solid paint as `#RRGGBB`, `none`, or `url(#id)`. Put alpha on the owning channel (`fill-opacity`, `stroke-opacity`, `stop-opacity`, `flood-opacity` in `0..1`); use element `opacity` only on `<image>` or an atomic object fading all channels together; prefer descendant alpha over group opacity.

---

### 6.3 Gradients and Paint Effects

Direct `<linearGradient>` / `<radialGradient>` in `<defs>` with ≥2 explicit-color stops at non-decreasing `0..1` offsets (`objectBoundingBox` only; no `gradientTransform`, `spreadMethod`, or CSS gradients). Linear exports as angle (`Native-normalized`); radial keeps focus `fx/fy` and normalizes outer circle (`Approximate`). Text accepts gradient fill only; images use §6.5 overlay rects instead. Gradient strokes require non-zero width AND height — author horizontal/vertical gradient ribbons as closed filled bands.

```xml
<defs>
  <linearGradient id="flow" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0%" stop-color="#2563EB"/>
    <stop offset="100%" stop-color="#10B981" stop-opacity="0.7"/>
  </linearGradient>
</defs>
<path d="M100 200 C260 80 420 320 620 180" fill="none" stroke="url(#flow)" stroke-width="12"/>
```

**Native text picture/texture fill**: fill `<text>` (or non-positional `<tspan>`) with a single-image `<pattern>` carrying `data-pptx-text-image-fill="stretch"` (`Native-normalized`) or `"tile"`. Use a near-uniform material/texture so letters stay readable against the ground (high-contrast scenes break glyph readability). Preset hatch/dot patterns live in [`native-data-interface.md`](./native-data-interface.md).

```xml
<defs>
  <pattern id="titleTexture" data-pptx-text-image-fill="stretch"
           patternUnits="objectBoundingBox" patternContentUnits="objectBoundingBox" width="1" height="1">
    <image href="../images/cloud-texture.png" x="0" y="0" width="1" height="1" preserveAspectRatio="none"/>
  </pattern>
</defs>
<text x="96" y="220" fill="url(#titleTexture)" fill-opacity="0.85"
      font-family="Microsoft YaHei" font-size="72" font-weight="700">国风之美</text>
```

---

### 6.4 Shadows, Glow, and Elevation

Direct `<defs><filter>` referenced by direct `filter="url(#id)"` on `<rect>`, `<circle>`, `<polygon>`, `<image>`, `<path>`, `<text>`, or compact authored preset `<g>` (forbidden on `<tspan>` and ordinary `<g>`). Built from `<feDropShadow>` or `feGaussianBlur` + `feOffset` + `feFlood` + `feComposite(in)` + `feMerge`. Non-zero `dx`/`dy` → outer shadow; `dx="0" dy="0"` → native glow (use an accent color for glow). Both are `Approximate`.

```xml
<defs>
  <filter id="softShadow" x="-15%" y="-20%" width="130%" height="150%">
    <feDropShadow dx="0" dy="6" stdDeviation="8" flood-color="#000000" flood-opacity="0.10"/>
  </filter>
  <filter id="titleGlow" x="-30%" y="-30%" width="160%" height="160%">
    <feGaussianBlur in="SourceAlpha" stdDeviation="6" result="b"/>
    <feFlood flood-color="#38BDF8" flood-opacity="0.45" result="c"/>
    <feComposite in="c" in2="b" operator="in" result="g"/>
    <feMerge><feMergeNode in="g"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
</defs>
```

| Level | Use | `dy` | `stdDeviation` | Alpha |
|---|---|---:|---:|---:|
| Resting | Lifted card over photo/panel | 2–4 | 4–8 | 0.06–0.10 |
| Raised | Primary CTA, focal callout, overlay | 6–10 | 10–16 | 0.12–0.20 |
| Glow | Short display text, KPI, focal accent | 0 | 4–8 | 0.35–0.55 |

Keep one consistent shadow direction per slide (default `dx="0"`, `dy="4..8"`). Pick one separation tool per container (shadow, hairline, gradient, or tint — do not stack); keep floor peers/dividers unshadowed. On strict renderers, stack 2–3 offset translucent shapes behind the object (`0.03–0.05` alpha, `Native-stable`).

---

### 6.5 Image Treatments, Overlays, and Glass-like Surfaces

Every `<image>` needs positive `width`/`height`, decodable local/data-URI `href`, and aligned `preserveAspectRatio` (`xMidYMid slice` for cover/clip, `meet` for contain, `none` for stretch). A `<clipPath>` disables `meet` frame-fit — always use `slice` (or match native ratio) on clipped images. Never put `clip-path` and `filter` on the same `<image>`: put the `filter` on an outer `<g>` whose sole child is the clipped `<image>`. Nested `<svg>` is exclusively the unit-space crop wrapper (`svg-contract.md` §6.5).

| Overlay | Construction (back-to-front: image → overlay → text) | Typical alpha |
|---|---|---|
| Directional scrim | Linear rect darkest behind text | `0%: 0.88 → 55%: 0.30 → 100%: 0` |
| Bottom title fade | Vertical linear rect over lower band | `#000000` `0 → 0.72` |
| Vignette / spotlight | Radial rect (`fx/fy` inside focus circle; outer rim approximate) | `#000000` `0 → 0.58` |
| Brand wash | Directional linear brand tint | `0.80 → 0.10` |
| Grid scrim | Seamless no-stroke rects with slight irregular alpha variation | Subordinate (avoid checkerboard) |
| Faux glass | Visible field + diagonal white linear panel (`0,0→1,1`) + light hairline stroke | Fill `0.38 → 0.12`; stroke `0.55` |

True source/backdrop blur requires a prepared bitmap derivative (§6.12).

---

### 6.6 Lines, Connectors, Borders, and Markers

Presets map cleanly to PowerPoint dashes: `4,4` / `6,3` (separator/dash), `2,2` (`sysDot` / subtle dotted), `8,4` (`lgDash` / optional flow), `8,4,2,4` (`lgDashDot` / technical), or one custom `dash gap` pair. Caps: `butt|round|square`; joins: `miter` (crisp, optional `stroke-miterlimit="4"`), `round` (organic), `bevel` (technical); `vector-effect="non-scaling-stroke"` supported. Match marker paint to stroke (fill for closed arrows/dots, stroke for open arrows); pair a small `<circle>` marker (`oval` line-end) with solid or dashed `4,4` / `2,2` lines for crisp dot-to-dot or dot-to-arrow callout leaders, and use multi-subpath `<path>` for exact grids:

```xml
<defs>
  <marker id="dotEnd" orient="auto" viewBox="0 0 8 8" refX="4" refY="4" markerWidth="6" markerHeight="6"><circle cx="4" cy="4" r="3" fill="#1A73E8"/></marker>
</defs>
<line x1="100" y1="420" x2="500" y2="420" stroke="#1A73E8" stroke-width="2" stroke-dasharray="4,4" marker-start="url(#dotEnd)" marker-end="url(#dotEnd)"/>
<polyline points="100,200 200,100 300,200" fill="none" stroke="#1A73E8" stroke-width="3" stroke-linejoin="round"/>
<path d="M40 0V120 M80 0V120 M0 40H120 M0 80H120" fill="none" stroke="#2E6EA8" stroke-width="0.8"/>
```

---

### 6.7 Advanced Text Treatments

Canonical attributes only: `font-weight` (`normal`/`bold`/`100..900`), `font-style` (`normal`/`italic`), `text-anchor` (on `<text>` or ancestor), `text-decoration` (`underline`, `line-through`, or both), direct `baseline-shift="super|sub"` on `<tspan>`, unitless-px `letter-spacing` & `font-size`, and `xml:space="default|preserve"`. Supported run treatments: inline `<tspan>` emphasis, solid outline (`stroke` + `stroke-width`), gradient fill (§6.3), picture/texture fill (§6.3), `<text>` filter shadow/glow (§6.4), and native bullets (leading `· • ● ▪ ■ ◆ ◇ ◦ ‣`).

```xml
<text x="80" y="200" font-size="20" fill="#333333">2024年营收同比<tspan fill="#1A73E8" font-weight="bold">增长35%</tspan>达<tspan fill="#1A73E8" font-weight="bold">12亿元</tspan></text>
<text x="80" y="240" font-size="18" fill="#333333">Read <a href="https://example.com"><tspan text-decoration="underline">the guide</tspan></a> · CO<tspan baseline-shift="sub" font-size="13">2</tspan></text>
<text x="80" y="280" font-size="20" xml:space="preserve">Current <tspan fill="#999999" text-decoration="line-through">old</tspan> value</text>
```

Keep CJK tracking near/below 2% of `font-size` (>5% triggers review). Text outlines are solid only; `textPath`, masks, and text-image knockouts are unsupported. AI decorative lettering is a prepared `<image>`, never native WordArt/warp.

---

### 6.8 Transforms, Layering, and Static Reuse

Lowercase `translate`, `scale`, `rotate`, and orthogonal `matrix` only (no `skewX`/`skewY`/shear; `matrix` excludes rounded rects). `<text>` and text-bearing `<g>` accept translate-only lists or a single `rotate` (never scale text — set `font-size` directly). Native chart/table markers accept translate/scale only. Mirror geometry around `cx` with `translate(cx 0) scale(-1 1) translate(-cx 0)` (never mirror text, logos, or directional evidence).

Document order = PowerPoint z-order (background/image → scrim/shadow → geometry → labels/icons → top annotations). Local `<use>` expands to cloned native shapes at export.

---

### 6.9 Freeform Shapes and Curves

All SVG path commands, `<polygon>`, and `<polyline>` export cleanly (normalized to absolute `M/L` and cubic Béziers; arcs split to ≤90° cubics, `Approximate`). Use finite unitless decimals, non-zero bounds, `Z` on filled shapes, `fill="none"` on open paths; never rely on `fill-rule="evenodd"` (use Boolean `subtract` or separate shapes). Prefer native primitives, presets, and Booleans (`native-shape-authoring.md`) before freeforms; use freeforms for organic silhouettes, custom curves, and hand-drawn styles. Rounded `<rect>` stays an adjustable native `roundRect` only when `rx == ry <= min(w,h)/2`.

```xml
<path d="M80 300 C180 180 300 180 400 300 S620 420 720 300" fill="none" stroke="#2563EB" stroke-width="4" stroke-linecap="round"/>
```

---

### 6.10 Radial Geometry, Donuts, Gauges, Sunbursts, and Diagonal Arrowheads

Point on circle `(cx, cy)`, radius `r`, angle `θ°`: `x = cx + r*cos(θ*π/180)`, `y = cy + r*sin(θ*π/180)` (`-90°` = 12 o'clock). Clockwise arc: `large-arc = 1` iff `|sweep| > 180°`; outer sweep `1`, inner return `0`; split full 360° rings into ≥2 arcs on both boundaries.

```xml
<!-- 75% donut: center (400,400), outer 180, inner 100, -90° → 180° -->
<path d="M400 220 A180 180 0 1 1 220 400 L300 400 A100 100 0 1 0 400 300 Z" fill="#2563EB"/>
```

- **Gauge**: `p = clamp((v-min)/(max-min), 0, 1)`, `sweep = p * plannedSweep`, omit value arc when `p=0`; track & value share center/radii/start.
- **Sunburst**: one explicit annular `<path>` per node per radius band (never `evenodd` compound ring).
- **Thick-circle dash shorthand (`Approximate`, non-angle-sensitive only)**: `<circle fill="none" stroke-width="48" stroke-dasharray="615.75 263.90" stroke-dashoffset="0"/>` (PowerPoint starts 90° CCW from SVG — use explicit arcs whenever start angle matters).
- **Diagonal filled arrowhead**: for `(x1,y1)→(x2,y2)` (`u = (dx,dy)/len`, `p = (-uy,ux)`), vertices `(x2,y2)`, `(x2-12*ux±5*px, y2-12*uy±5*py)`.

---

### 6.11 Constructed Technique Recipes

Explicitly constructed from native primitives when the active style calls for them (never browser filters):

| Technique | Construction |
|---|---|
| Faux glass | Translucent diagonal linear panel + light hairline over visible field (§6.5) |
| Paper cut | Ordered organic paths + one §6.4 shadow per layer (never on `<g>`) |
| Hand-drawn mark | Slightly rotated translucent highlighter `<rect>` + restrained `Q/C` strokes (`round` cap) |
| Ink wash | Layered low-alpha organic curves/strokes in one hue |
| Riso offset | Offset duplicate shape/text in second ink at lower alpha (no blend mode) |
| Pixel grid / Halftone | Integer-aligned rect cells or sparse calculated circles (bake dense full-slide screens) |
| Faceted / isometric | Shared-vertex polygons with one light direction and stepped lightness |
| Gradient ribbon / Line+area | Closed gradient-filled band; low-alpha area polygon beneath crisp line |

```xml
<rect x="80" y="80" width="240" height="28" fill="#FDE68A" opacity="0.72" transform="rotate(-1,200,94)"/>
<path d="M90 150 Q210 142 330 151" fill="none" stroke="#1F2937" stroke-width="3" stroke-linecap="round"/>
<g id="isometric-facets" transform="translate(520 160)">
  <polygon points="0,0 80,-24 160,0 80,24" fill="#60A5FA"/>
  <polygon points="0,0 0,48 80,72 80,24" fill="#3B82F6"/>
  <polygon points="80,24 80,72 160,48 160,0" fill="#2563EB"/>
</g>
```

---

### 6.12 Unsupported Effects and Native-Safe Alternatives

| Unsupported (Bake-required) | Native-safe alternative |
|---|---|
| Source/backdrop blur, `feTurbulence`, `feColorMatrix`, `feDisplacementMap` | §6.4 outer shadow/glow, translucent overlays, or prepared bitmap (`image_treat.py`) |
| Inner shadow, soft edge, reflection | Explicit inset/highlight shapes or baked bitmap |
| `<mask>`, blend modes, knockouts | Direct geometry, `<clipPath>` on `<image>`, Boolean `subtract`, or bake |
| Unannotated `<pattern>` / `patternTransform` | Multi-subpath grid, [`native-data-interface.md`](./native-data-interface.md) preset pattern, or bake |
| Skew / shear matrix | Pre-transformed path coordinates; bake text/image |

Note: zero-offset `feGaussianBlur` means glow, never backdrop blur.

---

### 6.13 Page-Level Composition Recipes (Back-to-Front Reference)

Omit any layer without a distinct job; open [`image-layout-patterns.md`](./image-layout-patterns.md) on demand for advanced photo layouts.

| Job | Back-to-front stack |
|---|---|
| Cover | Hero field → optional scrim/wash → sculptural contour/opening → native title (+ optional decorative lettering) |
| Divider | Image band or quiet field → restrained wash → recurring geometry → chapter number/title |
| Explanation | Quiet field → subtle anchor/contour → native hierarchy → inline `<tspan>` emphasis on key runs |
| Process / system | Context field → semantic connectors/chevrons/arcs → nodes/labels → optional focus accent |
| Evidence / metric | Context field → crisp chart/table or oversized KPI → native leaders/annotations |
| Comparison | Matched planes → divider or opposing wash → parallel labels → one contrast cue |
| Closing / CTA | Receded field → echoed deck motif → high-contrast native action |
| Cross-page motif | Reuse one contour, line language, or gradient direction; vary scale, crop, and placement by page job |
