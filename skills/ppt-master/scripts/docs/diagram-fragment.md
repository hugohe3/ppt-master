# Native Diagram Fragments

[`diagram_fragment_svg.py`](../diagram_fragment_svg.py) lays out one sequence or hierarchy in SVG page coordinates. It reads UTF-8 JSON from a file or stdin and writes one `<g id="…" data-pptx-bounds="x y w h">` to stdout. It uses the standard library and existing PPT Master modules. It never opens a project for writing, fetches icons, or generates a page.

## CLI

Run from the skill root, or use the absolute path to the script.

```bash
python3 scripts/diagram_fragment_svg.py describe
python3 scripts/diagram_fragment_svg.py describe hierarchy
python3 scripts/diagram_fragment_svg.py render --input diagram.json --check-only
python3 scripts/diagram_fragment_svg.py render --input diagram.json --json-summary
python3 scripts/diagram_fragment_svg.py render --input - < diagram.json
```

- `describe [sequence|hierarchy]` prints a compact JSON field reference. The first direction and connector in each list are the defaults.
- `render` prints SVG. `--json-summary` also prints the layout summary to stderr.
- `--check-only` runs the same checks and prints just the summary to stdout. It includes `status`, `kind`, `frame`, `used_bounds`, `node_count`, `edge_count` and `nodes: [{id, box}]` in input order. Edge counts include implicit sequence edges and each logical edge on a shared bus.

Insert the group at the chosen z-order, in page coordinates, under a host `<svg>` whose direct `font-family` matches `theme.font_family`. The fragment inherits that default and keeps real overrides. Reserve the full input frame on the page. Use a distinct fragment ID for each insertion. Arrowheads are inline polygons and need no `<defs>`. Run the canonical checker on the assembled page to check neighboring content, project assets, fonts and contrast.

## Shared input

| Field | Contract |
|---|---|
| `id` | SVG identifier beginning with a letter or underscore. The suffixes `--node-N` and `--shape-N` are reserved for generated IDs. |
| `kind` | `sequence` or `hierarchy` |
| `frame` | `[x, y, width, height]` in page pixels, with nonnegative origin and positive extents |
| `theme` | Supply `font_family`, `title_size`, `body_size`, `accent`, `text`, `secondary_text`, `surface` or `bg`, and at least one of `border` and `connector`. Sizes are positive pixels. Colors are `#RRGGBB`. |
| `item_style` | Default style for the nodes, chosen from the table below |
| `gap` | Optional nonnegative separation in pixels. Defaults to 28, or 6 for interlock. A minimum clearance of 1 px and space for any arrowhead are reserved. |

`theme.title_font_family` defaults to `font_family`. The surface defaults to `bg` if omitted. When only one line color is supplied, it serves both borders and connectors.

Each node requires a unique nonempty string `id` and at least one of `title` and `body`. Optional fields are `item_style`, `badge` (string), `icon`, `stroke_width`, `accent`, `fill`, `text_color` and `alt`. The fill paints the surface. The accent colors the stripe, badge and icon. A text override applies to title and body. Alternative text becomes `data-pptx-alt` on the node group.

Use an exact bundled icon ID such as `tabler-outline/compass`. Prepare it separately in the host project's `icons/` with [`icon_sync.py`](../icon_sync.py) before checking or exporting. The helper validates the bundled key offline and emits a local `<use data-icon="…" fill="…">` placeholder. Only `tabler-outline` accepts `stroke_width` (1.5, 2 or 3).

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

- `direction` accepts `horizontal` (default), `vertical` or `switchback`. Alternating rows reverse travel and turn outside the row. Set `per_row` to an integer of at least 2 for a fixed split, or omit it to try balanced splits. `row_gap` defaults to 36 px.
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
- `connector` accepts `elbow` (default) or `elbow-arrow`. Shared segments and arrowheads are drawn once. Edges spanning several levels receive empty routing lanes. Keep related siblings adjacent. A crossing that cannot be separated into unambiguous buses requires reordering the input.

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

## Failure and retry

An input or layout failure exits **2**, leaves stdout empty and writes one JSON object to stderr. The object contains `status: "error"`, `kind`, `frame`, `min_required: {width, height}` and `issues`. Geometry issues identify the affected `node`, `nodes` or `edge`. Unavailable dimensions are `null` for failures before layout.

For an undersized frame, retry with both reported dimensions at the original origin. They describe the required extent of the selected wrap and row split, rounded up to whole pixels. Other aspect ratios can admit different wraps. If the expanded area would intersect another page element, change the layout or the allocated region first. The tool never truncates labels, shrinks fonts or drops branches to make a drawing fit.
