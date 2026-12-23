> See [`svg-image-embedding.md`](./svg-image-embedding.md) for SVG image syntax and crop-policy enforcement.

# Image Layout Specification

Neutral geometry and review rules for image placement. Select each region from page hierarchy first, then apply the matching calculation below.

---

## 1. Geometry Notation & Measured Source Rule

`(x0, y0, W, H)` selected region; `(ws, hs)` measured source size; `R = ws / hs`; `Q = W / H`; `g`, `gx`, `gy` gaps; `ax`, `ay ∈ [0,1]` anchor fractions (`0.5` = centered). All dimensions are finite and positive; **always derive `R` from current measured source data** (`analysis/image_analysis.csv`, or root `width`/`height` falling back to `viewBox` for standalone `.svg`), never a planned size.

---

## 2. Aspect-Ratio Placement

```text
contain (meet): s = min(W / ws, H / hs)   # complete source visible
fill   (slice): s = max(W / ws, H / hs)   # covers (W, H) without distortion; use only when crop permits and focus stays intact
w = ws × s;  h = hs × s;  x = x0 + ax × (W - w);  y = y0 + ay × (H - h)
```

**Narrative intent before geometry**: choose whether the image is a hero/full-bleed page, a canvas for native evidence overlays (`#P2-*`), a receded backdrop, a coequal block, or a small accent — do not default every image page to side-by-side. On portrait canvases and `4:3` (`ppt43`), narrow side columns often read worse than stacked regions. Complete source or required edge detail → contain; region coverage preserving focal content → fill; complete source plus detail view → one contain placement plus a justified crop.

---

## 3. Single Image & Multi-Image Grids

- **Adjacent split**: divide `W - g` (or `H - g`) by positive visual weights `q_item` and `q_other`; the source ratio shapes the image inside its region, not the page split. Overlays keep image and overlay regions independently measurable; insets select `(xi, yi, Wi, Hi)` and reapply §2.
- **Grids & weighted tracks** (`c` columns, `r` rows; equal cells use `u[j] = v[k] = 1` for peer comparison; spanning items sum their tracks plus crossed gaps):
  ```text
  column_width[j] = (W - (c - 1) × gx) × u[j] / sum(u)
  row_height[k]   = (H - (r - 1) × gy) × v[k] / sum(v)
  ```

---

## 4. Free Multi-Item Composition

**Mandatory**: for montage, arc, overlap, or non-grid layouts, give every carrier a finite center `p[i] = (cx[i], cy[i])`, positive size `(w[i], h[i])`, and explicit stacking rank `z[i]` for every intended overlap; verify the visible union against `(W, H)`. Omit a parent contour `P` unless it visibly controls silhouette, seam, reveal, or attachment.

**Default — shared direction (may override with a bounded disorder rule when deliberate disorder serves the job)**: derive related carriers from one direction generator. For direction `θ`: `d = (cos θ, sin θ)`, `n = (-sin θ, cos θ)`, `p[i] = p0 + t[i] × d + e[i] × n`.

| Generator | Executable rule |
|---|---|
| `vector` | `t[i+1] = t[i] + advance[i]` (`advance[i] > 0`); control overlap through `advance[i]` |
| `shared-baseline` | `B(t) = b + t × d`; `p[i] = B(t[i]) + r[i] × n` (`r[i]` = half-extent along `n`) aligns one edge across varied sizes |
| `curve-spine` | Ordered `u[i]` on `C(u)` (`‖C'(u[i])‖ > 0`); `d[i] = normalize(C'(u[i]))`, `n[i] = (-d[i].y, d[i].x)`, `p[i] = C(u[i]) + e[i] × n[i]` |
| `panel` | Convex quad `A,B,C,D` (consistent winding): `F(u,v) = (1-u)(1-v)A + u(1-v)B + uvC + (1-u)vD`; split monotone `u`/`v` intervals into 2D quad cells |

**Angle mechanisms**: clip-shape angle (bitmap upright, contour angled), parent-group rotation (rotate carriers/frames/labels together around one pivot), or curve-spine tangent `atan2(d[i].y, d[i].x)`. Keep SVG panels flat without shear, skew or projective transforms.

**Continuous scene across separate windows** (`#M1-11`) — Apply the uniform fill scale in §2 once to the bounding box of all windows, including gaps. Let `(x, y, w, h)` be the resulting full scaled image on the slide. For each window box `(xi, yi, wi, hi)` inside that image, reuse the same source and calculate its crop.

```python
crop = ((xi - x) / w, (yi - y) / h, wi / w, hi / h)
g.photo(xi, yi, wi, hi, source, crop=crop, clip=outline)
```

Keep `outline` in slide coordinates. Omit `clip` for a rectangular window. A landmark crossing a gap should resume at the same scale and position on the far side. See [`executor-image.md`](./executor-image.md) §1 for registration and [`svg-effects.md`](./svg-effects.md) §6.5 for raw SVG.

---

## 5. Invariants

- Never stretch an image to fit residual space — recompose regions, adjust gaps, or switch between contain and fill.
- Never let fill crop out focal or required content — adjust anchor, enlarge region, or switch to contain.
- Keep peer scale, spacing, and shared direction consistent (or explicitly weighted/bounded) and remove any parent contour with no visible structural role.
- For actual Office camera presets see [native picture treatments](./svg-effects.md#native-picture-treatments). Use upright, focal-safe crops in 2D quadrilateral frames for simulated depth.
