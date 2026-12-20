> Default Generate also loads [`executor-base.md`](./executor-base.md); Quick loads this branch with its own §2 anchors.

# Executor Image Branch

Executor authority for prepared images, crop policy, and slide-level composition (part of the always-loaded Executor bundle in [`executor-base.md`](./executor-base.md)).

**Asset status** — Apply the status table and reference syntax in [`svg-image-embedding.md`](./svg-image-embedding.md). Use only prepared assets and their derivatives; on-the-fly `image_treat.py` pixel derivatives of already-approved project rasters are permitted during authoring and post-preview polish (`plan-core.md` §5.1; original preserved, `no-crop` still forbids `--crop-aspect`, `image_sources.json` inherits provenance automatically). For every `Sourced` or manifest-backed image (and any derivative inheriting from it), follow [`executor-web-image.md`](./executor-web-image.md) and check `image_sources.json` for attribution.

**Template-bundled images**: [`apply-template-workspace.md`](../workflows/stages/apply-template-workspace.md) copies them into project `images/`; every page, including `mirror`, rebases the same bytes to exact `../images/<name>` (a transport rewrite, not a visual edit). Never keep a bare or source-template href.

## 1. Image Composition & Non-Rectangular Shaping

**Visual role & composition first** — Before splitting an image page into columns, determine each image's visual role and identify what the prepared image can verify, if anything. With vision, inspect the prepared images or a contact sheet once to judge visible subjects, verifiable details, focal points, light, negative space, and peer relationships; without vision, rely on supplied captions and verified metadata, apply the crop fallback below, and omit unverifiable location-specific overlays. Never infer unstated facts from pixels or substitute assets, and anchor location-specific overlays only to verifiable details visible in the final crop; route unresolved required assets through failure recovery. Decide whether native callouts, hotspots, or detail lenses belong directly on the image (`P2`), and which shape, cutout, tone, framing, or continuity treatment (`M1–M3`, `C1–C3`, or prepared `A1–A3`) serves that job through [`image-layout-patterns.md`](./image-layout-patterns.md) §2 and §7.1; calculate placement and registration geometry with [`image-layout-spec.md`](./image-layout-spec.md). Adapt any §VIII `Image pattern` Reference freely unless labeled `(binding)`.

- **Subject fit and contour choice** — Shape or frame images when the contour supports the subject, visual hierarchy, or page role. Keep the subject recognizable at final size.
- **One direction generator per image group** — Distinct visual roles can mix freely. For adjacent peers or collages, keep shared seams parallel and gaps even.
- **Captions** — Keep captions and scrims clear of slanted or curved edges. For a backing that follows the edge, draw the matching `<polygon>` or `<path>` directly. Apply `clip-path` only to the image.

**Ordinary shaped images** — Pair a local `<clipPath>` with `preserveAspectRatio="xMidYMid slice"` or a frame matching the source aspect ratio. A mismatched clipped `meet` frame stretches in PowerPoint. Default `clipPathUnits` is `userSpaceOnUse` (same coordinates as `<image>` `x/y/width/height`, not `(0,0)`-relative); use `0..1` coordinates only with `clipPathUnits="objectBoundingBox"`. For helper-generated contours use `--as-clip-path` ([`native-shape-authoring.md`](./native-shape-authoring.md) §1).

```xml
<defs>
  <clipPath id="heroClip"><!-- validated single-contour clip --></clipPath>
</defs>
<image href="../images/hero.jpg" x="…" y="…" width="…" height="…" preserveAspectRatio="xMidYMid slice" clip-path="url(#heroClip)"/>
```

**Crop policy** — Read §VIII and its lock projection (`source`, `crop`) or Quick's active decisions. Return missing or conflicting projections upstream.

- **`crop=no-crop`** — On each slide using the asset, keep at least one complete, visible, unclipped instance with any of the nine `meet` anchors. An auxiliary detail may crop the same source only while that complete instance stays visible on the slide. Never stretch any instance.
- **`crop=adaptive`** — Choose complete display or a focal-safe crop from purpose, source ratio, and available space. If focus is uncertain, use unclipped `meet`.

**Hard rule — same-source addressable crops, only when adopted**: no layout suggestion (including `#M1-11`) activates this transport, and `#M1-09` is a deliberate-offset treatment with no registered or Morph continuity. Use it only when independent crops must preserve one exact scene map or an explicit editable/Morph requirement needs them: reuse one exact `href` without slice assets, give every independent object a stable page-unique id and its own nested crop wrapper, and derive every wrapper `viewBox` from one shared source-to-page transform over the union of the visible containers, so gaps remove pixels without rescaling. The wrapper grammar and the shaped-frame clip form are [`svg-effects.md`](./svg-effects.md) §6.5; repeated crops or SVG/PPT drift fail. DrawingML image `<clipPath>` supports one closed contour only (never disjoint subpaths): use `#M1-10` (a single image behind a foreground cutout mask) for unsplit multi-window reveals, and `#M1-11` registered single-contour crops when windows must stay independently editable or Morphable.

**Hard rule — visible-layer timing**: every crop, lens, scrim, comparison, evidence, or annotation layer an adopted motion plan needs already exists in the final SVG; the motion stage may regroup ordinary Slide-local content but never invents or modifies visible content. When no legal unit can serve a non-binding suggestion, simplify to available units, a page transition, or `none`; an unrepresentable explicit requirement follows failure recovery.

**Image continuity** — Apply [`executor-base.md`](./executor-base.md) §1 to continuing image units at draw time, even with custom motion disabled.
