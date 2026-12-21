# Geographic Basemap Tool (`geo_map.py`)

Use [`geo_map.py`](../geo_map.py) to prepare a basemap and registered overlay coordinates in advance (`Acquire Via: script`) or on demand during authoring. No source requires an API key or a GIS package.

## Purpose & Split-Layer Workflow

| `--source` | Content and inputs | Projection | Image output |
|---|---|---|---|
| `natural-earth` (default) | Bundled public-domain Natural Earth 110m land (`geo_data/ne_110m_land.json`, 127 polygons at 0.1° precision) | `robinson` (default) or `equirectangular` | SVG and PNG |
| `city` | [OpenFreeMap](https://openfreemap.org/quick_start/) vector tiles for a city or scenic area. Supply `--bounds` or `--points` | `mercator` only | SVG and PNG |
| `esri-light` / `esri-dark` | Esri Gray Canvas base tiles without a separate reference layer. Supply `--bounds` or `--points` | `mercator` only | PNG |
| `china-admin` | [DataV GeoAtlas](https://datav.aliyun.com/portal/school/atlas/area_selector) administrative boundaries (learning/reference terms; verify authorization for public commercial use). Supply `--adcode` | `mercator` (default), `equirectangular` or `robinson` | SVG and PNG |
| `gbopen` | [geoBoundaries gbOpen](https://www.geoboundaries.org/) simplified per-country administrative boundaries (`ADM0`–`ADM2`, excluding `CHN` and standalone `HKG`/`MAC`/`TWN` `ADM0`). Supply `--country ISO3` and optional `--adm 0\|1\|2` | Same as `china-admin` | SVG and PNG |
| `ne-admin` | Pinned public-domain Natural Earth 50m `ADM0` countries (`v5.1.2`, 2.94 MB cached on demand). Optional `--country ISO3[,ISO3...]` (rejects `CHN`/`HKG`/`MAC`/`TWN`; global view emits a de facto boundary notice) | `robinson` (global) or `mercator` (filtered/bounded), plus `equirectangular` | SVG and PNG |
| `geojson` | Offline `--geojson PATH` with longitude/latitude coordinates in degrees (auto-reads standard international name/ID properties, or override with `--name-field` / `--id-field`) | Same as `china-admin` | SVG and PNG |

Keep pins, callout leaders, legends and text **out of the basemap**. Author them as native editable SVG elements over `<image href="../images/world_map.png" .../>` using `--coords-out`. The renderer adds no labels or credits. Check the selected provider's terms and include required attribution on the slide. For OpenFreeMap, credit OpenFreeMap, OpenMapTiles and [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

### Coordinate Mapping Across Pipeline Stages

- **Before placement** (including Advanced Mode Step 5), run `geo_map.py` without `--slide-frame` so `--coords-out` records exact image-space `(image_x, image_y)` inside `--size WxH` while leaving slide geometry open.
- **`--slide-frame X,Y,W,H`**: optional convenience flag (requires `--coords-out`, `W > 0`, `H > 0`) that linearly maps `(image_x, image_y)` onto `(X..X+W, Y..Y+H)` independently per axis. Use it directly only when the final `<image>` frame is already known and matches `--size`'s aspect ratio (or uses `preserveAspectRatio="none"`).

### Read-only slide placement with `project`

```bash
python3 scripts/geo_map.py project --coords analysis/map_coords.json --frame 60,140,800,440 --fit meet [--regions "Bayern,Berlin"]
```

Match the SVG image's centered fit. `meet` (default) contains the full map and
`slice` fills the frame with cropping. Add `--points extra_points.json` for
additional unique IDs with explicit `lon` and `lat` in the saved projection, or
`--regions KEYS` (comma-separated region IDs, adcodes or names) to return only
the regions you plan to label without changing the full map's coordinate
transform (unmatched keys warn on stderr). This command never geocodes, accesses
the network or writes files.

Stdout is one JSON object with `frame`, `fit`, the rendered `image_box` (x, y,
width, height), `points`, `arcs` and (when saved in `--coords`) `regions`. Use `slide_x` and `slide_y` for pins and region labels.
Arcs use the saved endpoint IDs and lift. `in_frame` means the point, region centroid or entire
quadratic curve lies inside the frame. Coordinates remain unclipped.

## Dependencies

- `--svg-out` and `--coords-out`: Python standard library only.
- Vector sources use Matplotlib (Agg) for `--output`. Esri rasters use Pillow (LANCZOS).

## Source Selection and Network Use

**Public place lookup** — Follow the [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/). Use `query` only for a small, one-off set of public places, with attribution to OpenStreetMap contributors. Avoid personal or confidential data, parallel runs, bulk searches and scheduled queries. The tool sends only the search string and optional region to Nominatim, caches results and spaces uncached lookups by at least 1.05 seconds within a run. Verify the first match before placing a pin. Use explicit `lon` and `lat` to avoid lookup, including for all offline `geojson` runs.

**City geometry** — [`geo_map_sources.py`](../geo_map_sources.py) reads [TileJSON](https://tiles.openfreemap.org/planet) and decodes versioned MVT tiles with the standard library. Paint order runs from optional green space to water polygons and waterways, optional boundaries, then transport. Island holes use even-odd SVG fills. Transport includes optional rail/transit, secondary and primary roads, trunks, motorways and bridges. Local streets, paths, buildings and POI labels are omitted.

**Tile coverage** — With no explicit bounds, city and Esri sources pad the projected point span by 20% per side and expand the shorter axis to fill `--size`. A single location gets a neighborhood view. Explicit crops preserve aspect ratio with centered padding. Vector zoom ranges from 10 to 14 and raster zoom from 10 to 16. The tool targets up to 24 tiles, allowing at most 32 per provider and 64 including fallback. Narrow the crop if this limit is exceeded. Coordinates alone skip tile downloads.

**Raster fallback** — If OpenFreeMap is unavailable for a PNG request, `city` warns on stderr and uses Esri Light Gray or Dark Gray for `--theme dark`. The raster keeps the same Web Mercator registration and the provider's own colors. An SVG request requires a vector source and stops with an error if vector data is unavailable.

**Regions** — DataV tries `{adcode}_full.json` for child areas, then `{adcode}.json` for a leaf. `gbopen` queries `https://www.geoboundaries.org/api/current/gbOpen/{ISO3}/ADM{level}/` and downloads only `simplifiedGeometryGeoJSON` (never falling back to full-resolution files or a coarser ADM level on 404); it rejects `CHN` and standalone `HKG`/`MAC`/`TWN` `ADM0` so China maps stay on `china-admin` or an authorized local GeoJSON. Per-country `gbOpen` licenses vary (Public Domain, CC BY, DL-DE BY 2.0, OGL, ODbL, etc.): inspect the `source` provenance object written to `--coords-out` (and stderr summary) for `year`, `data_source`, `license` and `attribution`, and include required credits on the slide. `ne-admin` loads the pinned Natural Earth 50m `ADM0` snapshot (`v5.1.2`, Public Domain), resolves country codes across `ADM0_A3`/`ISO_A3_EH`/`ISO_A3` (ignoring `-99` sentinels), supports `--country ISO3[,ISO3...]` filtering (rejecting `CHN`/`HKG`/`MAC`/`TWN`), and records `source` provenance in `--coords-out`. Local input can be a FeatureCollection, a Feature or a bare Polygon, MultiPolygon, LineString or MultiLineString. Default property extraction checks `name` → `shapeName` → `NAME` → `name_en` → `NAME_EN` → `N03_001` for names and `adcode` → `shapeISO` → `shapeID` → `iso_3166_2` → `ISO_3166_2` → `GEOID` → `ADM0_A3` → `ISO_A3_EH` → `ISO_A3` → `N03_007` for `id` (preserving string leading zeros; override with `--name-field` / `--id-field`). Omitted bounds include 5% padding per side (global `ne-admin` defaults to `-180,-60,180,82` unless `--include-antarctica`); explicit `--bounds` filters out regions wholly outside the projected clip path. Fill precedence is `--highlight` (`--highlight-fill`) → `--fills` (`id` → `adcode` → `name`, warning on stderr for unmatched keys) → `--land`. Polygon features add `regions` to `--coords-out`, with `name`, `adcode` (null if absent), `id`, optional `fill` (when `--fills` is used), `in_bounds`, `image_x`, `image_y`, `slide_x` and `slide_y`. Each centroid weights projected polygon areas and subtracts holes; for concave or multi-island regions the centroid can fall outside the fill.

**Native editable map fragments (`--fragment-out`)** — For regional sources (`china-admin`, `geojson`, `gbopen`, `ne-admin`) without explicit `--bounds`, `--fragment-out fragments/<name>.svg` writes an unclipped single-root `<g id="geo-map-regions">` SVG fragment (no `<clipPath>`, no background `<rect>`) that merges each Feature's polygons and opposite-winding holes into **one compound `<path>`** carrying a unique SVG `id`, `data-pptx-shape-name` (PowerPoint Selection Pane name), `data-region-id` and `data-region-name`. Register `"file": "fragments/<name>.svg"` in `svg_components.json` and expand with `svg_components.py expand` so every province, state, district or country exports as an individually selectable, recolorable native PowerPoint freeform shape. Combine with `--only KEYS` (which filters features before auto-fitting bounds) for zoomed local subsets; keep `--output` / `--svg-out` for arbitrary `--bounds` crops or dense high-vertex maps.

**Cache** — HTTPS requests are limited to the approved providers (`OpenFreeMap`, `Nominatim`, `DataV`, `Esri`, `geoBoundaries`, plus GitHub download hosts for `gbOpen` / pinned Natural Earth `ne-admin` snapshots), with redirect validation, a 12-second timeout and a 16 MiB raw/decompressed response limit. Cached data is keyed by URL in `--cache-dir`. Mutable indexes (`planet` and `gbOpen` metadata) refresh after a day; immutable snapshot URLs cache persistently. Select a fresh directory to refresh all data. Natural Earth with explicit coordinates and local GeoJSON need no network access.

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

# City map fitted to a few public places
python3 scripts/geo_map.py \
  --source city --theme light --size 1600x900 \
  --points analysis/places.json --geocode-region "Chongqing" \
  --water "#4D9ABB" --road "#D4C4AE" --boundary "#A3AFAC" \
  --svg-out images/city.svg --output images/city.png \
  --coords-out analysis/city_coords.json

# Administrative map with names matching a local GeoJSON file
python3 scripts/geo_map.py \
  --source geojson --geojson sources/districts.geojson \
  --highlight "North,Central" --highlight-fill "#C65236" \
  --svg-out images/districts.svg --coords-out analysis/districts_coords.json

# Chongqing districts from the six-digit municipality code
python3 scripts/geo_map.py \
  --source china-admin --adcode 500000 --size 1200x1000 \
  --output images/region.png --coords-out analysis/region_coords.json

# Foreign administrative divisions via geoBoundaries gbOpen (e.g. Germany states)
python3 scripts/geo_map.py \
  --source gbopen --country DEU --adm 1 \
  --highlight "Bayern,DE-HE" --highlight-fill "#C65236" \
  --size 1200x1000 --svg-out images/germany.svg \
  --coords-out analysis/germany_coords.json

# Multi-country European choropleth via Natural Earth 50m ADM0 + thematic fills
python3 scripts/geo_map.py \
  --source ne-admin --country FRA,DEU,ITA,ESP,NLD,POL \
  --fills '{"FRA":"#1D4E89","DEU":"#0F766E","ITA":"#3B82F6","ESP":"#60A5FA"}' \
  --bounds=-11,35,25,56 --size 1200x900 \
  --svg-out images/europe_choropleth.svg --coords-out analysis/europe_coords.json

# Zoomed native-editable regional fragment (each state becomes 1 clickable PPTX shape via svg_components.py)
python3 scripts/geo_map.py \
  --source gbopen --country DEU --adm 1 --only "Bayern,Berlin,Brandenburg,Hessen" \
  --fills '{"DE-BY":"#C65236","DE-BE":"#1D4E89","DE-HE":"#0F766E"}' \
  --size 800x600 --fragment-out fragments/deu_focus.svg \
  --coords-out analysis/deu_focus_coords.json

# Direct slide-space projection when the exact same-aspect frame is fixed
python3 scripts/geo_map.py \
  --size 1160x440 \
  --points analysis/cities.json \
  --arcs analysis/routes.json \
  --slide-frame 60,140,1160,440 \
  --output images/world_map.png \
  --coords-out analysis/world_map_coords.json
```

At least one of `--output`, `--svg-out`, `--fragment-out`, or `--coords-out` is required. Maps fit `--size` with centered aspect preservation and no stretching; `--output`, `--svg-out`, `--fragment-out`, and `--coords-out` share the exact same viewport transform.

## Options

| Flag | Default | Description |
|---|---|---|
| `--source` | `natural-earth` | Choose from the source table above |
| `--projection` | Per source | `robinson` (19-row interpolation table), `equirectangular` or `mercator` (Web Mercator) |
| `--bounds LON_MIN,LAT_MIN,LON_MAX,LAT_MAX` | `-180,-60,180,82` for Natural Earth, otherwise automatic | Degrees with `-180 <= west < east <= 180` and `-90 <= south < north <= 90`. Web Mercator latitude is limited to about ±85.05113° |
| `--cache-dir PATH` | `<tempdir>/ppt_master_geo_cache` | Disk cache for tiles, TileJSON, DataV and geocoder responses |
| `--adcode CODE` / `--geojson PATH` | — | DataV code (six ASCII digits) or local GeoJSON file |
| `--country ISO3[,ISO3...]` / `--adm 0\|1\|2` | `1` (`gbopen`), `0` (`ne-admin`) | One required ISO3 for `gbopen` (`ADM0`–`ADM2`); optional comma-separated ISO3 list for `ne-admin` (`ADM0` only) |
| `--name-field FIELD` / `--id-field FIELD` | Auto-detected | Explicit GeoJSON property names for region names and IDs (`china-admin`, `geojson`, `gbopen`, `ne-admin`) |
| `--only KEYS` | All loaded regions | Comma-separated region IDs, adcodes or names selected before auto-fitting bounds (regional sources) |
| `--fills PATH\|JSON` | — | File path or inline JSON object mapping region IDs, adcodes or names to `#RRGGBB` thematic fill colors (regional sources; `--highlight` overrides) |
| `--highlight KEYS` / `--highlight-fill HEX` | No highlights | Comma-separated region names, IDs or adcodes and fill color |
| `--include-antarctica` | off | Extends default southern bound to `-90` (explicit `--bounds` takes precedence) |
| `--size WxH` | `1160x440` | Exact pixel canvas for PNG/SVG output |
| `--dpi` | `200` | PNG resolution in DPI |
| `--theme` | Off | `light` or `dark` vector palette. Explicit colors take precedence |
| `--bg` | `transparent`, light canvas for `city` | Canvas color `#RRGGBB` or `transparent`. City uses `--land` as its ground if supplied without `--bg` |
| `--land` | `#B6C8D5` | Land polygon fill `#RRGGBB` |
| `--coast` | `none` for Natural Earth, `#536C7C` for regions | Coastline or region outline `#RRGGBB` or `none` |
| `--water` / `--road` | `#93C7DB` / `#D0C5B7` | City water and major roads, each `#RRGGBB` or `none` |
| `--park` / `--boundary` / `--rail` | `none` | Optional city features, each `#RRGGBB` or `none`. A theme enables parks. Regional lines use `--boundary` or inherit `--coast` |
| `--coast-width` | `0.7` | Coastline stroke width in pixels (`>= 0`) |
| `--grid` | `none` | 30-degree meridian/parallel graticule `#RRGGBB` or `none` |
| `--equator` | `none` | Dashed equator line `#RRGGBB` or `none` |
| `--points PATH\|JSON` | — | JSON file path or inline JSON array of point objects. Requires `--coords-out` except when fitting a tiled map |
| `--geocode-region TEXT` | — | Append context to queries of at most 40 characters unless already present |
| `--arcs PATH\|JSON` | — | JSON file path or inline JSON array of arc objects referencing `--points` IDs (requires `--points` and `--coords-out`) |
| `--slide-frame X,Y,W,H` | `0,0,width,height` | On-slide rectangle for `slide_x`/`slide_y` and arc coordinates (requires `--coords-out`; `W > 0`, `H > 0`; match `--size` aspect ratio for `meet`) |
| `--output PATH` | — | Output PNG basemap path |
| `--svg-out PATH` | — | Output vector SVG basemap path (placeable via `<image href="../images/...svg"/>`) |
| `--fragment-out PATH` | — | Auto-fitted single-root SVG fragment with one compound `<path>` per region (`svg_components.json` `"file"`, omit `--bounds`; regional sources only) |
| `--coords-out PATH` | — | Output JSON with projected image-space and slide-space coordinates |

## Input & Output JSON Schemas

Each point has a unique string `id`, an optional `label` and either numeric `lon` and `lat` or a `query` string. For example, `analysis/places.json` for the city command can contain the following public places.

```json
[
  {"id": "pier", "query": "Chaotianmen Square"},
  {"id": "station", "query": "Liziba Station"}
]
```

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
