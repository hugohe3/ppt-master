> See [`strategist.md`](./strategist.md) for the core role and load trigger.

# Strategist Image Planning

Always-on Stage-2 rendering-candidate extension plus post-confirmation `design_spec.md §VIII` resource planning.

**Trigger**: load before every fresh Stage-2 direction set. Author the three `image_strategy` candidates (§2) from [`image-renderings/_index.md`](./image-renderings/_index.md) regardless of `recommend.image_usage`. Confirmed non-`none` activates §§1 & 3; confirmed `none` stops after §2.

**Contract — what this module writes**: one `image_strategy` per Stage-2 direction; §VIII rows only for planned images (`Filename` with `.jpg` opaque / `.png` alpha or key / `.gif` animated per [`image-base.md`](./image-base.md) §1, `Dimensions`, `Ratio`, `Purpose`, `Type`, optional `Image pattern`, `Crop Policy`, `Acquire Via` ∈ `{ai, web, user, placeholder, slice}`, `Status` per [`svg-image-embedding.md`](./svg-image-embedding.md), `Reference`, conditional `text_policy` / `page_role`); each placed row projects to `spec_lock.md images` as `<path> | source=<Acquire Via> | crop=<adaptive|no-crop>` (omit unplaced `Source` / `Illustration Sheet` parents; `Image pattern` never enters the lock). Keep unavailable required assets `Pending` / `Needs-Manual` — never delete or reclassify.

## 1. Proposed and Confirmed Image Plan

Run inside [`strategist.md`](./strategist.md)'s one-pass resource-need scan (`plan-core.md` §5): confirmed sources are the acquisition boundary; explicit `image_notes` assets/roles remain required; never reopen resource need or materialize files here.

- **Provided assets** — Start with captions, `image_notes`, and `analysis/image_analysis.csv`. On photo-led decks with vision, inspect a contact sheet or key candidates once for subjects, focal zones, and quiet space; without vision, rely on captions and verified metadata. When photographic mood serves the arc, representative photos may also appear on covers, section dividers, and closing pages. Omit unused optional assets and never infer unstated facts from pixels.
- **Illustration families, illustrated icons & decorative lettering** (confirmed `ai`): use the style's `Illus.` propensity (`core` / `supportive` / `sparse`) to tune recurrence without restricting scale or page types. Batch compatible transparent illustrations, illustrated-icon cues (`Type: Illustrated icon`, `Crop Policy: no-crop`), or exact-string decorative lettering (`text_policy: embedded`, paired with a separate native title where searchable/outline text matters) as one unplaced `ai` `Illustration Sheet` parent plus placed `slice` child rows ([`image-generator.md`](./image-generator.md) §§4.3, 5.3). Illustrated-icon slices live in `images/`, never `icons/`. Selecting zero lettering/illustrated icons is valid.
- **Preparation** — Follow [`plan-core.md`](./plan-core.md) §5.1. Whenever native SVG cannot supply pixel blur, brightness/contrast lift, desaturation/grayscale, brand-palette duotone, or downscaling, plan a `prepared derivative` via `image_treat.py` (`--brightness`, `--contrast`, `--desaturate`, `--grayscale`, `--duotone`, `--blur`, `--fit`) before Executor, and reserve any source texture needed for editable picture-filled text (`data-pptx-text-image-fill`).
- **Registration** — For independently placed subjects crossing native content, plan a clean full-canvas base and the necessary `no-crop` RGBA layers or a shared plate with disjoint padded bounds ([`image-generator.md`](./image-generator.md) §4.4, `#A2-03`).

## 2. AI Image Strategy — Always Propose Three; Lock Only for Confirmed `ai`

Project one `image_strategy` into each Stage-2 direction using [`image-renderings/_index.md`](./image-renderings/_index.md) as the sole basis selector: freeze each direction's exact reference IDs, read once only the deduplicated sibling files, and write `name`, `rendering: custom`, `visual`, `mood` (with a real-world analogy), and non-empty `behavior` in the confirmed UI language. Inherit the direction's deck HEX roles (never write a second image palette). Lock `image_rendering_behavior` (and `image_rendering_references` only when catalog bases are used) only when `ai` is confirmed.

List proposed full-bleed/image-led hero pages in Stage-2 `image_notes`; mark only confirmed hero pages `page_role: hero_page` (default `local`). Reserve `text_policy: embedded` for stable diagram-internal labels or decorative lettering; titles, data, and prose stay native SVG. Keep paper-figure prompt depth per `image-generator.md` §4.2.

## 3. Image Resource List (§VIII)

- **Prepared derivatives**: keep the canonical row and add a deterministic child `.png` (or `.jpg` for an opaque photographic derivative such as `--fit`) with `Reference: Derived from <bare filename>; treatment=<operation>;`. If the original never appears on a slide, mark it `Type: Source` (unplaced, excluded from lock, ≥1 derived child required; [`image-base.md`](./image-base.md) §§1–2).
- **References**: AI rows state subject + intent + composition (do not repeat locked rendering or HEX); web rows state exact subject, mood, focal/quiet zone, and crop safety (Image_Searcher derives a separate short provider query). Put stable composition needs (subject/quiet zones, seam/overlap, approximate share) in `Reference` or §IX `Images`.
- **Prepared-user fast path**: for imported/supplied `provided` assets, use the exact basename, derive `Dimensions`/`Ratio` from EXIF-corrected `Width`/`Height`/`AspectRatio` in `analysis/image_analysis.csv` (not `SourceDisplayRatio`), set `Acquire Via: user` and `Status: Existing`, use `Reference` to state grounded subject facts, integrity needs, and—where verified—visual evidence or focal zones (rather than a generic column-box label), and register any supplied licence terms in `image_sources.json` (`image-base.md` §4).
- **Image pattern & sizing** — Optionally note the image's visual-role hint as a non-binding Reference without pre-locking rectangular slots; declare any needed pixel derivative or registered layer here before Step 5 (`plan-core.md` §5.1). Derive `Dimensions`/`Ratio` from its intended region on the confirmed canvas.
- **Crop policy & `text_policy`** — Project the crop policy resolved under [`plan-core.md`](./plan-core.md) §5.1 (`no-crop` or `adaptive`) into §VIII, and set `text_policy` per AI row under [`image-generator.md`](./image-generator.md) §5.3.
