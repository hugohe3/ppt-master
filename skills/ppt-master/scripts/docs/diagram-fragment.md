# Native Diagram Fragments

[`diagram_fragment_svg.py`](../diagram_fragment_svg.py) lays out one diagram in SVG page coordinates. It reads UTF-8 JSON from a file or stdin and writes one `<g id="…" data-pptx-bounds="x y w h">` to stdout. It uses the standard library and existing PPT Master modules. It never opens a project for writing, fetches icons, or generates a page.

## CLI

Run from the skill root, or use the absolute path to the script.

```bash
python3 scripts/diagram_fragment_svg.py describe
python3 scripts/diagram_fragment_svg.py describe hierarchy
python3 scripts/diagram_fragment_svg.py render --input diagram.json --check-only
python3 scripts/diagram_fragment_svg.py render --input diagram.json --json-summary
python3 scripts/diagram_fragment_svg.py render --input - < diagram.json
```

- `describe [KIND]` prints a compact JSON field reference for one or all six kinds. The first direction and connector in each list are the defaults.
- `render` prints SVG. `--json-summary` also prints the layout summary to stderr.
- `--check-only` runs the same checks and prints just the summary to stdout. It includes `status`, `kind`, `frame`, `used_bounds`, `node_count`, `edge_count` and `nodes: [{id, box}]`. Nodes follow input order except that a cycle hub comes last and positioned quadrants follow reading order. Edge counts include implicit sequence and ring edges (even with `none`), each branch on a shared bus, axes and leaders.

Insert the whole group at the chosen z-order, in page coordinates, under a host `<svg>` whose direct `font-family` matches `theme.font_family`. The fragment inherits that family. Its root group restores the measured defaults with `text-anchor="start" font-weight="normal" font-style="normal" letter-spacing="0"`. Centered labels and bold titles keep their own overrides.

Reserve the full input frame on the page. Use a distinct fragment ID for each insertion. Keep the optional `<defs>` inside the group. Run the canonical checker on the assembled page to check neighboring content, project assets, fonts and contrast.

## Native connectors

Each visible edge is one compact Office preset with a source-to-target name in the PowerPoint Selection Pane. Its SVG path previews the route. The exporter writes one DrawingML object per edge inside the diagram group. Endpoints are positioned geometrically without PowerPoint attachment sites, so moving a node independently does not reroute its neighbors.

| Route | DrawingML object | Geometry |
|---|---|---|
| Straight segment, including a diagonal chord or spoke | `p:cxnSp` | `straightConnector1` |
| One shared rail or offset row turn | `p:sp` | `bentConnector3` with `adj1` locating the rail |
| Two rails joined by an intervening lane | `p:sp` | `bentConnector5` with `adj1`, `adj2` and `adj3` |

Elbows use `data-pptx-fixed-route="1"` to retain the prescribed path when an importer would otherwise reroute an unattached connector. The preset's local X axis follows the first leg. Each adjustment is a fraction of its local axis in units of 1/100000. Rotation and reflection place the result on the page. Ordinary connector presets without this option retain their `p:cxnSp` export.

An arrowed fragment defines one `<marker id="ID--arrow">` directly inside its own `<defs>`. The stroked path references it with `marker-end="url(#ID--arrow)"`. The exporter turns that reference into `<a:tailEnd type="triangle" w="lg" len="lg"/>` inside the object's `<a:ln>`. A bidirectional spoke adds `marker-start` for a matching `a:headEnd` on the same line. The marker creates no separate PowerPoint shape.

## Shared input

| Field | Contract |
|---|---|
| `id` | SVG identifier beginning with a letter or underscore. The suffixes `--node-N`, `--shape-N`, `--edge-N` and `--arrow` are reserved for generated IDs. |
| `kind` | `sequence`, `hierarchy`, `swimlane`, `cycle`, `quadrant` or `pyramid` |
| `frame` | `[x, y, width, height]` in page pixels with nonnegative origin. Each extent must round to at least one EMU. The right and bottom edges must fit the DrawingML coordinate range. |
| `theme` | Supply `font_family`, `title_size`, `body_size`, `accent`, `text`, `secondary_text`, `surface` or `bg`, and at least one of `border` and `connector`. Sizes are positive pixels. Six-digit hex colors accept either case and emit uppercase `#RRGGBB`. |
| `item_style` | Default style for the nodes, chosen from the table below |
| `gap` | Optional nonnegative separation in pixels. Defaults to 28, 6 for interlock or 8 for pyramid. A minimum clearance of 1 px and space for any arrowhead are reserved. |

`theme.title_font_family` defaults to `font_family`. The surface defaults to `bg` if omitted. When only one line color is supplied, it serves both borders and connectors.

Each node requires a unique nonempty string `id` and at least one of `title` and `body`. Optional fields are `item_style`, `badge` (string), `icon`, `stroke_width`, `accent`, `fill`, `text_color` and `alt`. The fill paints the surface. The accent colors the stripe, badge and icon. A text override applies to title and body. Alternative text becomes `data-pptx-alt` on the node group.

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

Text wraps with [`text_measure.py`](../text_measure.py) at the supplied font sizes. Use `\n` for explicit line breaks. Ordinary whitespace within a line follows the wrapper's collapsing rules. Protected words and nonbreaking spaces stay together. Layout reserves 5% beyond the measured text and uses the checker’s baseline envelope. Continuation lines use positioned `<tspan>` elements.

## Sequence

Supply `nodes` in reading order. Adjacent nodes form the edges.

- `direction` accepts `horizontal` (default), `vertical` or `switchback`. Alternating rows reverse travel. The last node's bottom center connects to the next row's first top center. Aligned centers use one downward straight connector. Offset centers use one elbow with a horizontal rail halfway across the row gap. The full frame width is available to the rows. Set `per_row` to an integer of at least 2 for a fixed split, or omit it to try balanced splits. `row_gap` defaults to 36 px and reserves at least 28 px for arrowed turns.
- `sizing` accepts `content` (default) or `equal`. Content sizing gives longer labels more horizontal room or taller vertical boxes. Equal sizing uses uniform boxes large enough for the largest wrapped peer.
- `connector` accepts `arrow` (default), `line`, `none` or `interlock`. Interlock requires horizontal `chevron` or `homePlate` items. The gap is the horizontal seam. A receiving chevron admits the preceding tip by exactly the notch depth, so its rectangular bounds can overlap its neighbor's bounds. A receiving homePlate keeps the gap to its flat edge.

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

## Hierarchy

Supply a nested `tree` (one node with optional `children` arrays), or flat `nodes` and `edges`. Each edge is `["parent", "child"]`, `{"from":"parent","to":"child"}` or `{"source":"parent","target":"child"}`. An optional flat `root` names the unique source. Omit it when several sources converge. The graph must be connected and acyclic. Use a shared target ID to merge branches.

- `direction` accepts `top-down` (default) or `left-right`. `gap` separates sibling subtrees. `level_gap` defaults to 48 px and expands when buses or arrowheads need more clearance.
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

Supply a nonempty `lanes` array in display order. Each lane needs a unique `id` and a `label`. Optional `fill` colors the header, `text_color` its title and `accent` the edge stripe and lightly tinted track. Set each node's `lane` to its lane ID. Supply an acyclic `edges` array using the same pair formats as hierarchy. Independent starts and disconnected lanes are allowed.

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

Supply 3–8 peer `nodes` in clockwise order. The solver measures each item, spaces the centers at equal angles on a circle and clips each chord or spoke to both surfaces. It tests separation from unrelated boxes, including the optional hub. A `center` uses its own unique `id`, a `title` and optional shared node fields.

- `variant: "ring"` (default) connects the last peer back to the first. The center is optional and has no spokes. Choose `arrow` (default), `line` or `none`.
- `variant: "radial"` requires the center. Choose `arrow` (outward, default), `inward`, `bidirectional` or `line`. Each spoke is one object.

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

Omit `axes` for two equal-width columns and two independently measured rows separated by `gap`. Supplying even `axes: {}` places two perpendicular lines at the exact frame center. The larger row determines both row heights. Optional `x_low`, `x_high`, `y_low` and `y_high` captions sit outside the grid. The positive ends carry optional `x_label` and `y_label` names. Set `arrows: true` to point right and up.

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

## Pyramid

Supply 3–6 `nodes` (alias `tiers`) in top-to-bottom order. `direction: "up"` (default) puts the narrowest tier first. `down` makes a funnel and preserves input order. The tier surface always uses a native `trapezoid` with the node fill. Set `apex: "triangle"` to replace the narrowest tier with a native triangle. The default is `flat`.

- `label_mode: "side"` (default) uses 45% of the width for the taper. Each tier contains its `badge` or a two-digit index in the accent color. One plain horizontal leader runs from its sloped side to an aligned callout carrying the title, body and any icon. Summary boxes describe the callouts.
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

For an undersized frame, retry with both reported dimensions at the original origin. They describe the required extent of the selected wrap and row split, rounded up to whole pixels. Other aspect ratios can admit different wraps. If the expanded area would intersect another page element, change the layout or the allocated region first. The tool never truncates labels, shrinks fonts or drops branches to make a drawing fit.
