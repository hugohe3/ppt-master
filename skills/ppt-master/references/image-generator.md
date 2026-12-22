> See [`image-base.md`](./image-base.md) for the common framework. For web images, see [`image-searcher.md`](./image-searcher.md).

# Image_Generator Reference Manual

Role manual for the **AI image path**: turn each active `Acquire Via: ai` row into one coherent prose prompt, generate into `project/images/`, and slice `slice` elements from illustration, illustrated-icon, and lettering sheets.

**Trigger**: Guided Mode §VIII has `ai` or `slice` rows, or Quick Mode resolved an AI/sliced image.

## 1. Core Principle

Pick the `page_role` and `text_policy` that best serve the page:
- **`page_role`**: `local` (SVG-composed subject, diagram, chrome, or cutout) or `hero_page` (full-canvas cover, divider, mood backdrop, or single-number hero).
- **`text_policy`**: `none` (zero text in image) or `embedded` (stable artwork text: decorative lettering, wordmarks, figure-internal axis/node/panel labels).

**Hard rules**:
- One `deck_rendering` and the same core deck color anchors for every image in the deck (no second image palette).
- HEX codes and color names are rendering guidance, never visible text.
- Editable copy, bullets, data, and long quotes stay native SVG — bake text only when it is stable artwork or figure-internal notation.
- Write one coherent prose paragraph per prompt, never tag soup.

## 2. Style and Composition Inputs

- **Rendering**: fixed once per deck (`spec_lock.md colors` when restricted in Guided Mode, otherwise active context).
- **Deck colors**: core background / primary / accent / secondary-accent / text anchors guide field, forms, and sparse accents.
- **Type**: optional internal skeleton for local structural infographics (`image-type-templates/_index.md`); omit for single-subject/portrait, sheets, and `hero_page`.

**On-demand loading (always ground in curated renderings)**:
- When `spec_lock.md` names a rendering preset ID (`image_rendering` or `image_rendering_references`), read `references/image-renderings/<id>.md` directly and skip `image-renderings/_index.md`.
- When rendering is unrestricted (Quick Mode or unrestricted Guided Mode), **still ground your art direction in the curated `image-renderings/` catalog** instead of winging generic AI clichés: read the paired `references/image-renderings/<paired>.md` leaf named by your chosen `visual-styles/_index.md` style (or read [`image-renderings/_index.md`](./image-renderings/_index.md) once to select 1 fitting rendering leaf; read at most 1–2 leaves, never glob unselected siblings).
- Read [`image-type-templates/_index.md`](./image-type-templates/_index.md) only when a structured local infographic type template helps, then load only the actually used type file(s).

## 3. Workflow

1. Resolve deck rendering + core colors (below); read the locked or selected `references/image-renderings/<id>.md` leaf (and any needed type template) on demand.
2. Plan a **cohesive multi-asset visual kit** rather than 1–2 isolated background wallpapers: pair your anchor `hero_page` cover with (a) **1–2 follow-up scenes/cutaways chained via `"reference_image": "<anchor_file>"`** so subject design, lighting, and physical materials stay 100% consistent across pages, and/or (b) **1 transparent motif/component/lettering sheet (§4.3 + `slice_images.py`)** producing 4–6 zero-background RGBA cutouts that float cleanly across interior slides without rectangular box seams.
3. Resolve the active execution path (§7) **before** authoring sheet prompts so §4.3's transparency/chroma-key rule matches backend capability.
4. Resolve each item's `page_role` (default `local`), `text_policy`, and type (sheet → §4.3; matching local infographic → type template; else §4.1 A–E), then assemble one prose prompt (§4 + §5). Never copy `Image pattern` into the prompt; carry any explicit subject/quiet-zone or seam contract from `Reference` / §IX.
5. Write `images/image_prompts.json` (§6), run `--render-md`, and execute the resolved §7 path; consult [`image-layout-patterns.md`](./image-layout-patterns.md) (§2, §7) before placing these assets onto slides (`clip=`, floating unboxed cutouts, quiet-zone bleeds, P2 evidence overlays).

**Rendering resolution**: Guided Mode reads `spec_lock.md colors` (`image_rendering` + `image_rendering_references` / `image_rendering_behavior` for `custom`) when restricted; when `image_strategy` is unrestricted (Quick Mode or unrestricted Guided Mode), read the exact 1–2 selected `image-renderings/<id>.md` leaf(s) and distill a concrete 30–50-word medium, material, and studio-lighting anchor matching the deck's palette — never fall back to vague generic AI clichés (`"cinematic sci-fi 3D digital art"`, `"high-end futuristic wallpaper"`). A missing Guided Mode lock stops Step 5.

## 4. Prompt Assembly Template

Assemble one coherent prose paragraph (~100–220 words for routine visuals; expand freely per §4.2, no keyword tag soup):
1. **Shared medium & color anchor** (30–50 words capturing the deck's medium, physical material/paint/print quality, lighting/depth temperament, and core deck-HEX role mapping — distilled from the loaded `image-renderings/<id>.md` leaf or confirmed `custom` behavior, naming concrete physical textures such as brushed titanium, wet-on-wet mineral wash, matte cut paper, or screenprint halftone instead of vague AI stock clichés like `"cinematic futuristic 3D digital art"`). Keep it focused on *how the artwork is rendered*, never on slide-layout metaphors (`invisible columns`, `dividers`, `inner padding` frames, or arbitrary `%` quotas).
2. **Image-specific subject, camera & light** (the main prompt budget: translate `Reference` into concrete visual nouns, framing/angle, physical depth, material cues, and lighting direction tailored to this image's job).
3. **Functional container & quiet zone** (`composed as a {W}x{H}px image for {page_role} use`; describe a clean, natural quiet zone — sky, wall, shadow, paper wash — only for `hero_page` or when §VIII/§IX plans native SVG overlays, without asking for artificial padded picture borders).
4. **§5 Hard rules**.

### 4.1 No-Type Composition Primitives

- **A — Single dominant subject**: one clear focal subject with deliberate framing and subordinate context (`local` object or `hero_page` reveal).
- **B — Single human portrait**: intentional framing, clear gaze/headroom, and softly separated ground; realism and lighting match the deck rendering and subject (§5.2).
- **C — Typographic hero** (`hero_page`, `embedded`): one large art-rendered word, number, or short lockup with dominant weight and generous breathing room.
- **D — Atmospheric backdrop** (`hero_page` only): natural depth, material, or light gradient keeping the planned SVG text field serene and uncluttered.
- **E — Custom**: 2–5 concrete sentences stating subject count, vantage point, and spatial layout (e.g. cutaway section, triptych, asymmetric multi-focal, narrative diorama).

> **Example A (3d-isometric, `none`, 600×600)**: Clean 3D isometric illustration in true 30°/30°/30° projection on a deep navy `#0A0E27` ground, pairing matte electric blue `#0EA5E9` lit planes with darker shaded sides and restrained cyan `#06B6D4` highlights. A single modular hardware node commands the center in crisp orthographic projection, showing layered cooling fins, subtle beveled ports, and a soft grounding shadow on the open canvas. Composed as a 600×600 local hero block. NO text, letters, numbers, or labels anywhere. Color values are rendering guidance only — do not display HEX codes or color names as text.
>
> **Example D (architectural gouache cover backdrop, `none`, 1280×720)**: Contemporary architectural gouache-and-fine-ink artwork on warm raw linen `#F4F0E8`, anchoring deep structure in forest cedar `#24342B`, sunlit accents in terracotta `#C4633A`, and water reflections in slate blue `#4D6D7A`. Low eye-level perspective across a still canal at golden hour: a cantilevered timber pavilion occupies the right half with warm interior light and crisp reflections, leaving the left 42% as pale sunlit sky and calm water reserved for native title typography. Composed as a 1280×720 full-bleed hero_page backdrop. NO text, letters, numbers, signs, watermarks, or written symbols anywhere. Color values are rendering guidance only — do not display HEX codes or color names as text.

### 4.2 Prompt Depth — Expand for Domain Accuracy

For scientific, engineering, medical, or regulated figures, ignore the 100–220-word routine default and expand to 500–1000+ words naming exact domain conventions (IUPAC colors, bond/lattice notation, scale bars, axis units, subplot markers, section cuts). Never pre-emptively shorten technical figures.

### 4.3 Illustration Sheets — One Generation, Many Composable Slices

Generate compatible transparent **illustrations**, **illustrated icons**, or **decorative lettering** sharing rendering and deck colors on one sheet, then slice via `slice_images.py`. Batch compatible elements (a single element may use `1x1`); split when style, aspect, or detail diverges. **Hard rules**: a sheet is never placed directly in SVG or locked in `spec_lock.md images` (only sliced outputs are placed, `crop=no-crop`); choose separable artwork that stands alone without an unremovable backing surface.

- **Grid & cell ratio**: match sheet `aspect_ratio` and `--grid RxC` to target shapes (`cell_ratio = sheet_ratio * rows / cols` — e.g. `1:1` + `2x2`/`3x3` for badges/icons, wide + `1xN` for tall accents, wide + `Nx1` for wide banners/lettering; `~4:1` narrow band for a lone lettering mark so models do not paint a ghost duplicate line). Center each element in ~65% of its invisible cell with ≥10% empty ground margin on all sides; forbid grid lines, panels, white cards, or frames (state ground rule first AND repeat it last).
- **Ground**: if Path A backend supports native transparency (`scripts/docs/image.md`), set `"background": "transparent"` on the `.png` sheet item and request pure transparent ground/gutters. Otherwise omit `background` and request one flat pure chroma key (`#00FF00`, `#0000FF`, or `#FF0000` whose hue and near-hues are absent from every element — split sheets rather than recoloring or picking a non-primary key), stated before palette/subjects with zero spill or cards.
- **Lettering sheet** (`text_policy: embedded`): quote one exact string per cell, describe glyph-native artistry (stroke, silhouette, material, depth, contour-bound light — no detached scene motifs unless a lockup was approved), and inspect for ghost lines.
- **Slicing & strict isolation**:
  ```bash
  # Native transparent (omit --bg); chroma-key adds --bg "${SHEET_KEY_HEX}"
  python3 "${SKILL_DIR}/scripts/slice_images.py" <project>/images/illus_sheet.png --grid 2x3 \
    --names a,b,c,d,e,f --trim --alpha --strict-alpha
  ```
  `--names` count must equal `rows*cols` (unique across manifest); size sheet so each cell is ≥1.5–2× display size (`1K`/`2K`/`4K`). On `--strict-alpha` failure, use `--inset` only for outer/inter-cell gutter lines (never cutting elements), tune `--tolerance` strictly below measured min element-to-key distance, pad tight `1x1` borders, or enlarge/split and regenerate. Place slices freely as unboxed accents/anchors rather than centered sticker boxes.

### 4.4 Registered Reconstruction Groups and Shared Plates

Used when a foreground subject crosses native titles/panels/shapes while the original scene sits behind it (`#A2-03` in `image-layout-patterns.md`), or under Image to PPTX.

- **Members** (every full-canvas member derived independently from the same canonical source, never from another generated layer, never trimmed, saved `no-crop`): (1) **Clean base** (removable subjects/text inpainted out, original background intact); (2) optional **Midground**; (3) **Subject / Foreground** RGBA layer(s).
- **Shared plate**: batch pairwise padded-bbox-disjoint objects (including shadows) onto one full-canvas plate (extracted per bbox via nested-SVG crop in [`svg-effects.md`](./svg-effects.md) §6.5) or regular-cell plate (sliced via §4.3); overlapping or distinct z-order objects take separate layers. Prefer direct RGBA, else one flat pure chroma key (`#00FF00`/`#0000FF`/`#FF0000`, or `#FF00FF` for multicolor art) sliced `1x1 --alpha` without `--trim` (use `scripts/image_layers.py mono-matte` for single-color logos/wordmarks).

```bash
python3 "${SKILL_DIR}/scripts/image_gen.py" "Remove planned foreground subjects and reconstruct hidden background; preserve exact canvas" \
  --reference-image <project>/images/<source>.png --aspect_ratio <W:H> --image_size <tier> -o <project>/images -f <group>_base
python3 "${SKILL_DIR}/scripts/image_gen.py" "Isolate listed non-overlapping foreground objects at exact original positions on flat #00FF00 matte" \
  --reference-image <project>/images/<source>.png --aspect_ratio <W:H> --image_size <tier> -o <project>/images -f <group>_plate_key
python3 "${SKILL_DIR}/scripts/slice_images.py" <project>/images/<group>_plate_key.png --grid 1x1 --names <group>_plate --alpha --bg "#00FF00"
```

## 5. Global Hard Rules (Append to Every Prompt)

- **5.1 HEX is not text**: *"Color values (HEX codes like #1E3A5F) and color names are rendering guidance only — do NOT display HEX codes, color names, or palette labels as visible text anywhere in the image."*
- **5.2 Human depiction**: match facial detail/realism to the rendering; never fabricate documentary photographs or likenesses of real named people or exact commercial products with AI — source verifiable user or official/editorial web images instead.
- **5.3 Text policy (two-layer ownership)**: Layer 1 (baked `embedded`) owns figure-internal labels (axes, units, schematic nodes, panel markers) and stable decorative lettering; Layer 2 (native `<text>`) owns editable titles, body, bullets, captions, chrome, and data. Decide by **editability**, never pre-judge by script or string length:
  - `none`: *"NO text of any kind anywhere in the image — no letters, numbers, signs, watermarks, labels, or written symbols."*
  - `embedded`: quote exact characters and describe glyph treatment (echo deck typography family when matching; freely style decorative lettering). For non-Latin `embedded` lettering, inspect once purely for exact character match — retry up to 3 times on typo, then fall back to native `<text>`.
- **5.4 No trademarks**: depict no identifiable logos/trademarks unless `Reference` explicitly names a user-owned brand asset.

## 6. Manifest Schema (`project/images/image_prompts.json`)

```json
{
  "project": "{project_name}",
  "generated_at": "{ISO-8601}",
  "deck_rendering": "vector-illustration",
  "color_scheme": {
    "background": "#FFFFFF", "secondary_bg": "#F8F9FA",
    "primary": "#1E3A5F", "accent": "#D4AF37",
    "secondary_accent": "#4A7BB5", "body_text": "#1D2430"
  },
  "items": [
    {
      "filename": "cover_bg.jpg",
      "purpose": "Cover background (Slide 01)",
      "page_role": "hero_page",
      "text_policy": "none",
      "aspect_ratio": "16:9",
      "image_size": "2K",
      "prompt": "{prose paragraph per §4}",
      "alt_text": "Clean geometric cover backdrop",
      "status": "Pending"
    }
  ]
}
```

Required item fields: `filename`, `page_role` (`local|hero_page`), `text_policy` (`none|embedded`), `aspect_ratio` (`W:H` from target placement), `prompt`, `status` (`Pending` → `Generated`/`Failed`/`Needs-Manual`). Optional: `type` (only matching local infographic), `image_size` (`512px|1K|2K|4K`, covering ≥1.5–2× display long edge), `model`, `alt_text`, `slice_grid` + `slice_names` (sheets; `slice_names` is a comma-separated string, not a JSON array), `background` (`"transparent"` only on supported Path A backends), `reference_image` (local basename for reference-guided generation and dependency ordering), and `.gif` with `gif_frames` (`2–16`) plus optional `gif_frame_ms` (no slicing) on supported backends.

## 7. Generation Execution

Resolve active path from `design_spec.md §I` (Guided Mode) or request/`auto` (Quick Mode) — never reopen `result.json` or probe during planning:
- **Path A (`api`, or `auto` with `IMAGE_BACKEND`)**:
  ```bash
  python3 "${SKILL_DIR}/scripts/image_gen.py" --manifest <project_path>/images/image_prompts.json --output <project_path>/images
  ```
  Retries retryable rows atomically; backfill actual pixel dimensions (`analyze_images.py`), never upscale (export handles `--image-sizing`). Ad-hoc single re-rolls use positional `image_gen.py "prompt" --filename ...`.
- **Path B (`host-native`, or `auto` fallback after 2 Path A failures / no `IMAGE_BACKEND`)**: invoke the host's native image tool using `items[].prompt` (batch ~3–4 if parallel), run `image_gen.py --render-md project/images/image_prompts.json` (never `--manifest`), save to `project/images/<filename>`, and mark each item `Generated`. Before switching a sheet from Path A to Path B/Manual, re-apply §4.3 ground rules (`background` removed outside Path A, prompt updated if transparency changed, `--render-md` refreshed).
- **Offline Manual Mode** (only on confirmed/explicit `manual`): set items `Needs-Manual`, hand off filenames + `image_prompts.md` prompts + target paths. Guided Mode draws dashed placeholders and blocks Step 7 export; Quick Mode blocks export until supplied and validated.
- **Guided Mode exhausted automation**: keep items `Failed`, pause once with filenames/prompts/errors, and ask the user to choose one of: (1) repair & retry same path, (2) generate manually (`manual` → `Needs-Manual`), or (3) cancel affected AI/slice rows and revise the Design Spec for native SVG or confirmed non-AI sources and recompile the lock.
- **Quick Mode exhausted automation (no-AI replan)**: never ask or enter Offline Manual — remove affected AI/slice items from manifest/context, carry the job with native SVG/text or non-AI assets, and disclose filename, error, and replacement in the final report.
- **Guardrails**: never mark `Generated` without a real file on disk; never switch a confirmed `api`/`host-native` path automatically (retry once only). Watermarked third-party outputs: `scripts/gemini_watermark_remover.py`.

## 8. Common Issues & Variants

- **Blank `Reference` on an existing AI row**: infer composition from `Purpose` (Cover/Divider/Mood → `hero_page` + D/A; Framework/Process/Comparison/Scene → matching `type` + `local`; Headshot → `local` + B; Big number/quote → `hero_page` + C `embedded`; stop if `Purpose` is also blank).
- **Targeted fixes**: adjust only the responsible sentence (reaffirm rendering paragraph, rebalance deck color roles, strengthen `none` text enumeration, add calm-zone cue, or strip stray lockup motifs on lettering). Re-run by setting `status` back to `Pending` (or add `_v2` filename for variants).

## 9. Forbidden

- Prompts for `web` rows (handled by `image-searcher.md`), tag-soup prompts, globbing subdirectories, mixing renderings or inventing a separate image palette, brand names/HEX in subject prose, embedding editable copy/bullets/data in rasters, or placing images without updating manifest status.
