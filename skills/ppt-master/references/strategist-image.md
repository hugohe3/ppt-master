> See [`strategist.md`](./strategist.md) for the core role and load trigger.

# Strategist Image Planning

Always-on Stage-2 rendering-candidate extension plus post-confirmation `design_spec.md §VIII` resource planning.

**Trigger**: load before every fresh Stage-2 direction set. Author the three `image_strategy` candidates (§2) from [`image-renderings/_index.md`](./image-renderings/_index.md) regardless of `recommend.image_usage`. Confirmed non-`none` activates §§1 & 3; confirmed `none` stops after §2.

**Contract — what this module writes**: one `image_strategy` per Stage-2 direction; §VIII rows only for planned images (`Filename` with `.jpg` opaque / `.png` alpha or key per [`image-base.md`](./image-base.md) §1, `Dimensions`, `Ratio`, `Purpose`, `Type`, optional `Image pattern`, `Crop Policy`, `Acquire Via` ∈ `{ai, web, user, placeholder, slice}`, `Status` per [`svg-image-embedding.md`](./svg-image-embedding.md), `Reference`, conditional `text_policy` / `page_role`); each placed row projects to `spec_lock.md images` as `<path> | source=<Acquire Via> | crop=<adaptive|no-crop>` (omit unplaced `Source` / `Illustration Sheet` parents; `Image pattern` never enters the lock). Keep unavailable required assets `Pending` / `Needs-Manual` — never delete or reclassify.

## 1. Proposed and Confirmed Image Plan

Run inside [`strategist.md`](./strategist.md)'s one-pass resource-need scan (`plan-core.md` §5): confirmed sources are the acquisition boundary; explicit `image_notes` assets/roles remain required; never reopen resource need or materialize files here.

- **Visual grounding of provided assets**: start from source captions, `image_notes`, and `analysis/image_analysis.csv`; on photo-led decks, inspect one contact sheet or key candidate photos once to judge real focal zones, negative space, and shaping potential (never infer unstated facts from pixels; omit unused optional assets). Representative photos may also be reused on covers, section dividers, and closing pages — as clean panoramic/split plates or treated atmospheric backdrops — whenever photographic mood serves the arc better than bare geometry.
- **Illustration families, illustrated icons & decorative lettering** (confirmed `ai`): use the style's `Illus.` propensity (`core` / `supportive` / `sparse`) to tune recurrence without restricting scale or page types. Batch compatible transparent illustrations, illustrated-icon cues (`Type: Illustrated icon`, `Crop Policy: no-crop`), or exact-string decorative lettering (`text_policy: embedded`, paired with a separate native title where searchable/outline text matters) as one unplaced `ai` `Illustration Sheet` parent plus placed `slice` child rows ([`image-generator.md`](./image-generator.md) §§4.3, 5.3). Illustrated-icon slices live in `images/`, never `icons/`. Selecting zero lettering/illustrated icons is valid.
- **Image treatment path**: per image choose `none`, `native` (SVG clip/crop/opacity/scrim/shadow), or `prepared derivative` (pixel blur/tone via `image_treat.py` — especially effective for misted, duotone, or darkplate cover/divider/closing backdrops and monochrome/desaturated historical or Before/After contrasts — or registered RGBA cutout layers `#A2-03` whenever a subject crosses native text/panels: clean full-canvas base + minimum `no-crop` RGBA layers or padded-bbox-disjoint shared plate under `image-generator.md` §4.4).

## 2. AI Image Strategy — Always Propose Three; Lock Only for Confirmed `ai`

Project one `image_strategy` into each Stage-2 direction using [`image-renderings/_index.md`](./image-renderings/_index.md) as the sole basis selector: freeze each direction's exact reference IDs, read once only the deduplicated sibling files, and write `name`, `rendering: custom`, `visual`, `mood` (with a real-world analogy), and non-empty `behavior` in the confirmed UI language. Inherit the direction's deck HEX roles (never write a second image palette). Lock `image_rendering_behavior` (and `image_rendering_references` only when catalog bases are used) only when `ai` is confirmed.

List proposed full-bleed/image-led hero pages in Stage-2 `image_notes`; mark only confirmed hero pages `page_role: hero_page` (default `local`). Reserve `text_policy: embedded` for stable diagram-internal labels or decorative lettering; titles, data, and prose stay native SVG. Keep paper-figure prompt depth per `image-generator.md` §4.2.

## 3. Image Resource List (§VIII)

- **Prepared derivatives**: keep the canonical row and add a deterministic child `.png` with `Reference: Derived from <bare filename>; treatment=<operation>;`. If the original never appears on a slide, mark it `Type: Source` (unplaced, excluded from lock, ≥1 derived child required; [`image-base.md`](./image-base.md) §§1–2).
- **References**: AI rows state subject + intent + composition (do not repeat locked rendering or HEX); web rows state exact subject, mood, focal/quiet zone, and crop safety (Image_Searcher derives a separate short provider query). Put stable composition needs (subject/quiet zones, seam/overlap, approximate share) in `Reference` or §IX `Images`.
- **Prepared-user fast path**: for imported/supplied `provided` assets, use the exact basename, derive `Dimensions`/`Ratio` from EXIF-corrected `Width`/`Height`/`AspectRatio` in `analysis/image_analysis.csv` (not `SourceDisplayRatio`), set `Acquire Via: user` and `Status: Existing`, and register any supplied licence terms in `image_sources.json` (`image-base.md` §4).
- **Image pattern & sizing**: optional concise hint in plain words (e.g. full-bleed split, arched clip, circular medallion, diagonal wedge, or blank); Executor adjusts freely. Derive `Dimensions`/`Ratio` from the intended region on the confirmed canvas.
- **Crop policy**: `no-crop` whenever cropping could cut required pixels, labels, evidence, logos, screenshots, or edge content (forbids `clip-path` and nested-`<svg>` crop on every instance); otherwise `adaptive` (allows complete display, focal-safe crop, or shaped `<clipPath>`). Judge `text_policy` per AI row under `image-generator.md` §5.3. Step 5 dispatches pending `ai`/`slice` to Image_Generator and `web` to Image_Searcher.
