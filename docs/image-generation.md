# AI Image Generation: Measured Behavior

[English](./image-generation.md) | [Chinese](./zh/image-generation.md)

---

PPT Master generates in-deck images through [`image_gen.py`](../skills/ppt-master/scripts/image_gen.py); configuration, flags, and backend options are documented in [`scripts/docs/image.md`](../skills/ppt-master/scripts/docs/image.md). This page records how OpenAI and Gemini actually behaved when called on their official APIs, so you can pick sizes, quality levels, and prompts with known costs and failure modes.

- **OpenAI**: `gpt-image-2.6-sunburst` (the backend default) / `gpt-image-2.6-flare`, and `gpt-image-2.5-sunburst`. Measured 2026-11-05, 2026-11-08, and 2026-12-09.
- **Gemini**: `gemini-nano-banana-3` (the backend default, `thinking_level=MINIMAL`; measured 2026-12-09), with `gemini-nano-banana-2.1` (`thinking_level=MINIMAL`) and `gemini-3-pro-image` as earlier baselines (measured 2026-11-08, plus 2026-12-09 repeats for `2.1`).

This page reports both single-run measurements and multi-run statistics (means, medians, ranges, and pass counts) recorded on those dates (costs are estimated from the `usage` block × the provider's published price; tiers not individually timed are marked as published specifications). Providers change models and prices; recheck their pricing pages before relying on a figure.

## Pricing mechanics

### OpenAI: billed by output tokens, and tokens follow the short edge

Image output costs $30 per 1M tokens (same unit price for 2.5 and 2.6). The token count depends on size and quality:

| 16:9 size | low | medium | high | xhigh |
|---|---|---|---|---|
| 1280x720 | $0.014 | $0.025 | $0.029 | $0.051 |
| 1536x864 | $0.016 | $0.028 | $0.033 | $0.058 |
| 1920x1088 | $0.019 | $0.035 | $0.040 | $0.071 |
| 2560x1440 | $0.026 | $0.048 | $0.056 | $0.099 |
| 3840x2160 | $0.047 | $0.086 | $0.101 | $0.178 |

(gpt-image-2.6-sunburst; 2.5 produced identical token counts at `high`.)

- At a similar pixel count, tokens scale with the **short edge squared**: 1:1 (1152x1152) cost 1.8× a 16:9 image (1536x864); 3:1 (2016x672) cost 0.6×. Swapping landscape and portrait costs the same.
- Above 720p, tokens grow roughly linearly with the short edge: 3840x2160 has 6.25× the pixels of 1536x864 but ~3.1× the tokens.
- Quality multipliers relative to `high` stayed constant across sizes: low ≈ 0.47×, medium ≈ 0.86×, xhigh ≈ 1.78×.
- `max` is accepted (although error messages only list `low/medium/high/auto`): across four paired 2026-12-09 `gpt-image-2.6-sunburst` prompts (three `1536x864` scenes and one `1536x1536` 3×3 sheet), output tokens scaled `1.00× / ~1.78× / 4.00×` across `high / xhigh / max` (`1,078 / 1,917 / 4,312` at `1536x864`, estimated total `$0.033 / $0.058–0.059 / $0.130` in `26.8–35.5 s / 37.9–45.4 s / 62.4–82.3 s`; `2,511 / 4,464 / 10,044` at `1536x1536`, `$0.076 / $0.135 / $0.302` in `47.0 s / 72.6 s / 116.1 s`), corresponding to `1.75–1.77×` / `3.90–3.97×` total estimated cost and `1.28–1.54×` / `2.24–2.47×` latency relative to `high`. Earlier 2026-11-08 `1024x1024` `Flare max` billed `$0.211` (a 2026-12-09 `1024x1024` `high` run billed `$0.053`).
- At 2.6, `medium` uses 3.3× the tokens of 2.5 `medium` (924 vs 280 at 1536x864); at `high` the two are equal.
- `gpt-image-2.6-flare` billed essentially the same output tokens as Sunburst (within 0–2 tokens across both the 4 paired 2026-12-09 16:9 text-to-image prompts and 12 paired `1280x720` prompts across 6 visual styles at `medium` `$0.025` / `high` `$0.029`, plus `1536x864` `medium` `$0.029` / `high` `$0.033` and `2560x1440` `high` `$0.056`), while returning in `4.7–10.3 s` versus `11.4–36.7 s` for Sunburst (median `3.94×` faster, range `2.65–5.08×` across the 12-pair `1280x720` matrix).
- On the paired `A2` and `A4` prompts, `1280x720 high` (`$0.029`) and `1536x864 medium` (`$0.028`) differed by `$0.0007` (`$0.000690`), trading pixel dimensions against quality tier. On a single 2026-12-09 bilingual architecture prompt (`Q3`, `1536x864`), all three tiers (`high`, `xhigh`, `max`) rendered all labels and all four KPIs (`42ms`, `18.4k tok/s`, `94.6%`, `68%`) with 0 character or number errors.

### Gemini: a fixed price per size tier

`gemini-nano-banana-3` (1K and 2K 16:9 runs measured 2026-12-09 with `thinking_level=MINIMAL`; 4K and 8K from published specifications):

| Tier | 16:9 pixels | Image tokens | Image-only / total cost | Time |
|---|---|---|---|---|
| 1K | 1344x756 | 1120 | $0.034 / $0.037–0.039 | 6.4–7.3 s |
| 2K | 2720x1530 | 1680 | $0.050 / $0.055 | 14.3 s |
| 4K | 5440x3060 | 3780 | $0.113 (published) | — |
| 8K | 10880x6120 | 11340 | $0.340 (published) | — |

- All 14 aspect ratios bill the same image token count per tier (1120 at 1K, 1680 at 2K, 3780 at 4K, 11340 at 8K), at $30 / 1M image output tokens (Batch API is 50% off). `image_gen.py` exposes `1K / 2K / 4K` for this model (not `8K`).
- Default output is JPEG. On `gemini-nano-banana-3`, `background=TRANSPARENT` returns an RGBA PNG directly through `generateContent` (`v1beta`, `google-genai>=3.8.0`); older Gemini models return JPEG only and have no transparent-background option.
- Thinking tokens are billed at $7.50 / 1M (`gemini-nano-banana-3` defaults to `medium`; `image_gen.py` sets `MINIMAL`). Across 2026-12-09 `generateContent` calls: on 1K text-to-image runs (16:9, 1:4, 1:8, and 1:1), `MINIMAL` spent 344–619 thinking tokens ($0.036–0.039 total, 6.4–7.5 s); on 2K text-to-image runs (16:9 and 1:1 transparent), `MINIMAL` spent 399–597 ($0.054–0.055, 13.3–14.3 s); on image-edit runs, `MINIMAL` spent 432–870; on 1K text-to-image runs, `medium` spent 812–1,416 ($0.040–0.044, 8.0–11.0 s), and on image-edit runs `medium` ranged from 471 to 1,794; `HIGH` on 1K/2K text-heavy runs spent 5,760–10,471 ($0.092 at 1K in 32.4 s; $0.094–0.137 at 2K in 42.0–95.7 s, where the rare-character run also emitted 1,086 text output tokens).
- Earlier baseline (2026-11-08, `thinking_level=MINIMAL`): `gemini-nano-banana-2.1` output `1376x768` (1K, 1120 image tokens, $0.036, 7–10 s), `2752x1536` (2K, 1680 image tokens, $0.054, 14–17 s), and `5504x3072` (4K, 3780 image tokens, $0.117, 23–28 s), with all 14 aspect ratios billing 1120 image tokens at 1K; `HIGH` added 900–3100 thinking tokens ($0.046–0.063, 28–38 s). `gemini-3-pro-image` used the same 1120 image tokens at 4× the unit price ($0.137–0.142 per 1K image).

## Size and aspect-ratio constraints

| | OpenAI 2.5 / 2.6 | Gemini nano-banana-3 (and 2.1) |
|---|---|---|
| Ratios | Any W:H up to 3:1; both edges multiples of 16 | 14 fixed values: 1:1, 1:4, 1:8, 2:3, 3:2, 3:4, 4:1, 4:3, 4:5, 5:4, 8:1, 9:16, 16:9, 21:9 |
| Pixel range | 655,360 – 8,294,400 total; long edge ≤ 3840 | `1K / 2K / 4K / 8K` on `nano-banana-3`; `1K / 2K / 4K` on `2.1` (`512` returns HTTP 400 on both) |
| Common trap | `1920x1080` is rejected (1080 is not a multiple of 16); use `1920x1088` | On `nano-banana-3`, direct `generateContent` with `imageSize="1920x1080"` and `aspectRatio` omitted returned `1920x1080` (billed at 2K: 1680 image tokens, $0.054, 12.5 s) |

`image_gen.py` already fits any requested ratio to these rules, so these constraints matter only when calling the APIs directly.

Composition across ratios: OpenAI composed natively at all 11 tested ratios from 1:3 to 3:1. Gemini `nano-banana-2.1` composed natively at 12 of 14; at **1:4 and 1:8 it tiled the same scene vertically** (3 and about 11 copies) instead of one tall picture, while 4:1 and 8:1 were single compositions. On `nano-banana-3` (measured 2026-12-09), both **1:4 (`512x2048`) and 1:8 (`352x2816`) rendered as single continuous vertical scenes** with no tiling.

Flat HEX accuracy (2026-12-09, 3-color geometric prompt targeting `#F8FAFC / #1E3A8A / #F59E0B`): filtering pixels near `#1E3A8A`, taking the per-channel RGB median, and computing L2 distance to `#1E3A8A` gave `3.7` on `nano-banana-3` 1K (`1.4` at `1920x1080`), `7.1` on OpenAI `2.6-sunburst`, `10.7` on `2.6-flare`, and `28.5` on `nano-banana-2.1`.

Resolution: OpenAI `high` / `xhigh` at 3840x2160 contained real added detail at 100% zoom; `low` became visibly mushy at large sizes. Gemini outputs showed no low-quality blur across tested tiers (1K and 2K on `nano-banana-3`; 1K, 2K, and 4K on `2.1`).

## Text inside images

On 2026-11-08, the same prompts were sent to both providers: 12 everyday cases (English slide, Chinese poster title, a 76-character Chinese paragraph, mixed CN/EN KPI cards, a bar chart with values, an 8-step flowchart, brush calligraphy, a 4×4 table, shop signage in a photo, vertical classical text, a whiteboard formula, a newspaper front page) and 10 stress cases (a 320-character two-paragraph text, rare characters, 12 bullets, a 9:16 poster, an 8×5 bilingual table, Traditional Chinese, a CN/EN/JA/KO sign, a 32-number financial table, a 10-node timeline, a tiny footnote). On 2026-12-09, four Chinese cases targeting the previously failing categories were run on `gemini-nano-banana-3` and `gpt-image-2.6-sunburst` (a 106-character / 81-Hanzi short paragraph, a 301-character / 252-Hanzi two-column passage, a 3-column 2K newspaper close-up with ~49–51 px body text, and 13 rare/place-name target characters), with `gpt-image-2.6-flare` also run on the short paragraph and rare-character cases, and `nano-banana-2.1` repeated on the short paragraph.

| Case type | OpenAI (2.6 / 2.5) | Gemini (`nano-banana-2.1`, 2026-11-08) | Gemini (`nano-banana-3`, 2026-12-09) |
|---|---|---|---|
| Titles, labels, bullets, KPI numbers, tables, chart values, multi-script signs | All correct | All correct | — (not re-run as a separate set) |
| Chinese paragraphs (2026-11-08: 76 & 320 chars; 2026-12-09: 106 & 301 chars) | All correct across 2.5, 2.6 Sunburst/Flare, medium/high/xhigh, 1536, 2560, and 3840 widths (2026-12-09: short paragraph Flare `medium` 5.2 s / $0.029, Sunburst `medium` 11.4 s / $0.029; 301-char 2K Sunburst `high` 25.1 s / $0.057, 0 errors) | 4 of 5 paragraph images had one added or dropped character (e.g. an extra 中 in 增长中中位数, a doubled 问 across a line break; 2026-12-09 short-paragraph repeat added 的 in 辅助的驾驶); the 4K version was correct | 0 errors across manual character-by-character checks: short paragraph at 1K `MINIMAL` (7.3 s / $0.039), 1K `HIGH` (32.4 s / $0.092), and 2K `MINIMAL` (14.3 s / $0.055); 301-char (252-Hanzi) two-column passage at 2K `HIGH` (47.1 s / $0.105) |
| Newspaper body text (2026-11-08: ~13 px at 1536, ~30 px at 3840; 2026-12-09: 3-column 2K ~49–51 px) | Coherent, correct Chinese across 2026-11-08 runs (1536 and 3840), and 0 errors in the 2026-12-09 3-column 2K Sunburst `high` close-up (30.7 s / $0.057) | Pseudo-Chinese: real and invented glyphs, sentences that do not read — at 1K, 2K, 4K, with HIGH thinking, and with 3-pro-image | 0 errors and no pseudo-Chinese in the 2026-12-09 3-column 2K `HIGH` close-up (42.0 s / $0.094) |
| Vertical classical poem | 2.6 dropped one comma in 3 of 7 images; 2.5 wrote one wrong character | All correct | — (not re-tested) |
| Rare characters (囹圄, 龃龉, 彧, place names such as 亳州 / 歙县) | 2026-11-08: place names correct; low-frequency single characters had errors (`彧` wrong across tested variants) and some were forced to Traditional forms. 2026-12-09 2K `high`: Sunburst had 3 malformed characters (`囹`, `圄`, `彧`); Flare had 6 (`囹`, `圄`, `龉`, `彧`, `耄`, `耋`) | Place names correct; 囹圄 and 龃龉 wrong in every variant, including 3-pro-image | All 13 target characters exact at 2K `HIGH` (`亳`, `歙`, `阆`, `黟`, `囹`, `圄`, `龃`, `龉`, `彧`, `饕`, `餮`, `耄`, `耋`; 95.7 s / $0.137, 10,471 thinking tokens; one extra space before `的`) |
| Total observed in the 2026-11-08 everyday set (60 OpenAI images) | 1 wrong character, 3 missing commas | — | — |

`medium` and `high` did not differ in text accuracy on OpenAI; they differed in layout polish. On `gemini-nano-banana-3`, `HIGH` thinking was used for the 301-character passage, 3-column 2K newspaper, and 13-character rare-glyph tests (42.0–95.7 s, $0.094–0.137 per image); the 106-character paragraph already had 0 errors at 1K `MINIMAL` (7.3 s, $0.039).

## Transparent backgrounds

Both providers support native RGBA PNG output through `image_gen.py --background transparent` (OpenAI 2.5 / 2.6 Sunburst and Flare; Gemini `gemini-nano-banana-3` via `generateContent` `v1beta` with Python 3.11+ and `google-genai>=3.8.0`, where `image_gen.py` sends `MINIMAL` thinking). Measured 2026-12-09 (`medium` Gemini runs below were direct-API tests):

| Test case | OpenAI 2.6 Sunburst | OpenAI 2.6 Flare | Gemini `nano-banana-3` |
|---|---|---|---|
| 1:1 glass hourglass (`1024x1024`) | 37.2 s / $0.053 (`alpha=0`: 56.6%, `alpha 16–254`: 34.1%) | 8.4 s / $0.053 (`alpha=0`: 64.5%, `alpha 16–254`: 32.5%) | `MINIMAL` (`generateContent`): 7.2 s / $0.036 (`alpha=0`: 69.7%, `alpha 16–254`: 2.3%); Interactions API: 8.3 s / $0.036 (`alpha 16–254`: 3.2%) |
| 1:1 foliage branch (`1024x1024`) | 39.9 s / $0.053 (no visible halo on light or dark backdrops) | — | Direct API `medium`: 9.2 s / $0.042 (no visible halo on light or dark backdrops) |
| 2×2 icon sheet → `slice_images.py --grid 2x2 --trim --alpha --strict-alpha` | `1536x1536`, 32.7 s / $0.076, exit 0 (4 RGBA slices) | — | `2048x2048`, `MINIMAL`: 13.3 s / $0.054, exit 0 (4 RGBA slices); direct API `medium`: 17.6 s / $0.058, exit 0 (4 RGBA slices) |

None of the tested outputs showed visible white halos on light or dark backgrounds. On translucent materials (the glass hourglass), OpenAI retained broad semi-transparent interiors (`33–34%` mid-alpha pixels), whereas `gemini-nano-banana-3` rendered mostly opaque highlights (`2–3%` mid-alpha pixels). At 1:1 1K, `gemini-nano-banana-3` cost 32% less than OpenAI on the `MINIMAL` hourglass ($0.036 vs $0.053; 1120 image + 344 thinking tokens vs 1756 image tokens) and 21% less on the `medium` foliage branch ($0.042 vs $0.053; 1120 image + 1,069 thinking tokens vs 1756 image tokens).

Additional 2026-12-09 OpenAI `2.6` sheet, lettering, and soft-glow slicing measurements (`slice_images.py --trim --alpha --strict-alpha`):

- **Native transparent vs `#00FF00` chroma-key** (`1536x1024`, 2×3 watercolor/glass/shadow sheet, `~$0.042` per sheet / `~$0.007` per cell in both modes): `#00FF00` chroma-key left visible green tint inside semi-transparent teapot steam, glass interiors, and soft underside shadows, whereas native `background=transparent` (`Sunburst` 32.5 s, `Flare` 8.5 s) kept clean alpha on both light and dark backdrops without key spill.
- **Non-square grids and decorative lettering sheets**: `3×3` icons passed 9/9 at both `1536x1536` (`$0.076`, `$0.0085/icon`, `1.40 MB` slices) and `2048x2048` (`$0.108`, `$0.0120/icon`, `2.50 MB` slices; `1536x1536` saved 29% cost and 44% slice bytes; across `high / xhigh / max` on a separate `3×3` `1536x1536` sheet, automatic divider snapping adjusted `1 / 2 / 0` interior dividers). On a `3×1` metallic embossed Chinese calligraphy prompt (`B4`), `1536x768` failed `--strict-alpha` when brushwork crossed row dividers while `1536x1024` passed 3/3 (`$0.042`, 30.3 s); a separate `3×1` running-script Chinese calligraphy sheet at `2016x1344` also passed 3/3 (generated in a 3-item concurrent batch taking 38.5 s total). `3×1` English 3D lettering passed at `1536x768` (`$0.028`, 3/3) and `1×3` vertical accents passed at `1536x1024` (`$0.042`, 3/3).
- **Soft-glow trimming and WebP transport**: `slice_images.py` trims native-alpha sheets using the union of `alpha >= 20` core bounds and a zero-padded 3×3 morphological opening of `alpha >= 6`, preserving feathered halos on glowing subjects (`681x861 → 735x910` on a test lantern; `718x829` on a dark-ground optical beacon with no rectangular cutoff seam on `#08111E`). Across two separate generations from the same prompt (`background=transparent`), direct API `output_format=webp` (`output_compression=90`) returned `230 KB` versus `1,264 KB` for the PNG run (`5.5×` file-size ratio).

## Editing an existing image (change the text, keep the rest)

On 2026-11-08, both providers took a slide or photo plus an instruction such as "change 210 to 260 and 中 to 低, keep everything else". On 2026-12-09, `gemini-nano-banana-3` direct-API mask editing (on a `1280x720` slide image with matching mask), transparent extraction, layer decomposition, and upscaling (on `640x360` slide images) were also tested.

| | OpenAI `/images/edits` | Gemini (image + instruction) |
|---|---|---|
| Correct text changes (2026-11-08) | 16 of 16 (2.6 Sunburst and Flare, 8 cases) | 8 of 8 (`nano-banana-2.1`) |
| Unchanged areas (2026-11-08) | Flat slides: mean pixel difference 1–3 (re-encode noise); photos: 5–8 (subtle full-image re-render, same composition) | `nano-banana-2.1`: not directly comparable (1376-wide JPEG output resized for comparison); one case moved a headline from its original position; one bar was raised only slightly instead of to the new value |
| Cost / time (2026-11-08) | ≈ $0.043 (1296 input image tokens at published $8 / 1M + ~1080 output), 25.7–33.0 s (Flare 9.4–12.1 s) | `nano-banana-2.1`: ≈ $0.038, 9.5–11.2 s (7 of 8 runs; 1 run 23.1 s) |
| Masks | **Blackout reproduced on large replacement boxes**: on 2026-11-08 a mask (alpha 0 = editable) turned the masked area into a solid black rectangle on both 2.5 and 2.6. Re-tested on 2026-12-09 on `2.6-sunburst`: two tight multi-box text-removal masks on `1280x720` slides returned `0.0%` and `0.5%` near-black pixels (`max(R,G,B) < 15`) inside the mask, whereas replaying the exact 2026-11-08 `E09` large-box replacement mask (`1536x864 high`) left `84.8%` of all masked pixels near-black and `63.9%` pure black (source near-black `0.005%`). Not wired in `image_gen.py` | No mask parameter on `2.1`; **supported on `nano-banana-3`** (direct API, not yet wired in `image_gen.py`): lossless PNG binary mask (white > 127 = editable, black ≤ 127 = kept) matching `base_image` dimensions. On a `1280x720` text-removal test, all masked text was removed (unmasked top-left `BeeCG` remained intact): at `medium` thinking, outside-mask mean pixel diff was `0.54` (`p95=2.0`, Interactions PNG, 35.6 s / $0.057) and `1.13` (`p95=4.0`, `generateContent` JPEG, 19.0 s / $0.046); at `MINIMAL` thinking (`generateContent` JPEG, 13.6 s / $0.041), outside-mask mean diff was `1.27` (`p95=3.7`), with faint dark figure and bear-like silhouettes visible inside the large left text-mask region |

In the 2026-11-08 unmasked tests, the requested text changes were correct in all 16 OpenAI runs and all 8 Gemini runs; because the `E09` large-box replay still produced `84.8%` near-black fill on 2026-12-09, `image_gen.py` does not expose OpenAI `mask`. Additional 2026-12-09 OpenAI `2.6` `/images/edits` measurements (direct API unless noted):

- **10-slide text-removal ablation (`2.6-sunburst`, 9 Playwright-rendered slides whose zero-drift ground truth PNGs were rendered with SVG `<text>` hidden + 1 real `640x360` slide, 34 outputs; visual inspection found no unintended readable text residue)**:
  - **`complexity="low"` vs omitted default** (not wired in `image_gen.py`; `2.5` returned HTTP 400 on `/images/generations`): `low` finished faster in **10 of 10 pairs** (`17.12 s` mean vs `26.71 s`, `-35.9%`) at identical billing (`947` output tokens), with lower mean protected-region RGB MAE (`3.178` vs `3.599`, lower on 6/10 pages) and lower mean inpaint-region MAE (`1.642` vs `1.792`, lower on 4/9 ground-truth pages; excluding `S08`, the page with the largest reduction, the other 8 averaged `1.768` vs `1.721`). This batch did not include same-prompt controls on style-transfer or creative edits.
  - **Dual-image red-box markup** (`image[]` sending source + red-box PNG overlay with updated prompt): added `+$0.0077`/page (`+920` input image tokens and `+59` input text tokens) and increased both protected-region MAE (`3.986` vs `3.599`) and inpaint-region MAE (`2.093` vs `1.792`); paired with `complexity="low"` on 4 slides, `markup_low` still scored higher MAE than single-image `cmpx_low` in 4/4 protected-region comparisons and 3/3 ground-truth inpaint comparisons. Four `markup` pages had non-zero red-channel threshold counts (`S02`, `S05`, `S09`, plus `8` pixels on `S10`); on `S02`, `S05`, and `S09`, those hits came from existing orange/burgundy scene elements shifting tone rather than visible red boxes leaking into the output.
- **Transparent registered foreground extraction (`image_layers.py check`, 4 slides, `2.6-sunburst`)**: passing `complexity="low"` moved official registration pass rate from **1/4 to 3/4** (MAE computed at the `1280x720` output resolution over foreground pixels with `alpha >= 200`: `L1` fail → pass, `33.58 → 20.07` [`image_layers.py check` default origin diff was `31.9`], `30.1 → 18.4 s`; `L4` fail → pass, `81.81 → 21.15`, `26.9 → 48.0 s`; `L3` pass → pass at `(0, 0)`, `13.12 → 7.10`, `23.2 → 14.2 s`), while small sparse gears (`L2`) failed under both and expanded bounding-box width from `402` to `847 px` under `low`.
- **Fine edit preservation on `Flare` vs `Sunburst`**: on a `640x360` slide edit (`P4`), `Flare` ran `4×` faster (`7.6 s` vs `30.5 s`) but erased the prompt-protected purple badge plus two other graphic marks (`///` slashes and a white underline) that `Sunburst` preserved.
- **Multi-image `image[]` and swatch references (direct API; `image_gen.py` sends a single `--reference-image`)**: on `M1–M3`, dual-image requests (`1,840` vs `920` input image tokens, `+$0.0073–0.0074`/call) combining a style reference with a monochrome layout wireframe aligned major silhouettes and negative space without leaving wireframe strokes. Separately on `M4`, pairing a style reference with a generated prop reference (`1,944` input image tokens, `$0.045`/call across two new scenes; no same-scene single-reference control) retained the octagonal brass compass's identity. On single-reference cross-slide consistency, a `384x384` style swatch used `576` input image tokens (`-37%` vs `920` for a `1280x720` frame) while maintaining matching brushwork and ground tone.

Additional 2026-12-09 `gemini-nano-banana-3` measurements on two `640x360` slide inputs:

- **Transparent foreground extraction** (`generateContent` at 2K; `image_layers.py check` run with `--occlusion-mask` excluding upper occluders): with `MINIMAL` thinking (matching `image_gen.py --background transparent --reference-image`), both outputs passed at offset `(+0, +0)` with origin pixel diff `4.6` (17.2 s / $0.056; corner logo kept at original scale) on page 1 and `6.8` (27.7 s / $0.059) on page 2. With higher thinking (`medium` on page 1, `high` on page 2), both outputs also passed at `(+0, +0)` with origin pixel diff `14.2` (38.2 s / $0.069; corner logo enlarged by ~2.5× when bundled with the large figure) on page 1 and `8.9` (82.8 s / $0.121) on page 2 (OpenAI `2.6-sunburst` on page 2 also passed at `(+0, +0)`: origin diff `27.1`, 25.3 s / $0.038 at published $8 / 1M image input pricing).
- **One-shot 3-layer decomposition** (direct Interactions API, `background` omitted/`auto`, `high` thinking; not wired in `image_gen.py`): returned 3 full-canvas `2720x1530` PNGs per call (background plate + 2 transparent foreground layers) in 77.2 s / $0.204 (page 1) and 127.7 s / $0.249 (page 2). All four foreground layers passed `image_layers.py check` at `(+0, +0)` with origin diff `4.7–9.3` and preserved the small corner logo's original scale; on page 2, the figure kept straight cut edges where four cards had occluded it.
- **Direct upscaling (`task=UPSCALE`)** (direct API, no text prompt or `aspectRatio`; not wired in `image_gen.py`): upscaling a `640x360` slide returned `1280x720` (`2K` target, 13.9 s / $0.034, 1120 image tokens) and `2560x1440` (`4K` target, 13.4 s / $0.050, 1680 image tokens) with preserved facial and edge geometry. Upscaling a pixelated `66x54` logo to `132x108` (9.3 s / $0.034) altered the logo's shapes (`task=UPSCALE` accepts no text prompt).

## Animated GIF

### OpenAI 2.6: native GIF output

`image_gen.py --gif-frames N [--gif-frame-ms MS]` requests a GIF from `gpt-image-2.6-*` (generation, or animating an existing image with `--reference-image`); see [`scripts/docs/image.md`](../skills/ppt-master/scripts/docs/image.md) for the flags. Measured facts:

- 2–16 frames; `frame_duration_ms` is honored (100–800 ms tested); default 200 ms, `loop=0`. 2.5 models reject GIF.
- The server renders all frames as one sprite sheet and slices it. Grids by frame count: 2–8 frames → 2×4 or 4×2 (always 8 cells), 9 → 3×3, 10–12 → 3×4 / 4×3 / 4×4, 13–16 → 4×4. The sheet must stay within 3840 px per edge and 8,294,400 px total.
- The combined sprite sheet determines image **output** tokens (total estimated cost also includes input tokens), so **whether 8 frames or 9 frames cost less depends on aspect ratio and grid packing** (measured 2026-12-09 on `gpt-image-2.6-sunburst` at `medium`, 8f × 180 ms vs 9f × 160 ms, same 1.44 s duration; 16:9 from the same date's paired reference-image runs, where 8f vs 9f output tokens rose `+40.1%` and total estimated cost rose `+33.6%`, `$0.066` vs `$0.050`):

  | Per-frame size (ratio) | 8 frames output tokens / est. cost | 9 frames output tokens / est. cost | 8f vs 9f output tokens |
  |---|---|---|---|
  | `512x512` (1:1) | `974` / `$0.030` | `2,073` / `$0.063` | `-53.0%` |
  | `768x576` (4:3) | `1,756` / `$0.053` | `2,132` / `$0.064` | `-17.6%` |
  | `432x768` (9:16) | `1,938` / `$0.059` | `1,383` / `$0.042` | `+40.1%` |
  | `768x432` (16:9, with ref image) | `1,938` / `$0.066` | `1,383` / `$0.050` | `+40.1%` |

  For `21:9`, only 9-frame sizes were tested (`896x384` `$0.031`, `1232x528` `$0.047`). At larger 16:9 frames, 9 frames at `1024x576` and 16 frames at `768x432` (both a `3072x1728` sheet) each cost ≈ `$0.06` at `medium`; 9 frames at `1280x720` (`image_gen.py`'s max legal 16:9 frame) billed `2,855` output tokens (`~$0.086–0.094` total estimated cost). Because 2–8 frames always use 8 cells, reducing frame count below 8 does not reduce image output token cost at the same frame size.
- `background=transparent` returns transparent pixels using GIF89a palette transparency (decoded alpha is binary `0 / 255`, unlike RGBA PNG; tested on loading spinners, a rotating 3D astrolabe at `512x512` / `768x768`, and a `960x960` 8-frame relay orb).
- Observed working motions: rotation, spinners, waves, particles, a product turntable (one full 360° turn with consistent details), a static Chinese title under a moving light sweep (text identical in all 9 frames), text-free 4-step pulse flows, step-by-step highlighting with fixed labels, a waving character that stayed on-model, and animating an existing slide (an arrow growing while all text stayed still).
- Text stability across frames (33-call 2026-12-09 multi-subject matrix, 294 decoded frames; 0-based frame index, `f0` = first frame): larger frame sizes did not guarantee text fidelity inside animated GIFs. On an animated bar chart (`G1`), `1280x720 medium` omitted the bar-end `"10"` on all 9 frames, whereas `1024x576 medium` Sunburst and `768x432 high` Flare retained `"10"` on all 9 frames (and `768x432 high` / `1024x576 high` Sunburst completed `"10"` from `f6`, the 7th frame, onward). On dense small Chinese copy (`G2` watch gears at `1280x720 medium`), `"轴"` in `"轴心伸出"` stayed legible through `f3` and showed a `扌`-radical glyph distortion on `f4`, `f5`, `f7`, and `f8` (recovering on `f6`). Keeping animated GIFs text-free and placing crisp text as native PPT elements avoids frame-to-frame glyph drift.
- Failed: a 2-frame discrete state change (a traffic light dimmed the red lamp but never lit the green one).
- Quality and `Flare`: `low` made shapes wobble between frames on the earlier 2026-11-08 gear test; `high` billed `16.8%–21.1%` more output tokens than `medium` on same-size paired runs (on the `768x432` 9-frame fan animation, switching `medium → high` removed a blur spot under `"How"` and lowered left-36% max drift from `f0` from `11.91` to `8.73`; `1280x720 medium` measured `13.42`). Across the 6 paired `D1` GIF runs (plus a separate Round-1 `E2/E6` pair), `Flare` had identical output tokens and estimated total cost while finishing in roughly half the time of Sunburst: on `G1` (`768x432 high`) it retained `"10"` across all 9 frames and on `G4` it lit each of the 4 nodes in sequence, whereas on `G3` (`1024x576 medium`) top-18% mean diff vs source was `14.30` (Sunburst `8.11`) and the footer mutated from `FEB 1977` (`f0`) to `FEB 1997` (`f8`), on `G5` (`768x768 medium`) full-frame adjacent-frame mean diff was `19.72` (Sunburst `10.94`) with visible metallic rim flicker, and on the 2026-11-08 waving character it left a ghosted hand.

### Gemini: no GIF output

Gemini (including `gemini-nano-banana-3`) returns still images only. In 2026-11-08 tests on `gemini-nano-banana-2.1`, asking for a 3×3 sprite sheet and slicing it locally did not produce usable animation: the gear's nine cells were nearly identical, and the bar-chart cells were unequal in size, so equal slicing mixed neighboring cells into each frame (sprite-sheet slicing was not re-tested on `nano-banana-3`).

## SVG output (not used by the pipeline)

- **OpenAI 2.6**: `output_format=svg` works only with the undocumented field `svg: {"model": "<text model>"}` and `n=1`; it is text → SVG only (edits reject SVG, so an existing image cannot be converted). Each SVG cost about $0.06–0.09 (image step plus the text model writing the SVG, which `usage` does not report).
- **Gemini `nano-banana-3` (`task="svg_layering"` on Interactions API / `SVG_LAYERING` on `generateContent`, measured 2026-12-09 via Interactions API at `medium` thinking)**: single-turn direct API returning an `image/svg+xml` payload plus a flattened PNG preview (billed at $7.50 / 1M text/SVG/thinking tokens plus $30 / 1M for embedded raster layers). A text → 3-column Chinese diagram returned pure vector SVG (41.3 s, $0.053, 14 `<text>` elements: all 11 prompted Chinese labels accurate plus 3 model-added English `STAGE` labels) and failed `svg_quality_checker.py --canonical-authoring --stage final` with 13 errors (`<style>`, `class`, `@import`, `text-rendering`, `<g clip-path>`, multi-primitive `<filter>`, out-of-circle `<radialGradient>`). An image → layered SVG run on a `640x360` cover slide (output `1280x720` `viewBox` and preview, 72.5 s, $0.167, two 2K embedded PNGs + 8 `<text>` elements covering all 7 prompted strings plus the `BeeCG` wordmark; foreground layer origin diff `4.1` at `(+0, +0)`) failed the same checker with 5 errors (`<style>`, `id` with `<style>`, `@import`, `text-rendering`, `patternTransform`).

PPT Master does not call either provider's SVG output; bring your own SVG through the icon library if you need vector art.

## Raw material

Scripts, per-request logs, every generated image, and comparison sheets for these measurements live outside the repository in the maintainer's project workspace; the facts above are the distilled result.
