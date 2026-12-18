# Native Diagram Fragments

[`diagram_fragment_svg.py`](../diagram_fragment_svg.py) lays out diagrams in SVG page coordinates. It reads UTF-8 JSON from a file or stdin. Each fragment is one `<g id="…" data-pptx-bounds="x y w h">`. It uses the standard library and existing PPT Master modules and never fetches icons or generates a page.

## Supported layouts

The first variant in each row is the default. Standard numeric bar, column, line and pie charts use the separate Excel-backed native chart exporter.

| Kind | Variants or layout options |
|---|---|
| [Sequence](#sequence) | `standard`, `roadmap`, `ascending-steps`, `zigzag-diamonds`, `winding-road`, `funnel`, `color-snake`, `stairs-front`, `waterfall`, `zigzag-vertical`, `interaction`, `filter-mesh`, `ribbon-overlap`, `cylinders-3d`, `ascending-stairs-3d`, `zigzag-pucks-3d`, `mountain` |
| [Hierarchy](#hierarchy) | `standard`, `mindmap`, `architecture` |
| [Swimlane](#swimlane) | Horizontal or vertical lanes |
| [Relation](#relation) | `network`, `dagre-flow` |
| [Wordcloud](#wordcloud) | Horizontal or mixed orientation |
| [Cycle](#cycle) | `ring`, `radial`, `segmented-ring`, `circle-arrows` |
| [Quadrant](#quadrant) | `grid`, `quarter-circular` |
| [Pyramid](#pyramid) | Up or down, inside or side labels |
| [Compare](#compare) | `paired-cards`, `mirror-bars`, `opposing-arrows`, `venn`, `hierarchy-left-right` |
| [Grid](#grid) | Two to five columns |
| [Columns](#columns) | `banner-columns`, `pillar-cards` |

## CLI

Run from the skill root, or use the absolute path to the script.

```bash
python3 scripts/diagram_fragment_svg.py recall --tag "milestones" --tag "timeline" --limit 3
python3 scripts/diagram_fragment_svg.py describe
python3 scripts/diagram_fragment_svg.py describe hierarchy
python3 scripts/diagram_fragment_svg.py render --input diagram.json --check-only
python3 scripts/diagram_fragment_svg.py render --input diagram.json --json-summary
python3 scripts/diagram_fragment_svg.py render --input - < diagram.json
python3 scripts/diagram_fragment_svg.py batch --input diagrams.json --output-dir fragments
```

- `recall --tag TAG [--tag TAG ...] [--limit 5]` ranks English and Chinese tags offline. Repeat `--tag` for additional cues. The limit must be positive. The compact JSON object contains a `matches` array in score order, with ties in schema order. Each entry has `kind`, `variant` (null when omitted), `summary`, `recommended_item_styles` and `describe_cmd`. The example above ranks `sequence/roadmap` first and returns `diagram_fragment_svg.py describe sequence` as its next command. Unknown tags can return an empty array.
- `describe [KIND]` prints the parser's shared and variant-specific options for one or all eleven kinds. Look up the variant under its kind. Read `fields`, `required`, `node_required`, count limits and any style restrictions there. The first variant is the default. Only listed direction and connector choices are settable. For example, standard sequences default to `arrow`, roadmaps accept only `none`, and a `fixed_connector` is selected internally.
- `render` prints SVG. `--json-summary` also prints the layout summary to stderr.
- `batch` uses the [shared fragment batch contract](./data-visual.md#batch-fragments). Add a unique filename-safe `key` to each diagram input. It also supplies `id` when omitted. Each result includes `layout` (the diagram kind) and measures the used bounds.
- `--check-only` runs the same checks and prints just the summary to stdout. It includes `status`, `kind`, `frame`, `used_bounds`, `node_count`, `edge_count` and `nodes: [{id, box}]`. Nodes follow input order except that a cycle hub or Venn intersection comes last and positioned quadrants follow reading order. Edge counts include implicit sequence and ring edges, individual branches, architecture membership, axes, vertical zigzag arms and funnel or pyramid leaders. An edge can be present with `connector: "none"`. Decorative tracks and Venn callouts have no directed edges.

### Using a measured reference

Handwrite bespoke editorial pages. When readers need to trace a relationship, optionally recall a structure and inspect its fields. Choose a unique ID, a free frame, the deck palette, title and body sizes, an item style and any synced icons at the deck's stroke width. Match `theme.font_family` to the host `<svg>` element's direct `font-family`. Run `render --input - --check-only`, resolve any [diagnostics](#failure-and-retry), then pass identical JSON to `render --input -`.

The measured group is an editable reference. It leaves the page composition open and adds no lock fields. Preserve the authoritative content and relationships in either approach.

- Insert the complete group with its local `<defs>` at page coordinates, free of inherited paint and transforms. Compose the page around it. The root resets `stroke="none" stroke-width="1" text-anchor="start" font-weight="normal" font-style="normal" letter-spacing="0"`. Individual objects retain their overrides.
- Recompose the page using the verified geometry, native presets and connectors as a starting point. Recheck clearances and endpoints after edits.

Reserve the full frame for each insertion. Run the canonical checker on the assembled page to check neighboring content, project assets, fonts and contrast.

Preserve preset metadata through [preset expansion](../preset_shape_svg.py) and native export. Geometry and text remain editable DrawingML objects. Fragments contain no `foreignObject`, raster fallback, detached polygon arrowheads or connectors assembled from individual lines.

## Native connectors

Each visible edge is one compact Office preset with a source-to-target name in the PowerPoint Selection Pane. Its SVG path previews the route. The exporter writes one DrawingML object per edge inside the diagram group. Ports account for notches, rounded panels and projecting medallions. Waterfall arrows must clear the next panel and disc. Endpoints are positioned geometrically without PowerPoint attachment sites, so moving a node independently does not reroute its neighbors.

| Route | DrawingML object | Geometry |
|---|---|---|
| Straight segment, including a diagonal chord or spoke | `p:cxnSp` | `straightConnector1` |
| One shared rail or offset row turn | `p:sp` | `bentConnector3` with `adj1` locating the rail |
| Two rails joined by an intervening lane | `p:sp` | `bentConnector5` with `adj1`, `adj2` and `adj3` |

Elbows use `data-pptx-fixed-route="1"` to retain the prescribed path when an importer would otherwise reroute an unattached connector. The preset's local X axis follows the first leg. Each adjustment is a fraction of its local axis in units of 1/100000. Rotation and reflection place the result on the page. Ordinary connector presets without this option retain their `p:cxnSp` export.

An arrowed fragment defines a marker per stroke color inside its own `<defs>`. The first uses `marker-end="url(#ID--arrow)"`. The exporter turns that reference into `<a:tailEnd type="triangle" w="lg" len="lg"/>` inside the object's `<a:ln>`. A bidirectional spoke adds `marker-start` for a matching `a:headEnd` on the same line. The marker creates no separate PowerPoint shape.

## Shared input

| Field | Contract |
|---|---|
| `id` | SVG identifier beginning with a letter or underscore. The suffixes `--node-N`, `--shape-N`, `--edge-N`, `--arrow`, `--arrow-N` and `--shadow` are reserved for generated IDs. |
| `kind` | Lowercase kind name from [Supported layouts](#supported-layouts) |
| `frame` | Finite `[x, y, width, height]` in page pixels with nonnegative origin. Each positive extent must round to at least one EMU. Keep the right and bottom edges within the slide and the PowerPoint limit of 5,376 px (51,206,400 EMU) per axis. |
| `theme` | Supply `font_family`, `title_size`, `body_size`, `accent`, `text`, `secondary_text`, `surface` or `bg`, and at least one of `border` and `connector`. Sizes are positive pixels. Six-digit hex colors accept either case and emit uppercase `#RRGGBB`. |
| `item_style` | Default style from the table below. Relation defaults to `card`. Wordcloud, interaction and filter-mesh have their own fixed styles and can omit this field. |
| `gap` | Optional nonnegative separation in pixels. Defaults to 28, with 5 for wordcloud, 6 for interlock, 8 for pyramid and funnel, 14 for architecture, 16 for compare, columns, color-snake, stairs-front, ribbon-overlap, the three 3D tracks and mountain, and 20 for grid and zigzag-vertical. The solver reserves minimum clearance and room for arrowheads. |

`theme.title_font_family` defaults to `font_family`. The surface defaults to `bg` if omitted. When only one line color is supplied, it serves both borders and connectors.

- Optional `theme.palette` takes 2–8 `#RRGGBB` strings, for example `["#127B74", "#D49737", "#BA5038", "#3F647E"]`. Colors cycle in display order, with separate rules below for branches and sides. Without it, the caller's accent supplies the primary. An explicit node accent or fill takes precedence where that paint is used.
- Match `theme.surface` to the page canvas. Tinted surfaces mix 12% primary into a light canvas or 21% into a dark one. Without a palette, borderless chevrons, home plates and pyramid tiers use this tint unless given an explicit fill. Saturated badges and banners use white or dark ink selected by relative luminance. Small accent labels adjust toward contrasting ink when needed.
- `theme.shadow` is a boolean, default `false`. Enabling it defines a single local `ID--shadow` [drop shadow](svg-contract.md#64-shadows-and-glow) shared by supported surfaces including cards, mind map roots, comparison headers, step badges, cycle hubs, funnel stages and pyramid tiers. Each painted target exports one native `a:outerShdw`. Allow surrounding whitespace for the soft edge.

Each node requires a unique nonempty string `id` and at least one of `title` and `body`. Optional fields are `item_style`, `badge` (string), `icon`, `stroke_width`, `accent`, `fill`, `text_color` and `alt`. The fill paints the surface. The accent colors the stripe, badge and icon. A text override applies to title and body. Alternative text becomes `data-pptx-alt` on the node group.

- `value` is a finite number from 0 to 100 inclusive, default 0. It controls progress geometry. Optional `value_label` is a nonempty display string, also usable as a funnel metric. Both progress styles default to `round(value)` followed by `%`. For example, `{"id":"review","title":"Reviewed","item_style":"progress-card","value":75,"value_label":"9 of 12"}` fills three quarters of the track.
- Only `progress-card` and `circular-progress` accept `value`. They both accept `value_label`. A funnel also accepts a standalone `value_label` as its stage metric. Only `done-list` accepts the boolean `done` (default `true`). Incompatible fields fail even for zero or false. A nonzero bar width or arc sweep that rounds to zero fails verification. `side` accepts `left` or `right` only on direct children of a mind map root.

Use an exact bundled icon ID such as `tabler-outline/compass`. Prepare it separately in the host project's `icons/` with [`icon_sync.py`](../icon_sync.py) before checking or exporting. The helper validates the bundled key offline and rejects mixed primary stylistic libraries within a fragment. [`simple-icons` brand marks](../../templates/icons/README.md) may accompany any primary library.

Every `tabler-outline` placeholder carries an explicit `stroke-width` on its `<use>` element. The node's `stroke_width` overrides `theme.icon_stroke_width`, which defaults to 2. Both accept 1.5, 2 or 3. Only outline nodes accept `stroke_width`. For a project with `icons.stroke_width` in `spec_lock.md`, pass the matching value once in the theme (for example, `"icon_stroke_width": 1.5`) or on each outline node. The helper does not read the project lock.

| Style | Geometry |
|---|---|
| `card` | Bordered, lightly rounded rectangle |
| `top-rule` | Borderless surface with a top stripe |
| `left-accent` | Borderless surface with a left stripe |
| `pill` | Capsule with centered text and room for the caps |
| `chevron` | Native Office chevron with inset text |
| `homePlate` | Native Office pentagon with a flat back and pointed front |
| `minimal-line` | Hairline frame, unfilled unless the node supplies `fill` |
| `badge-card` | Rounded tinted card with a circular medallion across the leading edge |
| `icon-medallion` | Centered disc and halo above a borderless, centered title and body |
| `ribbon-step` | Saturated title band and contrasting step badge over a tinted body |
| `capsule` | Solid pill with a contrasting inset disc at the left |
| `underline` | Open text with a leading dot, icon or badge and a short rule under the title |
| `circular-progress` | Circular track and clockwise `blockArc` from twelve o'clock, with a centered value and adjacent caption. Zero leaves the track bare and 100 draws a full arc. |
| `progress-card` | Tinted rounded panel with a trailing header value, wrapped body and proportional `roundRect` fill on a pill track |
| `indexed-card` | Large bold accent `badge` or automatic `01`, `02`, … alongside the title, with a rule above the description |
| `done-list` | Filled circle and native check stroke for `true`, muted hollow ring for `false`, beside the title and description |
| `candy-card` | Rounded accent cap with white title and optional badge or icon, above a light body panel |

The last five card styles can be mixed per node in ordinary item slots and the specialized callouts described below. Fixed layouts reject these styles on roadmaps, ascending steps, diamond zigzags, winding roads, overlapping ribbons, segmented rings, circular quadrants, pyramids, mirror bars, opposing arrows and Venn diagrams. Fixed slots include mind map roots, architecture containers, decision diamonds and circle-arrow centers. Inspect `describe` for the allowed styles before choosing a slot.

A medallion uses the prepared icon, a single-line badge, or a two-digit index, in that order. If both are supplied, the icon sits inside the disc and the badge stays with the text. Use short badges. The disc expands to enclose the full measured label. Specialized compositions such as circular panels, milestone tracks and pyramid tiers own their own surfaces and badge positions.

Text wraps with [`text_measure.py`](../text_measure.py) at the supplied font sizes. Use `\n` between nonempty lines. Leading, trailing and internal blank lines, including whitespace-only paragraphs, fail validation because native export collapses them. Ordinary whitespace within a line follows the wrapper's collapsing rules. Protected words and nonbreaking spaces stay together. Layout reserves 5% beyond the measured text and uses the checker’s baseline envelope. Continuation lines use positioned `<tspan>` elements. Both render modes check original content, explicit breaks, text counts and icons against the finished fragment.

## Relation

Supply `nodes` with unique IDs and titles, and a nonempty `edges` array. Use `["sourceId","targetId"]` or `{"from":"sourceId","to":"targetId","label":"Pass"}`. Keep labels short and on one line. A measured pill covers the middle of a clear connector segment. The solver can shift it along the segment to avoid other labels, endpoints and unrelated edges. Unknown endpoints, duplicate directed pairs and self-loops fail validation.

### Network

Use 3–12 nodes with `card`, `pill`, `badge-card` or `icon-medallion`. Nodes can also supply `body`, `icon`, `badge`, `accent` and other shared presentation fields. A network may contain cycles. Each edge is one straight arrow clipped to its endpoints. Edge objects also accept `accent`, `dashed` and `bidirectional`. Combine opposite directions into one bidirectional edge.

- `layout: "ring"` places peers around an ellipse. This is the default without a hub.
- Mark one node with `hub: true` or `center: true`, or pass its ID as top-level `center`, to select `hub` automatically. Explicit `layout: "hub"` without a marked node centers the most connected peer, breaking ties in input order.
- `layout: "force"` relaxes a deterministic seed with attraction and repulsion. Alternate positions and line wraps preserve clearance for the measured boxes and straight links.

### Dagre flow

Set `variant: "dagre-flow"` for 3–14 nodes and acyclic edges. Choose `direction: "left-right"` (default) or `"top-down"`. A node with `shape: "diamond"` places its content in the inscribed central rectangle of a native decision gate. Other nodes use ordinary item styles. The layout reserves the diamond's mitered stroke and enough receiving space for each incoming arrow. The verifier checks projected arrowhead envelopes and all edge labels.

Longest-path ranks determine the layers. Barycenter sweeps order peers within layers. Adjacent layers use a straight link or a fixed three-leg elbow. Edges skipping layers get separate outside lanes and five-leg elbows. The verifier reconstructs the rounded DrawingML routes and rejects shared collinear spans or paths through unrelated nodes.

## Wordcloud

Supply 6–45 `words`, each with single-line `text`, finite positive `weight` and optional `accent` and `alt`. Use `orientation: "horizontal"` (default) or `"mixed"` for occasional quarter turns. Each word remains one editable text box. The summary uses stable IDs `word-1`, `word-2`, … in input order and reports the bounds after rotation.

The requested size range goes from `min_font_size` (default `theme.body_size`) to `max_font_size` (default three times `theme.title_size`) in pixels. Weight interpolates within this range. Weights indistinguishable at floating-point precision use the midpoint when the whole range collapses. A word must have positive width both before and after SVG rounding. Heavier terms receive bold type and stronger palette tones. Colors adjust for contrast against the theme surface.

The largest term starts at the frame center. An Archimedean spiral searches outward for each successive measured box. Crowding restarts the entire layout at a smaller scale, including the requested minimum, down to the one-point Office limit. The solver keeps every term and leaves clearance even when `gap` is zero. This is the only kind that scales type to fit.

## Grid

Supply 2–12 `nodes` in row-major order. Set `columns` to an integer from 2 to 5 or omit it for a count-based layout. Six nodes default to two rows of three. An incomplete last row uses the same column tracks. `col_gap` overrides `gap` horizontally. `row_gap` defaults to 20 px.

All item styles are available. Cards in each row share the tallest wrapped height. In a grid, `badge-card` places its disc at the upper right and lets the description use the full padded width. `icon-medallion` centers a disc above its caption. Both use tinted rounded panels.

## Columns

Rows also accept `item_style`, `value`, `value_label` and `done`. Choosing one of the five card styles above replaces the bullet row with an inset card. The column heading retains its banner or pillar geometry.

Supply an array named `columns` with 2–5 objects. Each column takes `id`, `title`, optional `subtitle`, `accent`, `fill`, `icon`, and either `emblem` or its alias `badge`. Each needs a nonempty `items` array of objects with `id`, `title` and optional `body`, `icon`, `badge` and `alt`. All column and item IDs share one namespace. The summary lists each heading followed by its rows.

- `banner-columns` (default) uses a single-line emblem above the title, with an optional icon beside the emblem. The default emblem is a two-digit index. The accent colors the banner and bullet markers. The fill colors the body.
- `pillar-cards` places an icon, badge or index in a floating medallion above a narrow accent strip. A supplied badge accompanies the icon as text. Both variants align corresponding item starts across columns.

Example column for a SWOT board, with the shared diagram fields supplied at the top level.

```json
{"id":"strengths","title":"Strengths","emblem":"S","accent":"#1767D4",
 "items":[{"id":"stock","title":"Curated shelves","body":"Staff can recommend short reads."}]}
```

## Sequence

Supply at least two `nodes` in reading order except for the [interaction and filter inputs](#interaction-and-filter-inputs). For `variant: "standard"` (default), adjacent nodes form the edges.

- `direction` accepts `horizontal` (default), `vertical` or `switchback`. Alternating rows reverse travel. The last node's bottom center connects to the next row's first top center. Aligned centers use one downward straight connector. Offset centers use one elbow with a horizontal rail halfway across the row gap. The full frame width is available to the rows. Set `per_row` to an integer of at least 2 for a fixed split, or omit it to try balanced splits. `row_gap` defaults to 36 px and reserves at least 28 px for arrowed turns.
- `sizing` accepts `content` (default) or `equal`. Content sizing gives longer labels more horizontal room or taller vertical boxes. Equal sizing uses uniform boxes large enough for the largest wrapped peer.
- `connector` accepts `arrow` (default), `line`, `none` or `interlock`. Interlock requires horizontal `chevron` or `homePlate` items. The gap is the horizontal seam. A receiving chevron admits the preceding tip by exactly the notch depth, so its rectangular bounds can overlap its neighbor's bounds. A receiving homePlate keeps the gap to its flat edge.

For all other variants omit `sizing`, `row_gap` and `per_row`. Omit `direction` and `connector` to use the variant defaults. A fixed direction or connector below is the only supported value. Summary boxes describe the measured captions or cards.

| Variant | Nodes | Direction | Connector | Native layout |
|---|---|---|---|---|
| `funnel` | 3–7 | `vertical` | `line` | Inverted `trapezoid` stages with upright white labels and optional right-side callouts |
| `color-snake` | 3–8 | `horizontal` | `none` | Two colored runs reverse through a tangent 180° `blockArc` on the right. Captions alternate above and below the ribbon. |
| `stairs-front` | 3–7 | `horizontal` | `none` | Shaded horizontal bands with equal rises from left to right. Each exposed tread carries a disc below its caption. |
| `waterfall` | 3–6 | `horizontal` | `elbow-arrow` (default) or `elbow` | Equal cards descend to the right. One fixed-rail `bentConnector3` joins each pair of neighbors. |
| `zigzag-vertical` | 3–8 | `vertical` | `line` | Cards alternate from the left down a central spine. Each circular stop has one horizontal `straightConnector1` arm. |
| `interaction` | 2–3 actors, 2–7 steps | `horizontal` | `arrow` | Dashed lifelines and one numbered message per row |
| `filter-mesh` | 3–6 inputs, 1–3 filters, 1–3 outputs | `horizontal` | `arrow` | Input badges converge through perforated gates into outcome cards |
| `ribbon-overlap` | 3–6 | `horizontal` | `none` | Overlapping native `parallelogram` panels with upright icons and indices in the exposed central rectangle |
| `cylinders-3d` | 3–6 | `horizontal` | `none` | Rising `can` shapes with badges on the top ellipses and a common caption row |
| `ascending-stairs-3d` | 3–6 | `horizontal` | `none` | Native `cube` steps with front-face badges and captions above each step |
| `zigzag-pucks-3d` | 3–7 | `horizontal` | `line` | Shallow `can` discs alternate with their captions across a dashed diagonal path |
| `mountain` | 3–6 | `horizontal` | `none` | Overlapping native triangles, editable snowcaps and facets, summit pins and a shared baseline |

Ribbons always show an index or explicit `badge` and may add an icon. The 3D shapes and mountain pins use the icon, badge or two-digit index in that order. Turn on `theme.shadow` for native drop shadows. The presets are already expanded with `data-pptx-prst` and integer adjustment guides. The `can` top ellipse has a maximum height of half the cylinder height. Pucks use this limit and an inset oval for readable white text.

The **funnel** uses the [pyramid taper](#pyramid) with 180° rotation and a bottom edge one quarter of the top width. Omit `label_mode`. Titles alone fill the funnel without leaders. A body, icon, badge or value label on any node enables right-side cards for all stages. The taper then uses 55% of the width and each stage has one straight leader.

Progress labels stay on their cards. Of the remaining fields, the stage takes `value_label` first, then `badge`, then `title` if there is also a body. Otherwise it uses a two-digit index. The card carries the remaining text and any icon. Checklist states require side cards.

The snake, front stairs and vertical zigzag use a disc for the icon, badge or number. A badge or index appears once per node. The five card styles above can replace plain captions. The following tracks use `connector: "none"` unless specified.

- `roadmap` places 2–8 stations on a horizontal or vertical track. Opposite banks alternate. Each caption has a native straight stem. The track's dashed centerline is a separate straight connector.
- `ascending-steps` places 3–7 pillars left to right with a common base and equal rises. The shortest pillar reserves space for the tallest caption. Use `fill` to override an individual pillar's primary.
- `zigzag-diamonds` alternates 3–7 horizontal steps between upper and lower positions. Each native `diamond` has an upright sibling number (or single-line `badge`) and optional icon. Captions occupy the opposite positions. Choose dashed `line` (default), `arrow` or `none`. Each diagonal terminates at the two diamond edges.
- `winding-road` places 3–8 stops vertically, alternating left and right. Each pin shows an icon, badge or two-digit index. The default and only direction is `vertical`. Straight bars join 180° `blockArc` bends. Each bend has a radial thickness equal to one fifth of its diameter. A single dashed DrawingML freeform follows the entire centerline, preserving dash spacing through the turns.

```bash
python3 scripts/diagram_fragment_svg.py render --input - <<'JSON'
{
  "id": "delivery", "kind": "sequence", "frame": [64, 180, 1152, 280],
  "item_style": "chevron", "connector": "interlock", "gap": 6,
  "theme": {
    "font_family": "Arial, Microsoft YaHei", "title_size": 24, "body_size": 18,
    "surface": "#E0EEE8", "accent": "#12634E", "text": "#143327",
    "secondary_text": "#355246", "border": "#6E887C"
  },
  "nodes": [
    {"id": "scope", "badge": "01", "title": "Define scope", "item_style": "homePlate"},
    {"id": "review", "badge": "02", "title": "Review the evidence", "body": "Check dates\nCompare sources"},
    {"id": "publish", "badge": "03", "title": "Publish", "fill": "#F7E6C7"}
  ]
}
JSON
```

### Interaction and filter inputs

For `interaction`, provide `actors` with `id`, `title` and optional `subtitle`, `icon`, `accent` and `alt`. Supply either `steps` or `interactions` in chronological order. Each message needs a unique `id`, two distinct actor IDs in `from` and `to`, and a `title`. Optional fields include `body`, `badge`, `bidirectional` and `alt`. Each message is an independent arrow, including repeated exchanges between the same pair. The summary counts messages as edges and excludes lifelines.

For `filter-mesh`, supply three arrays named `inputs`, `filters` and `outputs`. All entries require `id` and `title` and may specify `body`, `icon`, `badge`, `accent` or `alt`. Each input connects to the first gate. Consecutive gates connect in array order, and the last gate connects to every output. Both variants infer all edges, use one ID namespace and omit `nodes`.

## Hierarchy

For `standard` (default) and `mindmap`, supply at least two nodes as a nested `tree` with `children` arrays or flat `nodes` and `edges`. Each edge is `["parent", "child"]`, `{"from":"parent","to":"child"}` or `{"source":"parent","target":"child"}`. An optional flat `root` names the unique source. The graph must be connected and acyclic. Only `standard` allows merges. Use a shared target ID and omit `root` when several sources converge.

- `mindmap` requires one root, main branches and optional leaves, with one parent per non-root node. Direction is `left-right`. A central pill sends fixed elbows to either side, with straight connections at equal heights. Set `side` on main branches to pin them. Unpinned branches fill the less populated side in input order, starting on the left for ties. Leaves inherit their branch's side and accent. Left labels face right and right labels face left.
- `architecture` takes 2–6 top-down `layers` (alias `nodes`). Each layer needs `id`, `title` and 1–8 `children`. A child may itself be a named group with 1–8 modules. Use unique IDs throughout. Each tinted band has a colored header strip and equal-width module slots. Leaf modules accept item styles. Membership is implicit, with `connector: "none"`. Omit `tree`, `root`, `edges` and `level_styles`.

Example `architecture` layers, with the shared diagram fields supplied at the top level.

```json
{"layers":[
  {"id":"app","title":"Application","children":[{"id":"web","title":"Web"},{"id":"mobile","title":"Mobile"}]},
  {"id":"data","title":"Data","children":[{"id":"store","title":"Storage","children":[
    {"id":"cache","title":"Cache"},{"id":"db","title":"Database"}]}]}
]}
```

### Standard hierarchy and branch styling

Use `"level_styles": ["capsule", "badge-card", "underline"]` for a prominent root, tinted branches and open leaves. The nonempty list starts at depth zero and repeats its last entry for deeper levels. A node's own `item_style` wins except for the fixed mind map root pill. With a palette, roots use the theme accent. Direct children take successive primaries and pass them down the subtree. At a merge, the first incoming edge in input order determines the inherited color. An explicit accent starts a new color for that node and its descendants. Connectors follow the receiving node.

- In `standard`, `direction` accepts `top-down` (default) or `left-right`. In both tree variants `gap` separates sibling subtrees. `level_gap` defaults to 48 px and expands when buses or arrowheads need more clearance.
- `connector` accepts `elbow` (default) or `elbow-arrow`. Each branch keeps its complete route. Branches on the same bus share a rail Y in top-down layouts or a rail X in left-right layouts.
- Incoming branches use evenly spaced entry ports in lane order. Three branches on a sufficiently wide flat edge enter at 25%, 50% and 75%. If the side lacks enough flat space, all branches share the center port and only the straight or nearest branch carries the arrowhead.
- Edges spanning several levels receive an empty routing lane. Nearly aligned ports can amplify rounding when Office stores the connector extent in EMUs. The solver shifts the exit along the source boundary when the bend guide would exceed its range or move the rail beyond SVG precision. The verifier checks the projected DrawingML route against node clearance. Keep related siblings adjacent. A crossing that cannot be separated into unambiguous buses requires reordering the input.

```bash
python3 scripts/diagram_fragment_svg.py render --input - <<'JSON'
{
  "id": "approval", "kind": "hierarchy", "frame": [64, 120, 1152, 500],
  "item_style": "left-accent", "direction": "left-right", "connector": "elbow-arrow",
  "theme": {
    "font_family": "Arial", "title_size": 24, "body_size": 18,
    "bg": "#EAF0F5", "accent": "#195885", "text": "#102E44",
    "secondary_text": "#394E60", "connector": "#345770"
  },
  "root": "plan",
  "nodes": [
    {"id": "plan", "title": "Proposal", "item_style": "card"},
    {"id": "cost", "title": "Cost", "body": "Check the budget"},
    {"id": "time", "title": "Schedule"},
    {"id": "quality", "title": "Quality"},
    {"id": "decision", "title": "Decision"}
  ],
  "edges": [["plan", "cost"], ["plan", "time"], ["plan", "quality"],
            ["cost", "decision"], ["time", "decision"], ["quality", "decision"]]
}
JSON
```

## Swimlane

Supply a nonempty `lanes` array in display order and at least two nodes overall, even for a single lane. Each lane needs a unique `id` and a `label`. Optional `fill` colors the header, `text_color` its title and `accent` the edge stripe and lightly tinted track. Set each node's `lane` to its lane ID. Supply an acyclic `edges` array using the same pair formats as hierarchy. Independent starts and disconnected lanes are allowed.

- `direction` defaults to `horizontal` for stacked lanes progressing right. Use `vertical` for columns progressing down.
- Omit `stage` on all nodes for longest-path depth from the sources, or supply a nonnegative integer on each node. Every edge must advance to a later stage. Only occupied stage numbers consume space. Concurrent nodes in one cell occupy parallel tracks in input order.
- `connector` accepts `elbow-arrow` (default) or `elbow`. Aligned handoffs stay straight. A cross-lane route turns in a stage gutter. Occupied intermediate tracks can require a five-leg detour along the lane edge.
- When incoming and outgoing legs share a track across stage gaps, the solver offsets the entry port. The verifier rejects any remaining ambiguous collinear overlap along the complete routes.

```bash
python3 scripts/diagram_fragment_svg.py render --input - <<'JSON'
{
  "id": "handoff", "kind": "swimlane", "frame": [60, 160, 1160, 420],
  "item_style": "top-rule",
  "theme": {
    "font_family": "Arial", "title_size": 24, "body_size": 18,
    "surface": "#FFFFFF", "accent": "#106C61", "text": "#122F32",
    "secondary_text": "#425B5B", "border": "#C1D2CF", "connector": "#1C7166"
  },
  "lanes": [
    {"id": "desk", "label": "Editorial", "fill": "#DAEAE4"},
    {"id": "art", "label": "Design", "fill": "#DAEAE4"}
  ],
  "nodes": [
    {"id": "plan", "lane": "desk", "title": "Pitch"},
    {"id": "draft", "lane": "desk", "title": "Write", "body": "Mark image slots"},
    {"id": "proof", "lane": "art", "title": "Prepare proof"},
    {"id": "sign", "lane": "desk", "title": "Approve"}
  ],
  "edges": [["plan", "draft"], {"from": "draft", "to": "proof"}, {"source": "proof", "target": "sign"}]
}
JSON
```

## Cycle

Supply peer `nodes` in clockwise order, 3–8 unless specified. The ring and radial layouts space items at equal angles and clip each chord or spoke to both surfaces. The solver checks separation from unrelated boxes, including the optional hub. A `center` uses its own unique `id`, a `title` and optional shared node fields. Its `subtitle` aliases `body`.

- `variant: "ring"` (default) connects the last peer back to the first. The center is optional and has no spokes. Choose `arrow` (default), `line` or `none`.
- `variant: "radial"` requires the center. Choose `arrow` (outward, default), `inward`, `bidirectional` or `line`. Each spoke is one object.
- `variant: "circle-arrows"` uses 3–6 clockwise `blockArc` segments with a tangent `straightConnector1` and triangular `a:tailEnd` in each gap. Use `connector: "arrow"` or omit it. Peer cards such as `indexed-card` sit in polar order on the two flanks. Supply `center` for a title disc with optional icon. Omit `label_mode`.
- `variant: "segmented-ring"` uses 3–8 native `blockArc` shapes with a common square frame. Omit `connector` or use `none`. Provide `center` for a concentric title hub.
  - `label_mode: "outside"` (default) keeps 4° seams. Each medallion sits at the angular and radial midpoint. Each flank keeps the labels in polar order. The summary describes the flanking labels and optional hub.
  - `label_mode: "inside"` places each required title, optional icon, badge and short `subtitle` (alias `body`) inside a colored sector. It uses 1.6° seams and a surface-colored center disc. The solver measures upright labels against both circles and both radial edges. The summary describes the inner stacks. Oversized content requires a larger frame or shorter copy.

Office measures `adj1` and `adj2` clockwise from three o'clock in 60,000 units per degree. `adj3` is thickness divided by **diameter**, in units of 1/100000. Outside labels use 16667 for an inner radius of approximately two thirds of the outer radius. Inside labels use 30000 for an inner radius of 40%. Every segment uses the same center even across the zero-angle seam.

```bash
python3 scripts/diagram_fragment_svg.py render --input - <<'JSON'
{
  "id": "discovery", "kind": "cycle", "frame": [260, 60, 760, 600],
  "item_style": "card",
  "theme": {
    "font_family": "Arial, Microsoft YaHei", "title_size": 22, "body_size": 18,
    "surface": "#F2F7F5", "accent": "#106C61", "text": "#122F32",
    "secondary_text": "#425B5B", "border": "#AACAC2", "connector": "#1C7166"
  },
  "center": {"id": "need", "title": "读者需求", "item_style": "pill"},
  "nodes": [
    {"id": "ask", "title": "访谈"}, {"id": "define", "title": "界定问题"},
    {"id": "idea", "title": "构思"}, {"id": "make", "title": "原型"},
    {"id": "test", "title": "试用"}
  ]
}
JSON
```

## Quadrant

Supply four `quadrants` in top-left, top-right, bottom-left, bottom-right order. Alternatively give all four unique `position` values using those names. Each quadrant takes an `id`, a `title`, shared node fields, optional `subtitle` and an optional `items` array of strings. Subtitle, body and bulleted points wrap in that order.

The default `grid` uses two equal-width columns and two independently measured rows separated by `gap`. Choose `quarter-circular` for four native 90° `blockArc` wedges with `adj3=48000`, canvas-colored seams and medallions at the quarter-disc centroids. Two measured panels flank each side. Their summary boxes exclude the central artwork.

Supplying even `axes: {}` places two perpendicular lines at the exact frame center. The larger row determines both row heights. Optional `x_low`, `x_high`, `y_low` and `y_high` captions sit outside the composition. The positive ends carry optional `x_label` and `y_label` names. Set `arrows: true` to point right and up.

```bash
python3 scripts/diagram_fragment_svg.py render --input - <<'JSON'
{
  "id": "matrix", "kind": "quadrant", "frame": [60, 100, 1160, 570],
  "item_style": "left-accent", "gap": 36,
  "theme": {
    "font_family": "Arial", "title_size": 24, "body_size": 18,
    "surface": "#E9F2EE", "accent": "#106C61", "text": "#122F32",
    "secondary_text": "#425B5B", "connector": "#1C7166"
  },
  "axes": {"x_low": "Low", "x_label": "Effort", "x_high": "High",
           "y_low": "Low value", "y_high": "High value", "arrows": true},
  "quadrants": [
    {"id": "first", "title": "Start now", "items": ["Group by date", "Add a return link"]},
    {"id": "pilot", "title": "Pilot", "items": ["Sync devices", "Test full-text search"]},
    {"id": "later", "title": "Bundle", "body": "Unify date formats"},
    {"id": "stop", "title": "Defer", "body": "Design extra themes", "fill": "#F7E8E0"}
  ]
}
JSON
```

## Compare

Supply exactly two `sides` in left-to-right order. Each requires a unique `id`, a `title` and a nonempty `items` list. Optional fields are `subtitle`, `icon`, `badge`, `accent` (banner and row accents) and `fill` (row surfaces). Each item needs a globally unique `id` and a `title`, with optional `body`, `icon`, `badge` and `alt`. Paired rows share the larger measured height. Extra rows remain in their own column.

`paired-cards` and `hierarchy-left-right` rows also accept `item_style`, `value`, `value_label` and `done`. In `hierarchy-left-right`, two colored headers flank the `center_label` (default `VS`). Side-colored straight connectors or fixed elbows run outward to circular badges. Rows default to inward-facing badge cards. For the five card styles in [Shared input](#shared-input), the branch disc carries the badge or automatic row number once.

`opposing-arrows` uses inward-facing native `rightArrow` and `leftArrow` headers with white text. The shaft reserves the full arrowhead depth. Each tinted row faces its circular icon, badge or two-digit index toward the middle. Omit `center_label`.

`venn` uses two overlapping circles with 72% fill opacity and solid outlines. Side titles sit in the crescents. Supply an optional `intersection` object with `title`, optional `body` and `icon`, or use `center_label` for a title alone. Omit both to leave the lens empty. Each header must fit its own arc boundaries. Horizontal native leaders connect the flanking lists to the circles. Unequal lists center independently.

`paired-cards` (default) uses the selected item style with colored header banners. Choose `badge-card` to face the medallions inward. `mirror-bars` uses opposing native `homePlate` rows. Both reserve an independent column for the vertical divider, concentric medallion and wrapped `center_label` (default `VS`). The summary includes each header and its items in side order.

```json
{
  "id": "workflow", "kind": "compare", "frame": [60, 150, 1160, 480],
  "item_style": "badge-card",
  "theme": {
    "font_family": "Arial", "title_size": 24, "body_size": 18,
    "surface": "#FCFAF5", "accent": "#143438", "text": "#143438",
    "secondary_text": "#435756", "border": "#B1C4C2",
    "palette": ["#B34B37", "#126D67"], "shadow": true
  },
  "sides": [
    {"id": "before", "title": "File exchange", "items": [
      {"id": "mail", "title": "Email a draft", "body": "Collect replies in separate files."},
      {"id": "merge", "title": "Merge changes by hand"}
    ]},
    {"id": "after", "title": "Shared editing", "items": [
      {"id": "share", "title": "Share one link", "body": "Discuss changes in context."},
      {"id": "publish", "title": "Publish the approved revision"}
    ]}
  ]
}
```

## Pyramid

Supply 3–6 `nodes` (alias `tiers`) in top-to-bottom order. `direction: "up"` (default) puts the narrowest tier first. `down` makes a funnel and preserves input order. The tier surface always uses a native `trapezoid` with the node fill. Set `apex: "triangle"` to replace the narrowest tier with a native triangle. The default is `flat`.

- `label_mode: "side"` (default) uses 45% of the width for the taper. Each tier contains its `badge` or a two-digit index in the accent color. One horizontal leader runs from its sloped side to an aligned callout carrying the title, body and any icon. With a palette, tiers take successive solid primaries, the icon or number moves into a contrasting circular disc, and the leader and title carry the tier color. Summary boxes describe the callouts.
- `label_mode: "inside"` centers the content in each tier. Wrapping reserves a conservative inner chord and the verifier checks the narrow end of the padded label against the quantized preset. Summary boxes describe the inner stacks.

The shared slope is the horizontal inset per vertical pixel across the full envelope, including gaps. The Office definition uses `x2 = min(width, height) × adj / 100000`. Each [authored preset](../pptx_to_svg/preset_authoring.py) therefore receives `adj = round(100000 × slope × height / min(width, height))`. Downward tiers rotate 180 degrees independently of the text.

```bash
python3 scripts/diagram_fragment_svg.py render --input - <<'JSON'
{
  "id": "funnel", "kind": "pyramid", "frame": [160, 100, 960, 540],
  "item_style": "card", "direction": "down", "label_mode": "inside",
  "theme": {
    "font_family": "Arial", "title_size": 24, "body_size": 18,
    "surface": "#DAEAE4", "accent": "#106C61", "text": "#122F32",
    "secondary_text": "#425B5B", "connector": "#1C7166"
  },
  "nodes": [
    {"id": "in", "title": "Ideas", "body": "Collect reader requests"},
    {"id": "review", "title": "Review", "body": "Compare effort and value"},
    {"id": "trial", "title": "Pilot", "body": "Test a prototype"},
    {"id": "release", "title": "Release", "fill": "#B5DACB"}
  ]
}
JSON
```

## Failure and retry

An input or layout failure exits **2**, leaves stdout empty and writes one JSON object to stderr. The object contains `status: "error"`, `kind`, `frame`, `min_required: {width, height}` and `issues`. Node and route failures identify the affected `node`, `nodes` or `edge`. Crossing buses report the conflicting target IDs in `nodes`. Overlapping routes report both directed pairs in `edges`, for example `[["a0","b2"],["b0","c2"]]`. Unavailable dimensions are `null` for failures before layout.

If both dimensions are present, reserve that integer size at the original origin and recheck. The solver has rerun the same input at that size, including label placement, geometry verification and rendering. Other aspect ratios may also work. If either dimension is null, no verified retry size is available. Resolve the reported issue before retrying. If more space would overlap another page element, change the layout or allocated region first. Only wordcloud permits uniform type scaling.
