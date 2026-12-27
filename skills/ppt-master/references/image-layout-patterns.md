# Image Layout Pattern Catalog

Compact composition vocabulary for prepared images and illustrations. Use as recall options, not a checklist.

---

## 1. Catalog Boundary

- **Reference — not a constraint**: use any pattern, combine compatible ones, or author a clearer free-form composition; no ID, family, or coverage quota applies.
- **Canonical IDs**: two-level prompt handles (`#P1-01`, `#M2-01`) with no exporter mapping; direction, side, position, proportion, contour, and intensity are options stated after the ID.
- **Asset & text ownership**: consume prepared project-local assets only; keep exact or editable text, data, labels, and annotations native.

| Group | Responsibility | Families | Entries |
|---|---|---|---:|
| `P` · Primary Structures | Define the page skeleton | `P1` Single Visual · `P2` Image as Canvas · `P3` Multi-Visual | 47 |
| `M` · Modifier Layers | Add crop/reveal, tone/focus, or framing/depth to a skeleton | `M1` Reveal/Crop/Registration · `M2` Tone/Focus/Contrast · `M3` Framing/Placement/Depth | 28 |
| `A` · Asset-Dependent Treatments | Require a prepared composite, cutout, or registered derivative | `A1` Composite/Appearance · `A2` Subject Layers · `A3` Registered Derivatives | 11 |
| `C` · Cross-Page Continuity | Sustain a visual relationship across slides | `C1` Persistent State · `C2` Camera Continuity · `C3` Matched Framing | 4 |

**Mechanism owners**: geometry [`image-layout-spec.md`](./image-layout-spec.md) · crops/scrims/shadows/per-pixel boundary [`svg-effects.md`](./svg-effects.md) & [`svg-image-embedding.md`](./svg-image-embedding.md) & [`shared-standards-core.md`](./shared-standards-core.md) · Boolean holes/text subtraction/faceted forms [`native-shape-authoring.md`](./native-shape-authoring.md) · chart overlays [`executor-chart.md`](./executor-chart.md) · motion [`animations.md`](./animations.md).

---

## 2. Situation Router

Start from the page's visual-evidence job and combine layers through §7.1 (`Skeleton P → Job → Modifier M → Prepared A → Continuity C`); the rows below index common situations rather than an exhaustive list:

| Page need | Pattern options |
|---|---|
| Audience must locate, inspect, or compare verifiable details inside one photo | `#P2-01` annotated evidence, `#P2-02` hotspots, `#P2-03` detail lens, `#P2-04` overview + zoom callout |
| Quiet, direct evidence or peer comparison | `#P1-11` negative space, `#P1-12` framed figure, `#P3-04` small multiples, `#P3-03` comparison |
| One visual should become the page canvas | `#P2-01`–`#P2-10` native overlays |
| A photo's silhouette, diagonal edge, or opening should carry hierarchy instead of a plain box | `#M1-01` geometric crop, `#M1-02` custom-path crop, `#P1-08` diagonal split, `#M1-06`/`#M1-07` cutout opening, `#M1-10` multi-window reveal, `#M1-11` addressable crops, `#M1-12` glyph-shaped picture |
| Several visuals should read as one system | `#P3-05` grid, `#P3-11` asymmetric collage, `#P3-14` mosaic with text cell, `#P3-20` tessellation, `#P3-21` split tiling, `#P3-22` curve array, `#P3-23` depth row, `#P3-24` curved photo wall |
| Several photos should form one recognizable outline | Split a parent (`#P3-21`), distribute separate frames along a curve (`#P3-22`), or carry one scene through them (`#M1-11`). See §7.2 for fans, waves and irregular cells |
| The boundary between images carries meaning | Share a seam for change (`#P3-03`), expose the overlap for common ground (`#P3-01`), or carve out space for a spanning title (`#P3-13`). See §7.2 |
| Parts of a picture pass in front of and behind other elements | Interleave registered strips (`#M1-11`), stack apertures (`#M1-06`), or thread a frame around a cutout (`#A2-02`). See §7.2 |
| A foreground needs an opening or reveal | `#M1-06` true hole, `#M1-07` cut scrim, `#M1-08` background-registered fill, `#M1-05` text subtraction |
| Text or a focal subject needs contrast without discarding the scene | `#M2-01` directional scrim, `#M2-05` spotlight, `#M2-08` edge fade, `#A3-01` sharp subject over receded copy, `#A3-02` prepared frosted panel, `#M2-09` grid scrim |
| A subject should cross or re-layer around native content | `#A2-02` frame breakout or `#A2-03` registered reconstruction group |
| A screenshot, print artifact, or book spread needs physical presence | `#A2-04` registered device/frame mockup, `#M3-02` repeated photo-print frames, `#M3-04` lifted panel, `#M3-05` contour echo |
| A cover, divider, or promotional page needs image-led structure | `#P1-01`, `#P1-04`, `#P1-13`, or `#P3-15`–`#P3-19` |
| Consecutive pages should share one visual world | `#C1-01` persistent state, `#C2-01` pan, `#C2-02` push/pull, or `#C3-01` matched framing |

---

## 3. Primary Structures

### 3.1 P1 · Single-Visual Structures

- **#P1-01 · Full-bleed title field** — native title directly over one canvas-filling visual (or poster-scale edge/corner stack without a card).
- **#P1-02 · Side image with content field** — partial- or full-height visual beside native copy.
- **#P1-03 · Edge-bleed image** — visual bleeds past one canvas edge instead of sitting boxed.
- **#P1-04 · Image band or belt** — top, middle, or lower horizontal band; copy may sit in a verified calm zone while the heading stays outside.
- **#P1-05 · Balanced horizontal split** — equal-weight top/bottom image and copy fields.
- **#P1-06 · Central image in a 3×3 field** — surrounding cells hold labels, evidence, or small data.
- **#P1-07 · Centered image with radial callouts** — native callouts routed outward from one focal visual.
- **#P1-08 · Diagonal visual/content transition** — angled boundary supporting reading direction.
- **#P1-09 · Receded image with oversized type** — backgrounded visual behind dominant typography.
- **#P1-10 · Slim image strip with large type** — narrow visual strip beside oversized horizontal type.
- **#P1-11 · Negative-space dominant** — compact visual and copy carried by open canvas.
- **#P1-12 · Framed figure with caption** — restrained frame and native caption in open space.
- **#P1-13 · Illustration as layout field** — one or more transparent illustration elements set page rhythm while copy occupies the resulting calm regions.

### 3.2 P2 · Image as Canvas with Native Overlay

**Reference — not a constraint**: use `P2` when native annotations, data, or process nodes bind to locations inside the visual; overlays sit inside the picture's root group ([`shared-standards-core.md`](./shared-standards-core.md) §4.3).

- **#P2-01 · Annotated evidence** — compact cards with routed leaders over the visual.
- **#P2-02 · Hotspots with sidebar legend** — numbered visual pins matched to a native legend.
- **#P2-03 · Detail lens** — outline one sub-region on the existing picture with a nearby native caption; keep one picture object (no rescaled image inset).
- **#P2-04 · Overview with zoom callout** — keep the full overview visible, add a second independently cropped picture from the exact same source, and link the selected region to that detail with native annotation; preserve source-region correspondence, not page-space registration.
- **#P2-05 · Contextual metrics** — native KPI tiles in calm visual regions.
- **#P2-06 · Process through a scene** — numbered flow nodes routed along scene geometry.
- **#P2-07 · Engineering overlay** — measurement lines, ticks, module tags, and exact labels.
- **#P2-08 · Architecture or network overlay** — native nodes, links, icons, and labels over the scene.
- **#P2-09 · Interface overlay** — translucent UI panels, progress marks, badges, and native arcs.
- **#P2-10 · Accurate chart over visual context** — native chart per [`executor-chart.md`](./executor-chart.md) using the image strictly as context.

`#P2-03` and `#P2-04` are not interchangeable: the former annotates one picture; the latter exports an overview plus a second same-source picture with an independent crop.

### 3.3 P3 · Multi-Visual Structures

- **#P3-01 · Diptych** — two adjacent images sharing one visual argument.
- **#P3-02 · Triptych** — three distinct sources aligned in sequence (distinct from a baked composite).
- **#P3-03 · Before/after or A/B comparison** — twin equal containers with explicit state labels.
- **#P3-04 · Small multiples** — identical containers and caption grammar for peer comparison.
- **#P3-05 · Equal-cell tiled grid**
- **#P3-06 · Linear image sequence** — equal-height horizontal strip or equal-width vertical strip with shared-side annotations.
- **#P3-07 · Z-pattern serpentine** — alternating image/text bands down the slide.
- **#P3-08 · Ascending or descending picture process** — stepped containers with native numbering/connectors.
- **#P3-09 · Picture-in-picture inset** — one framed visual over a larger source (use `#P2-04` for same-source magnification).
- **#P3-10 · Overlapping image stack** — restrained offset layers for archive/print depth.
- **#P3-11 · Asymmetric collage** — one dominant visual balanced by smaller peers with consistent gaps.
- **#P3-12 · Irregular mosaic** — varied tile sizes packed into one coherent field.
- **#P3-13 · Montage with spanning type** — legible native title spanning a tiled field.
- **#P3-14 · Photo mosaic with a text cell** — one cell reserved for copy to anchor hierarchy.
- **#P3-15 · Image-navigation table of contents** — visual section cards with native numbering/summaries.
- **#P3-16 · Asymmetric dual-image chapter banner** — compact + wide pair anchored by a section marker.
- **#P3-17 · Ambient image, evidence image, and text panel**
- **#P3-18 · Ribbon-header image cards** — peer image columns with native ribbon/chevron headers.
- **#P3-19 · Side hero with staggered evidence cards**
- **#P3-20 · Non-rectangular tessellation** — tiled clipped geometric cells with selected cells reserved for native copy or color.
- **#P3-21 · Split tiling** — fragment one parent contour into interlocking cells, each holding a different image as an independent object.
- **#P3-22 · Containers arrayed along a curve** — containers distributed along an arc, wave, or ring with intentional orientation.
- **#P3-23 · Embracing arc row** — center-weighted scale and vertical-offset rhythm creating 2D depth.
- **#P3-24 · Curved panoramic photo wall** — bow a multi-row lattice along one shared cylindrical curve: row edges follow common arcs, cell height and side slant grow from center outward as precomputed 2D clip contours, gutters stay even, and every cell remains an independent upright clipped picture (never shear/skew); optionally recede or omit central columns for a native title.

---

## 4. Modifier Layers

### 4.1 M1 · Reveal, Crop, and Registration

- **#M1-01 · Geometric crop** — circle, ellipse, rounded rect, or bounded polygon `<clipPath>`.
- **#M1-02 · Custom-path crop** — one authored organic or silhouette contour.
- **#M1-03 · Layered paper-cut stack** — independently clipped image layers plus final-geometry vector layers.
- **#M1-04 · Faux painted knock-out** — background-matched occlusion only where the surrounding field makes it credible.
- **#M1-05 · Text-as-subtraction** — reveal an image/field through glyph-shaped holes via [`native-shape-authoring.md`](./native-shape-authoring.md) text Booleans.
- **#M1-06 · Panel with a true hole** — subtract an opening from a foreground panel ([`native-shape-authoring.md`](./native-shape-authoring.md) §6).
- **#M1-07 · Scrim with true cutouts** — subtract image-reveal openings from a full-canvas scrim ([`native-shape-authoring.md`](./native-shape-authoring.md) §6).
- **#M1-08 · Background-registered shape fill** — fill a stationary shape with the page background sampled in root coordinates so it impersonates a hole while remaining an object.
- **#M1-09 · Deliberately misregistered fragments** — intentionally offset same-source fragments for torn/misprint/glitch language.
- **#M1-10 · One image across detached shapes** — reveal one continuous scene across detached windows using one full-frame image beneath a foreground Boolean cutout mask (`#M1-06`/`#M1-07`) or registered single-contour crops (`#M1-11`); DrawingML image `<clipPath>` accepts one closed contour only, never disjoint subpaths on one `<image>`.
- **#M1-11 · Same-source addressable crops** — export several independent native pictures sharing one exact source coordinate system ([`executor-image.md`](./executor-image.md) §1).
- **#M1-12 · Glyph-shaped picture** — default to editable native text picture fill ([`svg-effects.md`](./svg-effects.md) §6.3), which preserves multi-glyph strings and hollow counters; a single-contour clipped `<image>` works only for one solid single-contour glyph silhouette (never multi-glyph or hollow-counter `<clipPath>`). For non-text multi-glyph reveals use `#M1-05` or per-glyph `#M1-11`; rewordable copy never takes a materialized cutout.

| ID | Sources | Exported picture topology | Visual relationship |
|---|---|---|---|
| Masked multi-window reveal (`#M1-10`) | One source | One full-frame picture beneath a foreground cutout panel (`#M1-06`/`#M1-07`) | Continuous scene through detached openings without splitting the picture |
| Addressable same-source crops (`#M1-11`) | One exact source | Several independently addressable pictures | Crops share one source coordinate system in exact registration ([`executor-image.md`](./executor-image.md) §1) |
| Different-source split tiling (`#P3-21`) | Different sources | Independent picture objects in interlocking cells | Parent contour unifies peers; scene continuity not implied |

### 4.2 M2 · Tone, Focus, and Contrast

- **#M2-01 · Directional gradient scrim** — protect the copy side while keeping the focal side clear.
- **#M2-02 · Radial vignette**
- **#M2-03 · Flat wash** — uniform darken, lighten, or palette tint.
- **#M2-04 · Multi-hue gradient scrim**
- **#M2-05 · Radial spotlight** — focal region clear while surroundings recede.
- **#M2-06 · Texture or atmospheric wash** — low-contrast supporting surface.
- **#M2-07 · Watermark image field** — strongly receded image behind copy.
- **#M2-08 · Fade into a solid background** — fade endpoint matches page background seamlessly.
- **#M2-09 · Grid scrim with varied opacity** — seamless grid of translucent cells modulating one image.

### 4.3 M3 · Framing, Placement, and Depth Accents

- **#M3-01 · Restrained image frame**
- **#M3-02 · Repeated photo-print frames**
- **#M3-03 · Editorial rotation** — slight print-gesture tilt where style fits.
- **#M3-04 · Lifted image panel** — restrained depth cue per [`svg-effects.md`](./svg-effects.md) §6.4.
- **#M3-05 · Contour echo** — offset stroke reusing a non-rectangular clip contour instead of boxing it.
- **#M3-06 · Decorative corner fragment**
- **#M3-07 · Image divider band** — narrow visual strip replacing a rule.

---

## 5. Asset-Dependent Treatments

**Prepared-asset gate** — Prepare required assets per [`image-base.md`](./image-base.md) §1 before authoring. Keep authoritative or editable labels native. For missing assets follow [`executor-base.md`](./executor-base.md) §2.

### 5.1 A1 · Prepared Composites and Appearance

- **#A1-01 · Baked multi-scene composite** — one prepared multi-scene source (distinct from `P3` separate images).
- **#A1-02 · Prepared blurred backdrop** — prepared blurred asset (runtime blur is unsupported).
- **#A1-03 · Prepared duotone photograph**
- **#A1-04 · Prepared soft image-to-image blend** — precomposited/baked-alpha pixel blend.

### 5.2 A2 · Subject and Cutout Layers

- **#A2-01 · Transparent illustration or cutout** — prepared RGBA asset with open silhouette.
- **#A2-02 · Subject breaking out of a container** — prepared foreground subject registered across its frame boundary.
- **#A2-03 · Registered reconstruction group** — align clean base with prepared transparent midground/subject/foreground layers in one coordinate system at required z-order; give every full-canvas member identical `x`, `y`, `width`, `height`, and aspect mapping (never trim or independently crop). Padded-bbox-disjoint objects may share one prepared plate extracted as separate nested-SVG picture crops.
- **#A2-04 · Registered device or frame mockup** — seat flat content beneath a prepared transparent device/frame asset at its exact screen region; both stay independent picture objects so content remains replaceable.

### 5.3 A3 · Registered Derivatives

- **#A3-01 · Sharp subject over receded full-frame derivative** — sharp focal crop or cutout registered over a blurred/tinted/desaturated full-frame derivative (never covered by an opaque full-frame copy).
- **#A3-02 · Registered frosted-glass panel** — prepared registered blurred crop beneath a native text panel.
- **#A3-03 · Selective desaturation** — prepared color subject layer registered over a desaturated base.

---

## 6. Cross-Page Continuity

### 6.1 C1 · Persistent Visual State

- **#C1-01 · Persistent visual with progressive overlays** — keep source, crop, and placement stable while native overlays evolve across consecutive slides.

### 6.2 C2 · Camera Continuity

- **#C2-01 · Cross-page image pan** — distinct regions of one wide image across consecutive slides.
- **#C2-02 · Cross-page push-in or pull-out** — same source shifting crop/scale between overview and detail.

Motion implementation is owned by [`animations.md`](./animations.md); these entries define only the static framing relationship.

### 6.3 C3 · Matched Framing

- **#C3-01 · Matched framing across sources** — keep anchor, scale, horizon, or dominant contour aligned as consecutive slides swap sources.

---

## 7. Composition Playbook

### 7.1 Combination Procedure

**Reference — adaptable regions.** For jobs from [`visual-intent.md`](./visual-intent.md) §2, use `composition_recall.composition_regions(job, items, (x,y,w,h), gap=16)`. Feed named rectangles into editable text, photos, plots or grouped evidence. Confirm the lead and grouping from content. Verify each caption fits. When facts conflict with an attractive silhouette, change the regions.

**Read the silhouette.** Imagine the pictures as solid shapes and the copy as lines. Can the eye find the subject, the route through the page and a deliberate opening for the claim? If the page breaks into unrelated tiles, first change the shared edge, spacing or relative area. Restore the actual words and images to test the crop and reading order. For optional scripted studies see [`executor-base.md`](./executor-base.md) §1.1.

| Pass | Decision |
|---|---|
| Skeleton | Select the page relationship (`P` or custom); compatible relationships may share one page |
| Job | Name the concrete integration need: contrast, aspect fit, focus, reveal, peer cohesion, exact native info, or depth/print gesture |
| Apply | Add the smallest treatment serving each job (`M` when one fits); add nothing without a job |
| Prepared asset | Use `A` only when the named project-local composite, cutout, or derivative already exists |
| Continuity | Add `C` only when adjacent pages intentionally share persistent state, camera move, or matched framing |
| Integrate | Reuse contours, baselines, gap rhythm, palette, and required registration |
| Stop | Drop any optional layer that repeats a job, competes with the message, lacks an asset, or weakens legibility/editability |

**Reference — read the supporting layers.** Follow [visual intent](./visual-intent.md) §2. Use `--technique` to narrow a job search when a treatment is relevant. Check where the effect ends relative to the subject, edge and label.

| Visual question | What to inspect in the reference |
|---|---|
| Where can the viewer read? | Local contrast under the entire line, including the unit. Compare an atmospheric field behind the text with opacity on the glyphs themselves. |
| Which objects belong together? | Shared support, gap rhythm and repeated marks across distant labels. Preserve an independent shape or wording cue when color carries a relationship. |
| What establishes depth? | Occlusion, contact edge and perspective first. Distinguish a broad shadow under a surface from a short one at an inset. Protect documentary details. |
| What leads the eye onward? | Check turns in the reading path. A recurring contour can link a sequence without encoding a numerical slope. |

### 7.2 High-Order Geometry Recipes

**Reference — photo arrays.** Give each source its own focus or use one focal point for an entire panorama. Place independently moving windows in separate root groups with their captions. A paper backing can carry a shared shadow. For the optional Python array controls see `svg_slide.py describe photo`.

| Relationship | Layout options |
|---|---|
| Peers or a shared horizon | `strip`, `fan`, `bow`, `wave`, `slant`, `fold`, `wall` for inward-curving rows |
| Two states with a curved division | `seam` with exactly two windows |
| One lead or a progression | `focus` with the lead first, `steps` for increasing height |
| Irregular neighbors | `mosaic` with one normalized `centers=[(u,v),...]` site per picture |

Set gaps in canvas units. Adjust curvature, slant, first step inset or lead width to protect narrow ends, horizons and subject visibility. Keep no-crop originals intact with `preserveAspectRatio="xMidYMid meet"`. Keep evidence and text away from seams.

**Adapt the geometry to the content.** Start at the feature the viewer must be able to follow. Change the cuts when the material changes.

| Relationship to preserve | How to redraw it | What would break it |
|---|---|---|
| One scene through several openings | Locate the horizon, focal point and subject axis on the whole view. Place gaps in quiet stretches. Move a seam or change the number of windows to keep a central subject whole. | A roofline jumps across a gap, a face repeats, or a divider splits the action. |
| Several pictures reading as one shape | Reserve the title opening and draw the outside silhouette first. Subdivide along one set of guides. Give a lead room for the entire gesture. Keep comparable views at equal optical weight. | The eye counts boxes before seeing the group, or the narrowest crop loses the identifying detail. |
| A boundary carrying text | Set the real copy in reading order, starting with the longest block. Shape each edge of the picture band around its neighboring lines. Keep each label close to its own anchor. | A longer label forces all type smaller, a leader crosses words, or the reader jumps to the wrong event. |
| A familiar object organizing information | Borrow the part that orders the content, such as a spine, hub or track. Follow its tangent with repeated marks while keeping photos upright. Remove the decorative layer mentally. | The object competes with the message, or the grouping disappears with its ornament. |
| A subject crossing an edge | Choose the crossing that explains the action. Keep a recognizable part inside the frame and let a prepared foreground carry the gesture across it. | The boundary cuts a joint, doubles the silhouette or hides the point of contact. |
| An index and a changing focus | Keep the index positions fixed. Crop the chosen source independently for its thumbnail and enlarged view. Carry one recognizable detail between them. | The selected item cannot be traced back, or a static reader needs successive states to make a comparison. |
| One heading covering several views | Align its outer edges with the group it names. When a view is added, redivide that strip first. Keep matching views aligned across groups. | A new photo appears to introduce a new stage, or closing an empty position shifts evidence under the wrong heading. |
| Small pictures over a larger field | Identify the replaceable layer. Check the foreground row, backing and nested frames separately. Protect the subject behind the row. | A large backdrop is the only selected window, or an outer frame and its inset are counted as independent views. |

**Picture placement** — For independent photos, fit each upright source to its contour's bounding box with a clipped `<image>` per [`shared-standards-core.md`](./shared-standards-core.md) §1.2. Move the crop or widen the opening if the subject is cut off. For a continuous scene (`#M1-11`), derive every window from one placement ([`image-layout-spec.md`](./image-layout-spec.md) §4). Follow [`executor-image.md`](./executor-image.md) §1 for crop permissions.

**Shared cuts** — For Boolean partitions, use [`native-shape-authoring.md`](./native-shape-authoring.md) §2.2 with `shape_boolean_svg.py render-spec --input - --as-clip-path`. Take each closed path's `d` in slide coordinates. Match pieces to sources by position along the composition, e.g. polar angle for a fan.

**Shared outlines and edges**

| Page job | Construction recipe |
|---|---|
| Mixed-ratio photos in one visual rhythm | `#P3-06` + `#M1-01` + `#M2-01`: repeat equal-size parallelogram carriers on one horizontal `vector` with fixed positive advance and alternating transverse offsets, fill-crop each upright bitmap, overlay a same-contour directional scrim, keep labels native |
| Ceremonial fan or arc of peer photos | `#P3-22` + `#M1-01` — `layout="fan"` shares two continuous arcs, keeping each picture upright. Match arc rise with `bend` and inner-to-outer span with `inner_ratio` |
| Fan with continuous inner and outer arcs | `#P3-21` + `#M1-02` — Start with one `blockArc`. Center equal-width radial rectangles on the band, extending past both arcs. Use `partition` with `exclude_cutters=true` for constant-width gaps. Keep the inner opening for the title |
| A sequence following a wave | `#P3-06` + `#M1-02` — Draw one Bézier curve. Trace a vertically translated copy backwards to close the ribbon, reversing the control points of each segment. Partition across both edges at pauses in the sequence. Use `#M1-11` for a continuous panorama |
| Irregular mosaic around chosen centers | `#P3-20` — Start each Voronoi cell with the same convex field. For center `a` and every other center `b`, keep points `p` satisfying `(p − (a+b)/2) · unit(b−a) ≤ −gap/2`. Move centers apart if a cell collapses |
| Two states meeting along a curved seam | `#P3-03` + `#M1-02` — Align corresponding landmarks first. Trace one S-curve from top to bottom for the left picture and reverse it for the right. Close each along its outside edges. Label both states |
| Shared feature between two subjects | `#P3-01` + `#M1-02` — Overlap two disks whose boundaries cross twice. Use `subtract(A,B)` and `subtract(B,A)` for the photo crescents. Place the shared claim inside the native `intersect(A,B)` lens |
| A headline spanning several photos | `#P3-13` + `#P3-14` — Measure and pad one native headline. Center its box on a tile junction. Subtract the same box from each corner so each photo keeps one connected contour. Keep the headline in one editable frame |
| Immersive curved photo wall | `#P3-24` + `#M1-02` + optional `#M2-08` — Share the row arcs and gutter rhythm. Use `layout="wall"` to rebalance rows as the count changes. For a cylindrical perspective, slant the cell sides outward. Keep bitmaps upright. Use the recesses for copy or fade central columns for a native title. |
| Mixed evidence bento field | `#P3-12` + `#P3-14` + `#P2-05`: pack cells sharing one corner radius and gap rhythm, mixing image cells with native KPI/text cells anchored by one oversized cell |

**Continuous scenes and depth**

| Page job | Construction recipe |
|---|---|
| Detached windows over one scene | `#M1-10` (one full-frame image behind a Boolean cutout mask) or `#M1-11` (registered single-contour crops) + optional `#M3-05`; never disjoint `<clipPath>` subpaths on one `<image>` |
| Folded or louvered photo surface | `#M1-11` + `#M2-03`: cut one source into equal-width registered strips and alternate subtly darker/lighter washes per strip so seams read as folds while each strip stays addressable |
| Two scenes alternating across one field | `#P3-01` + `#M1-11` — Map each source once across the field. Alternate which source supplies each vertical strip. Preserve each scene's scale across the missing strips and keep the main subjects on visible strips |
| Two interwoven stories | `#P3-05` + `#M1-11` — Lay horizontal picture bands under vertical ones. At crossings where `(row + column)` is even, bring back the exact horizontal crop over the vertical band. Leave gaps between parallel bands so the alternating depth reads |
| A distant subject seen through receding frames | `#M1-03` + `#M1-06` — Place one picture behind native panels. Subtract nested openings that shrink toward the subject, with the widest opening nearest the viewer. Keep the subject inside their common visible area |
| A frame passing around a subject | `#A2-02` + `#M3-05` — Split one contour at two crossings hidden by a prepared transparent subject. Paint the rear segment first, then the subject, then the front segment. Match the tangents where the stroke reappears |
| Re-layering subject over its source | `#A2-03`: keep base and cutout registered; insert native middle layers only when they carry a distinct job |

**Registration boundary**: preserve exact coordinate registration for `#M1-10`, `#A2-02`, `#A3-01`, `#M1-08`, `#A2-03`, `#A2-04`, `#A3-02`, `#A3-03`, and `#M1-11`; `#M1-09` is the intentional exception.

**Source-correspondence boundary**: `#P2-04` reuses one exact source with changed crop, scale, and placement; preserve selected-region correspondence rather than page-space registration.
