# Geographic Basemap Tool (`geo_map.py`)

Zero-GIS-dependency geographic basemap renderer and coordinate projector for `Acquire Via: script` map visuals.

## Purpose & Split-Layer Workflow

`geo_map.py` renders an **unlabeled** land basemap (PNG and/or SVG) from the bundled Natural Earth 110m Public Domain dataset (`scripts/geo_data/ne_110m_land.json`, 0.1° precision, 127 land polygons) and simultaneously exports exact projected coordinates (`--coords-out`) for pins and connecting arcs.

Keep pins, callout leader lines, legend badges, and text labels **out of the basemap** and author them as **native editable SVG elements** over `<image href="../images/world_map.png" .../>`. That gives every map real coastlines plus 100% editable PowerPoint pins, curves, and typography.

### Coordinate Mapping Across Pipeline Stages

- **Default Step 5 (preparation)**: run `geo_map.py` without `--slide-frame` so `--coords-out` records exact image-space `(image_x, image_y)` inside `--size WxH` without pre-locking Executor's slide geometry.
- **Executor placement**: when `<image x="X" y="Y" width="W" height="H" preserveAspectRatio="xMidYMid meet"/>` matches the basemap's exact aspect ratio (`W / H == size_w / size_h`), scale uniformly: `slide_x = X + image_x * (W / size_w)`, `slide_y = Y + image_y * (H / size_h)` (and map arc `start`, `end`, and `ctrl` with the same uniform transform). If the `<image>` box has a different aspect ratio under `xMidYMid meet`, compute the rendered letterboxed sub-rectangle first (`s = min(W / size_w, H / size_h)`, `ox = X + (W - size_w * s) / 2`, `oy = Y + (H - size_h * s) / 2`) so markers never drift horizontally or vertically.
- **`--slide-frame X,Y,W,H`**: optional convenience flag (requires `--coords-out`, `W > 0`, `H > 0`) that linearly maps `(image_x, image_y)` onto `(X..X+W, Y..Y+H)` independently per axis. Use it directly only when the final `<image>` frame is already known and matches `--size`'s aspect ratio (or uses `preserveAspectRatio="none"`).

## Dependencies

- `--svg-out` and `--coords-out`: Python standard library only.
- `--output` (PNG): requires Matplotlib (`Agg` backend).

## CLI Usage

```bash
# Step 5 preparation: world Robinson basemap (transparent background) + image-space coordinates
python3 scripts/geo_map.py \
  --projection robinson \
  --size 1160x440 \
  --dpi 200 \
  --bg transparent \
  --land "#D8CFC2" \
  --coast "#9A8F80" \
  --coast-width 0.7 \
  --grid "#E6DED3" \
  --equator "#C2B6A6" \
  --points analysis/cities.json \
  --arcs analysis/routes.json \
  --output images/world_map.png \
  --coords-out analysis/world_map_coords.json

# Regional Europe vector basemap (standard library only)
python3 scripts/geo_map.py \
  --bounds=-10,35,40,65 \
  --size 900x520 \
  --land "#C9D6DF" \
  --coast "#52616B" \
  --svg-out images/europe_map.svg

# Direct slide-space projection when the exact same-aspect frame is fixed
python3 scripts/geo_map.py \
  --size 1160x440 \
  --points analysis/cities.json \
  --arcs analysis/routes.json \
  --slide-frame 60,140,1160,440 \
  --output images/world_map.png \
  --coords-out analysis/world_map_coords.json
```

At least one of `--output`, `--svg-out`, or `--coords-out` is required. Maps fit `--size` with centered aspect preservation and no stretching; `--output`, `--svg-out`, and `--coords-out` share the exact same viewport transform.

## Options

| Flag | Default | Description |
|---|---|---|
| `--projection` | `robinson` | `robinson` (19-row PROJ interpolation table) or `equirectangular` |
| `--bounds LON_MIN,LAT_MIN,LON_MAX,LAT_MAX` | `-180,-60,180,82` | Geographic bounding box in degrees (`-180 <= west < east <= 180`, `-90 <= south < north <= 90`) |
| `--include-antarctica` | off | Extends default southern bound to `-90` (explicit `--bounds` takes precedence) |
| `--size WxH` | `1160x440` | Exact pixel canvas for PNG/SVG output |
| `--dpi` | `200` | PNG resolution in DPI |
| `--bg` | `transparent` | Canvas background `#RRGGBB` or `transparent` |
| `--land` | `#B6C8D5` | Land polygon fill `#RRGGBB` |
| `--coast` | `none` | Coastline stroke `#RRGGBB` or `none` |
| `--coast-width` | `0.7` | Coastline stroke width in pixels (`>= 0`) |
| `--grid` | `none` | 30-degree meridian/parallel graticule `#RRGGBB` or `none` |
| `--equator` | `none` | Dashed equator line `#RRGGBB` or `none` |
| `--points PATH` | — | JSON array of point objects (requires `--coords-out`) |
| `--arcs PATH` | — | JSON array of arc objects referencing `--points` IDs (requires `--points` and `--coords-out`) |
| `--slide-frame X,Y,W,H` | `0,0,width,height` | On-slide rectangle for `slide_x`/`slide_y` and arc coordinates (requires `--coords-out`; `W > 0`, `H > 0`; match `--size` aspect ratio for `meet`) |
| `--output PATH` | — | Output PNG basemap path |
| `--svg-out PATH` | — | Output vector SVG basemap path (placeable via `<image href="../images/...svg"/>`) |
| `--coords-out PATH` | — | Output JSON with projected image-space and slide-space coordinates |

## Input & Output JSON Schemas

`--points` input (`JSON` array):

```json
[
  {"id": "01", "label": "Suzhou", "lon": 120.5853, "lat": 31.2989},
  {"id": "02", "label": "Milan", "lon": 9.1900, "lat": 45.4642}
]
```

`--arcs` input (`JSON` array; optional `lift` defaults to `0.15` of chord length, arching upward in slide space):

```json
[
  {"from": "01", "to": "02", "lift": 0.18}
]
```

`--coords-out` output (`JSON` object produced by `--size 1160x440 --slide-frame 60,140,1160,440` on the inputs above):

```json
{
  "projection": "robinson",
  "bounds": [
    -180,
    -60,
    180,
    82
  ],
  "size": [
    1160,
    440
  ],
  "slide_frame": [
    60.0,
    140.0,
    1160.0,
    440.0
  ],
  "points": [
    {
      "id": "01",
      "label": "Suzhou",
      "lon": 120.5853,
      "lat": 31.2989,
      "image_x": 908.8452226204777,
      "image_y": 147.4692668830092,
      "slide_x": 968.8452226204777,
      "slide_y": 287.4692668830092,
      "in_bounds": true
    },
    {
      "id": "02",
      "label": "Milan",
      "lon": 9.19,
      "lat": 45.4642,
      "image_x": 603.437387840057,
      "image_y": 101.97301987351064,
      "slide_x": 663.437387840057,
      "slide_y": 241.97301987351062,
      "in_bounds": true
    }
  ],
  "arcs": [
    {
      "from": "01",
      "to": "02",
      "lift": 0.18,
      "start_x": 968.8452226204777,
      "start_y": 287.4692668830092,
      "end_x": 663.437387840057,
      "end_y": 241.97301987351062,
      "ctrl_x": 824.330629691977,
      "ctrl_y": 209.7477331177842
    }
  ]
}
```

Use `<path d="M {start_x},{start_y} Q {ctrl_x},{ctrl_y} {end_x},{end_y}" fill="none" .../>` in the slide SVG to render each arc natively, and place circles/pins/labels at the mapped coordinates.
