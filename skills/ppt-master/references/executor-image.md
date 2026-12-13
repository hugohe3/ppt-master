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

Break the "all rectangular boxes" AI look on `adaptive` images. Treat each photo as an architectural or editorial silhouette integrated into the slide rather than an inset rectangle inside a hairline border (keep `crop=no-crop` evidence assets complete and unclipped):

| Visual move | Best when | Native SVG form (`adaptive` images) |
|---|---|---|
| **Full-bleed edge split** | Hero scenes, architecture, portraits with quiet sky/margin | Edge-to-edge half-canvas or top-band `slice` photo + directional scrim; title migrates into the quiet half |
| **Circular / oval medallion + arc ring** | Portraits, landmarks, focal case studies, radial hubs | `<clipPath><circle …/></clipPath>` covering the exact image frame + companion `blockArc` / dashed `arc` (`--stroke-dasharray "6,4"`) |
| **Architectural arch / dome** | Museums, buildings, cultural stories, vertical focal subjects | `<clipPath><path d="M x y2 L x y1 A r r 0 0 1 x2 y1 L x2 y2 Z"/></clipPath>` (exports as native custom picture geometry) |
| **Diagonal / chamfered wedge** | Bridges, dynamic skylines, motion, paired diptychs | `<clipPath><polygon points="…"/></clipPath>` echoing rooflines, cables, or split axes |
| **Reference — matching silhouettes** | Numbered photo series | Mask the photo with `diamond --as-clip-path`. Repeat the diamond as a larger hollow outline and a small solid badge with an editable number. |
| **Soft pill / rounded corner frame** | Calm editorial strips or inset companions | `<clipPath><rect x="…" y="…" width="…" height="…" rx="…"/></clipPath>` without heavy box borders |
| **Layered photo + floating plate** | Dense caption or pull quote meeting a hero scene | Hero photo overlapped by a clean white or tinted text plate or offset solid backplate (non-colliding text) |

```xml
<defs>
  <clipPath id="medallionClip"><circle cx="960" cy="360" r="210"/></clipPath>
  <clipPath id="archClip"><path d="M 760 660 L 760 280 A 210 210 0 0 1 1180 280 L 1180 660 Z"/></clipPath>
</defs>
<image href="../images/landmark.png" x="750" y="150" width="420" height="420" preserveAspectRatio="xMidYMid slice" clip-path="url(#medallionClip)"/>
```

[`image-layout-patterns.md`](./image-layout-patterns.md) and [`image-layout-spec.md`](./image-layout-spec.md) offer deeper catalog ideas and math whenever you want them — neither is a quota or lock; plain full-bleed or clean rectangular framing stays valid whenever a rectangular photograph reads strongest untouched. Keep the subject recognizable at its final on-slide size (never crush a hero photo into a tiny stamp).

**Reference — motion-ready layering**: when custom motion is active ([`executor-base.md`](./executor-base.md) §1), put each independently animated or Morphing image unit in its own descriptive direct-root `<g id>` (overlapping bounding boxes with companion rings, frames, or non-colliding text groups are fully allowed).
