> See [`shared-standards-core.md`](./shared-standards-core.md) for common SVG boundaries, [`svg-effects.md`](./svg-effects.md) §6.5 for crop/filter contracts, and [`svg-pipeline.md`](../scripts/docs/svg-pipeline.md) for Base64 finalization and export sizing flags.

# SVG Image Embedding Guide

Status lifecycle and canonical `<image>` embedding contract shared by Advanced Mode (`design_spec.md §VIII` + `spec_lock.md`) and Standard Mode (active context).

## Image Status Enum

| Status | Meaning | Executor Handling |
|---|---|---|
| `Existing` | User-supplied (`Acquire Via: user`) | `<image href="../images/<name>" …/>` |
| `Generated` | AI or `slice` output materialized | `<image href="../images/<name>" …/>` (unplaced `Illustration Sheet` stays out of slides) |
| `Sourced` | Web-sourced asset verified | `<image href="../images/<name>" …/>`; add inline credit only when `image_sources.json` marks `license_tier: attribution-required` ([`executor-web-image.md`](./executor-web-image.md)) |
| `Rendered` | Local script-rendered visual block (`Acquire Via: script`, e.g. `geo_map.py` basemap or non-chart visual plate) | `<image href="../images/<name>" …/>` (for `geo_map.py` maps, place at matching aspect or map `image_x`/`image_y` from `--coords-out` uniformly into the actual rendered `meet` image rect to draw native editable SVG pins, arcs, and labels) |
| `Needs-Manual` | Manual fulfillment required | Advanced Mode uses dashed placeholder until Step 7 readiness gate; Standard Mode blocks every required row until a validated replacement reaches terminal status |
| `Placeholder` | Intentionally deferred (`Acquire Via: placeholder`) | Dashed `<rect stroke-dasharray="8,4" …/>` + description |
| `Pending` / `Failed` / `Needs-Selection` | Non-terminal acquisition states | Resolved in Advanced Mode Step 5 / Standard Mode §2 before SVG authoring; never placed |

## Canonical `<image>` Form

```xml
<image href="../images/hero.png" x="0" y="0" width="1280" height="720" preserveAspectRatio="xMidYMid slice"/>
```

- Keep external relative `../images/<name>` references in `svg_output/` (never Base64 `data:` URIs — `finalize_svg.py` embeds those only into `svg_final/` preview).
- For ordinary images, unclipped `slice` supports all nine case-sensitive alignments (`xMin/xMid/xMax` × `YMin/YMid/YMax`) when source dimensions are readable, and `meet` accepts any legal alignment for a complete view. `none` scales axes independently. Follow [`executor-image.md`](./executor-image.md) §1 for `no-crop` and shaped images, and [`svg-effects.md`](./svg-effects.md) §6.5 for nested crops.
- `clip-path` on `<image>` follows [`shared-standards-core.md`](./shared-standards-core.md) §1.2; never combine `filter` and `clip-path` on the same `<image>`.
- **Optional alt text**: add `data-pptx-alt="<concise description>"` on key `<image>` or semantic `<g>` elements when accessible description aids review (`svg_to_pptx.py` writes non-empty trimmed text to `p:cNvPr/@descr`; omit rather than writing bare filenames).
- **Export boundary**: `svg_output/` through `svg_to_pptx.py` is the only native PPTX route (`svg_final/` is a self-contained preview only).
