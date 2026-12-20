> See [`image-generator.md`](./image-generator.md) and [`image-searcher.md`](./image-searcher.md) for path-specific behavior.

# Image Acquisition and Preparation Common Reference

Shared baseline for both acquisition paths and for prepared derivatives.

**Trigger**: at least one resource row has `Acquire Via: ai` / `web` / `slice` / `script`, or any §VIII / Quick active-context resource is a pending prepared derivative (`user` / `placeholder` rows are tracked but skipped) — in Default Generate from `design_spec.md §VIII`, in Quick from the main agent's active-context decisions plus required operational manifests, or standalone against an existing project.

## 1. Resource Row and Path Dispatch

Status enum: [`svg-image-embedding.md`](svg-image-embedding.md). Per non-skipped row `Acquire Via` and `Status` are required; `Reference` is required for every `web` / `slice` / `script` row, every newly authored `ai` row, and every derivative (an existing `ai` row with a blank `Reference` continues only through [`image-generator.md`](./image-generator.md) §8's declared inference). Quick: explicit user assets, URLs, and path instructions win; otherwise the agent chooses `user` / `ai` / `web` / `slice` / `script` rows and AI path `auto` without interaction.

| Filename | Dimensions | Purpose / Type | Image pattern | Crop Policy | Acquire Via | Status | Reference |
|---|---|---|---|---|---|---|---|
| `<planned file>` | `<planned size>` | `<planned role>` | `<owner-resolved recommendation>` | `adaptive` / `no-crop` | `ai` / `web` / `slice` / `script` | Pending | `<acquisition brief>` |

Name an opaque `ai` image `.jpg`; a row that needs alpha or a key — an illustration sheet and its slices, a keyed plate, a transparent layer — stays `.png`; an animated asset on supported backends uses `.gif`.

Classify `Reference: Derived from <canonical bare filename>; treatment=<operation>; …` before `Acquire Via`: the parent must be a distinct non-derived raster `user`, `web`, `ai`, `slice`, or `script` row (no placeholder parents, SVG parents for `image_treat.py`, chains, cycles, or self-reference; if a previously `Rendered` asset or its companion map coords JSON is missing/stale, reset the row to `Pending` before rerunning). Then for each Pending row:

| Row kind / Acquire Via | Load | Run | Success status |
|---|---|---|---|
| Deterministic prepared derivative | this reference | after the parent is usable, `image_treat.py` to a distinct `.png` (or `.jpg` for an opaque post-crop result); preserve the source | inherits the parent: `user → Existing`, `web → Sourced`, `ai/slice → Generated`, `script → Rendered` |
| Registered-layer derivative | [`image-generator.md`](./image-generator.md) §4.4 | after the parent is usable, §4.4 | supplied final `user → Existing`; generated `ai → Generated` |
| `ai` | [`image-generator.md`](./image-generator.md) | `image_gen.py` | `Generated` |
| `web` | [`image-searcher.md`](./image-searcher.md) | `image_search.py`; with vision, bounded thumbnail pages then one selected original; without vision, strict metadata-ranked best-only | `Sourced` (`Needs-Selection` is intermediate) |
| `slice` | [`image-generator.md`](./image-generator.md) §4.3 | `slice_images.py` after the parent sheet is `Generated` | `Generated` |
| `script` | this reference | Apply [`plan-core.md`](./plan-core.md) §5.1 scope and data origin. For unlabeled maps run `geo_map.py --size WxH --output images/<name>.png --coords-out analysis/<name>_coords.json` with `--points <path\|json>` for pins. Use `--source city` for roads and rivers, `--source china-admin --adcode CODE` for districts or `--source geojson --geojson PATH` for local geometry. See [`geo-map.md`](../scripts/docs/geo-map.md) for credits, colors, `--bounds`, `--arcs` and `--svg-out`. For other non-chart plates run a saved `project/scripts/<name>.py` emitting one file into `project/images/` | `Rendered` (verify both image and any named coords JSON exist) |
| `user` / `placeholder` | — | — | already `Existing` / `Placeholder` |

An all-`web` deck never reads `image-generator.md`, and vice versa.

**Mandatory — consume the resolved treatment path**: this phase never adds or reselects a treatment. `none` uses the canonical bitmap; `native` creates no file (SVG owns ordinary crop/clip, transform, opacity, frame/shadow/scrim/vignette, overlap); `prepared derivative` is a separate file only for deterministic focal-point aspect cropping (`image_treat.py --crop-aspect W:H|WxH --focal FX,FY`), pixel blur, desaturation/grayscale, duotone, brightness/contrast, downscaling to the planned on-slide size (`image_treat.py --fit WxH`, never upscaling; for an uncropped cover placement `WxH` is the uncropped image scaled to cover the slot, not the slot), or existing cutout/registered-layer preparation. Never bake a native treatment into a derivative.

**Reference — pattern → preparation (an adopted id creates nothing by itself)**: `P*` / `M*` / `C*` use existing assets with native composition; `A1-02` / `A1-03` → `image_treat.py` blur / duotone; `A1-01` / `A1-04` → an existing composite or the host/AI path (`image_treat.py` does not blend); `A2-01` → an existing RGBA or flat-key AI/slice asset (with `A2-02` / `A2-03` + §4.4 when scene registration is required); `A2-02` / `A2-03` → §4.4 registered layers; `A2-04` → an existing transparent frame/device asset plus a content picture registered beneath it; `A3-01` → original/subject plus a registered `image_treat.py` derivative; `A3-02` → a registered full-canvas blur derivative with native crop panels; `A3-03` → a desaturated base plus an existing/§4.4 color subject layer.

**Intent, not query**: `Reference` is intent (`"Diverse engineering team in modern office, natural light"`, `"Abstract digital waves, deep navy gradient #0A2540"`), owned by Strategist or Quick's agent; the receiving role translates it without reopening it, and a derivative's lineage prefix is metadata, not a query.

## 2. Procedure

1. Read the Design Spec/lock or reuse Quick's active-context decisions; separate derivatives, group canonical rows by `Acquire Via`; ensure `project/images/` exists.
2. Finish `user` and triggered `ai` / `web` / `slice` / `script` canonical preparation.
3. Materialize only declared derivatives from usable parents, preserving originals, then run `analyze_images.py` once before SVG.
4. Verify: every non-skipped row has `project/images/<filename>` (plus any companion `analysis/<name>_coords.json` named in `Reference`) or is `Needs-Manual`; each derivative has its distinct file and usable parent, with web provenance copied in `image_sources.json`; every `slice` row has its element file or is `Needs-Manual` because its sheet is unavailable; no `Pending`, `Failed`, or `Needs-Selection` remains — write each resource row's terminal `Status` back yourself, since the tools update only their own manifests; `image_prompts.json` exists when an active `ai` row remains, every entry `Generated` or `Needs-Manual`; `image_sources.json` exists when a web row was processed, every entry with `license_tier ∈ {no-attribution, attribution-required, manual}`. Standalone `.svg` outputs (without a manifest) supply dimensions from their own `viewBox` rather than `analyze_images.py`.

`Needs-Manual` is terminal for acquisition, not for export: a later supplied file is validated and its row reconciled to `Existing`, `Generated`, `Sourced`, or `Rendered`. Quick blocks every required row still in `Needs-Selection` or `Needs-Manual` whatever files happen to exist.

## 3. Failure Handling

**Hard rule — automatic exhaustion before blocking**: never open an interactive choice or stop while an untried permitted strategy remains. On a recoverable failure (network, no candidates, license rejection, rate limit) continue through materially different strategies inside the path's permissions without repeating an exhausted one; when the path's variants, ranked pages, providers, license stages, backends, and retries are exhausted, follow its terminal rule — web may set `Needs-Manual`; a Default AI row stays `Failed` until [`image-generator.md`](./image-generator.md) §7's three-outcome recovery decision, and only confirmed manual fulfillment sets `Needs-Manual`; Quick removes exhausted automated AI/slice jobs through §7's no-AI replan, while an explicitly selected manual path may set `Needs-Manual`. Afterwards summarize every `Needs-Manual` row: filename, target path `project/images/<filename>`, and its origin (for `ai`, `images/image_prompts.md` refreshed with `image_gen.py --render-md`; for `slice`, parent sheet and element names so the user places the sheet and the agent reruns `slice_images.py`; for `script`, its §VIII `Reference` / generator spec and any companion coords path). `Needs-Manual` is also the entry to Offline Manual Mode, reached only through an explicit `manual` decision; neither profile probes a provider during planning.

## 4. Credits and Handoff

License and attribution data live only in `project/images/image_sources.json` — never in `notes/*.md` (TTS would speak them), `total.md`, or SVG `<title>` / `<desc>` (stripped on export). A `user` asset that arrives with author or licence terms (a credits file, caption, or user note) is registered there too — `filename`, `author`, `license_name`, `source_page_url`, `license_tier` (`attribution-required` for CC BY / CC BY-SA, `no-attribution` for CC0, public domain, or the user's own work), `attribution_text` — so the same per-slide credit rule and checker binding cover it. A closing sources page may summarize them, but it never replaces the per-slide credit: Executor renders inline credits per slide under [`executor-web-image.md`](./executor-web-image.md) and [`image-searcher.md`](./image-searcher.md) §7.

SVG authoring consumes supported project images under `project/images/` (`.jpg`, `.png`, `.webp`, `.gif`, `.bmp`, `.tiff`, `.svg`, `.emf`, `.wmf`) and `image_sources.json`. Default Executor and Quick may use read-only `geo_map.py project` during authoring. Keep map generation, image acquisition, derivation and selection (`image_gen.py`, `image_search.py`, `slice_images.py`, `image_treat.py`) and all scripts writing to `project/images/` strictly before authoring. Missing Default assets return to Strategist-owned preparation.

**Native vector fragments** — Use `svg_draft.py` (`project/scripts/<name>.py` → `project/fragments/<name>.svg` + `svg_components.json` `"file"`) upfront ([`plan-core.md`](./plan-core.md) §5.1) or on demand during authoring ([`executor-base.md`](./executor-base.md) §3).

**Completion** — Verify every row, file, manifest and provenance record. Default proceeds to Executor. Quick exports only with validated evidence and usable statuses. Report only blocking recovery.
