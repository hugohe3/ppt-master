> Default Generate also loads [`executor-base.md`](./executor-base.md); Quick loads this branch with its own §2 anchors.

# Executor Image Branch

Conditional Executor authority for image status handling, placement, crop behavior, and template-bundled images.

**Trigger**: any image in §VIII, the lock, Quick's active-context resource decisions, or a selected template.

**Contract — status handling** (enum and lifecycle in [`svg-image-embedding.md`](svg-image-embedding.md), reference syntax there too). Executor consumes only prepared assets; derivatives already exist and native treatments are SVG work.

| Status | Handling |
|---|---|
| `Existing` (user-provided) | Reference from `../images/`; a manifest-backed file also loads [`executor-web-image.md`](./executor-web-image.md) |
| `Generated` (Image_Generator) | Reference from `../images/`; a manifest-backed file also loads [`executor-web-image.md`](./executor-web-image.md) |
| `Sourced` (Image_Searcher) | Reference from `../images/`; read `image_sources.json` for attribution — load [`executor-web-image.md`](./executor-web-image.md) |
| `Needs-Manual` | Default uses a placeholder until Step 7; Quick blocks every required row, file presence notwithstanding |
| `Placeholder` | Dashed `<rect stroke-dasharray="8,4" …/>` plus description text |

**Template-bundled images**: [`apply-template-workspace.md`](../workflows/stages/apply-template-workspace.md) copies them into project `images/`; every page, including `mirror`, rebases the same bytes to exact `../images/<name>` (a transport rewrite, not a visual edit). Never keep a bare or source-template href.

**Contract — crop policy**: read the §VIII row and its lock projection (`source`, `crop`). On every slide that uses a `crop=no-crop` source (or legacy `| no-crop`), keep one visible complete instance with one of the nine legal `meet` anchors — never `none`, `clip-path`, `mask`, overflow clipping, or a nested crop viewport; an auxiliary same-slide detail or lens may crop the source only while that instance stays visible. `crop=adaptive` permits cropping without requiring it: choose `meet` or a focal-safe `slice` from purpose, ratio, focus, and container. A missing or conflicting projection returns upstream; the §VIII `Image pattern` is a Reference — a starting sketch adjusted freely unless labeled `(binding)`.

**Hard rule — same-source addressable crops, only when adopted**: no layout suggestion (including `#M1-11`) activates this transport, and `#M1-09` is a deliberate-offset treatment with no registered or Morph continuity. Use it only when independent crops must preserve one exact scene map or an explicit editable/Morph requirement needs them: reuse one exact `href` without slice assets, give every independent object a stable page-unique id and its own nested crop wrapper, and derive every wrapper `viewBox` from one shared source-to-page transform over the union of the visible containers, so gaps remove pixels without rescaling. The wrapper grammar and the shaped-frame clip form are [`svg-effects.md`](./svg-effects.md) §6.5; repeated crops or SVG/PPT drift fail. A compound clip on one `<image>` is `#M1-10`, not a substitute when the objects must stay independently editable or Morphable.

**Hard rule — visible-layer timing**: every crop, lens, scrim, comparison, evidence, or annotation layer an adopted motion plan needs already exists in the final SVG; the motion stage may regroup ordinary Slide-local content but never invents or modifies visible content. When no legal unit can serve a non-binding suggestion, simplify to available units, a page transition, or `none`; an unrepresentable explicit requirement follows failure recovery.

**Visual inspection for photo-led decks**: on photo-led decks, inspect key candidate assets (or one contact sheet) once before composing so you see natural negative space, light direction, horizon/roofline geometry, and focal points directly rather than guessing from CSV dimensions alone; never infer unstated facts or provenance from pixels, never substitute assets, and route an unresolved must-use asset through failure recovery. Use `preserveAspectRatio="xMidYMid slice"` (or match the image frame to the source aspect ratio) on every clipped/shaped image — fall back to unclipped `meet` when focus is uncertain (never combine `clip-path` with a mismatched `meet` frame, which stretches in PowerPoint).

## 1. Image Composition & Non-Rectangular Shaping

Shape `adaptive` images selectively to echo the subject's geometry and page hierarchy (keep `crop=no-crop` evidence complete and unclipped):

- **Restraint & subject fit**: clean full-bleed photos and unclipped rectangles remain the natural default for most supporting shots, multi-photo grids, and preview strips. Apply non-rectangular `<clipPath>` silhouettes purposefully on heroes, close-ups, or thematic comparisons where the contour echoes the subject — and if using an occasional corner chamfer, orient it toward the composition's open edge rather than stamping uniform top-right `snip1Rect` cuts across every card.
- **One direction generator per image group**: different visual roles mix silhouettes freely on one slide (e.g., a rectangular panoramic hero beside a circular close-up medallion or matched oval comparison pair). Within an adjacent peer group or collage, share one geometric generator so shared gutters stay parallel and even (matching corners/curves, same-slope parallelograms, or parallel diagonal cuts across one panel — optionally echoing the hero's slope on companion `parallelogram` frames or a fine accent edge line).
- **Edge finishing & captions**: a crisp accent hairline or slash line integrates shaped edges into the canvas; keep captions outside slanted/curved borders or clip any caption scrim with the exact same `<clipPath>` so rectangular bars never protrude past slanted edges.

| Visual move | Best when | Native SVG form (`adaptive` images) |
|---|---|---|
| **Full-bleed edge split** | Hero scenes, portraits with quiet sky/margin | Edge-to-edge half-canvas or top-band `slice` photo + directional scrim; title sits in the quiet half |
| **Sweep / stadium pill** | Organic curves, paired historical-vs-modern views | Opposite-corner large radius (`A r r …`) or horizontal full-pill `<rect rx="h/2" ry="h/2"/>` |
| **Circular medallion** | Portraits, material close-ups, radial hubs | `<clipPath><circle …/></clipPath>` covering the frame + optional thin concentric ring |
| **Architectural arch** | Vertical portals, towers, cultural spaces | `<clipPath><path d="M x y2 L x y1 A r r 0 0 1 x2 y1 L x2 y2 Z"/></clipPath>` |
| **Parallel diagonal split** | Bridges, skylines, deconstructivist collages | `<clipPath><polygon points="…"/></clipPath>` keeping shared seams strictly parallel |
| **Selective corner chamfer** | Occasional hero accent on modern architectural plates | Single or opposite-diagonal 24–44 px 45° `<clipPath><path …/></clipPath>` oriented toward open space |
| **Matching silhouettes** | Numbered photo series | Mask with `diamond --as-clip-path`; repeat as hollow outline + small solid numbered badge |
| **Layered photo + plate** | Dense caption or pull quote on a hero scene | Hero overlapped by a clean white/tinted plate or offset backplate (non-colliding text) |

```xml
<defs>
  <clipPath id="heroClip"><!-- any single-contour <circle>, <rect rx>, <polygon>, or <path> --></clipPath>
</defs>
<image href="../images/hero.jpg" x="…" y="…" width="…" height="…" preserveAspectRatio="xMidYMid slice" clip-path="url(#heroClip)"/>
```

[`image-layout-patterns.md`](./image-layout-patterns.md) and [`image-layout-spec.md`](./image-layout-spec.md) offer deeper catalog ideas and math on demand — neither is a quota or lock. Keep every subject recognizable at its final on-slide size (never crush a hero photo into a tiny stamp).

**Reference — motion-ready layering**: when custom motion is active ([`executor-base.md`](./executor-base.md) §1), put each independently animated or Morphing image unit in its own descriptive direct-root `<g id>` (overlapping bounding boxes with companion rings, frames, or non-colliding text groups are fully allowed).
