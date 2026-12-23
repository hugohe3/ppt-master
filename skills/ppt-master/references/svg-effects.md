> See [`shared-standards-core.md`](./shared-standards-core.md) for the mandatory SVG foundation.

# SVG Effects and Geometry Specification

Use this module for advanced paint, filters, picture crops, transforms, and geometry. Generate Executor loads it on demand ([`executor-base.md`](./executor-base.md)); other SVG routes load it per [`shared-standards-core.md`](./shared-standards-core.md). [`svg-contract.md`](../scripts/docs/svg-contract.md) Part II gives the checker and exporter grammar under matching §§6.2–6.10.

Unqualified §1, §2, §4 references point to `shared-standards-core.md`; §6 references are local.

## 6. Advanced SVG Effects and Authoring Techniques

Apply advanced effects only when they materially improve hierarchy, legibility, semantics, or style fit — never as a quota.

### 6.1 Availability, Precedence, and Fidelity

| Native capability | Section |
|---|---|
| Paint, alpha, gradients, and editable text picture fills | §§6.2–6.3 |
| Outer shadow, glow, image filters, and registered picture crops | §§6.4–6.5 |
| Line styles, markers, and editable text runs | §§6.6–6.7 |
| Transforms, static reuse, freeforms, radial data, and layers | §§6.8–6.11 |
| Effects requiring prepared assets or alternative geometry | §6.12 |

**Precedence** — Apply the technical contract, then locked or Quick Mode anchors, active `visual_style`, and page purpose. Keep authoritative text and data native. Derive paint from deck anchors and contextual tints. Review meaning-bearing `Approximate` exports in PowerPoint.

**Image-treatment implementation map** — Compose supported effects in SVG. For pixel changes, use the prepared derivative or registered layers. Return missing assets upstream.

---

### 6.2 Color, Alpha, and Opacity

Write solid paint as `#RRGGBB`, `none`, or `url(#id)`. Put alpha on the owning channel (`fill-opacity`, `stroke-opacity`, `stop-opacity`, `flood-opacity` in `0..1`); use element `opacity` only on `<image>` or an atomic object fading all channels together; prefer descendant alpha over group opacity.

---

### 6.3 Gradients and Paint Effects

**Gradients** — Define `<linearGradient>` or `<radialGradient>` directly in `<defs>` with at least two explicit-color stops at non-decreasing offsets in `0..1` (`objectBoundingBox`). Linear export preserves the angle (`Native-normalized`); radial export normalizes the outer circle and retains the focus (`Approximate`; keep focus `(fx, fy)` strictly inside the outer circle `r`).

**Gradient targets** — Text accepts gradient fills only. For images, place paint on separate overlay geometry. A gradient stroke fails if either intrinsic width or height is zero. Use a closed filled band for a horizontal or vertical gradient.

**Native text picture fill** — Reference a single-image `<pattern>` directly on `<text>` or a non-positional `<tspan>`. Use `data-pptx-text-image-fill="stretch"` (`Native-normalized`) or `"tile"`. Keep the texture legible and put alpha on the text. Leave the image free of styling, effects, clips, and transforms. For 54 preset patterns (which also preserve independent foreground and background alpha from matching child paints) see [`native-data-interface.md`](./native-data-interface.md) §1.

```xml
<defs>
  <pattern id="titleTexture" data-pptx-text-image-fill="stretch"
           patternUnits="objectBoundingBox" patternContentUnits="objectBoundingBox" width="1" height="1">
    <image href="../images/texture.png" x="0" y="0" width="1" height="1" preserveAspectRatio="none"/>
  </pattern>
</defs>
<text x="96" y="220" fill="url(#titleTexture)" fill-opacity="0.85" font-size="72">Title</text>
```

---

### 6.4 Native Shadows and Glow

**Filter** — Reference a direct `<defs><filter>` with the XML attribute `filter="url(#id)"`. One filter maps to one `Approximate` effect. A non-zero offset (`|dx|` or `|dy|` above `0.01`) produces an outer shadow. Zero or negligible offset produces a glow.

```xml
<defs>
  <filter id="effect">
    <feDropShadow dx="…" dy="…" stdDeviation="…" flood-color="#RRGGBB" flood-opacity="…"/>
  </filter>
</defs>
```

**Targets** — Apply to `<rect>`, `<circle>`, `<polygon>`, `<path>`, `<text>`, unclipped `<image>`, or helper-authored shape presets and validated compact connectors. Ordinary groups and `<tspan>` cannot carry filters. For clipped images follow §6.5.

**Blur graph** — The full `feGaussianBlur` + optional `feOffset` + `feFlood` + `feComposite` (in) + `feMerge` graph also maps to shadow or glow. Never author bare blur (§6.12).

---

### 6.5 Image Treatments and Crop Wrappers

**Ordinary images** — Use a decodable `href` and positive `width` and `height`. Use aligned `meet` for complete display. For shaped images use `preserveAspectRatio="xMidYMid slice"` or a frame matching the natural ratio. Check text contrast against the actual visible image.

**Clipped-image filter** — Keep `clip-path` on the `<image>` and put `filter` on an outer `<g>` whose sole visual child is that image. Never put both on the same `<image>`.

**Registered crops** — Reserve nested `<svg>` for a crop with exactly one direct `<image>`. Express the source window `u v w h` in unit coordinates. Use `none` on both levels of this wrapper, even when shaped. The ordinary `slice` rule does not apply inside it. Match the outer frame ratio to the cropped pixels to prevent stretching.

```xml
<svg x="…" y="…" width="…" height="…"
     viewBox="u v w h" preserveAspectRatio="none" overflow="hidden">
  <image href="../images/…" x="0" y="0" width="1" height="1" preserveAspectRatio="none"/>
</svg>
```

**Shaped crop** — Set `data-pptx-crop="1"` on the outer `<svg>`. Apply `clip-path` to the inner image using `userSpaceOnUse` geometry matching the unit-space `viewBox`. For the full source (`0 0 1 1`), use an ordinary image.

---

### 6.6 Lines, Connectors, Borders, and Markers

**Lines** — Native preset `stroke-dasharray` sequences (commas or spaces): `none` (`solid`), `1,3` (`dot`), `4,4` or `6,3` (`dash`), `8,4` (`lgDash`), `4,4,1,4` (`dashDot`), `8,4,2,4` (`lgDashDot`), `8,4,2,4,2,4` (`lgDashDotDot`); system dashes: `2,2` (`sysDot`), `3,3` (`sysDash`), `3,3,1,3` (`sysDashDot`), `3,3,1,3,1,3` (`sysDashDotDot`). For a custom dash use one positive unitless `dash gap` pair (longer custom arrays keep only the first pair). `stroke-dashoffset` is specific to §6.10. Caps support `butt|round|square`, joins `miter|round|bevel`, unitless `stroke-miterlimit ≥ 1`, and `vector-effect="non-scaling-stroke"` resolves to native line width.

**Markers** — Match solid marker paint to matching solid line paint using fill for closed ends and stroke for open ends (gradient strokes cannot combine with line-end markers). Marker `<path>` commands must use explicit `M`/`L` per vertex (no `H`/`V`/curves); `markerWidth` maps to DrawingML `sm` (`≤ 2.0`), `med` (`2.0–3.5`), or `lg` (`≥ 3.5`) relative to `stroke-width`. See §1.1 for native line-end geometry.

---

### 6.7 Advanced Text Treatments

Canonical attributes only: `font-weight` (`normal`/`bold`/`100..900`; DrawingML collapses bold at `600`), `font-style` (`normal`/`italic`), `text-anchor` (on `<text>` or ancestor), `text-decoration` (`underline`, `line-through`, or both), direct `baseline-shift="super|sub"` on `<tspan>` (raw SVG keeps its own `font-size` without auto-shrinking; `svg_slide.py` defaults sub/sup to `0.68×` unless `size` is passed), unitless-px `letter-spacing` & `font-size`, and `xml:space="default|preserve"`. Supported run treatments: inline `<tspan>` emphasis (independent fill/alpha/weight/size/spacing; scalar inline `dx` shifts run spacing but disables bullet promotion), solid outline (`stroke` + `stroke-width`), gradient fill (§6.3), picture/texture fill (§6.3), `<text>` filter shadow/glow (§6.4), and native bullets (leading `· • ● ▪ ■ ◆ ◇ ◦ ‣` with solid fill/alpha promote to native bullets; gradient or picture-filled leading symbols remain ordinary text runs to preserve their fill). Generated text frames top-align.

Keep CJK tracking near/below 2% of `font-size` (>5% requires manual visual review). Text outlines are solid only and reject inherited `stroke-miterlimit`; `textPath`, masks, and text-image knockouts are unsupported. AI decorative lettering is a prepared `<image>`, never native WordArt/warp.

---

### 6.8 Transforms, Layering, and Static Reuse

Lowercase `translate`, `scale`, `rotate`, and orthogonal `matrix` only (no `skewX`/`skewY`/shear; `matrix` excludes rounded rects). `<text>` and text-bearing `<g>` accept translate-only lists or a single `rotate` (never scale text — set `font-size` directly). Native chart/table markers accept translate/scale only. Mirror geometry around `cx` in raw SVG with `translate(cx 0) scale(-1 1) translate(-cx 0)` (never mirror text, logos, or directional evidence).

Document order determines PowerPoint z-order. Local `<use>` (raw SVG) expands to cloned native shapes at export.

---

### 6.9 Freeform Shapes and Curves

All SVG path commands, `<polygon>`, and `<polyline>` export cleanly (arcs `Approximate`). Use finite unitless decimals, non-zero bounds, `Z` on filled shapes, `fill="none"` on open paths; never rely on `fill-rule="evenodd"` (use Boolean `subtract` or separate shapes). Prefer native primitives, presets, and Booleans (`native-shape-authoring.md`) before freeforms; use freeforms for organic silhouettes, custom curves, and hand-drawn styles. Rounded `<rect>` stays an adjustable native `roundRect` only when `rx == ry <= min(w,h)/2`.

---

### 6.10 Radial Data Geometry

- **Gauge** — For `max > min`, compute `p = clamp((v-min)/(max-min), 0, 1)` and `sweep = p * plannedSweep`. Omit the value arc at `p=0`. Track and value share center, radii, and start angle.
- **Sunburst** — Use one explicit annular `<path>` per node per radius band. Never rely on `evenodd` compound rings.
- **Thick-stroke ring shorthand** (`Approximate`) — Use only for rings insensitive to angle. PowerPoint starts 90° counterclockwise from SVG. Use explicit arcs for exact angles.

---

### 6.11 Layered Geometry

**Default** — Keep a consistent light direction across the slide. Layer treatments where each serves a distinct purpose. Align shared edges and preserve z-order across facets.

---

### Native picture treatments

**PowerPoint enhancements** — Start with the cross-renderer options in [`executor-base.md`](./executor-base.md) §1.3. LibreOffice may omit picture depth, reflections or soft edges and show curved type as straight. Keep the flat layout balanced and the copy legible without relying on a reflection to fill empty space. Check the native result in PowerPoint before removing an effect based on the preview.

Use `g.photo(..., effects={"camera":"perspectiveLeft", "reflection":.22})` for an editable Office exhibit. On `g.photos`, pass one dictionary or `None` per window. Use opposing `perspectiveLeft` / `perspectiveRight` for side views. Keep verification material flat. Reflection sets the fraction fading to zero. Set `yaw` in degrees between -90 and 90, excluding the endpoints. `soft_edge`, `inner_shadow`, `depth` and `bevel` use canvas units. Keep SVG filters separate.

Use `g.text(..., align="middle", box_h=110, warp="textArchUp")` or `textArchDown` with one line, one text run and top alignment. The SVG shows straight text. Check the exported curve for legibility and clearance.

### 6.12 Unsupported Effects and Native-Safe Alternatives

| Unsupported (Bake-required) | Native-safe alternative |
|---|---|
| Source/backdrop blur, `feTurbulence`, `feColorMatrix`, `feDisplacementMap` | Use a prepared bitmap for actual pixel changes. Native shadow and glow affect the silhouette only |
| Inner shadow, soft edge, reflection on non-picture SVG artwork | Explicit inset/highlight shapes or baked bitmap |
| `<mask>`, blend modes, knockouts | Direct geometry, `<clipPath>` on `<image>`, Boolean `subtract`, or bake |
| Unannotated `<pattern>` / `patternTransform` | [`native-data-interface.md`](./native-data-interface.md) preset pattern, supported geometry, or bake |
| Skew / shear matrix | Pre-transformed path coordinates; bake text/image |
