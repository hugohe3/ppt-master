# SVG Pipeline Tools

> **Maintenance boundary**: post-processing modules serve both the on-disk
> `svg_final/` preview and in-memory native PPTX conversion. Check both
> consumers before changing or removing a step.

For delivery, follow the [recommended pipeline](#recommended-pipeline).
The individual tools below also support diagnostics, SVG validation, notes and recorded narration.

The normal release contract has one PPTX path: `svg_output/` → the project
SVG-to-DrawingML converter → native PPTX. An explicit dangerous compatibility
path may apply its supported in-memory normalizations to the default
`svg_output/` or to a project-relative directory selected with `-s`, then enter
the same strict DrawingML converter.
`finalize_svg.py` separately creates self-contained
`svg_final/` visual previews, which may be opened directly or inserted into
PowerPoint as SVG pictures. There is no SVG-image PPTX output, and PowerPoint's
manual Convert-to-Shape operation is unsupported.

## `project_manager.py next-commands`

`python3 scripts/project_manager.py next-commands <project_path> [--stage all|strategy|assets|author|finalize]`
prints up to 14 shell examples with absolute paths. The default is `all`.
The command reads no project content and runs no listed tool. Follow the
selected mode's gates. The `init` and `validate`
receipts link to this [command list](../project_management/commands.py).

The `assets` stage includes [`image_search.py --promote-batch`](./image.md#reviewed-selections).
The `author` stage includes [`data_visual_svg.py batch`](./data-visual.md#batch-fragments),
[`diagram_fragment_svg.py batch`](./diagram-fragment.md#cli),
[`svg_components.py expand`](#project-local-svg-components) and
[`data_visual_svg.py verify`](./data-visual.md#independent-geometry-check).

## Inline expansion

[`quick-verify`](project.md#verify-a-quick-or-guided-mode-draft) scans
`svg_output/` once and runs only the expanders whose declaration attributes
are present, in the order below. Comments and expanded provenance attributes
do not trigger a rerun. For standalone checks or previews, run the pending
`expand <project_path>` commands in this order first.

| Script | Declaration |
|---|---|
| `svg_components.py` | `data-pptx-component` |
| `shape_boolean_svg.py` | `data-pptx-boolean` |
| `preset_shape_svg.py` | `data-pptx-preset` |
| `mermaid_to_svg.py` | `data-pptx-mermaid` |
| [`diagram_fragment_svg.py`](./diagram-fragment.md#inline-diagrams) | `data-pptx-diagram` |
| `data_visual_svg.py` | `data-pptx-visual-spec` |

[`shape_boolean_svg.py describe`](../shape_boolean_svg.py) prints operand examples
and an empty `<g>` carrying one painted `render-spec` object in local coordinates.
`shape_boolean_svg.py expand <project_path> [page.svg ...]` inserts editable paths,
preserves group attributes and replaces the declaration with `data-pptx-boolean-expanded`.
Use `render-spec --input -` for batches or clips.

Component, Boolean, Mermaid and diagram expansion each reject symlinks and
preflight the selection before digest-guarded atomic writes. A failed later
step leaves earlier successful expansions in place. Outstanding stubs block
Live Preview, checking, finalization and native export. `--skip-expand` skips
automatic expansion and keeps validation active.

Both hand-written pages and expanded diagrams can contain `<use data-icon="…"/>`.
The checker validates project-local icons and the native converter
[inlines them in memory](#embed_iconspy). Sync each required asset into
`icons/` with [`icon_sync.py`](../icon_sync.py) before checking. Formula
groups marked `data-pptx-replace-with="formula"` go directly to the
[native formula compiler](#native-formula-compiler).

## Mermaid subset compiler (`mermaid_to_svg.py`)

Use `describe` for syntax and the XML-safe stub. `render --input FILE` compiles Mermaid
or JSON into Office shapes and bound connectors. Use `--check-only` for fit or
`--out diagram.svg` for preview.

## Project-local SVG components

For each local illustration or repeated fragment in `<project>/svg_components.json`,
choose either an inline `"template"` or a project-relative `"file"` such as
`{"file":"fragments/hardware.svg"}`. [Expansion](../svg_components.py) never runs scripts.

```bash
python3 scripts/svg_components.py describe
python3 scripts/svg_components.py expand <project_path>
python3 scripts/svg_components.py expand <project_path>/svg_output/01.svg
```

`describe` prints JSON for the manifest, stubs and supported elements.

```json
{
  "components": {
    "label": {
      "template": "<text x=\"0\" y=\"24\" font-size=\"{{size}}\">{{caption}}</text>",
      "params": {
        "caption": {"type": "string", "required": true},
        "size": {"type": "number", "default": 20}
      },
      "x": 0, "y": 40
    }
  }
}
```

Place an empty group in `svg_output/` at the intended paint order.

```xml
<g id="topic" data-pptx-bounds="80 40 160 48" data-pptx-component="label"
   data-pptx-component-x="80" data-pptx-component-params='{"caption":"R&amp;D"}'/>
```

- Parameters accept `string` (default type) or finite `number` and require values
  unless given a matching `default`. Override reserved offsets `x` and `y` once per
  axis via instance JSON or `data-pptx-component-x` / `-y`. Translation (default zero,
  two decimals) sits between host and fragment transforms. Bounds use page coordinates.
- Use one UTF-8 `<g>`, optionally inside `<svg>` with `<defs>`, in unscaled local
  coordinates. Exclude absolute paths, `..`, symlinks, DTDs, external references,
  CSS and events. Fragment `data-pptx-*` is limited to non-empty
  `data-pptx-shape-name` on ordinary shapes and validated presets including
  `Draft.preset()` ([`svg-contract.md`](./svg-contract.md) §1.5).
- A preset root gains a plain `<g>` for instance ID, bounds, offsets and host transform.
  Generate at target size. Stretching `chevron` with `scale(2 1)` produces `a:custGeom`
  without adjustment handles.
- Only text and attribute values accept `{{name}}` (escaped once). No expressions,
  raw markup or nested components. Invalid parameters, unknown components,
  unresolved ID conflicts and invalid assembled preset trees block publication.
- Expansion lifts gradients and clips to slide `<defs>`, scopes IDs per instance
  and rewrites `url(#id)`. Files and templates with definitions also scope repeated
  or conflicting IDs. See [`svg-contract.md`](./svg-contract.md) §1.2 for image clipping.
- Only stubs and new definitions change. Expanded groups retain IDs, bounds and
  `data-pptx-component-expanded` across reruns. Edit ordinary geometry or restore
  a stub. Downstream tools ignore the manifest.

## Slide composition (`svg_slide.py`)

In both Generate modes, flat decks default to
[hand-written native SVG](../../references/executor-base.md) in `svg_output/`.
The optional Python helper `svg_slide.py` writes the same
editable format for triggered pages (recalled studies, shaped photos, scripted
connectors). Run [`python3 scripts/svg_slide.py describe`](../svg_slide.py) (or
`describe text`, `describe photo`, `describe study`) for its API and keep any
page-specific scripts in `<project>/scripts/`.

- `Grid` and `Rect` compute 12-column layouts, weighted splits, insets, grids, and canvas-edge bleeds (`rect.bleed(grid.page, ("top", "right", "bottom"))` / `s.canvas`) without hand-computed XML coordinates or painted surfaces.
- `Slide` manages root `<svg>`, solid/gradient/pattern `background(fill)` fills (`p:bg`), `bg_photo`, directional 7-stop translucent `scrim` (default `max_opacity=0.80`), gradients, shadows, `picture_fill(image, fit=...)`, `preset_layout(...)`, inline `diagram` (`diagram_fragment_svg.py` with automatic `<defs>` lifting), `formula` (direct OMML compilation, optional `href=`), and inline stubs for `chart`, `table`, `mermaid`, and `component(..., params=...)` (native objects accept optional `href=`).
- `s.chart()`, `s.table()`, `s.diagram()`, and `s.mermaid()` inherit the slide font (default `Arial, Microsoft YaHei`) unless the spec sets `theme.font_family`. Charts and tables also inherit solid `#RRGGBB` backgrounds (or explicit `theme.bg`) and supply contrasting text, grid/border, and a matching surface on dark canvases. Explicit theme values take precedence. The original spec stays unchanged.
- `Group` (`with s.group("id", alt=...) as g:`) computes `data-pptx-bounds` automatically, wraps `\n`-separated prose via `text_measure.py` (`g.text` with optional `preserve_space=True`, `stroke_opacity`, `fill_opacity`), performs continuous focal-point crops and shaped clips (`g.photo`), supports bindable primitive IDs (`g.rect/circle/ellipse(..., id=...)`), emits expanded native Office presets (`g.preset` / `g.connector` with unified `dash`/`cap`/`join`/`miterlimit`/`marker_*`/`name`), Booleans (`g.boolean(..., piece_fills=, exclude_cutters=)`), icons (`g.icon`, longest-side aspect-preserving unless both `w` and `h` are set), `g.plot_area(...)` for bespoke SVG-only charts, and `g.picture_text(..., w=...)`.
- `s.group(id, role="footer")` marks a structural group for exclusion from automatic animation. `with g.subgroup(id, rotate=0, pivot=None, href=None, alt=None) as part:` creates an editable group in page coordinates that shares the root group's bounds and playback, supporting shared pivot rotation, independent child links, and accessibility descriptions.
- `s.measure_text` and `g.text` measure each span with its own `font` or `font-family`, support signed scalar `dx`, independent span `stroke`/`stroke_width`/`stroke_opacity`/`fill_opacity`, and accept slide gradients or `s.picture_fill(...)` references on `fill` (inline formulas require a visible solid color). Gradient/pattern paint tuples `(url_ref, alpha)` set independent channel opacity.
- `line` and `rule` accept `cap` and `stroke_opacity` on slides and groups. Stroke opacity multiplies the paint alpha and shared `opacity`. `rect`, `circle`, `ellipse` and `polygon` accept `cap` for dashed borders. `g.polygon` also accepts `join`/`miterlimit`, and `g.path` accepts `cap`/`join`/`miterlimit`/`rotate`. Supply `stroke_width` or `width` to `line`, and `width` to `rule`. For `rect`, `ellipse`, `circle`, `polygon` and `path`, optional `fill_opacity` and `stroke_opacity` multiply their paint alpha and shared `opacity`.
- Use `g.dividers(regions, axis="auto", stroke=..., width=..., inset=..., bottom=...)` (or `s.dividers(...)`) to draw `N - 1` shared hairline rules between adjacent `Rect` columns or rows without painting outer boxes.
- Use `g.text_stack(region, items, gap=10, gaps=None, align="left", valign="top", container=False)` to stack measured headings and paragraphs inside an invisible `Rect` and return `TextStackResult(bottom, bounds, tops, bottoms)`. With `container=True`, the region bounds every item. Omit item-level `container` overrides.
- Use `g.text_box((x, y, w, h), content, size=...)` for a label inside a rectangle. It centers both axes by default, supports `align` and `valign`, and checks the measured text against the box. With `g.text`, x is the anchor (left, center or right) and y is the top.
- Size a backplate with `s.measure_text(...)`, or pass `container=Rect(x, y, w, h)` to `g.text(...)` to enforce all four edges before drawing. Both calls reject unbreakable tokens whose unpadded width exceeds the line by more than `max(1px, 5% of width)`.
- `g.text` defaults to `valign="top"` at `y`. Use `valign="middle"` (alias `"center"`) to center visible ink or `"bottom"` to align the full frame. Both use `box_h` starting at `y`, falling back to the container's vertical span. The returned bottom includes descent.
- Wrap one or more direct `g.text` or `g.text_box` calls in `with g.accent_bar(x, fill=color, width=3):` to fit a vertical stripe to the estimated visible extent of the placed text. The scope rejects empty or nested bars and rotated or warped text. Run `svg_slide.py describe text` for placement signatures.
- `s.save(...)` publishes each page atomically and records its SHA-256 digest in `validation/svg_slide_hashes.json` under the project directory write lock; subsequent reruns refuse to overwrite an SVG modified outside `svg_slide.py` unless `force=True` is passed.

### Intent-led regions and native treatments

Use `composition_recall.py --job <job> --items <semantic-count> [--images <available-count>] [--frame X Y W H]` for short, non-binding proposals. Repeat `--job` to compare different meanings for the same inputs. Counts describe content units. A leader plus five peers has six units, whereas two channels each illustrated with three photos have two. For reusable coordinates call `from composition_recall import composition_regions` then `composition_regions("channels", 2, (60, 100, 1160, 530))`. The named regions are editable construction aids. Measure actual copy and recompose the page when evidence no longer fits.

Native treatments on `g.photo` accept `effects={"camera":"perspectiveRight","yaw":-30,"depth":4,"bevel":1.5,"reflection":.22}`. Supply `effects=[...,None,...]` in source order for `g.photos`. Use `soft_edge`, `inner_shadow`, `depth` and `bevel` in slide units. Reflection is a fade length fraction in [0,1]. Yaw uses signed degrees strictly between -90 and 90. Keep filter layers separate from picture effect lists. Use `g.text(...,warp="textArchUp",box_h=100)` or `textArchDown` with one line, one text run and top alignment. Flat SVG views do not project the camera or warp the label. LibreOffice may omit 3D perspective and reflections. Verify these effects in PowerPoint before changing them. A matching, positioned outline for a single arched label may produce a `pdf_outlined_arch` advisory in LibreOffice. Review those glyphs visually.

### Private native reference banks

For local reconstruction and explicit reuse of an existing native page, work from an authorized PPTX. The following invocations use paths relative to the repository root.

```bash
python3 skills/ppt-master/scripts/layout_bank.py learn "reference.pptx" --name "editorial"
python3 skills/ppt-master/scripts/layout_bank.py learn "decks_dir/" --overwrite
python3 skills/ppt-master/scripts/layout_bank.py capture "source.pptx" -o "study.pptbank"
python3 skills/ppt-master/scripts/layout_bank.py inspect "study.pptbank" --page 4
python3 skills/ppt-master/scripts/layout_bank.py build "study.pptbank" -o "all.pptx"
python3 skills/ppt-master/scripts/layout_bank.py build "study.pptbank" --pages 4 7 --bindings "changes.json" -o "adapted.pptx"
python3 skills/ppt-master/scripts/layout_bank.py catalog "study.pptbank" --labels "jobs.json" -o "catalog.json"
python3 skills/ppt-master/scripts/composition_recall.py --job compare --items 2 --catalog "catalog.json"
```

- Capture splits each slide into DrawingML frames and independent text, picture, chart and placement records. It checks canonical XML after reassembly and keeps package dependencies. The bank contains original content including private assets, notes, embedded files and links. Keep it local. It is neither a sanitized deck nor a registered template.
- All pages rebuild in presentation order by default. Select source page numbers to reuse a subset. Source indexes start at 1 and include hidden pages. Selected rosters inherit the existing native clone engine's dependency and hyperlink checks. Output must be a new path. Verify results with `pptx_delivery_check.py` and inspect renders. Faithful assembly preserves source defects.
- Bind by original page and inspected slot, e.g. `{"4":{"t1":"New title","p2":"view.jpg"},"7":{"c1":{"series":[[7,12,8]]}}}`. A text string inherits the first run's style. Use a same-length run list for mixed formatting. Text also covers table paragraphs. Check wrapping. Image paths resolve beside the JSON. Local JPEG or PNG replacements use a centered crop within an untiled picture, shape or group with explicit dimensions. The mask stays editable. For native charts use same-length `names` or `series` in the original plot order, including combination charts. Scatter series replace Y values while preserving X. Use `categories` only for aligned category series. Validate chart labels and the workbook. Use Edit Native for more complex changes.
- Omitted slots keep the original data, including any literal KPI callouts. All occurrences of a source page receive its overrides. For a reference-only redesign take structural cues from the catalog and author from the new facts. Never use partial rebinding to generate a clean deck from an unrelated reference.
- `catalog` keeps only pages listed in a job map such as `{"4":{"job":"compare","items":2}}`.
  `learn` infers jobs for unlabelled pages. Both omit slide text, media, paths and chart values.
- `learn` accepts one PPTX or a directory of PPTX files. Each writes a Git-ignored
  `templates/local/compositions/<stem>.regions.json`. Use `--overwrite` to replace it. For one deck, choose
  `--name` or `-o <file.json>` and optionally supply a partial `--labels` map. A job forces inclusion of any page
  with extractable regions, even a hidden page. A `null` entry excludes that page.
- Check `skipped_pages` for hidden slides (unless `--include-hidden`), empty or sparse pages, fragment dumps,
  bare covers, closings, dividers, credits and other filler, screenshots, text walls and repeated layouts.
  Filtering inspects headings in memory. Dense maps and directories can qualify regardless of region count.
- `composition_recall.py --job compare --items 2 --technique shadow` filters studies by an observed treatment.
  The proposal and its `design_test` remain available independently. `--page` and `layout_bank.py inspect --page`
  return `design.treatments` grouped by target, settings and slide-local object IDs. Repeated IDs can represent
  multiple text runs. `explicit_pt` lists explicit run sizes only. In photo sequences and peer studies,
  `picture_windows` estimates capacity from relative picture areas, excluding likely backgrounds and small
  accents. This breaks ties between unlabelled studies only. Authored `items` remains a separate semantic count.
- The study reads slide-local declarations. Theme references, hidden objects, baked pixels and alternate branches can differ from the visible result. Gradient stops and opacity use fractions, angles use degrees, and distances use points. Palette slots are relative to the original theme. Inspect the visual role before mapping an effect onto a new layer. Native blur radius and SVG standard deviation differ. See [the effect reference](../../references/svg-effects.md) for supported exports.
- Regions approximate visible content bounds in thousandths of the canvas (role, left, top, width, height).
  Extraction clips bounds to the canvas and omits wholly off-slide pictures. A missing frame alone cannot
  identify a staged object. Studies do not capture entrance directions or Morph pairs. For new motion,
  use the visible layout as the landing state and [plan the other endpoint](../../references/animations.md#31-morph--author-an-action-as-the-difference-between-two-pages).
  Regions can overlap and include background pictures. Placeholders inherit available layout and master geometry.
  Picture contours use normalized coordinates or preset names. Complex outlines may be absent.
  Check proportions before reuse and review studies before sharing.
- Recall reads only JSON studies and never opens presentations. Valid local `*.regions.json` files override
  matching names in `templates/compositions/`. A broken override falls back to the built-in file by absolute path.
  `--no-local` bypasses both libraries. `--catalog` selects one catalog, preferring explicit paths and existing
  working-directory files over library names. Pass the returned `catalog` unchanged to `s.study`.
- Reserve copy space with `--reserve X Y W H` in frame fractions, e.g. `--reserve .34 .70 .32 .22`.
  Matching item counts and photo counts come first. Overlapping media or data regions lower the rank (testing actual clip contours when a clipped picture's box overlaps `--reserve`); on pure-text studies with no media/data regions, overlapping text grids incur a softer penalty so open copy zones win. Check backgrounds, masks and contrast.
- Pass positive width/height ratios in input order, e.g. `--aspects 16:9,.75 4/3 --aspects .8`. Spaces, commas and repeated flags can be mixed. The query matches the input count. Within comparable matches it prefers the highest minimum `box_retained`. Each value is the fraction of an original that would fit its rectangle before silhouette clipping. A fractional `--frame` scales the study canvas. Check subjects and reading order visually. For interchangeable peers only, `--reorder` may swap slots to improve the worst crop.
- Each `references[].layout` summarizes principal picture count, proportions, arrangement and the busiest text zones. Use a match directly below. For object-order diagnostics, `composition_recall.py --catalog "catalog.json" --page 4 --frame 0 0 1280 720` returns boxes, projected clips and picture options. New catalogs store a rounded custom contour as `roundRectAxes` only when expanding its coordinates reproduces every original command. `catalog_clips` also reads the original command lists and presets.
- `--frame` sets the coordinate system for the result. For job suggestions the default `--gap` is 16 in slide units and zero for a frame within the unit square (`--frame 0 0 1 1`). Explicit gaps use the frame units. `--reserve` always uses fractions.

### Composition study lookup

Use `--job` for a ranked shortlist of up to 3 studies. Within each `(photo-availability, reserve-clearance)` tier,
each `study_group` submits its single best-fitting variant so distinct groups compete for the top 3 (breaking exact
ties in favor of built-in `studio` studies and preserving distinct studio families); same-group or severely cropped
variants backfill only when fewer than 3 distinct groups qualify in that tier. Positive `--images` ranks by actual
bindable `photo_inputs` (never letting 0-photo text slides outrank photo studies), and picture-style `--technique`
filters prefer studies whose `picture_treatments` actually bind to pictures even when `--images` is omitted.

The [method index](../../templates/compositions/methods.json) applies to the bundled business and creative
catalogs. A method describes what readers should see, a group describes one arrangement, and a variant
preserves a specific set of regions. Groups marked `"featured": true` (125 curated visual, chart, and table
groups alongside all 58 `studio` studies) form the default `--job` recall pool so pure-text box grids stay out
of default recommendations. Pass `--all` with `--job` to include non-featured long-tail text/grid studies;
`--methods`, `--list`, `--method`, `--group`, `--page`, local/custom `--catalog` files, and direct `s.study()`
handles always retain full access to all 753 indexed studies. Browse one example per method, then one per group,
then every member.

```bash
python3 skills/ppt-master/scripts/composition_recall.py --methods
python3 skills/ppt-master/scripts/composition_recall.py --list --method grouped-evidence
python3 skills/ppt-master/scripts/composition_recall.py --list --family panorama --preview panorama_options.png
python3 skills/ppt-master/scripts/composition_recall.py --list --group C034
python3 skills/ppt-master/scripts/composition_recall.py --job channels --method grouped-evidence --items 4 --images 5
python3 skills/ppt-master/scripts/composition_recall.py --catalog creative.regions.json --page 35 --frame 0 0 1280 720
```

- `--list` alone retains every page. `study_id` uses B for business and C for creative, followed by the original
  page number. Use the returned `catalog` and `page` together. A same-named personal catalog keeps its own content.
- `study_group` names the representative. `boundary_case` identifies an alternative worth inspecting when
  density or grouping changes. In C034–C036 two charts stay above a strip of four, five or six pictures.
  In B362 one stage spans two pictures. Keep the stage count stable when changing its evidence.
- `picture_regions` counts addressable frames. `overlapping_pairs` counts pairs whose bounding rectangles
  have intersection over union of at least 90%. Inspect the layers before sourcing. Repeated small marks
  can matter more than a large backing, and coincident frames may hold a device and its screen.
- `foreground_slots` gives an additional selection in reading order. Use its count with `--images`, supply that
  many ratios to `--aspects` or pass that many files to `study.photos` or the demo's `--auto-slots`.
  A complete layout takes precedence over a foreground selection when both fit equally well.
  For instance, C061 normally selects the large picture. Four files select its lower windows in order
  4, 3, 2, 5. Use `slots=[...]` to override a selection. The original picture numbers and stacking order stay intact.

Use `--family` with a job to find a particular kind of studio composition.
The [studio catalog](../../templates/compositions/studio.regions.json) has stable, nonconsecutive study numbers.
In `svg_slide.py`, `s.study()` accepts either `(catalog, page=N, frame=...)` or the preview handle directly (`s.study("studio:380")`, `s.study("C077")`, `s.study("B485")`, defaulting `frame` to `s.canvas`).
Use the returned catalog and page together. A study number identifies a geometry reference, independent of the page being authored.

| Studio study | What to try | When the material changes |
|---|---|---|
| 380 · continuous view | One picture across four stepped openings | Shift a seam away from the subject's axis. Keep the horizon aligned. |
| 331 · lead with supporting views | Three independent pictures within two shared arcs | Widen the lead around its defining action. Give peers equal weight if the hierarchy disappears. |
| 413 · curved collection | Six upright pictures along one arc | Let the longest line determine the inside opening. Keep originals intact for inspection. |
| 416 · annotated timeline | One winding band between eight milestones | Reflow the text first. Change each edge independently to clear its nearest labels. |
| 388 · persistent index | Five files for a large view and five thumbnails | Keep the index steady. Repeat the selected source with an independent crop. |

```bash
python3 skills/ppt-master/scripts/composition_recall.py --list --catalog studio.regions.json
python3 skills/ppt-master/scripts/composition_recall.py --role cover --sample --images 1 --preview "<project_path>/analysis/recall_cover.png"
python3 skills/ppt-master/scripts/composition_recall.py --role section --sample --images 1 --preview "<project_path>/analysis/recall_section.png"
python3 skills/ppt-master/scripts/composition_recall.py --role toc --sample --preview "<project_path>/analysis/recall_toc.png"
python3 skills/ppt-master/scripts/composition_recall.py --role content --sample --job compare --items 2 --images 2 --aspects 16:9 4:3 --preview "<project_path>/analysis/recall_content.png"
python3 skills/ppt-master/scripts/composition_recall.py --catalog studio.regions.json --page 413 --frame 0 0 1280 720 --preview arc.svg
python3 skills/ppt-master/scripts/photo_layout_demo.py --layout study --catalog studio.regions.json --page 380 --auto-slots --text 2 64 "Dusk" coast.jpg
```

- `--role cover|toc|section|content|ending` (repeatable, matching `data-pptx-page-role`; breathing/quote pause slides draw from `section` or `ending`) filters `--list`, `--sample`, and `--job` queries by each study's natural structural role (`roles`). Optional `--tone restrained|expressive` narrows silhouettes by visual register (`restrained` architectural/geometric contours for formal/executive topics vs `expressive` organic/sculpted shapes for cultural/creative decks) across `--sample`, `--list`, and `--job` (including formal `references`, where `restrained` filters out `expressive` silhouettes while keeping neutral data layouts). `--sample [N]` (default `9` for a standalone sample, or `max(1, 9 - reference_count)` with `--job`, optional `--seed` for tests; auto-infers `--list` when no other mode is given; accepts `--images`, `--aspects`, `--reorder`, `--reserve`, `--technique`, `--frame`, and `--exclude`) draws up to `N` sculpted silhouettes from shipped `studio` studies plus curated `creative`/`business` gems (`C003`, `C007`, `C014`, `C016`, `C022`, `C030`, `C044`, `C053`, `C063`, `C099`, `B201`, `B450`, `B485`, `B506`, `B527`) across distinct contour buckets (`lattice`, `organic-aperture`, `arch-capsule`, `sweeping-curve`, `geometric-slanted`) while holding `folded-ribbon` panels out of the default surprise pool (returning fewer than `N` if exhausted rather than padding). Vetted `flexible` multi-window studies compete in tier 1 on single-photo draws via continuous panorama binding, bucket fill weights candidates directly rather than pinning small buckets, and presentation order shuffles within equal rank tiers so no single silhouette pins slot 1. Without `--tone`, `cover`/`section`/`ending` draws of `N >= 2` automatically surface both a `restrained` and an `expressive` silhouette when available at the best clearance tier; draws of `N >= 3` on built-in catalogs also reserve up to `min(2, N // 2, (studio_pool - 1) // 2)` slots for `studio` studies at the best clearance tier so featured `creative`/`business` entries do not crowd them out without causing small-pool monotony. Unfiltered `--list --role` previews cap at 18 curated-first tiles with a stderr note. For single-photo draws outside content-only mode, `--sample` surfaces both an unbroken single-window opening and multi-window apertures when available at the best clearance tier. With `--job`, it appends a disjoint `sampled` list honoring `--role`, `--tone`, `--aspects`, `--reserve`, `--technique` and `--exclude` (also supported on `--list` / `--list --method`; equivalent handles like `C34`, `C034`, `creative:34` normalize together). Pass `--exclude` only when you want fresh variation rather than reusing one contour for series continuity.
- Shortlisted and sampled studies include a compact objective `framing` summary (`windows`, `span_ar`, `slot_ar`, `coverage`, `center` [`"open"`/`"gap"`], and `pan_axis` when a single aspect is supplied) plus descriptive `contour` tags (printed on `--preview` tiles), `tone` (`"restrained"` or `"expressive"`), `roles`, `flexible: true` on vetted `1..W` multi-window studies, and `caution` notes on folded/warped ribbon studies (`studio:307`, `165`, `397`, `159`, `331`, `337`). `--reserve` tests actual clip-contour intersection when a clipped picture's bounding box overlaps the reserved copy zone.
- `--preview` writes geometry in result order. Color bars mark copy positions. SVG writes directly. PNG tries `rsvg-convert` or CairoSVG first. If neither is available, Pillow draws the same wireframes at 2× and downsamples to 480 × 310 px per cell. If Pillow also fails, the original SVG goes to the sibling `.svg` path. Both fallbacks report on stderr and preserve stdout JSON. Existing files and symlinks are refused at either destination. A renderer rejecting the SVG still reports an error.
- Rebuild lettering, props, foreground cutouts, masks and motion for the new content. See [`visual-intent.md`](../../references/visual-intent.md) §2 for selection.
- Optional `family` groups related compositions. The `cue` describes what to notice. Use these as design references only. `images` counts embedded image objects, `picture_windows` counts main windows and `photo_inputs` counts files to supply.
- Curated `picture_slots` list the main picture numbers in input order, including important edge fragments. Other studies use estimated windows in reading order. `study.slots` still addresses all regions in object order.
- Optional `picture_sources` maps each selected window to a one-based input number. For instance, study 388 uses five files for a hero and five thumbnails. The first file appears twice with independent crops. Repeated sources retain their assignments under `--reorder`. The least retained area across each file's windows determines its `box_retained`.
- `panorama: true` registers one file across several windows. A `panorama` family query prefers registered windows. One aspect fits their enclosing rectangle, gaps included. `binding.slots` lists all participating windows. With `--page` and one aspect, `binding.crops` gives the centered source fractions for each window. For independent views use one file per selected slot.

```python
study = s.study("studio.regions.json", page=380, frame=s.canvas)
views = study.photos("ridge.jpg", group="ridge", focal=(.6, .5))
# Flexible 1..W binding on a vetted multi-window study (single atomic call preserves original paint order):
# - panorama=True spans 1 photo across a multi-window collage (e.g. studio:285 or C044)
# - panorama=False places W independent photos into a panorama study (e.g. studio:258)
# - slot_groups spans adjacent windows continuously for one source while placing independent sources in others:
mix = s.study("studio:165").photos(["scene.jpg", "detail.jpg"], slot_groups=[[1, 2], [3]], group="views")
# Optional matching-contour path for a spare window accent tile:
spare_path = study.clip(4)
```

One focal point applies to the whole panorama. Editing a window's `.box` before placement recomputes the common crop.
Use `ids` for one animation target per window. Check that the new subject clears the seams.
For an inward-curving photo wall with a variable number of pictures, let the rows adapt to the available views with
`g.photos(*box, files, layout="wall", bend=.48, gap=6)`.

### Motion studies and rotating photos

```text
python3 skills/ppt-master/scripts/composition_recall.py --motion {carousel,focus-swap,orbit}
    [--images N] [--family FAMILY] [--role ROLE]... [--tone {restrained,expressive}]
    [--exclude HANDLE ...] [--catalog FILE] [--preview NEW.svg|NEW.png]
```

`--motion` is a separate lookup mode. It returns a JSON list of tagged studies, including `asset_needs`, `photo_inputs`, original picture numbers in `main_slots`, the default `active_slot`, and `tool_hint`. Repeat `--role` for multiple roles. `--images` counts the files for the full study. Motion tags do not affect ordinary job ranking, listing or sampling.

Catalog rows may set `motion`, e.g. `{"kind":"focus-swap","main_slots":[1,2],"active_slot":1}`. Use a listed kind. Optional `main_slots` selects at least two main windows in reading order. The default includes all main windows. Optional `active_slot` defaults to the first selected window.

| Intent | Study | Main slots in reading order | Default focus | Inputs |
|---|---|---|---|---|
| `carousel` | `studio:391` | 1, 2, 3, 4, 5, 6 | 1 | Six independent photos |
| `carousel` | `studio:113` | 2, 4, 6, 5, 3 | 6 | Five independent photos |
| `focus-swap` | `studio:453` | 1, 2 | 1 | Two subjects plus a separate transparent foreground in slot 3 |
| `orbit` | `studio:454` | 1, 2, 3, 4, 5, 6 | 1 | Five files, six instances. Use `study.photos(files, ids=instance_ids)` with six distinct IDs |

```python
study = s.study("studio:453")
items = [
    {"id": "coast", "file": "coast.jpg", "focal": (.3, .45), "label": "Coast"},
    {"id": "ridge", "image": "ridge.jpg", "keep": (.4, .3, .12, .16), "label": "Ridge"},
]
state = study.cycle(items, step=1, active_slot=1)
study.photos("foreground.png", slots=[3], group="foreground")
caption = state.active["label"]  # Ridge
```

`study.cycle(items, *, step=0, active_slot=None, slots=None, techniques=(), scale=1, morph_staging=False, **options)` paints only the current slide. Supply a unique stable group `id` and one `file` or `image` path per selected window. Optional `focal` or `keep` travels with the item. Custom metadata stays available for authored copy. Use one crop control per picture.

An integer `step` shifts items left in reading order with wraparound. Negative values shift right. `slots` selects an ordered subset of at least two distinct main picture numbers. `active_slot` names a selected original picture number and defaults to the study focus or the first selected slot. The return value exposes the active item and aligned `targets` (group/frame pairs), `ids` and `files` in slot order. Painting follows the original stacking order. Single windows, panoramas and shared-source studies cannot cycle.

See `svg_slide.py describe photo` and `svg_slide.py describe study` for the binding API. After authoring both endpoints, use [explicit Morph pairs](#explicit-morph-pairs) for selected continuations.

### Picture treatments from a composition study

For a two-picture match with a shadow in `picture_treatments`, supply your own images in reading order.

```python
study = s.study(ref["catalog"], page=ref["page"], frame=(64, 90, 1152, 544))
targets = study.photos(["low.jpg", "high.jpg"], ids=["low", "high"], techniques=["shadow"])
```

- `study.pictures` lists main windows and `study.texts` lists copy frames, each in reading order. Each slot retains its original `.key` and editable `.box`, e.g. `g.text_box(study.texts[0].box, title, size=32)`. `study.slots["picture-2"]` addresses any original window, including backgrounds and accents.
- Supply `study.photo_inputs` files, or select specific original windows with `slots=[3, 1]`. For reordered peers use `slots=ref["binding"]["slots"]`. Use `group="views"` instead of `ids` for one playback unit. Both forms preserve picture stacking and return `(group, frame)` pairs in window order.
- `study.photo("lake.jpg", group="lake", slot=2)` places one window and returns one `(group, frame)` pair. Omit `slot` for a single main window.
- Before placement, assign a new frame to a slot’s `.box`. Clips follow the new frame. `study.photos` applies only the requested `techniques` from unambiguous picture links, including picture fills. Older catalogs without links still supply geometry. Pass a positive `scale` to resize physical lengths. Shared `Group.photo` keywords override catalog settings. Slot options win last, e.g. `study.pictures[0].options.update(clip=None, fit="contain")`.
- For manual construction, `composition_recall` still exposes `read_catalog`, `catalog_regions`, `catalog_clips` and `catalog_picture_styles`. The latter returns all supported picture settings when called without `techniques`. Page-wide `treatments` can include separate decorations, type and gradients outside the picture controls.

- Structured `effects` for `shadow`, `inner_shadow`, `reflection`, `camera` and `bevel` take the corresponding settings from a picture study. Lengths ending in `_pt` are points. Angles are degrees. Opacity, gradient endpoints and scales use fractions. For example, `effects={"shadow": {"blur_pt": 15, "distance_pt": 6, "angle": 180, "ink": "accent1", "alpha": .2}}`. A theme color follows the new theme. An explicit RGB color stays fixed. Luminance modifiers accept signed fractions, including `lumMod` above 1 and negative `lumOff`. Empty `bevel` and `reflection` dictionaries select Office defaults. Catalog reuse skips unsupported layers such as shadows bound to unresolved `phClr` placeholders.
- Numeric `soft_edge` and the original scalar controls still use slide units. Keep `yaw` and `depth` separate from structured cameras, which carry `lon` and `depth_pt`. A picture with native shadow or reflection cannot also carry an SVG filter. Check the rendered subject, light direction, crop and contrast. Presentation viewers may differ on 3D and shadow rendering.

### Overview and same-source details

For a whole picture with independently editable close-ups, use `view = g.photo_view((x,y,w,h), file)`. This fits the complete picture without distortion. The returned `view.frame` is the painted rectangle inside the available space. Use `view.point(x,y)` or `view.box((x,y,w,h))` to locate source landmarks. All inputs use fractions of the original source by default. With `pixels=True`, supply coordinates in the actual file's pixel grid, including any transparent margins.

```python
view = s.group("whole").photo_view((48, 106, 650, 500), "panel.jpg")
zoom = view.detail(s.group("dial"), (804, 160, 300, 300), (.42, .38, .1, .1),
                   padding=.35, circle=True, guide="#A54A2C")
```

- For each detail choose a separate group and an original source region. The content expands to the frame aspect when possible. Padding is a fraction of the selected size per side. At source edges the crop can shift and the destination can shrink to preserve the whole selection. Check `zoom.frame` for label placement. Circular windows enclose the selected region or report a cut corner.
- `guide` draws a locator, border and edge-to-edge line for separated views on one slide. Without it a later slide can use the same overview. Use a distinct group ID for each animation target. A detail can carry a `filter` directly on the picture or on a matching native `backing` such as `"#FFFFFF"` for a paper shadow.
- For editable marks on illustrations pass `marks=[(region, painter), ...]` to `photo_view`. A painter receives the group and a scaled `Rect`. Draw relative to that rectangle, scaling strokes with it. Fully visible marks replay at each magnification. Crops cutting a mark require adjustment. Keep labels and page-specific annotations outside the painter. Check the source and final rendering for accuracy.
- `composition_recall.py --job inspect --items 3 --frame 64 90 1152 544` returns the overview `field` plus a `comment` area. For multiple details it also divides that area into `detail-N` and `caption-N` pairs. Use the whole area or its subdivisions.

### Fixed-view comparisons

Use `g.photo_view(frame, src, crop=region)` for an exact initial selection. The region and all marks use the original image coordinates in the chosen units. Its aspect ratio is preserved. Start from the complete picture when calling `detail`.

Use `other = view.variant(group, frame, marks=[(region, painter)])` for alternative designs against the same scene. It keeps the source and exact crop of the overview or detail, centering it inside a differently proportioned frame. Use equal frames to compare size. Omit `marks` to repeat the existing marks, or pass `marks=[]` to show the bare image. Replacement regions use the original coordinate system and must fit inside the crop.

A variant may live on a later slide. Supply a new `alt`, border or filter per placement as needed. The underlying image dimensions are resolved once per overview. Keep the same file throughout construction. Source locators, guides and captions belong to each page. See `svg_slide.py describe photo` for examples.

### Multi-picture composition

Run `python3 skills/ppt-master/scripts/svg_slide.py describe photo` for single pictures, independent animation targets and one panorama. The geometry helper exposes the same examples through `photo_layout.py --help`.

For a single-slide study, run the standalone example from the repository root with local files. It creates a new Quick workspace, copies the inputs, runs `quick-verify` with notes and animation disabled, and publishes the verified native slide under the reported project's `exports/`. Use `--dir` to choose the parent directory. Inspect narrow ends in the preview before reusing the slide.

```bash
python3 skills/ppt-master/scripts/photo_layout_demo.py --layout fan --gap 16 --label "River" --label "Valley" --label "Hill" --border "#FFFFFF" --border-width 3 --shadow --title "Field notes" "a.jpg" "b.jpg" "c.jpg"
python3 skills/ppt-master/scripts/photo_layout_demo.py --layout wave --count 4 --focal 0.7 0.5 "vista.jpg"
python3 skills/ppt-master/scripts/photo_layout_demo.py --layout album --gap 14 --reorder "portrait.jpg" "landscape.jpg" "sketch.png"
python3 skills/ppt-master/scripts/photo_layout_demo.py --layout study --catalog "catalog.json" --page 21 --technique shadow --text 1 36 "Tides" "low.jpg" "high.jpg"
python3 skills/ppt-master/scripts/photo_layout_demo.py --layout inspect --detail .3 .2 .1 .15 --label "Dial" --detail .6 .5 .12 .1 --label "Switch" --circle --shadow --backing "#FFFFFF" "panel.jpg"
```

For `album` or `gallery`, use independent pictures. The composer fits rows or columns of intact originals, centers the entire arrangement and leaves any extra space at the outside. Album justifies rows or columns with the requested gutter. Gallery displays each image at equal area, with at least the requested spacing. Omit focal controls, source insets and shape adjustments. Use `reorder=True` (`--reorder` in the demo) only for unordered peers. It can group similar proportions without changing which source, caption, alt or animation ID belongs to each frame. Return order stays in source order. For a reading sequence keep the default. Code that plans geometry only can pass `aspects=[w1/h1, w2/h2, ...]` to `photo_windows(..., layout="album")`. For manually placed captions, reserve `caption_h=40` below each picture and place `g.text_box((box.x, box.bottom, box.w, 40), label, size=22)` in its group. The demo also supports one `--label` per source in input order.

For `study`, inspect the page in the chosen content-free catalog. Bind one source per picture in catalog object order or repeat `--slot N` in input order to select specific picture numbers. Use `--auto-slots` for the main windows and registered panoramas per [composition study lookup](#composition-study-lookup). Use `--reorder` only for interchangeable views. The slide retains the selected windows' drawing order. For editable copy repeat `--text N SIZE COPY` against numbered text frames. Inspect wrapping and contrast. Geometry is automatic, picture treatments are opt-in via repeated `--technique`. Check the available `picture_options` first. For a shadow on a matching paper mount use `--backing "#FFFFFF" --shadow` alone. `--technique shadow` keeps the original effect on the picture. This one-slide study uses the new assets and local numeric regions only. Use the native bank for an explicit full-page reconstruction.

For `inspect`, supply a single local image and repeat `--detail X Y W H` in source fractions. Use one `--label` per region or omit all labels. Use `--circle` for round views, and `--guide "#D29A52"` for optional locators and connecting lines. Check leader crossings in the preview.

Repeat `--focal X Y` per source. The demo supplies staggered default sites for `mosaic`, or accepts repeated `--center U V` pairs. For placement on a real content slide use the group method directly.

`Group.photos(x, y, w, h, sources, *, layout, count=None, gap=8, bend=None, clip=None, reorder=False, caption_h=0, labels=None, label_size=24, label_color=None, centers=None, focal=None, focals=None, keeps=None, source_inset=0, backing=None, mount=None, overlay=None, inner_ratio=None, alts=None, border=None, border_width=1, filter=None, effects=None)` returns a tuple of tight `Rect` frames in source order. Adjacent bounding rectangles may overlap even when the clipped pictures do not.

```python
g = slide.group("ridgeline")
cells = g.photos(60, 80, 1160, 460, ["a.jpg", "b.jpg", "c.jpg"],
                 layout="fan", gap=14, border="#FFFFFF", border_width=3,
                 filter=slide.drop_shadow(), focals=[(.3, .5), None, (.6, .2)])
g.photos(60, 560, 1160, 90, "vista.jpg", count=4, layout="strip", gap=6)
```

For independent entrances or Morph, use `s.photo_groups(*box, files, ids=names, layout="slant")`. It accepts the same window options, creates a top-level playback group per picture and returns `(group, frame)` pairs in source order. Give each group a unique ID. A single panorama uses the number of IDs as its default window count. Keep captions in their picture group when they should move together. Use `hrefs=["#slide-2", "#slide-3", None]` to attach optional jumps in input order, even after reordering. In the demo add `--tour` to an array or catalog study for a linked overview and an intact slide per input. Click a picture or the gallery glyph to return. A divided panorama links all windows to one original.

- Pass one short name per window in `labels` (CLI `--label` repeated in input order). Each label remains editable. `album` and `gallery` reserve a line below each picture. Other layouts fit a single line inside the lower half of each silhouette and add a dark fade behind it. Shorten names that cannot fit. Check subjects and contrast in preview. For custom captions, `cell.caption_box(width, height, padding=10)` returns the usable strip as a frame. Supply the measured dimensions of one line.
- On one `g.photo` or an array, `overlay=slide.scrim_fill(side="bottom", extent=.5)` adds a native gradient along that contour. Extent is the fraction of the frame covered by the fade. An explicit overlay replaces the automatic one. A translucent color or another local paint works too. Keep these flat layers off projected 3D faces and transparent cutouts.
- With a sequence, omit `count` and supply optional per-picture `focals` (normalized cover offsets, `None` centers). With a single path, set `count` and optionally a single `focal`. The latter fits the parent once and projects each window through the same transform. It preserves the portion of the scene hidden by gaps. `alts` supplies one description per window in either mode.
- With `g.photo` or `s.bg_photo`, pass `keep=(u,v,w,h)` in source fractions to preserve one required region during cover fitting. Include breathing room in the region. An optional `avoid=(x,y,w,h)` reserves a text box in slide coordinates before rotation. The crop pans on the available axis, keeping the subject near the center while clearing that box and the actual silhouette. For independent windows use `keeps=[region,None,...]` or one `--keep U V W H` per input in the demo. Built-in labels reserve their own boxes. A single photo takes only one of `keep`, `focal`, or `crop`. Use intact prints or change the frame when the region cannot fit. Inspect the result after applying perspective or other effects.
- Use two or more windows. `strip` shares a baseline. `fan` spans concentric elliptical arcs. `bow` and `wave` share a smooth ribbon. `wall` balances pictures across rows with a common inward curve. Its `bend` is the fraction of total height lost at the center. `slant` and `fold` use parallel or alternating cuts. `seam` requires exactly two. `steps` increases in height. `focus` reserves the first image at left. `mosaic` clips perpendicular bisectors around user-supplied normalized `centers`, in image order.
- For mixed proportions, `layout="poster"` sizes rows or columns from source aspects and fills the frame using cover crops. Every tile in a chosen partition retains the same fraction before masking. Use `reorder=True` only for interchangeable subjects. Check the crop or use `keeps` for critical regions. For any cropped array, `clip="arch"` (CLI `--clip arch`) intersects all windows with a common silhouette before fitting. Each must remain connected. For a panorama use a single picture and `layout="strip"` with `count`. A paper mount or an intact album cannot be cut.
- `gap` measures physical separation normal to straight cuts and horizontal separation along curved seams. `bend` is a fraction strictly between zero and one, default 0.36 (0.56 for the lead width in `focus`). It controls relative band displacement, panel shear, seam control offset, first step inset or lead width. `strip` and `mosaic` have no bend.
- With `layout="fan"` set `bend` to the outer arc rise divided by fan height and optional `inner_ratio` (CLI `--inner-ratio`) to the distance between inner tips divided by the distance between outer tips. Both fractions lie strictly between zero and one. Omit `inner_ratio` to keep the default curvature. For example, `bend=.375, inner_ratio=.725` opens the lower arc for a longer title.
- If a scan or print already has margins, `source_inset=.04` (CLI `--source-inset 0.04`) excludes 4% per edge before cover fitting, keeping the original embedded. Check that the crop leaves the subjects intact. Panorama windows share one inset. The default is zero.
- `border` and `border_width` draw an editable outline along each contour. A shared `filter=slide.drop_shadow()` casts one shadow per picture. Allow room in the gaps for both. Reserve `effects` for pictures without a filter. Run `photo_layout.py --help` for API examples.
- For a paper mount, add `backing="#FFFFFF"` or another solid color (CLI `--backing "#FFFFFF"`). The shadow then belongs to a native shape underneath each picture, following the same outline. This helps viewers that omit effects on pictures. Leave the backing unset for artwork that must remain transparent.
- Use `mount="print"` for a wide paper margin or `mount="stamp"` for a perforated one (CLI `--mount`). Supported layouts are `strip`, `steps`, `focus`, `album` and `gallery`. The mount, picture and optional caption move together. Captions occupy paper below the print. The gap is between mounts, and the returned frames still describe the pictures. For a single perforated picture without a margin use `g.photo(..., clip="stamp")`.
- Use `photo_layout.photo_windows((x, y, w, h), n, layout=...)` for geometry only. Each window provides a `frame` tuple (also `x`, `y`, `w`, `h`) and optional `clip` path for an independent `g.photo`. Keep an intact original elsewhere when a source must remain uncropped. A clip is a framing choice and cannot guarantee that a face or label survives it.

## Procedural vector drafting (`svg_draft.py`)

Draft fragments during asset preparation or on demand while authoring slide SVGs.
Optionally run `svg_draft.py preview <fragment.svg> -o <out.png> [--bg '#RRGGBB'] [--scale 2.0]` (0.25–8, transparent by default). It reports PNG pixel dimensions and uses `rsvg-convert` or CairoSVG without changing the SVG.

Run [`python3 scripts/svg_draft.py describe`](../svg_draft.py) for signatures and the handoff.
Place the skill's `scripts/` on the Python import path when running a project-local
script such as `<project>/scripts/hardware.py`.

```python
from pathlib import Path
from svg_draft import Draft

d = Draft("hardware", 240, 160)
steel = d.linear_gradient("steel", [(0, "#CBD5E1"), (1, ("#64748B", 0.8))])
d.iso_box(0, 0, 0, 90, 70, 20, ox=110, oy=60, top_fill=steel, group_id="base")
d.dots([(80, 80), (110, 95), (140, 80)], 3)
d.save(Path(__file__).resolve().parents[1] / "fragments" / "hardware.svg")
```

Use `group` for editable assemblies and `lines` or `dots` for one compound path
per batch. After validating the file, expansion preserves named single-child groups
with the native group marker. Angles increase clockwise. Isometric axes point down-right, down-left
and up. Cylinder and slab coordinates mark the top center. Declare the saved
file as above, hand-place its stub, then run `svg_components.py expand`.

`d.boolean(operation, operands, fill=paint, elem_id=name)` loads `skia-pathops`
on first use. It accepts the same operands as inline Booleans and the paints
of `d.path`. For `fragment` or `partition`, `piece_fills` cycles over ordered paths
and `elem_id` names the group when multiple paths result.
For hand-drawn whiteboard/sketch aesthetics (zero extra dependencies), use
`sketch_rect`, `sketch_oval`, `sketch_poly`, `sketch_line`, and `sketch_arrow`
with deterministic `seed`, `roughness`, and optional `hachure` / `cross_hatch` fills.

## Animation candidates

```bash
python3 scripts/animation_config.py scaffold <project_path> --auto-plan
python3 scripts/animation_config.py list-groups <project_path>
python3 scripts/animation_config.py morph-pairs <project_path> --input <file|-> [--apply] [--duration SECONDS] [--json]
python3 scripts/animation_config.py validate <project_path>
```

[`scaffold`](../animation_config.py) without the flag keeps neutral `{}` rows.
`--auto-plan` writes `animations.json` with an inherited 0.4 s fade transition.
Visible top-level content groups receive 0.5 s `entrance_fade` entries in SVG
order, using `with-previous` delays of 0, 0.25, 0.5 s and so on from the beat
start. Chrome, structural layers, hidden groups and anonymous objects stay out.
Pages without eligible IDs inherit just the transition. No SVG is rewritten.
Tune emphasis, Morph pairs and narration cues separately. Use `-o candidate.json`
and `validate <project_path> -c candidate.json` to preserve an existing sidecar.
Overwriting requires `--force`.

`list-groups` flags zero, one or more than twelve eligible groups with
`no-groups`, `single-group` or `fragmented(N)`. These are review hints only.

### Explicit Morph pairs

Pass a non-empty JSON array in a UTF-8 file or on stdin (`-`). The command expands only the requested identities. For example, given slides `01_a`, `02_b`, `03_c` in `svg_output/`, this preview adds three continuations across the run and a fourth just on the last edge.

```bash
python3 scripts/animation_config.py morph-pairs "$PROJECT" --input - --json <<'JSON'
[
  {"range": [1, "03_c"], "ids": [
    "wheel",
    {"id": "pointer", "key": "index"},
    {"key": "hero", "endpoints": {"01_a": "hero-1", "02_b": "hero-2", "03_c": "hero-3"}}
  ]},
  {"range": [2, 3], "ids": [{"from": "curtain-in", "to": "curtain-out"}]}
]
JSON
```

- `range` is inclusive and increasing. Use one-based positions in numeric SVG export order or exact stems without `.svg`. Every adjacent pair in the range gets a destination entry.
- Each `ids` entry is a stable group ID, an `id` object, a two-slide `from`/`to` object, or an `endpoints` map covering every slide in the range exactly once. Map keys match stems first, then decimal page positions. An optional `key` on any object overrides the first endpoint ID as the shared name. Omit the `!!` prefix.
- The default preview lists destination keys. `--json` prints a `slides` object containing just the affected destinations' merged `transition` and `morph` blocks. Neither form writes files unless `--apply` is present.
- `--apply` atomically merges into `<project_path>/animations.json` after validation. It sets `transition.effect` to `morph`, replaces effect options with `{"morph_by":"object"}` and merges `morph.pairs` from the immediately preceding stem. A positive finite `--duration` in seconds overrides each destination's duration. Otherwise explicit or inherited timing stays intact. Defaults, sounds, auto-advance, triggers, group effects and unrelated slides survive.
- Overlapping rules must add distinct keys per edge. Reapplying an identical existing pair is safe. Conflicting assignments, duplicate JSON keys, non-object Morph, missing or ambiguous groups, hidden or structural groups, native chart/table markers and placeholders fail before writing. Explicitly pair every staged endpoint on each affected Morph.
- A destination entrance (including inherited entrance modes) or a source exit or hide competes with the requested transition. Resolve that row first, using `{"effect":"none"}` on a group to suppress inherited builds. Compatible in-slide effects may coexist. Final export verifies PowerPoint shape kinds and forced names.

## `svg_authoring_view.py`

Create a lightweight editable authoring IR bundle from one PPTX-imported SVG or
a directory of imported SVGs:

```bash
python3 scripts/svg_authoring_view.py <svg-file-or-directory> -o <output-dir> \
  --projection-kind layered
```

The operation is non-destructive and refuses existing output files unless
`--force` is explicit. It never writes back to the source SVG. The JSON report
on stdout records original/projected byte counts and removals by category. The
output directory contains the editable SVGs, one model-readable
`authoring_summary.json`, and one tool-only `authoring_manifest.json`.

The projected copy:

- translates each recognized native shape into one visible geometry carrier
  plus at most one structured text body;
- translates each recognized native table into one inline
  `ppt-master.semantic-table.v2` payload with table/cell/run defaults and named
  cell styles, plus an external authoring-preview cache;
- removes duplicate render geometry, embedded `txbody`, and import-only
  identity/style/hash payloads;
- keeps visible semantic paths, text, images, stable ids, Master/Layout root
  markers, native-shape intent, and a document-local `data-pptx-source-ref` on
  each imported logical object;
- rewrites relative local asset references for the projection's new location;
- compacts model-facing coordinates, promotes a common page font to the root,
  and removes descendant presentation declarations equal to inherited values.

PPTX authoring publication applies two object-level reductions inside its
staging transaction, before the editable bundle first appears:

- non-semantic vector decorations that cross the readability threshold may
  move to `icons/imported/*.svg`; the asset, placeholder, and v2 inventory all
  declare the fixed `decoration` role. Any subtree containing semantic
  authoring content remains inline;
- unsupported graphic frames (including SmartArt and OLE) become atomic source
  proxies, retaining their existing labelled preview. Large text-free,
  schema-free source ornaments may also become
  `<image data-pptx-source-proxy="native-restore">` references whose hashed SVG
  previews live under `images/source-object-previews/`.

The live editor expands `data-icon` references for complete-page preview. Read
an imported vector asset only when editing that decoration. An unchanged asset
restores its native source objects; editing the asset rebuilds every slide whose
placeholder references that vector edit unit. A source proxy remains atomic: leave it unchanged
to restore the original native PowerPoint object. A complete Slide-local proxy
may be removed to delete that object. Every inherited Master/Layout source ref
must remain unchanged because one flat page cannot edit shared structure. Editing the proxy
or its preview asset fails round-trip export instead of silently rasterizing or
flattening the object.

The summary stores the current SVG roster plus compact per-file canvas, size,
text, image, vector, placeholder, icon, source-ref, and source-proxy counts.
Models read the summary and editable SVGs; they do not read the machine
manifest. The manifest stores relative source/authoring filenames, source and initial authoring
hashes, source element paths, and immutable preview hashes for source proxies.
It deliberately does not copy the opaque payload.
The layered authoring bundle remains the editable source for template creation;
the complete imported SVG remains immutable native-payload backing. Final
`templates/*.svg` files are materialized and validated from that pair. A
complete-page `authoring-svg-flat/` bundle is the user's editable source for an
imported-deck round-trip. `pptx_template_import.py` publishes its compact
layered authoring bundle and decoration inventory in the same transaction as
its immutable backing. `pptx_to_svg.py --roundtrip` places image media in
`images/`, decoration-only vectors in `icons/imported/`, cues/audio/video/notes in their named
directories, opaque payloads in `native-payloads/`, the source package in
`sources/`, and tool-owned backing/contracts in `analysis/`; `assets/` is
invalid. `svg_to_pptx.py --roundtrip` always reads `authoring-svg-flat/`,
restores unchanged source refs from `analysis/roundtrip-svg/`, expands imported
vector edit units from `icons/imported/`, and retains edits/deletions/new
content without rewriting the bundle. Unchanged slides and resources pass
through byte-for-byte. Object comparison includes effective ancestor transforms,
opacity, inherited styles, and enclosing links; changing a proxy's context also
fails. When an edited shape's text and effective text style still match the
baseline, unchanged geometry or a pure translation retains its relationship-free
source `txBody` through the existing fingerprint/relationship checks. This
preserves the complete text body, including native Office Math, fields,
numbering, autofit, language, and text effects. Translation may change frame
x/y without changing width/height, or move the object or its ancestors with
unchanged effective rotation, flip, and scale. Moving frame, geometry, and
text coordinates together is also supported: when absolute text positions
differ, the materializer compares every numeric `text`/`tspan` x/y coordinate
relative to the frame origin. Relative text positions, text-local transforms,
and styles remain part of the fingerprint; moving only one line or editing
text/style never restores stale text over the edit.

Imported text runs retain resolved normal weight/style, no decoration, and full
opacity as explicit overrides. Editing one run therefore does not make later
runs inherit the first run's formatting; rebuilt DrawingML writes explicit off
values for inline overrides while omitted inline properties continue to inherit.

On rebuilt pages, restored source connectors follow surviving Slide-local
endpoint IDs, including replaced pictures and nested source objects. Deleting
an endpoint removes only its `stCxn`/`endCxn` attachment and preserves connector
geometry; reusing the deleted numeric ID does not reconnect it. Generated
connections follow their own remapped IDs. If an edited endpoint maps to
multiple objects, export removes that attachment, preserves connector geometry,
and continues. A warning in stderr and the output page's round-trip report
`warnings` names the connector, attachment end, and original endpoint ID.
Reconnect that end to the intended object in PowerPoint, or keep one endpoint
object in the authoring SVG before the next export.

For imported groups carrying a pure rotation, temporary placeholders for
unchanged native objects retain that rotation on the group until source XML
restoration. Replacing a picture href keeps the unedited siblings' native
geometry and style, including through nested rotation groups.

Width/height or non-translation transform changes continue to rebuild from
SVG. Whenever a source `txBody` is not restored and its `a14:m` count exceeds
the remaining formula marker count, including after text or style edits, the
materializer emits a non-blocking `[ROUNDTRIP][WARNING]` to stderr with the
output page, SVG filename, object id, and source ref, stating that native
formulas will become plain text. Its reason is `size/transform-changed` or
`text-edited`. An unreadable payload has an unknown formula count, produces
no formula-loss warning, and remains subject to the converter's existing
payload validation when consumed. The same `native-formula-to-text` diagnostic
is recorded under each document's `warnings` in the postflight report's
`source.authoring_roundtrip`; ordinary text and formulas rebuilt from native
markers do not receive this warning. This does not expand the formula reverse
import boundary, certify resized text layout/autofit, or change the existing
POSTFLIGHT quality-gate status.

Native charts rebuilt from edited JSON retain the marker's scoped source shape
id on the chart `graphicFrame`, just like restored source chart packages.
For a rebuilt imported frame, `data-pptx-shape-name` takes precedence over the
payload name. Source animation targets and forced-Morph `!!` names survive.
Synthesized companion text receives fresh ids and follows the frame as sibling
shapes without a new wrapper or inherited source name. The frame retains its
original hierarchy level and `graphicFrame` type. Markers without a source id
keep generated chart grouping, id allocation, and naming unchanged. Rebuilt
chart relationships point to the newly generated chart/workbook parts;
restored packages keep their source parts.
Data-only edits in older imported workspaces may encounter a normalized chart
preview containing invisible one-point line segments. Materialization omits
those segments with a `native-chart-empty-line-segment` warning while preserving
values, gaps, markers, labels, and the native source package. Reimporting the
source deck refreshes that stored preview; malformed or edited geometry still
passes through the ordinary geometry checks.
New chart part families reserve unused names across the complete export
(including source/template parts, workbooks, relationships, and ChartEx
styles/colors); conflicting writes or content types fail with the part path
and both owners, while identical immutable source dependencies may be reused.

A page edit rebuilds that output page; a changed
materialized or derived resource rebuilds every output page that references it.
Changed materialized bytes must still match the source package part's extension
and Content-Type. Resource hrefs resolve exactly relative to the page or
extracted asset and must remain inside the workspace.

### Round-trip deck page plans

`page_plan.json` is an optional, model-authored file at the root of a
`pptx_to_svg.py --roundtrip` workspace. Without it, export uses the existing
identity roster and preserves the no-plan package behavior. With it, the
`pages` array is the complete output order and may select, reorder, repeat, or
omit source slides:

```json
{
  "schema": "ppt-master.roundtrip-page-plan.v1",
  "pages": [
    {"source_slide": 3},
    {"source_slide": 1, "svg": "intro.svg"},
    {"source_slide": 3, "svg": "intro_b.svg"}
  ]
}
```

`source_slide` is the one-based source presentation index (within the source
slide count); `pages` must be non-empty, and only `source_slide` and optional
`svg` fields are accepted. `svg` defaults to that source slide's canonical
imported filename, normally `slide_03.svg`, and must name one file directly
inside `authoring-svg-flat/`. Each output entry must use a different SVG
filename. To author independent edits from one source page, copy its SVG to a
new filename and list that filename on the repeated entry. To build a new page
on an empty canvas, copy the closest source page under a new filename, list it
with that `source_slide`, and delete its Slide-local elements except any
externally linked picture proxies (inherited Master/Layout proxies stay, and
the page exports as `rebuilt`). The exporter always compares the copy with the
baseline regenerated from its declared `source_slide`, so source-ref
restoration, proxy checks, and edit detection remain source-correct. Every
extra authoring SVG must appear in the plan; an unknown, duplicate, or
cross-owned canonical filename fails.

Move an object between pages before export with the authoring helper:

```bash
python3 scripts/svg_authoring_view.py <authoring-dir> \
  --adopt-object <from.svg>:<element-id> --into <target.svg>
```

The helper appends a copy to the target page, materializes its effective
inherited presentation attributes and ancestor transforms, removes its
source/native restore transport, gives colliding ids fresh local names,
inlines any source-owned `icons/imported/` vector reference, and refreshes the
page-plan-aware summary. It refuses a source proxy because that atomic object
cannot leave its source page (and on its own page, externally linked picture
proxies and inherited Master/Layout proxies cannot be deleted). Raw cross-page
source refs remain invalid and export reports that the page contains unknown
source refs.

An unchanged planned page keeps the source slide XML and receives its own
relationship graph. Repeated pages clone notes slides, charts, diagrams,
embeddings, and other private structured parts under unique part names while
ordinary media may remain shared. An edited copy overlays only its edited
owners onto its cloned source page. Inherited same-deck slide jumps retain
source-page identity through text edits and adoption, then map to the output
roster. New links and changed destinations use output-page `#slide-N` numbers.
An inherited target must map to exactly one output page; omitted or repeated
destinations fail, except that a source self-jump follows its own output copy.
An adopted link still targets its source destination. Removed/replaced object
links do not block the source-package preflight; surviving links still do.
External links remain unchanged.
Omitting a source slide deliberately drops its private video, audio, or opaque
native payloads; a kept slide still fails if rebuilding it would discard such
relationships.
With a plan present, presentation-level `sectionLst` and custom-show rosters
are dropped, show/range playback selections reset to all output slides, every Master and Layout part is retained, output
`p:sldId` values are renumbered, and the slide count in `docProps/app.xml` is
updated. A retained action targeting a removed custom show fails with its
slide/part and show ID; delivery checking also verifies this semantic closure.

After a slide edit, unused explicit payload relationships are removed before
package reachability pruning. This removes replaced charts, their workbooks,
and deleted diagram dependencies. Layout/notes and other implicit structural
relationships stay. Legacy SmartArt drawing-cache references in live diagram
data also stay. Delivery checking reports explicit Slide relationships with no
remaining XML consumer under `relationships.problems`.

Output-page sidecars are keyed by the authoring SVG stem. A repeated copy
inherits its source row from `animations.json` unless that output stem has its
own row. Canonical pages keep identity notes semantics: a manifest `notes.file`
must equal `notes/<svg-stem>.md`; deleting that file removes the source notes,
different bytes override them, and matching bytes remain unchanged. A canonical
page without source notes treats a present stem-keyed file as an addition. For a copied SVG, a present `notes/<svg-stem>.md` overrides its inherited
source notes (an empty file strips notes on that copy, though empty notes fail
TTS preflight), while deleting or omitting the copy's file reverts to
inheriting source notes. Note that if the canonical source slide's Markdown
note was edited, `notes_to_audio.py` falls back to that edited workspace note
for copies without their own file while PPTX export keeps the source package
note unless overridden — give copies their own note files whenever canonical
notes change. The same output-stem rule applies to narration audio.

Imported notes Markdown excludes text in author-hidden notes shapes or groups
and records a `hidden-notes-content` diagnostic. Unchanged round-trip notes
still retain their original native XML, including its hidden state; editing a
visible note does not promote the excluded text into the replacement notes.

When a round-trip recorded-narration export omits `--animation-config`, it reads the workspace `animations.json` the importer wrote; that sidecar is part of the workspace contract, so deleting it fails export rather than restoring source motion.

Narration audio is keyed by the output SVG stem. A copied output page uses its
own stem-keyed notes when present and otherwise inherits the declared source
slide's canonical notes.

`-t`, `-a`, `--recorded-narration`, `--use-narration-timings`,
`--no-animations`, and `--no-notes` continue to resolve per output page.

Import and export from the repository root:

```bash
python3 skills/ppt-master/scripts/pptx_to_svg.py source.pptx \
  -o /path/to/workspace --inheritance-mode both --roundtrip
python3 skills/ppt-master/scripts/svg_to_pptx.py /path/to/workspace \
  --roundtrip -o /path/to/output.pptx
```

Successful round-trip export prints one deck receipt:
`Round-trip export summary: output_pages=N passthrough=P
cloned_passthrough=C patched=M rebuilt=R`. `patched` keeps source shape XML
while order, notes, or motion may change; `rebuilt` means visible authoring or
one of its referenced resources changed.
Without `-o`, round-trip export names the deck `<workspace-directory-name>_<timestamp>[<flavor-suffix>].pptx` under `exports/`.

Round-trip export rejects an output that would replace `sources/source.pptx`
or the original source recorded in `analysis/roundtrip_manifest.json`
(`source.originalPath`, an absolute path saved by new imports), before writing
export artifacts. Choose a different output path, such as `exports/revised.pptx`.
Parent-directory aliases are resolved for this check. A distinct leaf symlink
or hardlink is still allowed: publishing atomically replaces only that alias
entry, preserving the source. If atomic replacement fails, export stops without
copying through the alias; choose a writable local output location. Older
workspaces without `originalPath` protect the workspace source only; re-import
the original deck to record its external path. Absolute paths from a different
operating system do not block a moved workspace and are not compared locally.
Ordinary Generate export is unaffected.

Before export, run `python3 scripts/svg_quality_checker.py <workspace> --roundtrip --receipt json`
as the round-trip text-capacity gate. It resolves the output roster from
`authoring-svg-flat/` and optional `page_plan.json`, then applies the shared
font-family, font-size, text-width, and canvas metrics only to new text or
changed source-ref objects. The gate asserts horizontal capacity: it estimates
single-line width for each positioned line and does not model vertical
wrapping. Width beyond the nearest owning `data-pptx-frame` (imported) or
`data-pptx-bounds` (authored) is blocking. Without explicit bounds, only a rect
in the text's own group containing its anchor can supply an advisory frame;
page-level decorations and rectangles beside ancestor groups are excluded.
Bounds leaving the page canvas remain blocking. Other advisories remain non-blocking.
Unchanged source refs, source proxies, and generated-project-only spec,
template, canonical-authoring, and resource-manifest checks are excluded.

The checker also enforces the exporter's semantic shape text contract on
converted content: a `data-pptx-semantic-object="shape"` group may contain at
most one direct `<text>`, with `data-pptx-frame` on its owner. Multiple lines
belong in that component's `<tspan>` paragraphs. Ordinary groups are unaffected;
unchanged native source objects remain excluded. Generate checks the same
contract.

`--receipt json` writes `validation/svg_quality_report.json`. Both tools fingerprint
`authoring-svg-flat/*.svg` and the optional `page_plan.json`; changing either
after validation makes the export receipt `quality_gate=stale`. A current
report with no blocking errors yields `quality_gate=passed`. Without a report,
export remains allowed and reports `quality_gate=not-provided`.

`--roundtrip --no-notes` removes all speaker notes slide/master parts, their
relationships, and Content-Type overrides, including on the identity export
without a page plan. `pptx_delivery_check.py` reports unreferenced notes parts
as an advisory.

Regenerate the summary after direct edits that do not pass through one of the
in-place normalization tools:

```bash
python3 scripts/svg_authoring_view.py <authoring-dir> --refresh-summary
```

`pptx_to_svg.py` preserves expanded carrier/preview evidence for round trips.
For new SVGs and templates see [`shared-standards-core.md`](../../references/shared-standards-core.md)
§1.5 and the [registry checks](./svg-contract.md#15-authored-native-powerpoint-presets--machine-contract).

## `edit_native_ops.py`

Compact object query, run-level inspection, and preflighted conditional text edits for `edit-native-pptx` (`authoring-svg-flat/`) workspaces.

```bash
python3 scripts/edit_native_ops.py query <workspace> [--page <name_or_index>] [--kind <kind>] [--contains <substr>] [--editable-only] [--json]
python3 scripts/edit_native_ops.py inspect <workspace> --page <name_or_index> (--ref <source_ref> | --id <element_id>) [--json]
python3 scripts/edit_native_ops.py apply <workspace> (--ops-file <path.json> | --ops-json <json>) [--dry-run] [--json]
```

- `query` lists slide objects in compact one-line form (`page  ref  kind  editable  text_preview` plus total count) without reading full SVG XML; `inspect` surfaces paragraph/run boundaries, editable operations, native source locks/fields, and measured text width.
- `apply` runs whole-batch preflight before any write: requires explicit page + unique `source_ref`/`element_id`, checks `expected`, `expected_matches`, and optional `source_sha256`, blocks non-slide scopes, opaque proxies, source locks/fields, and cross-run style-boundary replacements, then byte-splices only changed text runs via `guarded_svg_batch` so untouched pages stay `passthrough` during `svg_to_pptx.py --roundtrip`.

## Native connector bindings

In `svg_slide.py`, give each target an `id` and draw shapes and connectors in either order.
Use `g.connector("straightConnector1", start_target="a:right", end_target="b:left")`
or the same call on `Slide`. A named side (`top`, `right`, `bottom`, `left`) snaps bound
ends to actual sites after rotation. Ties favor the center, then the lowest Office index.
Supply `x, y, w, h` for a free endpoint or numeric-only bindings, which retain the
authored frame. The SVG stores numeric indices in either case.

Attach either end to a unique same-slide SVG shape ID and a zero-based Office site.
For a horizontal link from (200, 140) to (400, 140) between rectangles, run

```bash
python3 scripts/preset_shape_svg.py render straightConnector1 --object-kind connector \
  --id handoff --frame 200 140 200 0 --stroke "#175369" \
  --start-target source:3 --end-target result:1
```

Batch fields `start_target` and `end_target` accept the same strings.
Use the [same endpoint attributes](svg-contract.md#15-authored-native-powerpoint-presets--machine-contract)
on preset groups, shorthands and `<line data-pptx-object="connector">`.
Inspect `connection_sites_px` with `describe PRESET --frame X Y W H` before transforms.
Top, left, bottom and right use 0/1/2/3 on rectangles, rounded rectangles and diamonds,
or 0/2/4/6 on ellipses and circles.

Checker and export reject missing or ambiguous targets, ordinary groups and
endpoints off their selected site, allowing for stroke and rounding. Export
reserves IDs before traversal, resolves either drawing order and writes
`a:stCxn` before `a:endCxn` under `p:cNvCxnSpPr`. Authored `lineInv` connectors
export as vertically flipped `straightConnector1` because PowerPoint rejects
`lineInv` on `p:cxnSp`. Imported numeric IDs retain their part scope.

## Shape Boolean maintenance smoke

Run this manual smoke from the repository root after changing
`shape_boolean_svg.py`, preset geometry, path conversion, or custom-geometry
import/export. It uses only a gitignored `projects/_smoke_*` workspace and the
inline-smoke convention from [`code-style.md`](../../../../docs/rules/code-style.md)
§11; do not turn it into a test file or example deck.

```bash
python3 - <<'PY'
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pathops

project = Path(tempfile.mkdtemp(prefix="_smoke_shape_boolean_", dir="projects"))
scripts = Path("skills/ppt-master/scripts")
svg_output = project / "svg_output"
svg_output.mkdir()
(project / "spec_lock.md").write_text(
    """<!-- ppt-master-schema: spec-lock/v1 -->
# Execution Lock

## canvas
- viewBox: 0 0 1280 720
- format: ppt169
## communication
- audience:
- objective:
- core_message:
## mode
- mode: briefing
## visual_style
- visual_style: Boolean maintenance smoke
## colors
- bg: #FFFFFF
- primary: #2563EB
- accent: #F97316
- text: #0F172A
## typography
- font_family: Arial, sans-serif
- title_family: Arial, sans-serif
- body_family: Arial, sans-serif
- title: 36
- body: 20
## icons
- library: none
- inventory: none
## page_rhythm
- P01: dense
## pptx_structure
- mode: flat
## forbidden
- Unsupported SVG constructs
""",
    encoding="utf-8",
)


def run_tool(script, *args):
    result = subprocess.run(
        [sys.executable, str(scripts / script), *map(str, args)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    return result.stdout.strip()

preset = run_tool(
    "preset_shape_svg.py", "render", "rightArrow",
    "--id", "preset-source", "--frame", "500", "120", "240", "120",
    "--fill", "#2563EB", "--stroke", "none",
)
source = project / "operands.svg"
source.write_text(
    f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">
  <defs><clipPath id="clip"><rect width="80" height="80"/></clipPath></defs>
  <g transform="translate(100 80) scale(1.2)">
    <rect id="body" x="40" y="40" width="400" height="240" rx="20"
      fill="#2563EB" stroke="#0F172A" stroke-width="5"
      stroke-dasharray="10 4"/>
    <circle id="cutout" cx="240" cy="160" r="70" fill="#F97316"/>
    <text id="text-cutout" x="240" y="235" text-anchor="middle"
      font-family="sans-serif" font-size="180" font-weight="700">01</text>
    <text id="missing-font" x="240" y="235"
      font-family="Definitely Missing Font" font-size="80">X</text>
    <text id="nested-text" x="240" y="235"
      font-family="sans-serif" font-size="80"><tspan>X</tspan></text>
    <path id="open" d="M 40 320 L 260 320 L 260 420" fill="#2563EB"/>
    <rect id="clipped" x="40" y="320" width="160" height="100"
      clip-path="url(#clip)" fill="#2563EB"/>
    <path id="imported" d="M 240 320 H 400 V 420 H 240 Z"
      data-pptx-geometry-kind="custom" fill="#2563EB"/>
    <rect id="dashoffset" x="440" y="320" width="120" height="100"
      fill="#2563EB" stroke="#0F172A" stroke-dashoffset="2"/>
    <rect id="non-scaling" x="500" y="40" width="150" height="120"
      fill="#2563EB" stroke="#0F172A" stroke-width="5"
      stroke-dasharray="10 4" vector-effect="non-scaling-stroke"/>
    <circle id="non-scaling-cut" cx="625" cy="100" r="45" fill="#F97316"/>
    <rect id="far" x="800" y="320" width="100" height="80" fill="#2563EB"/>
  </g>
  {preset}
  <circle id="preset-cut" cx="690" cy="180" r="52" fill="#F97316"/>
</svg>
""",
    encoding="utf-8",
)

operations = [
    ("union", "union", "preset-source", "preset-cut"),
    ("combine", "combine", "body", "cutout"),
    ("fragment", "fragment", "body", "cutout"),
    ("intersect", "intersect", "body", "cutout"),
    ("subtract", "subtract", "body", "cutout"),
    ("text-subtract", "subtract", "body", "text-cutout"),
]
expected_custom_shapes = 0
for index, (name, operation, first, second) in enumerate(operations, start=1):
    fragment = run_tool(
        "shape_boolean_svg.py", "render", source, "--operation", operation,
        "--source", first, "--source", second, "--id", f"result-{name}",
    )
    paths = list(
        ET.fromstring(
            f'<svg xmlns="http://www.w3.org/2000/svg">{fragment}</svg>'
        )
    )
    assert paths and all(path.tag.endswith("}path") for path in paths)
    assert all(
        token not in fragment
        for token in ("clip-path=", "fill-rule=", "mask=", "transform=")
    )
    if operation == "fragment":
        assert len(paths) > 1
        assert [path.get("id") for path in paths] == [
            f"result-{name}-{piece}"
            for piece in range(1, len(paths) + 1)
        ]
    else:
        assert len(paths) == 1
        assert paths[0].get("id") == f"result-{name}"
    if operation == "combine":
        assert all(path.get("stroke-width") == "6" for path in paths)
        assert all(path.get("stroke-dasharray") == "12 4.8" for path in paths)
    if operation == "subtract":
        assert (paths[0].get("d") or "").count("M ") >= 2

    expected_custom_shapes += len(paths)
    (svg_output / f"{index:02d}_{name}.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
        'data-pptx-page-role="content">'
        '<rect x="0" y="0" width="1280" height="720" fill="#FFFFFF"/>'
        f"{fragment}</svg>\n",
        encoding="utf-8",
    )

non_scaling = ET.fromstring(
    run_tool(
        "shape_boolean_svg.py", "render", source, "--operation", "union",
        "--source", "non-scaling", "--source", "non-scaling-cut",
        "--id", "result-non-scaling",
    )
)
assert non_scaling.get("stroke-width") == "5"
assert non_scaling.get("stroke-dasharray") == "10 4"
assert non_scaling.get("vector-effect") == "non-scaling-stroke"

rejections = [
    ("union", "body", "open", "open subpath"),
    ("union", "body", "clipped", "uses clip-path"),
    ("union", "body", "imported", "PPTX import/round-trip metadata"),
    ("union", "body", "dashoffset", "stroke-dashoffset"),
    ("intersect", "body", "far", "produced no filled area"),
    ("subtract", "body", "missing-font", "cannot resolve an installed font"),
    ("subtract", "body", "nested-text", "child content is unsupported"),
]
for operation, first, second, expected_error in rejections:
    rejected = subprocess.run(
        [
            sys.executable,
            str(scripts / "shape_boolean_svg.py"),
            "render", str(source), "--operation", operation,
            "--source", first, "--source", second,
            "--id", f"reject-{second}",
        ],
        capture_output=True, text=True,
    )
    assert rejected.returncode != 0
    assert expected_error in rejected.stderr, rejected.stderr

run_tool(
    "svg_quality_checker.py", project,
    "--quick-generate", "--format", "ppt169",
    "--canonical-authoring", "--stage", "final", "--receipt", "json",
)
pptx = project / "boolean-smoke.pptx"
run_tool("svg_to_pptx.py", project, "--quick-generate", "-o", pptx)
with zipfile.ZipFile(pptx) as archive:
    slides = [
        name
        for name in archive.namelist()
        if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
    ]
    custom_shapes = sum(
        archive.read(name).count(b"<a:custGeom>")
        for name in slides
    )
assert len(slides) == len(operations), slides
assert custom_shapes == expected_custom_shapes

readback = project / "readback"
run_tool(
    "pptx_to_svg.py", pptx, "-o", readback,
    "--inheritance-mode", "flat", "--strict",
)
slides = sorted((readback / "svg").glob("slide_*.svg"))
readback_custom_shapes = sum(
    slide.read_text(encoding="utf-8").count('data-pptx-custgeom="')
    for slide in slides
)
assert len(slides) == len(operations), slides
assert readback_custom_shapes == expected_custom_shapes
print(
    f"Shape Boolean smoke: passed "
    f"({expected_custom_shapes} custom shapes; {project})"
)
PY
```

The seven inline negative cases must return nonzero and match their expected
errors; every other command must pass. Open the printed
`boolean-smoke.pptx` path in PowerPoint: both shape-cut and text-cut Subtract
results must have real holes, and every Fragment sibling must remain separately
selectable.

## `compact_svg_coordinates.py`

Compact safe model-facing page-space coordinates without rewriting unrelated
SVG formatting:

```bash
python3 scripts/compact_svg_coordinates.py <svg-file-or-directory>
python3 scripts/compact_svg_coordinates.py <template-directory> \
  --inplace --keep-native-frames
```

The default run is a dry-run JSON report. `--inplace` atomically replaces only
changed legacy SVG files. `--keep-native-frames` compacts `data-pptx-bounds`,
translation values, rotation centers, and matrix `e/f`, while preserving canonical
authored-preset or inline native frames. `svg_authoring_view.py` separately
compacts imported model-facing frames because the compact authoring tree owns
visible coordinates; lossless backing only validates identity and recovers
supported non-visible semantics.

The compactor never rounds path/points geometry, normalized crop or nested
`viewBox` ratios, gradient offsets, opacity, scale arguments, rotation angles,
or matrix `a/b/c/d` coefficients. Type A mirror materialization invokes the
same tree-level implementation before its first write. The CLI is a migration
and diagnostic tool; standard authoring is checked read-only.

## `compact_svg_styles.py`

Diagnose or migrate older authoring SVG to shared root/group defaults plus
local overrides:

```bash
python3 scripts/compact_svg_styles.py <svg-file-or-directory>
python3 scripts/compact_svg_styles.py <svg-file-or-directory> --inplace
```

The default run reports proposed changes without writing. `--inplace` prepares
the complete input set first and then atomically replaces changed files. When
every rendered `<text>` has a resolvable typeface, the most common page
`font-family` becomes one root declaration. Descendants retain only true
exceptions. The same pass removes any supported inheritable presentation
attribute or inline declaration that exactly repeats its effective parent
value; it never invents a paint, size, weight, or other non-font default.

PPTX imports and mirror materialization compact before publication. Standard
checks leave completed SVG unchanged. `--canonical-authoring` reports compact
syntax suggestions as advisories. Explicit declarations remain valid.
For authored pages the checker's `--fix-mechanical` uses a conservative subset
of this tool. Keep structured template rosters explicit so shared Master/Layout
atoms stay consistent. After any independent manual migration, verify native
data against the visible fallback before renewing its fingerprint and rerun
the final gate.

## `extract_svg_assets.py`

Factor large vector subtrees out of lightweight authoring IR documents and
replace them with compact `<use data-icon>` references:

```bash
python3 scripts/extract_svg_assets.py <layered_svg_dir> \
  --icons-dir <icons_dir> --icon-namespace imported \
  --inplace --id-prefix layered
python3 scripts/extract_svg_assets.py <flat_svg_dir> \
  --icons-dir <icons_dir> --icon-namespace imported \
  --reuse-inventory <layered_inventory.json> \
  --inplace --id-prefix flat
```

`pptx_template_import.py` and `pptx_to_svg.py --roundtrip` invoke the same
extractor automatically inside their staging transactions. They use the
imported namespace and record thresholds in the adjacent vector inventory so
template materialization and round-trip export can regenerate the same
baseline before comparing edits. The CLI form is for external SVG and legacy
migration input, not a standard post-generation rewrite.

The first pass records a source fingerprint before namespacing each extracted
asset's internal ids. The second pass reuses a fingerprint-matched asset and
writes no duplicate SVG file. Unmatched flat-only subtrees still extract
normally. Use `--clean-stale` on both import-workspace passes to remove stale
generated files for their respective prefixes. In create-template workspaces,
`imported` is the fixed decoration-only namespace: assets live once under
`icons/imported/`, and the working SVGs reference them as
`data-icon="imported/<name>"`. Each asset root and placeholder declares
`data-pptx-asset-role="decoration"`; the v2 inventory repeats that role. The
extractor and both consumers fail closed if a semantic marker or semantic
descendant crosses this boundary. Inventory entries may retain source refs from
eligible decoration subtrees, allowing expansion to reconnect the
authoring-manifest mapping. A rerun on an
already rewritten namespaced projection inventories those references and does
not progressively extract their remaining parent or sibling geometry. An
in-place pass over an authoring bundle refreshes `authoring_summary.json`
automatically.

## `stamp_native_fallbacks.py`

After an SVG-first Chart/Table fallback and its inline JSON projection are
updated together, validate and bind the visible subtree explicitly:

```bash
python3 scripts/stamp_native_fallbacks.py <svg-or-directory> --write
```

Omit `--write` for a read-only preview. The command prevalidates every direct
Chart/Table marker, skips JSON-first markers, and atomically adds/updates only
`data-pptx-fallback-sha256` without reformatting the document. The fingerprint
detects later visible edits; it is not a semantic-equivalence proof.

## `mirror_template_materialize.py`

Validate and publish one Type A PPTX import workspace as a deterministic
structured mirror directly from the importer's layered IR; no per-page edit or
summary refresh is needed:

```bash
python3 scripts/mirror_template_materialize.py \
  <import_workspace> <template_workspace> [--kind deck|layout]
```

The command treats `<import_workspace>/authoring-svg/` as the sole visible
editable source. It reads the tool-only layered authoring manifest internally
and validates source SVG/PPTX hashes, known refs, the source Slide roster and reachable Master/Layout
graph, inheritance visibility facts, source-ref closure, and extracted-vector inventory before it
writes anything. It accepts an absent/empty destination or a project
`templates/` containing unique qualified Brand/Style specs plus, for a
Layout-over-Deck transition, one qualified Deck spec with no staged roster. A
bare spec, active structural roster, SVG, Layout spec, or other template payload blocks direct
materialization; Create Template uses its isolated transition workspace when a
new Layout or Deck must be composed with the other structural kind. It stages the whole
result before atomic publication, so a failed preflight cannot leave a partial
template.

Materialization preserves source Slide order and only the Layout/Master chains
reachable from those Slides. Each source Slide becomes one standalone prototype
with Master + Layout + Slide context resolved. Explicit layer markers preserve
ownership; source Master/Layout identities unused by every Slide produce no SVG.
The v2 report lists source counts plus retained and omitted structure keys.
For PPTX-backed mirror input, `templates/source_themes.json` stores the exact
Theme bytes keyed by retained Master. Structured export validates that sidecar
against the Master roster and installs one Theme per Master; it is not an SVG
prototype or page-authoring input.
It mechanically expands fixed Master/Layout group wrappers into direct atoms,
publishes the current compact visible authoring tree for both changed and
unchanged refs, recovers only supported non-visible semantics such as explicit
text hard breaks, and removes every IR-only source ref. It never replaces an
ordinary visible subtree with lossless source XML. Imported axis-flipped groups retain their
geometry reflection while descendant SVG text receives a matching
counter-reflection, preserving PowerPoint's upright glyph appearance in browser
previews. Supported opaque `p:txBody`,
relationship-free `p:style`, and `a:custGeom` payloads are deduplicated into
`templates/native_payloads.json.gz`. Repeated native restoration attributes
are stored there as short `data-pptx-native-ref` records; page and
imported-vector SVGs retain only those record ids and content-hash payload
references. The native record referenced by an imported text placeholder
carrier owns its authoritative source frame, so the Slide-local frame can
differ from reusable Layout bounds without restoring long exact coordinates
inline. Structural Master/Layout, placeholder, layer, and editable-object
fields remain inline. Source `p:sldLayout@showMasterSp` and
`p:sld@showMasterSp` facts become canonical root
`data-pptx-show-master-shapes` and
`data-pptx-show-inherited-shapes` booleans.

Checker, template-structure validation, and export hydrate both store layers in
memory; legacy inline payload and v1 payload-only stores remain readable.

The published `ppt-master.template-execution-manifest.v1` roster points to one
compact `ppt-master.template-text-slots.v2-min` sidecar per prototype. Each text
slot contains only `selector`, `role`, `current_text`, `text_segments`, and
`tspan_count`; a top-level tool hash covers its selectors and immutable
text/tspan topology and attributes. These records are deterministic tool
diagnostics, not page-authoring inputs. Page-context emits only the complete
prototype's path and SHA for that reference, so the model reads the SVG once
per execution context and reuses it until the SHA changes. The model chooses
semantics and edits only permitted visible text values; a direct JSON-first
Chart/Table may regenerate its derived preview children while keeping marker,
metadata, bounds, and structure. Checker and
structured export validate output attributes, text/tspan topology, and
referenced-resource hashes against
the prototype.

The output routes reusable decoration vectors once to `icons/imported/`, image media to
`images/`, audio and video to their semantic directories, and opaque referenced
files to `native-payloads/imported/`. The JSON report
reports payload occurrence, native-record, unique-byte, and compressed-store
counts and is written to stdout only. It also writes a factual Design Spec
skeleton by default (kind `deck`; choose `--kind layout` for a neutral Layout
publication). The skeleton records canvas, source slide count, Master/Layout keys,
picker names, slots, and a Source Preservation Map. Identity and design prose
remain TODOs; finish them before registration. Resolved workspaces under
`skills/ppt-master/templates/<kind_dir>/` (built-in) or
`skills/ppt-master/templates/local/<kind_dir>/` (personal) use `templates/design_spec.md`;
all other workspaces use `templates/design_spec.<kind>.TODO.md`, even when their
`templates/` is empty. The `spec_skeleton` receipt records that path.
See [template-tools.md](template-tools.md#mirror-publication). This validator/publisher is for Type A mirror,
not `standard` / `fidelity`, loose Type B SVGs, ordinary generation, finalize,
or export.

## `extract_svg_pictures.py`

Normalize one deliberately selected complex SVG object into one PowerPoint
picture. The command accepts exact `<g id>` values only, writes each group as a
tight standalone SVG asset, embeds its local image/CSS dependencies, and
replaces the source group at the same parent index with one `<image>`. Native
export therefore emits one `p:pic` backed by SVG media.

```bash
python3 scripts/extract_svg_pictures.py \
  "<workspace>/authoring-svg/<layered_svg_file>.svg" \
  --select "<group_id>" \
  --resource-root "<workspace>" \
  --images-dir "<workspace>/picture-assets" \
  --inplace
```

Imported PowerPoint groups normally provide `data-pptx-frame`, which is used
as the picture bounds. For a large standalone SVG without frame metadata, the
tool measures the selected group with Playwright; use repeated
`--bounds ID=x,y,width,height` values when browser measurement is unavailable
or when effect overflow needs an explicit frame. `--padding` expands the
chosen bounds. The generated `*_picture_asset_inventory.json` records the
bounds source, asset hash, copied definition ids, and embedded local resources.
Nested selections are accepted only through metadata-only `<g>` ancestors.
When an ancestor carries a transform, style, clip, opacity, or other visual
attribute, select that outer group instead; this prevents applying the ancestor
effect once inside the SVG asset and again to the replacement `<image>`.
Scripts, `foreignObject`, SVG animation, remote resources, and external SVG
fragment references fail closed; local image/CSS resources must stay inside
the declared `--resource-root` and are embedded into the asset.
An in-place rewrite inside an authoring bundle refreshes
`authoring_summary.json` automatically.

This operation belongs only to an explicit `create-template` normalization
decision in `standard` or `fidelity` mode. It does not choose groups, detect
repetition, infer a Master/Layout, or run during ordinary import, free
generation, mirror materialization, finalize, or export. Placeholder, native
single-shape, table/chart, icon-placeholder, and authored-preset groups are
rejected because they already own a different semantic route.

Do not confuse this tool with `extract_svg_assets.py`:

- `extract_svg_assets.py` is a model-readability optimization. It replaces
  heuristic vector runs with `<use data-icon>`, then re-inlines them before
  export so the PPTX still contains native shapes.
- `extract_svg_pictures.py` is an explicit representation change. It replaces
  only named groups with `<image>`, so each result intentionally remains one
  editable PowerPoint picture rather than individually editable paths.

## Recommended Pipeline

Use [`quick-verify`](project.md#verify-a-quick-or-guided-mode-draft) in both
[Quick Mode](../../workflows/profiles/quick-generate.md) and
[Guided Mode](../../workflows/generate-pptx.md). Prepare any requested notes
and animation files first. For a standalone chart check, run
`data_visual_svg.py expand <project_path>` before `data_visual_svg.py verify`.

```bash
python3 scripts/project_manager.py quick-verify "<project_path>" --json
```

1. Check `status` and `failed_step`. Resolve blockers before publication.
2. If `preview_status` is `passed`, inspect the returned contact sheet once.
   Make at most one round of visual fixes in the source files. Rerun
   `quick-verify` after edits to refresh the draft and delivery receipt.
   When rendering was skipped, ignore any previous preview files.
3. Publish the exact verified draft only after a successful check.

```bash
python3 scripts/svg_to_pptx.py "<project_path>" --publish-draft
```

Add `--also-pdf` to publication only for a requested PDF verified by the current
receipt. If rendering is unavailable, report PDF delivery as blocked.
The verified PPTX can still be published independently.

### Individual diagnostic steps

Use the following commands to isolate a failing step. Restore the same mode,
notes, animation and export options used for the draft. Quick Mode adds
`--quick-generate` to the checker and exporter and skips the optional SVG preview.

```bash
python3 scripts/svg_quality_checker.py <project_path> --canonical-authoring --stage final --receipt json
python3 scripts/total_md_split.py <project_path>  # enabled notes
python3 scripts/animation_config.py validate <project_path>  # enabled custom animations
python3 scripts/finalize_svg.py <project_path>  # optional Guided SVG preview
python3 scripts/svg_to_pptx.py <project_path> --draft
```

For disabled notes, skip splitting and use `--no-notes` on export. For static
output, pass `--no-animations` to the checker and exporter and skip standalone
animation validation. The selected sidecar must still be readable JSON with
valid `auto_advance` timings.

Render the current draft in place with an available [preview backend](#pptx_previewpy).
Add `--odp` only for an Impress motion check.

```bash
python3 scripts/pptx_preview.py <project_path>/validation/preview/draft.pptx [--odp] --json
```

Verify the staged draft and write the atomic receipt. Supply only files
returned by this preview. With no renderer, omit both render inputs.

```bash
python3 scripts/pptx_delivery_check.py <project_path>/validation/preview/draft.pptx \
  [--pdf <project_path>/validation/preview/draft.pdf --pdf-page-scope visible] \
  [--odp <project_path>/validation/preview/draft.odp] \
  --receipt-out <project_path>/validation/preview/delivery_receipt.json --json
```

After diagnostics, return to the recommended pipeline to verify and publish.

## `finalize_svg.py`

Unified post-processing entry point. This is the preferred way to run SVG cleanup.

It aggregates:
- `embed_icons.py`
- static same-document `<use>` expansion from `svg_to_pptx/use_expander.py`
- `align_embed_images.py` (`crop-images` / `fix-aspect` / `embed-images` aliases route here)
- `flatten_tspan.py`

EMF/WMF images referenced by a page are preserved as external references, never embedded or rasterized.

`svg_final/` is an optional Guided Mode preview artifact. The native exporter reads `svg_output/` and never requires it. It is the self-contained visual reference and may be manually inserted as an SVG picture.

## `svg_to_pptx.py`

Convert project SVGs into PPTX. EMF/WMF images referenced from `svg_output/` are embedded as native `image/x-emf` / `image/x-wmf` media at full vector fidelity.

Each exported object is named after `data-pptx-shape-name`, else its SVG `id` (or `data-name`), else a positional `Group N` / `TextBox N`; forced-Morph `!!` names still win. The PowerPoint Selection and Animation panes therefore read like the source SVG. When an `<image>`, cropped `<svg><image>`, `<g>`, semantic carrier, or authored-preset group sets a non-empty `data-pptx-alt="..."`, `svg_to_pptx.py` writes the trimmed, XML-escaped text to `p:cNvPr/@descr` (absent or whitespace-only values emit no `@descr` and never fall back to filenames).

Generated `notesMaster1.xml` computes its `sldImg` placeholder dynamically from the presentation's actual `p:sldSz` aspect ratio (centered inside the `5,486,400 × 3,429,000` EMU upper thumbnail region on the `6,858,000 × 9,144,000` EMU notes page, so 16:9, 4:3, portrait, and ultra-wide decks never distort or overlap the notes body). Postflight package validation checks both directions of OPC relationships — verifying every non-empty explicit `r:id`, `r:embed`, and `r:link` across package XML parts resolves in its owning `.rels` file — and validates slide-level `p:cNvPr/@id` uniqueness on both static and animated generated slides (accounting for mutually exclusive `mc:AlternateContent` branches; round-trip passthrough slides and patched slides that preserve source animations unchanged are exempt).

The deck language — the lock's `primary_language`, else the first page's root `<svg lang="...">` (Quick Mode), else `--primary-language TAG` — tags base-template default text (new text boxes, master and layout placeholders) and docProps; a right-to-left language also makes those defaults right-to-left and right-aligned, and the theme's script font for that language (`Arab`, `Hebr`, `Thai`, `Deva`, ...) points at the locked face, which a lockless roster takes from its pages. A run of Latin letters inside a non-Latin deck is tagged `en-US`; the tag is per run, so an English phrase sharing one run with CJK text (both scripts in a single `<text>` with one style) takes the deck language — give it its own `<tspan>` with a distinct attribute when spell-check and hyphenation should treat it as English.

Native formulas use the two markers owned by
[`native-formula.md`](../../references/native-formula.md). A standalone block
stores delimiter-free LaTeX in the JSON metadata of
`<g data-pptx-replace-with="formula">` and exports `m:oMathPara`. An omitted
block color or font size uses the first visible preview run's solid color
or declared size, falling back independently to black and 28 px. A leaf
`<tspan data-pptx-inline-formula="...">preview</tspan>` inside ordinary text
exports `m:oMath` in the same DrawingML paragraph as its surrounding runs; it
inherits computed size and visible solid fill, then uses the project text
language and Cambria Math. LaTeX can be compile-checked before any SVG is
written, so an unsupported command is caught at planning time:

```bash
python3 -c "import sys; sys.path.insert(0, 'skills/ppt-master/scripts'); from svg_to_pptx.native_objects.formula_compiler import compile_latex_to_omml as c; c(sys.argv[1])" '\frac{a}{b} \int_0^T e^{-i\omega t}\, dt'
```

Matrices, multiline derivations, and other high-structure expressions remain
blocks. Formula replacement is always active, independent of
`--native-charts-and-tables`: export replaces only the registered SVG preview
and writes editable PowerPoint 2010+ Office Math in `mc:Choice Requires="a14"`.
The same `mc:AlternateContent` carries an `mc:Fallback` built from the SVG
preview as ordinary native shapes (block) or the same text box with the preview
run in place of the math (inline), with fresh shape ids; no formula PNG or media
relationship is created. A round-trip shape that restores source Office Math
from its unchanged txBody gets the same branch from its visible SVG text. Clients without a14 math, such as LibreOffice, show
that fallback; no rendering/editability promise is made for Keynote, WPS,
LibreOffice, or another non-PowerPoint client.

```bash
python3 scripts/svg_to_pptx.py <project_path> --draft
python3 scripts/svg_to_pptx.py <project_path> --publish-draft [--also-pdf]
python3 scripts/svg_to_pptx.py <project_path>  # direct legacy export
# Explicit compact image export:
python3 scripts/svg_to_pptx.py <project_path> --image-sizing display --image-scale 2 --image-quality 85
# Force original image bytes:
python3 scripts/svg_to_pptx.py <project_path> --no-image-optimize
python3 scripts/svg_to_pptx.py <project_path> --native-charts-and-tables  # safe no-op when zero chart/table markers exist
python3 scripts/svg_to_pptx.py <project_path> --pptx-structure structured  # deck/layout template override
python3 scripts/svg_to_pptx.py <project_path> --pptx-structure flat  # free-design/brand-only override
# Template-import visual round-trip diagnostic only:
python3 scripts/svg_to_pptx.py <template_import_output> -s svg-flat
# Editable authoring-svg-flat/ -> source-preserving PPTX round-trip:
python3 scripts/svg_to_pptx.py <pptx_import_output> --roundtrip
# The same compatibility mode defaults to svg_output/ when -s is omitted:
python3 scripts/svg_to_pptx.py <project_path> \
  --enable-dangerous-nonconforming-svg-export
# Post-processed-source comparison diagnostic only (never a release export):
python3 scripts/svg_to_pptx.py <project_path> -s final
python3 scripts/svg_to_pptx.py <project_path> --no-notes
python3 scripts/svg_to_pptx.py <project_path> -t none
python3 scripts/svg_to_pptx.py <project_path> --auto-advance 3
python3 scripts/svg_to_pptx.py <project_path> --animation mixed --animation-duration 0.8
python3 scripts/svg_to_pptx.py <project_path> --reflow-text  # opt-in PowerPoint reflow
python3 scripts/svg_to_pptx.py <project_path> --no-merge    # one text frame per visual line
python3 scripts/svg_to_pptx.py <project_path> --recorded-narration audio
python3 scripts/svg_to_pptx.py <project_path> --recorded-narration audio --animation-config animations.json
python3 scripts/svg_to_pptx.py <project_path> --recorded-narration audio --no-animations
```

Native image export defaults to `--image-sizing cap`: it preserves source bytes
when no resize or EXIF geometry normalization is required, and re-encodes only
images that require one of those transformations. The `display` command above
is an explicit compact export; `--no-image-optimize` disables all native image
optimization and forces original bytes.

In Guided Mode the exporter reads `pptx_structure.mode` from `spec_lock.md`. For legacy
projects whose lock exists but predates that field, export emits one compatibility
warning and uses `flat`; no SVG regeneration is required. A missing `spec_lock.md`,
an explicit legacy/unknown mode, or a requested `structured` export without an
explicit current structured contract remains blocking.

[Quick Mode](../../workflows/profiles/quick-generate.md) defaults to direct
authoring without Strategist, Confirm UI, `design_spec.md` or `spec_lock.md`.
The agent reads sources, researches factual gaps, prepares required images,
icons and manifests, and retains source LaTeX for native formulas. Use
`project_manager.py quick-verify <project_path> --json` and follow the
[recommended pipeline](#recommended-pipeline).

For diagnostic runs, `--quick-generate` takes `svg_output/` as its authored
page source, resolves project-local resources and infers one consistent
canvas without requiring a lock. Flat exports in either mode retain declared
theme roles and infer missing colors, fonts and sizes from the finished pages.
Oversized numeric displays with common units are excluded from flat title
and body samples. Content pages supply body fonts ahead of cover subtitles.
Automatic secondary text moves toward primary ink until it reaches 4.5:1
against both surfaces or reaches the primary ink. Explicit colors stay fixed.
Installing a Brand or Style workspace keeps this inference active.
It infers one all-page PPTX
structure mode from the authored SVGs: no structure metadata creates clean flat
package scaffolding; any structure metadata requires every page to satisfy the
complete Master/Layout/slot contract and creates structured output. A mixed or
partial roster fails closed. Notes, motion, narration, native objects, conversion
trace, and other exporter capabilities remain available. Quick Mode enables
speaker notes and custom animations (`animations.json`) by default and leaves
narration off. Image to PPTX and Beautify keep their profile defaults.
The exporter refuses a missing, blocking, non-final, or stale final report
before PPTX creation. Publishing to the default path preserves the postflight
report and `backup/` snapshot. Explicit `-o` skips the backup. Existing source, analysis, image/icon, and resource-manifest
artifacts remain untouched; formula source stays inside its authored SVG marker.

For generated-project narration, follow the
[`generate-audio`](../../workflows/stages/generate-audio.md) stage. It owns voice
selection, audio generation, and the narrated re-export workflow.

Behavior:
- Two-phase clean-export staging (`--draft` → `--publish-draft`):
  - `--draft` writes fixed staging files under `validation/preview/` (`draft.pptx`, `draft.report.json`, `draft_meta.json`) without touching `exports/` or `backup/`, so a verified repair replaces the staged files in place. `--draft` cannot combine with `--publish-draft`, `-o/--output`, `--roundtrip`, or `--also-pdf`.
  - `--publish-draft` checks `draft_meta.json` against the current SVG roster
    (`svg_output/` or the diagnostic `-s` source), referenced local images and
    icons, `design_spec.md`, `spec_lock.md`, selected notes and animation config.
    Rerun `--draft` if the recorded `svg_fingerprint` has changed.
  - Publication requires a matching `pptx_sha256` in `validation/preview/delivery_receipt.json`,
    status `passed` or `passed-with-advisories`, and zero blockers. It promotes the
    verified PPTX bytes, records the final `output.path` and `backup_path` in
    `validation/<stem>.report.json`, and then cleans up the consumed staging files
    (`draft.pptx`, `draft.pdf`, `draft.odp`, `draft.report.json`, `draft_meta.json`,
    `png/`, `chartex_svg/`) while retaining `contact_sheet.png` and
    `delivery_receipt.json`. The report retains the original paths and
    digests in `draft_source`. Timestamp collisions advance to the next free second.
    Pass `--also-pdf` only for a requested PDF with a matching `pdf_sha256` in the receipt.
  - Passing `--native-charts-and-tables` on a deck whose SVGs declare zero native chart/table markers is a safe no-op after preflight: export succeeds cleanly and omits the `_native_charts_tables` filename tag.
- Formal published output (`--publish-draft`, or legacy direct export with no `-o`):
  - `exports/<project_name>_<timestamp>.pptx` — native editable pptx (canonical output; plus matching `.pdf` only with `--also-pdf`)
  - `validation/<project_name>_<timestamp>.report.json` — package postflight, quality-gate linkage, unresolved resource audit, and published part counts
  - `backup/<timestamp>/svg_output/` — copy of authored SVG source for re-export without re-running the LLM
- `exports/` contains only verified user-requested final deliverables (never `preview/`, intermediate drafts, or unsolicited `.zip` bundles); machine-readable quality and postflight reports belong in `validation/`.
- Quick Mode skips `finalize_svg.py`. Guided Mode attempts to build a separate optional `svg_final/` preview. Both modes export from `svg_output/`.
- In both Generate modes, explicit `-o/--output` changes the native PPTX destination and skips `backup/`; the postflight report still uses the output stem under the project `validation/` directory.
- A custom `-s/--source` also skips `backup/`: that directory remains the caller-owned SVG source and is never copied under a misleading `backup/<timestamp>/svg_output/` name. Default or explicit `-s output` export retains the normal SVG backup behavior.
- Postflight reruns ZIP integrity and published Slide count. Internal relationships,
  structured-package validation, transitions, and animations are enforced before the
  builder publishes the PPTX and are reported as `enforced-at-build`, not as repeated
  postflight checks.
- `font_portability` warns when a complete font stack has no concrete family or when
  the converter resolves its Latin / East Asian role to a platform-only or unknown
  typeface that normally requires a custom installation. A recommended stack such as
  `"Microsoft YaHei", Arial, sans-serif` does not warn merely because it ends with a
  generic fallback. Face resolution writes one face per script: the first named
  Latin face fills `latin`, the first named CJK face fills `ea` (and `latin` when
  no Latin face is named), and a generic family fills `latin` only when it
  precedes every named face. Curated OFL-1.1 TrueType faces (`scripts/font_catalog.json`)
  and Office 365 cloud faces export verbatim without silent fallback downgrades.
- Curated fonts and PowerPoint EOT embedding
  - **Recommended setup.** Run both commands from the repository root.

    ```bash
    pip install -r requirements.txt
    python3 skills/ppt-master/scripts/font_assets.py install
    ```

    This installs 18 curated OFL-1.1 open-source families (23 TTFs, including
    3 true italics) for the current user without admin rights. The full fonts
    allow a 1:1 font match across raw SVGs, Live Preview, PowerPoint, WPS and
    Keynote, including new characters typed beyond the embedded subset.
    PPTX export still embeds lightweight EOT v2.1 subsets by default if you
    skip local installation.
  - **Selection and offline use.** `font_assets.py install` and `sync --install`
    download missing sources before installation. Plain `sync` only populates
    the cache. All three commands and `uninstall` accept `--font NAME [NAME ...]`.
    Omit it for the full catalog, use `--font inter "Swei Gothic CJK SC"` for
    both families including separate italic and bold sources, or select a
    specific variant such as `--font inter-italic`. For offline use, pass
    `--no-download` to `install` or `sync`, pass `--no-font-download` to
    `svg_to_pptx.py`, or set `PPT_MASTER_FONT_OFFLINE=1`.
  - **User destinations.** macOS uses `~/Library/Fonts/ppt-master/`. Linux uses
    `$XDG_DATA_HOME/fonts/ppt-master/` (default `~/.local/share/fonts/ppt-master/`)
    and refreshes Fontconfig when available. Windows uses
    `%LOCALAPPDATA%\Microsoft\Windows\Fonts` and registers each file under HKCU.
    Use `--dest-dir DIR` for a custom directory. Reopen running apps if needed.
  - **Removal.** Run `python3 skills/ppt-master/scripts/font_assets.py uninstall`
    with the same cache and destination overrides. It removes only copies tracked
    in the cache's `.installed-manifest.json` that still match the catalog SHA-256.
    Pre-existing files, modified fonts and cached sources are preserved. Keep the
    manifest until removal. Install and uninstall print one tab-separated row
    per source with its ID, status (`installed`, `up-to-date`, `unavailable`,
    `removed` or `skipped`) and destination path.
  - **External cache.** `font_assets.py list` and `verify` inspect
    `~/.cache/ppt-master/fonts/` without downloading. Override it with
    `PPT_MASTER_FONT_CACHE_DIR` or `--cache-dir DIR` outside Git. Downloads
    verify size and SHA-256 for both the release ZIP (when present) and the TTF.
    Only the named member is read. Atomic installation requires TrueType
    `glyf` outlines and `OS/2.fsType` of 0 (installable) or 8 (editable).
  - Embedding CLI: `svg_to_pptx.py --font-embed {subset,editable,full,none}`
    (default `subset`) embeds only curated OFL-1.1 faces actually rendered by the
    deck as uncompressed W3C EOT v2.1 `ppt/fonts/fontN.fntdata` parts (subsetting
    before instantiating variable fonts, preserving roundtrip source font parts,
    and placing `<p:embeddedFontLst>` between `<p:notesSz>` and `<p:defaultTextStyle>`).
    Pure Office-safe/system decks incur zero embedding overhead; missing `fontTools`
    or offline cache misses degrade with a non-blocking warning. `--draft` and
    `--publish-draft` bind both `--font-embed` and the embedded-font fingerprint,
    and `pptx_delivery_check.py` validates EOT headers, relationships, and XML order.
  - LibreOffice previews and `visual_review.py` mount the external
    cache via a temporary `FONTCONFIG_FILE` overlay (mapping standalone `Medium`
    families back to variable faces); `svg_editor/server.py` serves verified cached
    OFL files read-only at `/fonts/<filename>` for browser preview without modifying
    saved SVGs.
- Multiline text export modes:
  - Default: one editable frame retains authored breaks and disables PowerPoint wrapping. An ordinary generated frame uses PowerPoint's native resize-shape-to-fit-text behavior, so deleting a retained break expands the frame instead of leaving text outside it; imported exact frames and structured multiline placeholder carriers retain fixed-size behavior.
  - `--reflow-text`: eligible same-size lines become flowing prose that PowerPoint may rewrap; a font-size change, list marker, or accepted larger gap remains a paragraph boundary. Legacy `--merge-paragraphs` aliases this mode.
  - `--no-merge`: each dy-stacked line becomes an independent frame with its own placement.
  - Detection is conservative: mixed-layout `<text>` falls back to per-line frames. Use `--reflow-text` only for resizable body copy and `--no-merge` only for independent line objects or absolute line positions.
- Native release export reads `svg_output/`; `-s <directory>` selects another project-relative SVG source. `-s final` remains an explicit diagnostic comparison against post-processed SVGs and does not change artifact ownership. `--enable-dangerous-nonconforming-svg-export` is a separate, explicitly requested flat compatibility path for either the default or selected source; it forces flat structure, restores no imported source object, and cannot combine with `--roundtrip` or `--quick-generate`.
- `--roundtrip` accepts only `authoring-svg-flat/` and the source/contracts emitted by `pptx_to_svg.py --roundtrip`; predecessor root sidecars and alternate `-s` inputs fail. It restores unchanged refs from `analysis/roundtrip-svg/`, preserves unchanged Slide XML/relationships and source resources byte-for-byte, rebuilds a page whose authoring changed, and rebuilds every output page that references a changed resource. Closed unchanged chart packages recover exactly; editing their fallback disables stale replacement. With `--native-charts-and-tables`, an imported JSON-first chart whose edit changes only numeric data (supported null gaps included), category labels, or series names — types, axis assignments, series/point counts, every non-data JSON field, and its SVG presentation unchanged against the `analysis/roundtrip-svg/` baseline — patches a copy of its source package: only the affected cache entries (`xVal` / `yVal` / `bubbleSize` for XY) and matching workbook cells change (new shared strings when an entry is shared), while `formatCode`, ranges, every other chart byte, and the style/colors/theme-override/workbook relationships stay as imported under independent part names. A data-only edit that cannot be patched safely (workbook reference not a single A1 row or column, formula cell, missing source package) fails with a repair message. Any other chart edit rebuilds from JSON and emits a non-blocking `native-chart-rebuilt` warning listing that object's import diagnostics from `validation/conversion-report.json`; source-only gradients, layouts, text overrides, and extensions can be lost on that path. Optional root `page_plan.json` uses the versioned deck-plan contract above; the no-plan path remains the identity export. Motion fields are compared independently with the import baseline: omitted slide `transition` preserves source motion even when importer defaults say `none`, while changed `defaults.animation` participates in animation replacement. Effect-only changes preserve source `advClick` / `advTm`; explicit advance settings or narration timings replace them. Explicit `-t <effect>` without `--transition-duration` on a source without transitions uses the default duration.
- `svg_final/` may be opened directly or inserted into PowerPoint as an SVG picture. PowerPoint's manual Convert-to-Shape operation is outside the compatibility contract.
- On every SVG-authoring route, each file in `svg_output/` is the complete visible
  page-design source. Templates and locks may guide authoring, but finalize/export
  never use them to overlay visible content missing from the SVG. Notes, animation,
  narration, transitions, and direct native-PPTX workflows keep their separate
  inputs and package-level processing.
- For PPTX template-import workspaces, use `-s svg-flat` when you need a visual round-trip check. The layered `svg/` tree is the machine-readable template source and intentionally does not inline inherited master / layout decoration into each slide.
- Native mode is strict about unsupported visual SVG elements: if a visual element cannot be represented or safely preserved, export fails with the SVG file, element tag, and position instead of silently dropping content. Dangerous compatibility export first applies the registry in `svg_compatibility.py`; it currently lowers a filter on an otherwise attribute-free one-child group whose child is a supported native filter target. The complete strict preflight then runs normally; every remaining contract, resource, conversion, relationship, or package error still blocks export.
- In Guided Mode, omitting `--pptx-structure` selects the structure from `spec_lock.md`. Free-design, brand-only, and `template_reuse_scope: style` releases declare `mode: flat`, omit Master/Layout mappings and SVG structure metadata, and materialize one clean project-owned Master plus one Blank Layout from the current lock. Deck/layout templates use `mode: structured` only for `template_reuse_scope: mirror|layout`, with explicit registered `pptx_masters` / `pptx_layouts` sets and one `page_pptx_layouts` assignment per page. Only Layouts listed in `pptx_layouts` register; this may be a subset of installed prototypes. Every page assignment must reference that set. An unused prototype registers only when explicitly listed. Quick Mode registers only Layouts used by its pages. The checker uses the same dependency set for typed chart/table export hints.
- On structured template routes, every page root repeats Master/Layout keys and picker names. Master/Layout fixed visuals are direct semantic atoms. The only allowed layer `<g>` is a validated compact preset atom ([`pptx-structure-interface.md`](../../references/pptx-structure-interface.md) §2).
- Every visible direct root `<g>` except a compact helper-authored preset atom requires root-coordinate `data-pptx-bounds`; nested bounds are ignored. The text-free preset atom remains top-level when standalone, uses `data-pptx-frame`, and never carries bounds. Frame/native metadata never replaces bounds on any other group; placeholder bounds also define the slot frame. Overlapping root-module bounding boxes are allowed for layered graphics (recorded as informational `overlapping_root_bounds`); the checker instead blocks per-line visible text collisions exceeding `1px` across non-exempt root modules and severe same-module collisions including header, footer and page-number text. See [svg-contract.md](./svg-contract.md) §4 for exemptions. Checker compares root bounds with `viewBox`, estimable descendant text—including the canonical direct first line plus later positioned tspan form—with its module using DrawingML wrapping headroom, and every estimable visible text carrier directly with the root `viewBox` before that headroom. Images, shapes, paths, `<use>`, effects, and object frames are excluded from module containment. Per side, ≤`1px` is ignored; module overflow ≤`5%` warns and >`5%` fails, while larger page text overflow always fails. Bounds never clip/reflow; unestimable visible text warns. A wholly off-canvas direct-root Morph endpoint may opt out of page containment with `data-pptx-morph-staging="true"`; it still needs valid module bounds, retained Morph uses an explicit pair, and partial overflow remains blocking.
- Missing required root bounds fails on final pages/templates and under `--template-mode`; references warn until adapted.
- On structured template routes, each normal slot is a direct root `<g id>` with semantic type, positive design-zone bounds, and exactly one compatible carrier. Composite `object` slots use explicit proxy binding; zero-slot Layouts are valid. Flat pages keep all SVG objects Slide-local.
- Flat export maps locked or inferred typography and colors into a clean project-owned theme/Master, removes stock content placeholders and unused built-in Layouts, retains only the standard date/footer/slide-number capability hooks, and keeps one Blank Layout without promoting Slide content. Structured export additionally creates one reusable Layout per declared key and reopens the package to verify the full Presentation → Master → Layout → Slide graph, fixed-object order, placeholder identities/bounds, carrier bindings, hidden proxies, and zero-slot Layouts.
- Template `page_layouts` remains input provenance. Strict preserves the prototype contract; adaptive keeps its Master; new Layouts require the Guided Mode plan and compiled lock or the frozen Template Application in Quick Mode. Construction cannot allocate or mutate Layout identity downstream.
- Legacy structured/template contracts using `baseline`, `template`, `preserve`, `layout_strategy`, `data-pptx-layout-kind`, `distilled`/`utility`, direct atomic placeholders, or incomplete Master identity are rejected with a pointer to [`create-template`](../../workflows/create-template.md). Create a new workspace and generate new structured SVG pages; do not upgrade the existing project in place. Explicit flat free-design/brand-only projects intentionally omit Master identity.
- Native output uses content-hash media filenames, so identical images are reused and different images cannot overwrite each other by sharing a basename.
- `[Content_Types].xml` is generated from the actual media extensions written into the PPTX. Unknown media extensions fail unless Python's `mimetypes` can identify them.
- Native export writes to a temporary file first and publishes the requested PPTX only after conversion succeeds. A failed conversion does not replace the main output file.
- `--conversion-trace` without a path writes `validation/<output_stem>.trace.json`. `--conversion-trace <path>` respects the explicit destination; relative paths are resolved from the project root, so `exports/<name>.trace.json` remains available when intentionally requested.
- Release exports in both modes (with or without `--quick-generate`) compute the exact SVG source fingerprint and refuse a missing, unreadable, unsupported, non-final, blocking, stale, or unverifiable final quality report before PPTX creation. A project without `validation/svg_quality_report.json` exits nonzero with the `not-provided` gate status; run the final checker against its current `svg_output/` first. An explicit non-`output` `--source` remains outside this release gate. Dangerous compatibility export also stays outside it even when reading the default `svg_output/`: it automatically writes a conversion trace, marks postflight `passed-with-warnings`, and records its normalization count; it never claims that the source passed the normal authoring quality gate.
- The final quality report carries an informational `carrier_receipt` aggregate plus each page's `files[].info.carrier_receipt`. It records text, images, icons, SVG geometry, native preset names, markers, native Chart/Table/Formula objects, largest image-frame share, effect use and [framing telemetry](#framing-telemetry).
  - `effects.inline_emphasis_runs` counts `<tspan>` elements inside `<text>` with no `x`/`y`/`dx`/`dy` that set `fill`, `font-weight`, `font-size`, `font-style`, `text-decoration` or `letter-spacing`.
  - `effects.gradient_uses` counts visible fill/stroke references to same-document linear or radial gradients. `effects.filter_uses` counts visible references to same-document filters. `effects.text_effects` counts visible `<text>`/`<tspan>` elements with gradient/pattern paint, a filter or a non-`none` stroke. Content inside `defs`, `clipPath`, `mask`, `pattern`, `marker` or `symbol` is excluded.
- After publication, native export writes `validation/<output_stem>.report.json`. The report distinguishes authored Slides from internal Layout definitions, reruns ZIP integrity and published Slide-count checks, records slide/layout/master/notes part counts, labels relationship/structured/transition/animation validation as enforced at build time, links the final SVG quality report only when its SHA-256 source fingerprint matches the exact export inputs, and surfaces stale/unverified gates, unresolved template tokens, generic-only font stacks, and external image references. A matching final quality report with introduced warnings yields `passed-with-warnings` and a `quality_introduced_warnings=<N>` receipt instead of a clean `passed` claim.
- By default, a successful command also prints a compact receipt instead of requiring a report read: `[POSTFLIGHT] status=<...> quality_gate=<...> slides=<N> warning_categories=<N>`, followed by one compact line per warning category and the `[PPTX]` / `[REPORT]` paths. Resource-warning lines carry counts; a non-passing quality gate carries its status. Routine agents use this receipt and do not load either complete validation JSON into model context. Full reports remain cold audit artifacts; failure investigation and explicit audits extract only the required fields. `--quiet` keeps suppressing successful-run output.
- Before publishing structured template output, export reopens the temporary PPTX and validates the Slide → Layout → Master graph and registrations, Layout identity, placeholder identity, reusable bounds, and prompt/level-one sizes. A mismatch aborts publication. Flat release instead validates its single referenced Master/Layout shell and exact date/footer/slide-number hook roster before packaging.
- Authored SVG clip-path restrictions remain. Crop wrappers use an
  overflow-hidden viewport; preview-safe shape clips target the inner image in
  viewBox coordinates, while legacy imported wrapper clips remain compatible.
  Both map to native picture crop/geometry when possible.
- Both Generate modes embed speaker notes automatically whenever `notes/` files exist unless `--no-notes` is used (`--with-notes` remains accepted explicitly)
- In Generate, `--no-animations` disables visual transitions and object animations but still reads the selected config (by default `animations.json` when present) to retain `auto_advance`. A malformed file still blocks export.
- Recorded narration is opt-in:
  - `notes_to_audio.py` uses `edge-tts` by default, or a configured cloud TTS provider (`elevenlabs`, `minimax`, `qwen`, `cosyvoice`, `openai`), and generates one audio file per slide into `audio/`; provider capabilities and configuration are in [`narration.md`](./narration.md)
  - Narration text is read strictly from the matching `notes/*.md` file; the script only skips Markdown heading lines (`# ...`) and does not summarize, rewrite, or filter delivery notes
  - `--recorded-narration audio` prepares PowerPoint's "recorded timings and narrations": every slide must have matching `m4a` / `mp3` / `wav` audio, `ffprobe` must read every duration, and `--animation-trigger on-click` is rejected
  - `--recorded-narration audio` keeps speaker notes, embeds each matching audio file, and writes slide auto-advance timings from page-start lead-in + audio duration + page-tail padding. `--narration-start-floor` and `--narration-padding` are independent optional seconds; their defaults are `0.8` and `0.5`, and the post-transition lead-in is `max(0, start floor - transition duration)`
  - While motion remains enabled, narrated export without an explicit `--animation-config` selects `<project>/narration_animations.json` when either animation sidecar exists; canonical-only cue synchronization therefore blocks until the derived file exists. Narration-independent custom motion explicitly passes `--animation-config animations.json`, even when a derived sidecar also exists
  - Without animation sidecars, Generate narration may inherit base-report deck motion via `--inherit-motion-from`; direct low-level omission keeps legacy `fade` / no object builds. Use `--no-animations` to remove object/page motion while retaining narration timings and configured slide advances
  - Non-narrated export keeps the existing optional `<project>/animations.json` default
  - Narration timing merges into the existing slide timing DOM. While motion remains enabled, object-animation rows and the resolved page transition are preserved rather than regenerated; inherited `-a none` suppresses object rows, and `--no-animations` removes both motion layers
  - `--narration-audio-dir audio` is the lower-level embedding path: it embeds whatever files match and allows partial audio coverage
  - With either narration flag, the default export filename is `<project_name>_<timestamp>_narrated.pptx`
  - This is intended for direct PowerPoint video export with "Use recorded timings and narrations"
  - Long-audio import and automatic long-audio splitting are not supported; keep narration assets page-level
  - Voice choices can be listed with `python3 scripts/notes_to_audio.py --list-common-voices`, `python3 scripts/notes_to_audio.py --list-voices --locale zh-CN`, or provider-specific `--provider <name> --list-voices`
- Page transitions are controlled by `-t/--transition`; per-element object animations are controlled by `-a/--animation`
- Per-element animation applies to ordinary top-level SVG `<g id="...">` groups; each group is a PowerPoint shape-target anchor, not necessarily one Animation Pane row. Use one group per logical Slide-local content unit rather than targeting a group count
- For chrome defaults, static role/placeholder overrides, and structural exclusions, see [`animations.md`](../../references/animations.md) §5
- Start mode is set globally by `--animation-trigger`, mirroring PowerPoint's Start dropdown: `after-previous` (default, cascade with `--animation-stagger` spacing on slide entry), `on-click` (presenter-paced), or `with-previous` (all together on slide entry). A sidecar row may override it with `trigger`; the slide value is only the inherited Start mode
- `on-click` is for live presentations only; recorded narration rejects every row that resolves to it, including `trigger_shape`, authored `dim` and `hide-on-next-click` after-effects, and preserved native click/interactive timing that could not be reconstructed into the sidecar. Diagnostics identify the output stem, source slide, and shape ids; the tool does not generate object-level click timings
- Flat SVG roots without top-level groups fall back to at most 8 visible primitives; beyond that, animation is skipped on the slide
- Per-element animation defaults to `none`. `auto` is opt-in (`-a auto`) and maps
  generic entrance effects from the group's SVG id: information-dense elements
  get a stable entrance (chart→wipe, card-/step-/pillar-→fly,
  title/takeaway→fade); image-like and unmatched ids rotate through bounded
  entrance pools.
- `mixed` (legacy) deterministically rotates through the canonical entrance pool; `random` selects from the same entrance pool with a stable seed from the effective deck input. `auto`, `mixed`, and `random` never choose emphasis, motion-path, or exit effects; select an explicit canonical `entrance_*`, `emphasis_*`, `path_*`, or `exit_*` key for those authored duties. `--conversion-trace` records each resolved effect when enabled
- `--animation-duration` sets the requested per-play duration (default
  `0.4`). Finite non-scalable presets use their authored span (`entrance_appear`
  takes 1 ms) for scheduling, narration sync and read-back before repeats
  and auto-reverse. Indefinite emphasis uses the requested span for scheduling.
  `--animation-stagger`
  supplies the default gap between successive non-trigger-shape rows in
  `after-previous` mode (default `0.2`)
- Optional object overrides live in `<project>/animations.json` or a path passed via `--animation-config`. See [Animation candidates](#animation-candidates). Each populated group uses either single-effect fields or a non-empty `effects[]` with an explicit effect per row.
- Transition/object sound remains off by default. After SVG and visual motion are complete and one row has a concrete auditory job, read the complete [`sound-vocabulary.md`](../../templates/sounds/sound-vocabulary.md), then copy only selected ids with `sound_sync.py <project> <namespace>/<sound_id> [...]`; `list --query <term>` is optional exact filtering after that review. `transition.sound` references a project-relative `.wav`; object-animation `sound` accepts the existing `.m4a`/`.mp3`/`.wav` path contract, while bundled selections use the synced project-relative `.wav`. With no selected cue, do not create `<project>/sounds/`. Export never resolves ids or reads `templates/sounds/` directly. Generated cues require complete PCM samples or a decodable audio frame (ffprobe for compressed streams and RF64)
- One `effects[]` row becomes one Animation Pane record on the group's shape target. Each row may independently set sequence `order`, `delay`, `duration`, `trigger`, and `trigger_shape`; ordinary rows use page-wide order, while `trigger_shape` rows keep relative order in separate interactive sequences and imply `on-click`
- Animation configuration is strict: unknown effects/modes/triggers, invalid finite/range/order values, missing slides/groups, and structural-layer targets fail export without fallback or silent omission
- Generated export reads every slide back and verifies animation row order, including repeated rows on one shape target, trigger, shape target, resolved effect tuple and native behavior signature, duration, and offset. Package validation then checks timing placement, `p:cTn` ids, and `p:spTgt` references before publication
- The animation writer does not emit paragraph/text-range builds (`p:bldP`), custom freeform motion paths, native Chart/SmartArt build sequences, or media playback commands for grouped SVG content. Direct-PPTX routes preserve source object animation and perform structural package validation only; they do not author effects
- The full registry, OOXML rules, and compatibility boundary are documented in [`pptx-animations.md`](./pptx-animations.md)

Dependency:

```bash
pip install python-pptx
```

### Structured export mechanics

Checker and exporter behavior behind [`pptx-structure-interface.md`](../../references/pptx-structure-interface.md) §2.

**Master text styles**: the effective `title` anchor maps to every `a:defRPr@sz` in Master `p:titleStyle`. Level 1 in `p:bodyStyle` and `p:otherStyle` uses the `body` anchor; levels 2–9 descend deterministically from `15/16` through `8/16` of that size, rounded to 0.5 pt and floored at the smaller of 8 pt or the body size. Only `p:txStyles//a:defRPr@sz` changes; indentation, bullets, margins, paragraph settings, and direct run sizes on generated slides are untouched. Guided Mode keeps locked `title` and `body` sizes and infers missing anchors from the SVGs. Quick Mode infers them from semantic slot carriers in structured decks and includes visible text in flat decks without templates. Both paths have deterministic fallbacks.

| Master style | Effective source | XML field changed |
|---|---|---|
| `p:titleStyle` | title anchor | every `a:defRPr@sz` |
| `p:bodyStyle` | body anchor | level 1 plus derived level 2–9 `a:defRPr@sz` |
| `p:otherStyle` | body anchor | level 1 plus derived level 2–9 `a:defRPr@sz` |

**Layout level-one text default**: for every text-bearing placeholder whose first prototype run has a direct `a:rPr@sz`, export copies that size to the generated Layout prompt run and `p:txBody/a:lstStyle/a:lvl1pPr/a:defRPr@sz`; Slide direct runs and Layout levels 2–9 are not rewritten.

**Placeholder identity**: export writes the semantic type on both the Layout and Slide carrier (except `obj`, already the OOXML default). Date, footer, and slide-number placeholders enable the matching Layout `p:hf` flags; a date placeholder also gets a `datetimeFigureOut` field in the Layout while the Slide keeps its authored date text. An omitted `p:ph@idx` has effective value `0`, so an omitted-index title reserves `0`; every other indexed placeholder on that Layout uses a unique OOXML UInt32 index. An imported title with an explicit index keeps that exact index.

**Text carriers** — Standard and fidelity Slide text inherits the Layout’s `data-pptx-bounds` unless rotated, reflected or explicitly framed. A positive `data-pptx-frame="x y width height"` owns the Slide `a:xfrm`, including on imported mirror carriers. Insets preserve the SVG anchor and baseline. Default export and `--reflow-text` keep multiline placeholders in one frame. Multiple `--no-merge` line shapes cannot share a placeholder. Whitespace-only carriers retain one invisible U+200B run.

**Visibility attributes**: `data-pptx-show-master-shapes` writes the Layout's `p:sldLayout@showMasterSp` and must repeat the same value on every SVG sharing that Layout key; `data-pptx-show-inherited-shapes` writes this Slide's `p:sld@showMasterSp`. Both accept only exact lowercase `true` / `false`; omission means `true`.

**Static structure consistency**: the same master element ids on every slide and the same layout element ids on every slide sharing a layout must compile to identical OOXML within that group. Static objects may carry shapes, text, or images; non-image/external relationships are rejected. Interleaved layers fail: paint order is Master background, Layout background, optional Slide background, remaining Master atoms, remaining Layout atoms, then slot groups and Slide-local content. Structured export narrows background ownership to a direct full-canvas solid `<rect>` and disables the generic conversion-level promotion; an unmarked full-canvas solid rect in the background plane is treated as Slide scope.

**Final-package read-back gate**: before publishing, export reopens the temporary structured PPTX and verifies that each Slide targets exactly one Layout, one Layout key resolves to one part, distinct keys do not collapse, and every declared Layout—including unused ones—is registered through its Master and the Presentation; that physical Slide/Layout/Master part rosters, content-type overrides, and registrations are exact; the Layout picker name, Master picker identity, placeholder type and effective index, `p:hf` flags, design-zone frame, prompt size, and level-one default size; every owned `p:bg` as an exact zero-or-one payload against the pre-promotion result (preserving the base Master background when none replaces it); the exact top-level shape-name roster and order of every Slide, Layout, and Master; carrier-bound slot bindings, ordinary composite visible carriers, hidden composite proxies, and zero-slot Layouts with no placeholder. Later Slides may keep different Slide-local geometry; only the reusable Layout frame is checked. Any mismatch fails export without replacing the requested output.

### Native formula compiler

Behind [`native-formula.md`](../../references/native-formula.md) §3. The compiler implements every explicitly named LaTeX-to-OMML input in Microsoft's documented [Microsoft 365 LaTeX profile](https://learn.microsoft.com/en-us/office/math/latex) (Windows 2606 / Mac 16.110) and [mhchem profile](https://learn.microsoft.com/en-us/office/math/latex.mhchem) (Windows 2605 / Mac 16.109): outer delimiters, listed symbols and relations, fractions and binomials, roots, right and left scripts, delimiters and `\middle`, accents, bars and group characters, limits, all 21 listed n-ary operators, standard/custom functions, matrices and equation-array environments, CD diagrams, fonts and local colors, boxes and phantoms, spacing, global 0–9 argument macros, and the documented `\ce` chemistry grammar. Microsoft's open-ended "etc." wording defines no undisclosed names; only explicitly named commands and retained project aliases are contractual. The closed command tables in `svg_to_pptx/native_objects/formula_profile.py` are the executable vocabulary; the compiler facade and OMML structure gate are `formula_compiler.py` and `formula_omml.py`, with `formula.py`, `formula_ast.py`, `formula_parser.py`, `formula_run_properties.py`, and `inline_formula.py` alongside.

**Normalization**: `\dfrac` / `\tfrac`, `\dbinom` / `\tbinom`, and continued-fraction alignment normalize to the corresponding OMML structure; explicit big-delimiter grades become auto-sizing delimiters; `\mathscr` → `\mathcal`; `smallmatrix` → `matrix`; array columns become centered; style/size commands and equation tags are accepted but not stored. Color is stored in generated formula runs and structural control properties; `\boldsymbol` / `\bm` applies bold-italic to structural control glyphs.

The compiler validates its output against the closed OMML grammar before
marker-level defaults are applied.
The block and inline builders then merge marker-level run/control styles;
the inline exporter can emit theme colors and alpha in that styled OMML.
The import-only normalization and transparency boundary are owned by
[`conversion.md`, Native formula reverse import](conversion.md#native-formula-reverse-import).

**Fail-closed**: unknown commands or environments, Microsoft's explicitly unsupported commands, unsupported mhchem arrows, unescaped `%` comments, invalid macros, and resource-limit overflow block conversion — stricter than Microsoft 365's literal-text passthrough and macro-limit behavior.

**Compatibility**: the package uses standard editable Office Math and keeps the PowerPoint 2010+ target; the executable profile is pinned to the documentation versions above. Repository verification covers compilation, OMML structure, and PPTX packaging, not a Microsoft 365 UI rendering/editability certification. Earlier PowerPoint versions are not the source-profile baseline; WPS, Keynote, LibreOffice, and other clients receive only the native-shape preview fallback. Reverse import is described in [`conversion.md`](conversion.md#native-formula-reverse-import).

## `pptx_delivery_check.py`

```bash
python3 scripts/pptx_delivery_check.py deck.pptx
python3 scripts/pptx_delivery_check.py deck.pptx --json \
  --source-report validation/preview/draft.report.json \
  --pdf deck.pdf --odp deck.odp \
  --receipt-out validation/preview/delivery_receipt.json
```

The read-only audit prints the full v1 JSON report by default (plus a compact
`typography` distribution line on stderr). Use `--json` for one line with
`status`, `blocking_count`, `warning_count`, non-blocking `typography`
distribution (`total_visible_chars`, `p10_pt`, `p50_pt`, `p90_pt`,
`pct_below_11pt`, `pct_below_12pt`, `smallest_slides`, `densest_slides`),
per-category `checks` and `issues`. Blocking errors exit 1. Warnings alone exit
0 (`status: "passed-with-advisories"`). Optional `--receipt-out <path>`
atomically writes a compact single-line JSON receipt binding `pptx_sha256` (and
`pdf_sha256` / `odp_sha256` when provided), `status`, counts, and `typography`
for `svg_to_pptx.py --publish-draft` (failing if checked inputs change during
the audit or if the target collides with an input or symlink).

- Checks ZIP integrity, content types, internal targets, part-local relationship
  IDs and XML references, slide and timing order, shape and animation IDs,
  animation targets, integer geometry and RGB colors. A screen preset that
  conflicts with the slide dimensions produces a warning.
- Checks per-slide animation ergonomics without external tools, warning on
  `animation_click_overload` (`> 8` `clickEffect` triggers on a slide or
  `> 2.5 × slide_count` deck-wide) and `animation_target_fragmentation`
  (`> 30` distinct animated `spid` targets on a slide).
- Checks connector preset compatibility on `p:cxnSp`, endpoint order, uniqueness,
  same-slide `p:sp` targets and site indices against the target's preset or
  explicit connection table.
- Checks classic chart order, shape-property namespaces and unsigned axis IDs.
  Embedded XLSX links must resolve. Classic string and number caches must match
  stored worksheet values in single-cell, row or column A1 ranges (absolute
  numeric tolerance `1e-6`). The checker does not recalculate formulas.
- Optional `--source-report <export.report.json>` (automatically passed by
  `project_manager.py quick-verify` and `svg_to_pptx.py --publish-draft` when
  `validation/preview/draft.report.json` is present) reconciles emitted native
  Classic charts, ChartEx charts, and native tables in the finished `.pptx`
  against the exporter's recorded `native_expectations` — independently
  comparing source data against both chart XML caches and embedded XLSX
  workbooks (`rel_tol=1e-6`, `abs_tol=1e-6`), plus table dimensions, merge
  topology, and normalized cell text. Records `source_report_sha256` in
  `--receipt-out` when provided.
- Optional `--pdf` checks an existing render for page count, U+FFFD, words
  more than 3 pt outside a page and missing extractable slide text.
  `--pdf-page-scope visible` excludes hidden slides. Use `all` only for an existing
  full-deck render. The default `auto` accepts either exact count. Any other
  count blocks delivery. Findings retain the PDF `page` and mapped `slide_index`.
  The audit compares
  static runs in slide order after Unicode normalization, ignoring whitespace,
  symbols and chart internals. A single Han character wrapped onto its own
  line in a rendered native run can trigger a `pdf_cjk_orphan_wrap` advisory.
  Adjacent lines splitting one no-wrap figure or its short unit can trigger
  `pdf_figure_wrap`. Inspect the pages and samples in `quick-verify`'s
  `delivery.wraps` against the render. Intentional breaks are excluded.
  Missing text remains blocking. For translucent text with positive letter
  spacing, inspect the rendered line for clipping even if the full text is
  present in the slide XML. Missing PyMuPDF skips PDF checks with a warning.
- Optional `--odp` inspects an Impress round-trip `.odp` (`content.xml`, stdlib
  only) for page count alignment, dropped per-slide transitions or animations
  (`odp_transition_dropped` / `odp_animation_dropped`), valid Office 2010+
  `mc:AlternateContent` extension transitions dropped by LibreOffice
  (`odp_extension_transition_unpreviewed` advisory), and severe effect-count
  reduction (`odp_animation_count_reduced` advisory).

## `pptx_preview.py`

Render a finished `.pptx` into a PDF, numbered PNGs and a contact sheet.

```bash
python3 scripts/pptx_preview.py deck.pptx [--backend {auto,libreoffice,powerpoint}] \
  [--out-dir review] [--odp [PATH]] [--dpi 150] [--no-pdf-toc] [--office-diff [REF_DIR]] [--json]
```

- `auto` prefers LibreOffice with an isolated profile. Only if LibreOffice is
  absent can it use registered desktop PowerPoint via Windows PowerShell COM.
  Explicit choices never switch backends. Standalone rendering exits 1 if
  unavailable or unsuccessful. Runtime failures with `--json` include `error_code`,
  `stage` and `error`. No macOS desktop automation is attempted.
- Use trusted, local presentations on an idle interactive Windows desktop.
  PowerPoint opens the original read-only with macros disabled. Linked content
  must be embedded first. Existing sessions are busy. The worker tries
  `ExportAsFixedFormat` and retries with `SaveAs` only for dispatch binding errors.
  A timeout (`--timeout`, default 180 seconds) stops only the worker. Check
  for a remaining Office session or dialog before retrying.
- `preflight.py --require pptx-preview` checks installation and rasterization
  prerequisites without starting Office. Use `powerpoint-preview`, `pdf-audit`
  or `impress-odp` to require those specific capabilities. Activation and
  desktop access remain unverified until export.
- `pdftoppm` or PyMuPDF rasterizes PDF pages. PyMuPDF preserves valid native
  PowerPoint bookmarks and otherwise adds slide titles. `--no-pdf-toc` leaves
  the outline untouched. Protected PowerPoint exports stop before rasterization.
  The JSON receipt records `backend`, `renderer`, `rasterizer`, `page_scope`
  (`visible`), `pdf_slide_indices` (one-based PPTX positions in PDF order), and paths.
  PNG names and contact sheet badges retain original slide numbers across gaps.
- The contact sheet defaults to `contact_sheet.png` (override with `--contact-sheet PATH`). When given
  `validation/preview/draft.pptx` without `--out-dir`, outputs default in place
  to `validation/preview/` (instead of `draft_preview/`). When slide count
  shrinks between polish passes, stale numbered `png/slide-*.png` files are
  pruned automatically after rendering succeeds.
- `--odp [PATH]` requires LibreOffice Impress even in automatic mode.
  Combining it with `--backend powerpoint` is a usage error (exit 2).
  Only pass an Impress round trip to `pptx_delivery_check.py --odp`.
- Optional `--office-diff [REF_DIR]` runs `powerpoint_diff.py` against `REF_DIR`
  (or project `.preview/` / current LibreOffice `png/` when omitted) using
  desktop PowerPoint on Windows to produce advisory difference heatmaps in
  `<out-dir>/office_diff/`. A PowerPoint preview reuses this run's PNGs and
  reports `skipped_no_independent_reference` if no separate baseline exists.
  On non-Windows hosts or when desktop PowerPoint is
  absent, it records `office_diff.status: "skipped_no_powerpoint"` without
  failing the preview. Standalone `python3 scripts/powerpoint_diff.py <pptx>
  --reference-dir <dir> [--actual-dir <dir>] [--out-dir <dir>] [--json]` also
  supports cross-platform PNG directory comparison without PowerPoint.

## `visual_review.py`

Pure render-and-validate tool for the [`visual-review`](../../workflows/stages/visual-review.md) stage; it never edits SVGs and reads no rubric rule.

```bash
python3 scripts/visual_review.py <project_path> [--pages <token> ...] [--contact-sheet [PATH]] [--diagnostics] [--server-url http://127.0.0.1:<P>]
```

- Optional `--contact-sheet [PATH]` combines successful slide PNGs into one
  framed, aspect-preserving overview grid (`<project>/.preview/contact_sheet.png`
  when `PATH` is omitted) and records `contact_sheet` in the JSON summary.
- Optional `--diagnostics` samples rendered `<text>` bounds against a text-free
  background capture for advisory `low_local_contrast` (15th-percentile WCAG
  contrast) and `text_canvas_overflow` findings, plus `<image>` effective pixel
  density (`image_upscaled`). Findings are strictly advisory in
  `visual_diagnostics` and never fail a saved render.

- Requires `playwright` plus chromium and a running live-preview server for the same project; without `--server-url` it discovers the port from `<project>/live_preview/lock.json`, and in either case validates `/api/health` against the target project and rejects a server for another project.
- Output PNG matches the live-preview browser (inlined `<use data-icon>`, resolved `<image href>`); the root SVG `viewBox` is the canvas source of truth, and each successful page record carries `view_box`, `width` / `height`, and raster `png_width` / `png_height`; output dimensions equal that record's raster size. A record with `"all_background": true` rendered to a blank surface.
- Pillow flags nearly uniform renders (over 98.5% within 8 levels of the median in every RGB channel) and extreme saturation (channel spread ≥200 on over 55% of pixels). Sparse, high-contrast lettering can clear a blank-page match. The new warnings never set `all_background`, change `ok` or exit status, or block export. Only affected pages get `pixel_warnings` and one `[WARN]` line on stderr.
- Renders are serialized by `<project>/.preview/.render.lock`, so concurrent invocation is safe.
- Exit codes: `0` all requested pages rendered; `2` live-preview server unreachable or serving a different project; `3` playwright/chromium missing or unable to launch; `4` page-level render failure (details on stderr, partial output on disk).

## `deck_rhythm.py`

Read-only advisory review of a deck's title progression, per-slide framing/carrier rhythm, and consecutive body-layout similarity.

```bash
python3 scripts/deck_rhythm.py <project_or_svg_dir> [--preview-dir <dir>] [--with-preview] [--json]
```

- Automatically detects and strips running chrome (shared top headers, footers, page numbers across `>= 50%` of content slides) before scoring body composition similarity, so shared brand headers never trigger false layout-repetition runs.
- Reuses `svg_quality/frame_density.py` for per-slide and deck-wide framing metrics without duplicating box counters.
- With `--with-preview` or `--preview-dir <dir>` (when Pillow is installed), blends SVG spatial occupancy cosine similarity with chrome-cropped preview PNG edge correlation; works offline with stdlib only when previews or Pillow are absent.
- Strictly advisory: consecutive similar content runs are reported for author judgment with zero composition quotas and exit code `0` for valid SVG rosters.

## `total_md_split.py`

Split `total.md` into per-slide note files.

```bash
python3 scripts/total_md_split.py <project_path>
python3 scripts/total_md_split.py <project_path> -o <output_directory>
python3 scripts/total_md_split.py <project_path> -q
```

Use a matching slide heading such as `# Slide 1` or `# 01_cover` for
`01_cover.svg`. Each page needs non-empty text below its heading.
Horizontal separators are optional and do not count as note content.

## Measuring, wrapping, and calibrating text before authoring

Ordinary generated text frames preserve the SVG's first-line baseline using
`svg_to_pptx/drawingml/text_baseline.py` and the bundled `font_metrics.json`.
The metric table records numeric OpenType fields and source-font versions;
export never reads installed fonts. The selected style uses `typo` metrics
when `USE_TYPO_METRICS` is set, otherwise `win` metrics. Missing italic styles
keep the matching bold face when present, then fall back to regular metrics;
missing faces use an ascent ratio of 0.8. Font aliases resolve through the
same mapping as emitted text runs.

The first visual line combines the largest size-adjusted ascent and descent
of its active Latin/CJK faces. Default spacing uses a 1.2-times-font-size
line height; explicit `spcPts` spacing has a separate first-baseline model,
including its transition at the natural line height. The renderer rounds
explicit spacing and the final offset to whole points; the authored `spcPts`
value stays intact. Preserved line breaks carry the preceding run's font
properties so presentation defaults do not change line metrics. This behavior
was measured in PowerPoint for Mac 16.113.2; other renderers and font versions
can differ. SVG glyph bounds and checker measurements are not PPT frame offsets.

Ordinary horizontal PPTX text imports use the same baseline model with font
roles resolved from the source DrawingML, including theme fonts, and carry
`data-pptx-text-baseline="metrics-v1"` on the SVG text element.
Fixed line advances remain absolute; percentage spacing scales the natural
line height, with 100% equivalent to the default spacing. Baseline coordinates
retain enough precision to avoid accumulating inset drift on repeated edits.
The marker survives line splitting and semantic-shape projection. When marked text is
rebuilt inside an exact `data-pptx-frame`, export subtracts the shared baseline
offset from the SVG y coordinate before reconstructing the top inset. Unmarked
exact-frame text retains the earlier `0.85 * font-size` convention, so existing
round-trip workspaces do not require migration. Unchanged source text bodies
still restore their original XML. Native math, baseline-shifted runs, and
vertical text retain their separate positioning models.

`text_measure.py` imports the same single-line DrawingML width estimator used by
the SVG quality checker.
Use Arial, Times New Roman, Georgia, Verdana, Calibri, Cambria, Trebuchet MS, or
Garamond for bundled per-glyph advance measurements from
`svg_to_pptx/drawingml/font_advances.json` in regular, bold, italic, and
bold-italic styles; Tahoma and Segoe UI carry regular and bold only (Segoe UI is
measured from Selawik, Microsoft's OFL metric-compatible replacement).
Arial Black uses one measured upright face for regular and bold. Curated
families use measured `hmtx` advances for available weights and dedicated
italic faces. Synthesized italics reuse the corresponding upright advances.
Missing measurements fall back to class estimates or fixed monospace widths.

- `measure` prints one `width<TAB>text` line per input, or a JSON array with
  `--json`.
- `wrap` prints greedy word- or CJK-cluster-wrapped SVG text content; a CJK
  line breaks after clause punctuation (U+FF0C, U+3002, U+FF1B, U+FF1A) when that keeps at least
  three quarters of the greedy line, otherwise at the greedy limit. `--y`
  includes the outer `<text>` element, and `--json` prints line metrics.
- `box` prints a `data-pptx-bounds` attribute plus numeric `top` and `bottom`, or
  a JSON bounds object with `--json`.
- `calibrate` measures fixed CJK and Latin samples for every typography role
  from `spec_lock.md` or repeatable `--role NAME:FAMILY:SIZE[:bold]` overrides, writes
  `validation/text_calibration.json`, and prints a compact table or JSON.
  Incremental `--role` calls retain other saved roles with their weights, rates,
  and script samples; unmeasured script cells display `-`. The
  estimator is additive across scripts, so a line mixing CJK with Latin words
  or digits is estimated as (CJK chars ÷ CJK rate + other chars ÷ Latin rate)
  × 100; spaces and ASCII punctuation count as Latin, fullwidth punctuation as
  CJK, digits use the DIGITS rate.
  The rates are sample averages taken with the checker's own estimator
  (headroom included), while the checker measures each real line glyph by
  glyph: capital-heavy words, digits, and wide letters run wider than the Latin
  rate, so the table also prints CAPS and DIGITS rates, and a zone should stay
  about 5% below its bounds width. The rates ignore `letter-spacing`, so a
  tracked role or a display-size line is sized per string with `measure
  --letter-spacing`. `--outline` adds the longest §IX planned
  line per role — the planned wording only; a line rewritten while authoring
  is re-estimated with the rates. Quick Mode projects have no Design Spec, so
  the column stays empty there and the table says so. The checker's overflow
  diagnostic prints that line's average px per character, which is not a
  reusable rate. Without `<role>_family`, lock roles matching `cover` or
  `chapter` exactly or containing `title` or `numeral` use `title_family`.
  Others use `body_family`. Both fall back to `font_family`. Add `--outline` to include
  the longest planned line per mapped role from Design Spec §IX; a Content
  value joined by spaced `·`, `•`, `|`, `/` separators or by semicolons counts
  each block as its own line.

```bash
python3 scripts/text_measure.py measure "Editable DrawingML text" --size 22
python3 scripts/text_measure.py measure --size 22 -- "34.5%" "-1.3%"   # values that start with "-" go after --; a paragraph over 255 characters goes through --stdin
python3 scripts/text_measure.py wrap "Editable DrawingML text stays measurable" --size 22 --max-width 240 --x 96 --dy 30 --y 140
python3 scripts/text_measure.py box "First line" "Second line" --x 96 --y 140 --size 22 --lines 2 --dy 30
python3 scripts/text_measure.py calibrate projects/example --outline
```

## `svg_quality_checker.py`

Validate SVG technical compliance.

```bash
python3 scripts/svg_quality_checker.py projects/project/svg_output/01_cover.svg
python3 scripts/svg_quality_checker.py projects/project/svg_output
python3 scripts/svg_quality_checker.py projects/project
python3 scripts/svg_quality_checker.py projects/project --canonical-authoring --stage early --receipt json
python3 scripts/svg_quality_checker.py projects/project --canonical-authoring --stage final --receipt json
python3 scripts/svg_quality_checker.py projects/project --canonical-authoring --fix-mechanical --stage final --receipt json
python3 scripts/svg_quality_checker.py projects/project --format ppt169
python3 scripts/svg_quality_checker.py --all projects
python3 scripts/svg_quality_checker.py projects/project --export
python3 scripts/svg_quality_checker.py path/to/template/templates --template-mode
```

Checks include:
- `viewBox`
- banned elements
- paint compatibility: unsupported values error; supported non-default spellings such as `rgba()` receive non-blocking recommendations for `#RRGGBB` plus explicit alpha
- line-break structure
- explicit Master/Layout/slot structure for reusable templates
- duplicate empty Layout contracts under different keys

Warnings are advisory and require no modification or acknowledgement. Only errors
block the quality gate.

`--receipt json` writes the full fingerprinted report and prints one compact JSON
object to stdout regardless of `--json`. It includes `stage`, `status`, `ok`,
`report_path`, `files_checked`, `blocking_count`, `mechanical_auto_count`,
`mechanical_fix_cmd` (null if unavailable), non-blocking `typography`
distribution telemetry (`total_visible_chars`, `p10_pt`, `p50_pt`, `p90_pt`,
`pct_below_11pt`, `pct_below_12pt`, `smallest_slides`, `densest_slides`, `by_category`), and
aggregate `carriers` (maps omit zero counts except [framing page counts](#framing-telemetry)). `blocking` lists `file`, `rule`,
`message`, `fix_hint` and `count` per distinct error (`[]` on success).

`by_category` reports visible character share (`pct_chars`) and median point
size (`p50_pt`) for nonempty categories. Table runs count as `table` first.
Footer and page-number markers or footer, source and footnote IDs identify
`footer_source`. All remaining text, including headings, counts as `body`.

`warning_summary` groups introduced warnings by `rule` and `repair_kind`.
Each group reports `count` (including repeats), `sample` (first message) and
`files` (unique SVG basenames, `project/filename` under `--all`);
`backdrop_contrast` groups also carry `advisory: true` and `page_count` while
aggregating shared backdrop and foreground style advisories. Counts sum to
`warning_count`. Project-level warnings add no files (`files: []` for
project-only groups).

In `carriers.totals`, read `expressive_preset_shapes` (excluding connectors,
`rect`, `roundRect`, `ellipse`) alongside `shaped_clips` (visible clipped images,
including preset silhouettes).

The default `--receipt text` preserves human stdout. Legacy `--json` still writes
the report with this text summary. `--json-output` overrides its location in text
mode and writes an extra copy in JSON receipt mode.

`--stage final` checks the complete project. Both JSON options write
`validation/svg_quality_report.json`. Partial gates permit incomplete rosters
and write separate reports under `validation/`. Use `--stage early` for all
authored pages (`svg_quality_early_report.json`) or `--stage first-page` for
the first alone (`svg_quality_first_page_report.json`).

The report fingerprints each SVG and separates release failures (`blocking`),
new or changed warnings (`introduced`), unchanged prototype findings
(`inherited`) and conversion losses (`source-import`). Use the exit status and
receipt on success. Read targeted details only for failures or explicit audits.

The JSON report's `diagnostics` array covers every blocking error and introduced
warning. Each entry has `rule`, `severity` (`error` or `warning`), `page` (filename),
`element_id`, `group_id`, `message`, `metrics`, `repair_kind` and a one-line
`fix_hint`. Unavailable IDs and deck-wide pages are null. Bounds use page-space
pixels before display rounding. Minimum dimensions cover the measured text from
the declared origin or the earlier content edge. `overlap_px` is the smaller
intersection depth. Use `layout_decision` for placement or reflow and
`semantic_decision` for content, provenance and native metadata review.
Only `mechanical_auto` points to automatic cleanup.

`text_container_overflow` warns when the first line's anchor and baseline
identify an earlier filled rectangle in the same group and any line extends
past an edge by more than `max(2px, 0.25 × font size)`. It uses unpadded
advances and positioned line ascents and descents. Backgrounds, header bars,
thin strips, ambiguous overlaps, rotated or clipped/masked content, native
chart/table internals, slots and Morph staging are excluded. The report gives
the inferred host `[x, y, width, height]`, available and required space, and
per-edge excess in SVG pixels. Resize the plate, move the text or reflow it. For compact plates, a horizontally centered label anchored on the edge can also trigger this warning. Use `align="middle"` with the center x coordinate.

For a short centered label, the immediately preceding filled circular badge takes precedence over a ribbon behind it. A label crossing the top or bottom of the circle can still trigger this check. For a badge with center `(cx, cy)` and radius `r`, place the text with `g.text_box((cx-r, cy-r, 2*r, 2*r), label)`.

The contrast advisory includes opaque decorative plates under text. For filled paths it checks the sampled position against the contour, including holes. Masked and filtered path fills are uncertain.

`production_copy` is a non-blocking review of visible copy during canonical authoring. It samples possible editing, speaker and image placement directions in Chinese or English. Confirm that the audience needs the line. Preserve mandated wording, qualifications, source credits and meaningful explanations of editing features.

The composer and `text_measure.py` try to avoid leaving one or two Han characters on a final line. They can move whole characters across the last automatic break if both lines still fit and the first retains at least 75% of its width. Explicit breaks stay in place. `cjk_orphan_wrap` also checks a two-line cover title set at 48 px or larger on a 720 px high canvas, scaled by canvas height. Inspect a lone final Han character after four or more characters.

`map_callout` reviews opaque circular markers over registered `geo_map.py` images. It flags a pin over earlier text, a pin centered inside another marker and a standalone leader ending more than one local em from all text. Concentric fills and pin-to-pin routes are allowed. Verify the intended location visually.

`shared_slide_jump` flags multiple numbered labels inside a single linked group during canonical authoring. Check the intended destination of each label. A common destination can be intentional.

`image_stretch` flags a measured aspect change above 2% on visible local raster images with explicit stretching during canonical authoring. For a crop it compares the selected source area with the displayed frame. Use cover for a filled window, contain for a whole original, or `photo_view` for an intact detail. This warning is independent of file-size advice and existing no-crop checks.

`image_over_text` flags a visible line where a later raster picture appears to obscure a continuous part of the text. The check samples the transformed raster, including letterboxing, slice crops and nested viewports with a single source contour. It skips masks, other clips, filters and rotated text. Inspect the preview and move the label or place it above the picture.

`dangling_accent_bar` reports a vertical accent extending at least 32 px
and 22% of its height below adjacent content. `misaligned_accent_bar`
compares the centers of a local stripe and an adjacent text stack of comparable
height in the same group. It flags offsets of at least 0.35 em and skips
panel edges and ambiguous dividers. `top_heavy_box_content` compares top and
bottom padding in simple panels. These advisories estimate ink down to 0.10 em
below the baseline. Use `g.accent_bar` for a variable stripe or center text
with `valign="middle"` in a fixed band.

`crowded_text_blocks` checks matching left edges within one group when at least
one block has multiple lines. It reports gaps within the reserved descent or paragraph
breaks adding at most that much space over the tighter internal line spacing
of two same-size multiline blocks. Inspect the measured gap and start the next
paragraph from the previous block's returned bottom plus a deliberate gap.

`table_column_alignment` advises on mixed alignment within a native table
body column during canonical authoring. It resolves cell and paragraph
styles, skipping header rows, empty cells and multi-column spans. Rebuild
the affected table from its source. A fresh export alone preserves the
existing explicit alignment.

`crowded_sibling_panels` reports the tightest gap and both panel IDs once per
slide. On a 1280 × 720 canvas, one gap up to 8 px or two distinct gaps below
12 px trigger the advisory. Thresholds scale with the canvas. Gaps of 1 px or
less between painted panels count as joined edges. Panels must overlap by at least 40% of the shorter
edge on the other axis. The check measures independent visible rectangles
and native chart/table frames. For unframed top-level groups with at least
two lines, it measures the closest facing text blocks and horizontal rules.
It skips nested details, counts shared seams
once and ignores gaps between anonymous marks in a single group with alt text.
Review outer spacing before reducing type or padding. In `quick-verify`,
`text_container_overflow` has first priority, followed by image occlusion
and stretching, spacing and alignment, then line geometry.
These warnings allow export.

`near_axis_slanted_line` warns once per slide when a standalone non-marker
`<line>` (outside charts, tables, diagrams, icons, presets, and connectors) is
nearly vertical (`0.5–10 px` horizontal drift over `>= 24 px` height, slope
`<= 0.25`, scaled to canvas) or nearly horizontal (`0.5–10 px` vertical drift
over `>= 120 px` width, slope `<= 0.12`). `rule_crosses_text` warns once per
slide when an opaque non-decoration horizontal divider rule (`80 px` to `< 95%`
canvas width, effective opacity `>= 0.6`) penetrates a visible text line box
beyond asymmetric edge tolerances (`4%` of `font-size` from the top edge and
`15%` from the bottom edge, catching top-edge cuts without false-positiving
underlines).

Readability `layout_decision` checks use PowerPoint font sizes and
`communication.consumption_mode` in `spec_lock.md`. Without an explicit mode,
portrait documents such as A4 and long images use the `text` thresholds; other
canvases default to `balanced`. Two body-only rules exclude footers/source
strips, chart internals, decoration roles, and native tables (skipped when
`template_mode` is active or a slide has fewer than 40 visible body
characters): `readability_body_too_small` is a **blocking error** (waived only
when an explicit locked `spec_lock.md` body anchor sits below the floor), while
`readability_body_small_text` emits a non-blocking warning when the blocking
rule did not fire. Whole-page `readability_small_text_ratio` and per-table
`native_table_small_font` remain non-blocking warnings.

| Reading mode | `readability_body_too_small` (blocking error) | `readability_body_small_text` (warning) | `readability_small_text_ratio` (whole page) | `native_table_small_font` (per table) |
|---|---|---|---|---|
| `presentation` | Body median `< 15 pt` or `>= 50%` `< 15 pt` | Body median `< 18 pt` or `> 25%` `< 16.5 pt` | `> 25%` below `12 pt` | Below `12 pt` |
| `balanced` | Body median `< 12 pt` or `>= 50%` `< 12 pt` | Body median `< 13.5 pt` or `> 30%` `< 12.75 pt` | `> 40%` below `11 pt` | Below `10.5 pt` |
| `text` (`handout`) | Body median `< 10.5 pt` or `>= 50%` `< 10.5 pt` | Body median `< 12 pt` or `> 35%` `< 11.25 pt` | `> 45%` below `9 pt` | Below `9 pt` |

All ratios and medians weight each run by visible character count. Only `text`
/ `handout` layouts allow dense reference waivers.

`--fix-mechanical` opts into in-place inherited style cleanup on the selected
SVGs before the normal checks and fingerprinting. It reports changed and
inspected file counts. It skips uncertain inheritance, protected native
objects and structured pages. It never shrinks type, edits visible text,
changes geometry or restamps native data. All layout and semantic checks
remain active. Use a single authored file, directory or project. Template,
round-trip and `--all` runs cannot request writes. `--stage page --page 02.svg`
limits both operations to that page and writes a separate page report with
`--receipt json` or `--json`. Early and final gates and required rechecks still apply.

Template mode accepts the same compact canonical preset groups as generated
pages: one atomic `<g data-pptx-authoring="preset">` with direct visible paths.
It validates those paths dynamically against the locked registry and does not
require an import-style carrier, preview wrapper, fingerprint, or a separate
source-payload opt-in marker. Exact syntax remains owned by the linked
standards rather than this pipeline overview.

### Study provenance

`svg_slide.py` writes `data-pptx-studies` on the root `<svg>` after successful
`study.photos()`, `study.photo()`, `study.cycle()` or a nonempty `study.clip()`.
Lookup alone and failed placements add nothing. For hand-copied `--page` clips,
use the same attribute, e.g. `data-pptx-studies="studio:145,C077"`.
List distinct handles in first-use order, separated by commas. Use `study_id`
when present or `<catalog_stem>:<page>` without directories or the
`.regions.json` / `.json` suffix. Escape literal `%` and `,` as `%25` and `%2C`.

The checker trims entries and drops blanks and duplicates in
`files[].info.carrier_receipt.studies`. The deck's `carrier_receipt.studies`
reports `pages` (also `pages_with.studies`) and ordered unique `handles`.
`[CARRIERS]` shows the page count and a handle sample.
[`quick-verify`](./project.md#verify-a-quick-or-guided-mode-draft) adds recall
preview counts. These observations impose no quotas or warnings.

### Framing telemetry

[`frame_density.py`](../svg_quality/frame_density.py) reports observations only.
The counts never create warnings, errors, quotas or scores and have no effect on
exit status. Each page's `files[].info.carrier_receipt.framing` records the
following measurements in slide coordinates. Static `<use>` instances count at
their expanded positions. Text needs at least one painted run. Fully off-canvas
Morph staging groups are excluded.

- `page_role` reads root `data-pptx-page-role` and defaults to the empty string.
- `top_header_y` is the transformed baseline of a visible, nonempty `<text>`
  with effective `font-size` ≥24 px and its anchor in the top quarter of the
  canvas. Largest font wins, then smallest transformed y, then smallest x.
  A page without a candidate returns `null`.
- `non_rect_visual` is true for an applied circle, ellipse, polygon, path or
  rounded-rectangle clip, a Boolean declaration or expanded Boolean group,
  or any edge-bleed photo. A painted `circle`, `ellipse`, `polygon` or `path`
  outside page framing and preset previews also qualifies when its transformed
  bounding box spans at least 8% of the shorter canvas side on either axis.
  Measurements skip hidden content, unused definitions and native replacement
  subtrees, including legacy `data-pptx-native`.

The deck's `carrier_receipt.framing`, the terminal `[CARRIERS]` line and the
checker's JSON `carriers.framing` summarize the checked pages, including
partial runs.

| Field | Count |
|---|---|
| `content_pages` | All pages except roles `cover`, `closing` and `section`. The distinct role `ending` and pages without a role count here. |
| `shared_top_header_pages` | Largest set of content-page baselines within ±14 px of a common center. A sorted sliding window spans at most 28 px, including both endpoints. The count is zero when fewer than two pages match. |
| `non_rect_visual_pages` | Pages with `non_rect_visual` across all roles. A page counts once regardless of how many elements qualify. |

Panel metrics include `content_panels`, `stroked_panels`, `stroked_per_slide`,
`nested_panels` and `enclosed_text_pct`. They use preset `data-pptx-frame`,
exclude full-canvas backgrounds and count connector targets, linked panels and
explicitly supplied trigger groups separately as `functional_frames`.
`repeated_panel_groups` uses connected components of similarly sized panels,
and `repeated_panel_pages` lists the affected pages. `shared_rules` requires
visible strokes. `edge_bleed_photos` projects nested image crops into their outer
viewports, intersects clip bounds and counts photos reaching within 2 px of
a canvas edge.

`quick-verify --json` includes the three page counts in `checker.framing`
when space permits. To stay below 2,400 UTF-8 bytes including the newline,
it trims repeated-panel filenames and then drops the whole framing summary
before trimming warnings, `postflight`, `contact_sheet`, `draft_pptx` or
`publish_command`. The full quality report retains these observations.

## `svg_position_calculator.py`

Analyze and review supported chart coordinates after SVG generation.

Numeric parameters and data values must be finite; NaN and either Infinity sign exit non-zero with the offending parameter or data point identified.

Follow [verify-charts](../../workflows/stages/verify-charts.md) for checker order and coverage. The calculator supports `bar`, `pie` / `donut`, `radar`, `line` / `area` / `scatter`, and `grid`. Use `calc line` for area boundaries.

### Calculate expected coordinates

```bash
python3 scripts/svg_position_calculator.py calc bar --data "A:185,B:142" --area "130,155,1200,480" --bar-width 120
python3 scripts/svg_position_calculator.py calc bar --data "A:185,B:142" --area "130,155,1200,480" --gap-width 150   # native-ready: equal category slots, bar width = slot / (1 + gap_width/100)
python3 scripts/svg_position_calculator.py calc line --data "0:50,10:80,20:120" --area "120,120,1200,600" --y-range "0,150"
python3 scripts/svg_position_calculator.py calc pie --data "A:35,B:25,C:20" --center "420,400" --radius 200
python3 scripts/svg_position_calculator.py calc grid --rows 2 --cols 3 --area "50,150,1230,670"
```

For a category line with values `[1, null, 3]`, use `--data "0.5:1,2.5:3" --x-range=0,3`. Compare the two coordinates separately and keep the gap in the SVG.

For an area chart, compute `y_zero` at value zero on the same Y scale. It equals `y_max` only when the value axis starts at zero.

```svg
M first_x,first_y ... L last_x,last_y L last_x,y_zero L first_x,y_zero Z
```

The calculator reports expected coordinates for manual comparison. It leaves the SVG unchanged.

### Analyze (inspect existing SVG)

```bash
python3 scripts/svg_position_calculator.py analyze <svg_file>
```

Use this after SVG generation to inspect existing SVG geometry when manual comparison needs more context.

### Verification recipes

Used by the [`verify-charts`](../../workflows/stages/verify-charts.md) stage for chart objects whose geometry reduces to repeated direct calculations (`decomposable-calc` / `partial-calc`), a closed formula (`formula-verify`), or inspection only (`manual-verify`). Every recipe produces one receipt line; a page that cannot be reduced cleanly is marked `manual-verify` with the reason, never dropped.

**Stacked bar** — for N stacked series on the same categories, run `calc bar` N times. Pass each segment's height as the data value and shift `--area`'s `y_max` down by the sum of all lower segments for that category; compare each segment's `(x, y, width, height)`.

```bash
# two-series stack at "Q1" with bottom=30, top=20, plot y from 100 to 500
python3 scripts/svg_position_calculator.py calc bar --data "Q1:30,Q2:..." --area "x_min,100,x_max,500" --bar-width 80 --value-range=0,axis_max
python3 scripts/svg_position_calculator.py calc bar --data "Q1:20,Q2:..." --area "x_min,100,x_max,<500 - bottom_height_px>" --bar-width 80 --value-range=0,axis_max
```

**Stacked area** — run `calc line` N times on cumulative y-values (series 1 raw; series 2 = s1+s2; …); each call yields one band's top boundary, and each band's path closes to the previous band's top, not `y_max`. Negative segments or percent-stacked totals other than 100 are `manual-verify`.

**Dumbbell** — the two endpoints are points, not bar ends (`calc bar --horizontal` anchors at `x_min`). Number categories `0.5, 1.5, …, N-0.5` with `--y-range=0,N` (swap axes for vertical dumbbells), set `--x-range` from ticks, run `calc line` once per endpoint series with identical `--area` / ranges; each `(SVG_X, SVG_Y)` is the endpoint circle's `(cx, cy)`, and the connector is `x1=cx_left, x2=cx_right, y1=y2=cy`.

```bash
python3 scripts/svg_position_calculator.py calc line --data "42:0.5,55:1.5,37:2.5" --area "100,100,700,460" --x-range=0,100 --y-range=0,3
python3 scripts/svg_position_calculator.py calc line --data "68:0.5,71:1.5,49:2.5" --area "100,100,700,460" --x-range=0,100 --y-range=0,3
```

**Pareto** — `calc bar` on the descending values with the bar-axis range; precompute cumulative percentages; `calc line` on `0.5:cum1,…,N-0.5:cumN` with `--x-range=0,N`, the right-side percentage axis as `--y-range` (usually `0,100`), and the same `--area` (the `n - 0.5` offset centers each point on its bar). Compare bars, line, and markers separately.

**Dual-axis line** — read each Y-axis tick range independently; run `calc line` once per series with its own `--y-range` and a shared `--x-range` / area; never apply the left scale to the right series.

**Bullet** — bands overlap in one y row, so run `calc bar --horizontal` once per band with a single data point: `--data "<band>:<right_edge_value>" --area "<x_min>,<band_y>,<x_max>,<band_y+band_height>" --bar-width <band_height>` (widest band's right edge = axis max). Run once more for the actual bar with its inset area; the target marker is a `<line>` at `x = x_min + target/axis_max × area_width`.

**Butterfly** — read the value range and center-line `cx`; run `calc bar --horizontal` once per side with `x_min = cx`, `x_max = cx + side_width`; right bars map directly, left bars mirror as `x = cx - width`; verify both sides share `y + height/2` per category.

**Grouped bar** — with N series and group width `W`, each series bar is `W/N` wide at offset `(i - 1) × W/N`; run `calc bar` once per series with the same `--area` / `--value-range` and `--bar-width` set to the inner width; the per-category center is the group center, so `x = group_center - W/2 + (i-1) × W/N`.

**Box plot** — five y-values per category on one axis. Run `calc bar` once treating the box (Q3 − Q1) as a synthetic segment with `y_max` shifted to the Q1 baseline; median and whisker y = `y_axis_top + (axis_max - value) × pixels_per_unit`.

**Gantt** — pixels-per-unit from the header tick positions `(x_unit_n - x_unit_1) / (n - 1)`; run `calc line` over `start_index:row_y` and again over `end_index:row_y` — the two `SVG_X` values are `x` and `x + width`; row y is read directly. A qualitative stage/lane plan not derived from dates is not a chart and never enters verification.

**Waterfall** — compute running totals (`cum[i] = cum[i-1] ± delta[i]`, reset for totals); build `top[i] = max(cum_before, cum_after)` and `bot[i] = min(...)`; run `calc bar` twice with identical parameters — the `top` run's `Y` is `y`, `height = bot.Y - top.Y`; connectors run from `(x + width, Y_i)` to `(x_next, Y_{i+1})` at the shared cumulative value; total bars use `bot = 0`.

**Bubble / plotted 2×2 matrix** — `calc line` verifies `cx/cy` from x/y values and ticks. For `matrix_2x2`, the axis midpoint must match the quadrant split; Low/High-only axes need an explicit numeric mapping from the active §IX decision or an SVG comment, otherwise record `xy=manual (scale missing)`. Verify radius only when a size scale is declared (`radius = sqrt(value) * k` or min/max mapping) — `spec_lock.md` is not a size-scale authority; otherwise record `radius=manual (scale missing)` and inspect ordering by hand.

**Bar-of-pie / pie-of-pie** — replace the expanded tail with one aggregate value and `calc pie` the main pie; `pie_of_pie` runs `calc pie` again on the tail at the secondary center/radius, `bar_of_pie` verifies each detail height as `tail_value / sum(tail) × detail_height` with no gaps or overlap; the aggregate slice equals the sum of expanded values and connectors touch both plot regions.

**Stock** — `calc line` for open, high, low, close on the shared price axis; the wick spans `high_y..low_y`, the body `min(open_y, close_y)..max(...)`; body color follows `close >= open` and stays inside its wick.

**Formula-verify** (no calc call): progress bar `fill_width = value / max × track_width`; gauge `needle_angle = start_angle + value / max × sweep_angle`, compared against `transform="rotate(α …)"` or the endpoint `(cx + L·cos α, cy + L·sin α)`; funnel `top_width = prev.bottom_width`, `bottom_width = top_width × next_value / curr_value`, inset `(top_width - bottom_width) / 2`, first top width from the outer frame; sunburst arc length `node_value / root_total × 2πr` per ring with offsets from cumulative siblings plus any declared gap, children inside the parent span, siblings summing to the parent. The receipt quotes the formula and result (`formula=0.92×700=644px`).

**Manual-verify**: sankey — link widths proportional to flow, node totals in = out; heatmap — grid positions are fixed, verify each cell's color falls in the bin matching its value and extremes use the legend's high/low colors; treemap — `width × height ≈ total_area × value / sum(values)` for top-level cells, nested cells summing to the parent; word cloud — font sizes monotonic with declared weights or bins, then inspect bounds for overlap and clipping; position is layout-driven.

## Advanced Standalone Tools

### `flatten_tspan.py`

Positioned `x`/`y`/nonzero `dy` rows keep the existing split/preserve/reflow
behavior. A row starter's `dx` is consumed by its resolved line position;
later inline scalar `dx` stays with its run through flattening.

Split rows retain text names, roles, classes and visibility. The first row
keeps the original text id; later rows use collision-free `-line-N` ids.
Inline anchors and id-bearing tspans survive splitting. These preservation
rules do not broaden the native Generate authoring gate.

Native export represents inline `dx` with a separate NBSP run before the
affected text. Its `a:rPr@spc`, in hundredths of a point, is
`round(75 * (dx_px - estimated_space_width_px))`. The space estimate uses the
current run's font and size. This keeps both positive and negative movement
local to the boundary, including the first run, without changing tracking
inside a label. Font substitution and estimated space metrics can introduce
a small width difference. Spacing runs stay separate; positioned bullet
markers remain literal text so bullet extraction cannot remove the offset.

A small nonzero `dy` still starts a positioned row; it is not an inline
superscript/subscript displacement. Use the supported `baseline-shift` form
for inline vertical shifts.

```bash
python3 scripts/svg_finalize/flatten_tspan.py projects/<project>/svg_output
python3 scripts/svg_finalize/flatten_tspan.py path/to/input.svg path/to/output.svg
```

### `align_embed_images.py`

```bash
python3 scripts/svg_finalize/align_embed_images.py path/to/slide.svg
python3 scripts/svg_finalize/align_embed_images.py --dry-run path/to/slide.svg
```

Use for rare single-file diagnostics when image `slice` / `meet` alignment and
Base64 embedding must be inspected outside `finalize_svg.py`. Embedded hrefs are
`data:<mime>;base64,...` with `image/png`, `image/jpeg`, `image/gif`,
`image/webp`, or `image/svg+xml`; recover an embedded payload with
`base64 -d image.b64 > image.png`. In normal project
runs, use `python3 scripts/finalize_svg.py <project_path>`; the old
`crop-images`, `fix-aspect`, and `embed-images` names remain accepted only as
`finalize_svg.py --only` aliases for the merged `align-images` step.

### `embed_icons.py`

```bash
python3 scripts/svg_finalize/embed_icons.py output.svg
python3 scripts/svg_finalize/embed_icons.py svg_output/*.svg
python3 scripts/svg_finalize/embed_icons.py --dry-run svg_output/*.svg
```

Replaces project-local `<use data-icon="library/name" .../>` placeholders with
SVG paths. The exact case-sensitive file must exist under the workspace
`icons/`; bare, aliased, template-source, and unsynced references fail. Use
this only for manual checks outside `finalize_svg.py`.

The replacement group retains the placeholder's id, class, style, opacity,
visibility, clipping/filter context, and `data-pptx-*` / `data-edit-*`
attributes. Hidden icon placeholders therefore remain hidden after embedding.
Internal icon IDs receive a deterministic prefix for each instance, avoiding
existing page IDs; local `url(#id)` and `href` references are rewritten together.
This isolation also applies to editor previews and native in-memory expansion.
An invalid icon XML error requires repairing that project-local icon before retrying.

## SVG Compatibility Contract

The always-on SVG authoring contract lives in
[`shared-standards-core.md`](../../references/shared-standards-core.md), with
advanced effects, native data objects, and structured PPTX metadata owned by
their conditionally loaded modules. The complete closed grammar those files
rely on — mapping tables, accepted-but-warned spellings, rejection boundaries,
and imported native-shape metadata — is documented in
[`svg-contract.md`](svg-contract.md). This tool guide does not repeat it.

For custom `stroke-dasharray` lists and stroke-width normalization, see
[`svg-contract.md`](svg-contract.md) §6.6.

`svg_quality_checker.py` validates source SVG before finalization.
`finalize_svg.py` and native export apply the preprocessing required by that
contract, while native conversion fails on unsupported visual elements rather
than silently dropping them.
