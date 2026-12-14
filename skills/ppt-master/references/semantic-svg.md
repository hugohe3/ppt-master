# Minimal Semantic SVG Markers

Rendering-neutral compiler hints used only where ordinary SVG cannot express PowerPoint Master/Layout/placeholder structure or static-framing roles. Stripping these attributes must not change browser rendering, and markers never duplicate visible text, geometry, style, or assets.

## 1. Boundary

| Marker | Placement | Purpose |
|---|---|---|
| `data-pptx-page-role` | Root `<svg>` (flat only) | Classify page as `cover`, `toc`, `section`, `content`, or `ending` |
| `data-pptx-master` / `-master-name`, `data-pptx-layout` / `-layout-name` | Root `<svg>` (structured only) | Bind page to one Master and one Layout under it |
| `data-pptx-layer="master\|layout"` | Direct atomic child of root | Promote fixed visual object to Master or Layout |
| `data-pptx-placeholder` | Direct child `<g id>` of root | Declare reusable Layout slot (visible content stays Slide-local) |
| `data-pptx-role` | Static framing element | Package/page-number/animation framing not owned by a specialized marker |

**Hard rule — route boundary**: flat routes (free design, brand-only, `template_reuse_scope: style`) set `data-pptx-page-role` on `<svg>` and omit all Master/Layout/layer/placeholder markers. Structured routes (Default `mirror|layout`, or Quick with an installed Layout/Deck structure owner) declare Master/Layout before drawing and omit `data-pptx-page-role`; export compiles that contract literally and never infers structure.

**Hard rule — specialized metadata wins**: never duplicate Master/Layout/placeholder markers, `data-pptx-replace-with` (native Chart/Table/Formula), or shape metadata ([`shared-standards-core.md`](./shared-standards-core.md) §§1.4–1.5) with `data-pptx-role`.

## 2. Master and Layout Atoms

Structured routes only (full contract: [`pptx-structure-interface.md`](./pptx-structure-interface.md) §2):

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"
     data-pptx-master="master-default" data-pptx-master-name="Default Master"
     data-pptx-layout="content-two-column" data-pptx-layout-name="Two Column">
  <rect id="master-bg" data-pptx-layer="master" x="0" y="0" width="1280" height="720" fill="#F8FAFC"/>
  <path id="layout-rule" data-pptx-layer="layout" d="M72 132H1208" stroke="#CBD5E1"/>
</svg>
```

Each atom is a direct root child with a unique `id` compiling to one DrawingML shape or picture; no `<g>` may carry `data-pptx-layer` except one validated compact authored-preset group or an exact single clipped-picture effect group. Slide-specific content stays Slide-local or inside a declared slot.

## 3. Layout Slots

Structured routes only (rules & bounds: [`pptx-structure-interface.md`](./pptx-structure-interface.md) §2):

```xml
<g id="title-slot" data-pptx-placeholder="title" data-pptx-bounds="72 48 1136 72">
  <text id="title-carrier" data-pptx-carrier="true" x="72" y="100">Actual title</text>
</g>

<g id="hero-composite-slot" data-pptx-placeholder="object" data-pptx-binding="proxy"
   data-pptx-bounds="544 160 664 472">
  <rect x="544" y="160" width="664" height="472" fill="#E2E8F0"/>
  <text x="576" y="214">Visible composite content</text>
</g>
```

A carrier-bound slot holds one compatible `data-pptx-carrier="true"` child; `data-pptx-binding="proxy"` is the `object`-only downgrade for a composite region (visible group stays Slide-local + hidden placeholder). Zero-slot Layouts are valid.

## 4. Minimal Structural Roles

Use `data-pptx-role` only for static framing not covered above: `background`, `decoration` (excluded from auto-entrance animation), `header`, `footer`, `logo`, `watermark`, `chrome`, or `page-number` (when no `slide-number` slot exists). On flat pages, direct root background/scrim/free-floating decorative primitives with a unique `id` may carry `data-pptx-role` without wrapping in `<g>` (if wrapped in `<g>`, declare `data-pptx-bounds`). Never tag titles, body copy, cards, KPIs, diagrams, charts, icons, or content images with `data-pptx-role`.

## 5. Validation and Migration

Structured validation rejects missing/lock-mismatched root identity, ordinary Master/Layout `<g>`, nested structure markers, missing/stale IDs, conflicting shared atoms/keys, invalid slot bounds/carriers, or non-`object` proxy bindings. Legacy metadata stays rejected per [`pptx-structure-interface.md`](./pptx-structure-interface.md) §3; export never migrates structure.
