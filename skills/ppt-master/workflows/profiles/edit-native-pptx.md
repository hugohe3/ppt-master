---
description: Edit Native PPTX profile — source-preserving round-trip workspace for keeping an existing PPTX shell intact while making targeted edits or adding notes, narration, timings, transitions, and object animations
---

# Edit Native PPTX Profile

> Source-preserving `pptx_to_svg.py --roundtrip` profile for an existing `.pptx` when the user explicitly wants to **keep its native design/template shell** (targeted copy/image/chart-data replacement, slide selection/reordering) or **add notes, narration, timings, transitions, or object animations with visible slides untouched (`rebuilt=0`)**. For 1:1 visual redesign use [`beautify-pptx.md`](./beautify-pptx.md); for one-off style/layout reference + new content use [`quick-generate.md`](./quick-generate.md) with `inspect-reference`; for recurring reusable structure use [`create-template.md`](../create-template.md).

**Hard rule — isolated round-trip workspace**: never run `project_manager.py init`, `pptx_template_import.py`, `finalize_svg.py`, `total_md_split.py`, `quick-verify`, or Generate-only stages (`customize-animations`, `verify-charts`, `live-preview`, `visual-review`), and never create `svg_output/`. The imported `--roundtrip` directory is the project, and `svg_to_pptx.py --roundtrip` is the only exporter that restores source slides. For video/self-running requests, reuse only script, pacing, and delivery guidance from [`video-design.md`](../../references/video-design.md) (never `notes/total.md` or `video_sound_mix.py`).

---

## 1. Import the Round-Trip Workspace

Requires an existing source `.pptx` (and new source material converted via `source_to_md.py` whenever content changes; a bare topic without facts is not enough for factual replacement).

```bash
python3 "${SKILL_DIR}/scripts/pptx_to_svg.py" "<source.pptx>" -o "projects/<slug>_<YYYYMMDD>" --inheritance-mode both --roundtrip
```

| Path | Content | Rule |
|---|---|---|
| `authoring-svg-flat/slide_NN.svg` | One compact editable SVG per source slide | Open only pages you will edit or must inspect |
| `authoring-svg-flat/authoring_summary.json` | Roster plus per-page canvas, text, image, vector, placeholder, source-ref, and proxy counts | Read first to locate target pages |
| `images/`, `icons/imported/`, `audio/`, `video/`, `sounds/` | Source media and imported vectors | Keep filenames; changed bytes rebuild referencing pages, format mismatches fail export |
| `notes/slide_NN.md` | Source speaker notes (if present) | Edit, delete, or add per output page (§4) |
| `sources/source.pptx` | Immutable source package | Read slide text via `source_to_md/ppt_to_md.py "<workspace>/sources/source.pptx" -o "<workspace>/validation/source_readback.md"` without opening every SVG |
| `native-payloads/`, `analysis/`, `validation/`, `exports/` | Tool-owned contracts, diagnostics, and outputs | Never read, edit, or quote `native-payloads/` or `analysis/` |

**Hard rule — atomic source proxies**: an `<image data-pptx-source-proxy="native-restore">` stands for an unsupported native object (SmartArt, complex media frames, etc.). Leave it untouched to restore the original; only Slide-local non-external proxies may be deleted (keep inherited Master/Layout and externally linked picture proxies). Editing a proxy or its preview fails export.

---

## 2. Plan & Roster (Direct by Default, Conditional Confirmation)

- **Execute directly without pausing** for clear, low-risk requests: delivery-only add-ons (`rebuilt=0` notes, narration, timings, transitions, animations) without click conflicts, local copy/translation/image/chart-data updates, or unambiguous slide edits.
- **Confirm briefly in chat before mutating or synthesizing TTS when any of these holds**:
  1. The user explicitly asked to review or confirm a plan first (stays inside this profile — never switch to Guided Mode);
  2. A broad template fill requires choosing what content to drop, map, or reorganize across slides;
  3. Writing `page_plan.json` would drop existing presentation sections, custom shows, restricted slide-show playback ranges, or slide-exclusive audio/video/opaque native payloads (these losses occur silently even at `rebuilt=0`);
  4. Recorded narration has known source `on-click` animation conflicts or retained `hide-on-next-click` after-effects — confirm **before TTS** whether to convert to auto-play, clear with `"<stem>": {"animation": {"effect": "none"}}`, or omit recorded narration (if export later diagnoses hidden native click triggers, return to confirm before re-exporting).
- **Facts rule**: every substantive claim comes from user material; template placeholder wording never ships as output content.

### Optional `page_plan.json`

Write `page_plan.json` at the workspace root **only** when the output differs from the source roster (subset, reorder, repeat, or copied page); omit it for an identity round-trip.

```json
{
  "schema": "ppt-master.roundtrip-page-plan.v1",
  "pages": [
    {"source_slide": 1},
    {"source_slide": 4, "svg": "chapter_market.svg"},
    {"source_slide": 7, "svg": "kpi_second_half.svg"}
  ]
}
```

- `source_slide` is the 1-based source index backing the page; omit `svg` to use `slide_NN.svg`, or name a distinct file in `authoring-svg-flat/` (to reuse one source page twice, copy and rename its SVG — the stem also keys its notes and motion row).
- For cross-page element merges (`svg_authoring_view.py --adopt-object`), empty-canvas new-page skeletons, or full plan refusal rules, consult [`scripts/docs/svg-pipeline.md#round-trip-deck-page-plans`](../../scripts/docs/svg-pipeline.md#round-trip-deck-page-plans) on demand.

---

## 3. Edit Targeted Pages (Skip on Delivery-Only Jobs)

Load [`shared-standards-core.md`](../../references/shared-standards-core.md) only when editing slide SVGs; conditionally load [`svg-effects.md`](../../references/svg-effects.md), [`native-data-interface.md`](../../references/native-data-interface.md), [`preset-shape-vocabulary.md`](../../references/preset-shape-vocabulary.md) + [`native-shape-authoring.md`](../../references/native-shape-authoring.md), [`native-formula.md`](../../references/native-formula.md), or [`native-hyperlinks.md`](../../references/native-hyperlinks.md).

**Hard rules**:
- **Touch only targeted pages** so untouched pages export as `passthrough` / `cloned_passthrough` / `patched` rather than `rebuilt`.
- **Edit in place and preserve identity**: keep `data-pptx-*` attributes on untouched objects and keep shape IDs on edited objects (so animations/Morph survive); never edit or delete `layout:` / `master:` objects, and never overwrite a round-trip page with `svg_output/` conventions.

| Target | Rule |
|---|---|
| Text & fit | Fit replacement copy to slot geometry and font size without `...` truncation; match peer headings to the layout hierarchy. For overflow: shorten → split across pages → pick a roomier source layout → shrink affected text last. |
| Imported multi-line text | Arrives as `data-pptx-text-model="lines"` (`<tspan data-paragraph-line-break>`) or `"paragraphs"` (`data-paragraph-line-height`) without `x`/`dy`. Edit text in place, or replace the whole `<text>` with canonical positioned lines and drop import-side attributes. |
| Native charts & tables | Objects with `data-pptx-native-authority="json"`: edit only cell text or categories/series values in the inline JSON, keep all non-data fields verbatim (including `of_pie` + `of_pie_type`), and export with `--native-charts-and-tables`. Leave `unsupported-table-*` unchanged to preserve the native table. |
| Images | Point the existing `<image>` at a new file in `images/` while keeping its frame. |
| Same-deck links | Inherited `<a href>` (`data-pptx-source-href`) remaps automatically and fails if its destination page was dropped; delete that attribute and write the new `#slide-N` to retarget. |

**Mandatory after any SVG edit**:

```bash
python3 "${SKILL_DIR}/scripts/svg_authoring_view.py" "projects/<slug>_<YYYYMMDD>/authoring-svg-flat" --refresh-summary
python3 "${SKILL_DIR}/scripts/svg_quality_checker.py" "projects/<slug>_<YYYYMMDD>" --roundtrip --json
```

🚧 **GATE**: clear all `--roundtrip` checker errors before export. For native-fidelity loss warnings (such as `native-chart-rebuilt`, `native-formula-to-text`, `native-picture-effects-lost`, or edited `unsupported-table-*`), repair to preserve native fidelity or explicitly report the trade-off rather than silently shipping degraded objects.

---

## 4. Notes, Narration, and Motion (Skip if Unchanged)

- **Speaker notes**: key by output SVG stem in `notes/<stem>.md`. Deleting a canonical source slide's note file removes its notes; deleting a copy's note file reverts to inheriting source notes (write an empty `notes/<copy>.md` to remove notes on a copy, noting empty notes fail TTS preflight; if the canonical slide's notes were edited, give copies their own note files so PPTX and TTS stay aligned). Follow spoken-prose rules in [`executor-notes.md`](../../references/executor-notes.md); never run `total_md_split.py`.
- **Narration audio**: after verifying click-animation conflicts (§2) and notes on every output slide, run [`generate-audio.md`](../stages/generate-audio.md) Steps 1–4 (Step 4 **audio synthesis only**, never `2A`/`2B`/`2E`), then return to §5 for `--roundtrip` embedding (and optionally `2C`/`2D`/`2F` for subtitles/video; per-object cue sync and trace-mixed MP4 are Generate-only).
- **Transitions & animations**: load [`animations.md`](../../references/animations.md) when requested. `animations.json` keys rows by output stem, and a copied page inherits its source slide's row unless given its own (so clearing or changing the source stem's `animation` also affects un-overridden copies). Omitting `transition` preserves the source transition (including `transition-not-reconstructed` native transitions). If an edit removes a shape targeted by a source animation (`shape-<id>`), explicitly update `animation` or `groups` on that slide's row — or set `"animation": {"effect": "none"}` — because a transition-only or empty row does not clear orphaned targets.

---

## 5. Export and Validate

```bash
python3 "${SKILL_DIR}/scripts/svg_to_pptx.py" "projects/<slug>_<YYYYMMDD>" --roundtrip
```

Optional flags: `-t <effect> [--transition-duration <s>]`, `--recorded-narration audio --use-narration-timings`, `--auto-advance <s> [--kiosk]`, `--animation-config animations.json`, `-a <preset>`, `--native-charts-and-tables` (required whenever chart/table JSON changed), `--no-notes`, `--primary-language <tag>`.

Export prints the exact output path in `exports/` and one receipt:

```text
Round-trip export summary: output_pages=N passthrough=P cloned_passthrough=C patched=M rebuilt=R
```

- Delivery-only jobs (notes/narration/timings/transitions/animations only) **must** show `rebuilt=0`; edited jobs must rebuild only targeted pages (plus any page sharing a modified media asset). Review any export native-fidelity warnings (`native-chart-rebuilt`, etc.) before accepting delivery.
- **Revision round**: re-import the delivered `.pptx` as a new round-trip workspace so counts stay measured against the latest package.
- **Validation**: run `pptx_delivery_check.py "<output.pptx>" > ".../validation/<stem>.delivery.json"` (0 structural errors) and `source_to_md/ppt_to_md.py "<output.pptx>" -o ".../validation/readback.md"` to verify slide count, replaced text, and notes count.

**Unsupported limits**: resizing slides; adding Master/Layout structure (use `create-template` → Generate); editing proxies or deleting inherited/external proxies; per-object narration cue sync or trace-mixed MP4.
