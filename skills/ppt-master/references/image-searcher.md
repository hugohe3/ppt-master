> See [`image-base.md`](./image-base.md) for the common framework. Technical SVG/PPT constraints are in [`shared-standards-core.md`](./shared-standards-core.md).

# Image_Searcher Reference Manual

Role definition for the **web image acquisition path**: translate the resource owner's intent into keyword queries, search openly-licensed providers, download one license-cleared image into `project/images/`, and record provenance and license in `image_sources.json`.

**Trigger**: the Advanced Mode resource list contains `Acquire Via: web`, or Standard Mode has resolved a required web image in active context.

---

## 1. License Tier Discipline

Every provider-sourced image lands in one of two tiers; everything else is rejected. `manual` exists only for a directly selected `--from-url` replacement or an adopted-page package image — never for a provider result with an unknown license. Downstream consumers read `license_tier` alone and never interpret raw license strings.

| Tier | Licenses | On-slide attribution |
|---|---|---|
| `no-attribution` | CC0, Public Domain, Pexels License, Pixabay Content License | None |
| `attribution-required` | CC BY, CC BY-SA, publisher terms that require a source credit | Inline credit `<text>` on the slide (the CC token only for a CC licence) |
| `manual` | Directly selected URL or adopted-page image, license unverified | None — rights and any credit are the user's responsibility |

**Forbidden — auto-rejected**: CC BY-NC, CC BY-NC-SA, CC BY-ND, CC BY-NC-ND, All Rights Reserved, unknown or missing license.

---

## 2. Search Strategy

Quality first across all allowed tiers — never prefer CC0 over a better CC BY image; the manifest's `license_tier` lets Executor add credit only when needed. `--strict-no-attribution` (CC0 / PD / Pexels / Pixabay only) is opt-in for decks that cannot carry any on-slide credit. Multimodal Generate evaluates ranked thumbnail sheets visually; non-visual runs apply strict metadata gating.

---

## 3. Providers

| Provider | Config | Strength |
|---|---|---|
| Pexels | `PEXELS_API_KEY` (free, [signup](https://www.pexels.com/api/)) | modern stock photography, people, workplace, lifestyle |
| Pixabay | `PIXABAY_API_KEY` (free, [signup](https://pixabay.com/api/docs/)) | broad coverage including illustrations; its API serves at most a 1280 px long edge, so prefer Wikimedia or Pexels for full-bleed heroes |
| Openverse | zero-config | fallback aggregator: Wikimedia + Flickr + museums + rawpixel |
| Wikimedia Commons | zero-config | educational, scientific, geographic, historical; pin `provider: wikimedia` for murals, manuscripts, artworks, and museum objects, which stock providers tag with tourist snapshots |

Default chain: `pexels` → `pixabay` (each when keyed) → `openverse` → `wikimedia`; a keyed provider without a key is silently skipped. Configure Pexels or Pixabay when stock coverage serves the brief; their absence is never a failure.

---

## 4. Intent → Query Translation

| Layer | Owner and grammar |
|---|---|
| Advanced Mode `design_spec.md §VIII Reference` / Standard Mode active `Reference` | The owner's complete visual intent — exact subject, view/mood, focal or quiet region, crop safety, positive quality cues — fixed for the run and never rewritten by this role |
| `image_queries.json.items[].query` / positional query | This role's concrete entity keyword string: the shortest phrase that preserves identity, keeping exact multi-word names and disambiguators even beyond four words; no mood, quality, composition, HEX, or negative wording |

Web APIs match metadata, not intent: providers try each explicit query, then progressively simplified four/three/two/one-word variants, so keep a concise primary `query` plus `query_variants` for materially different official translations, spellings, aliases, or Chinese names (never cosmetic word-order changes); for Chinese landmarks pair the Wikimedia Chinese name with compact English identity terms. Follow the §5 replacement ladder. Never loosen `required_terms`, the license policy, or the intent to manufacture a match.

**Hard rule — `required_terms` for exact entities** (landmarks, people, companies, products, venues, named artworks and institutions): write them with the query — one group per identity anchor, `|` for aliases, e.g. `["Chongqing|重庆", "Jiefangbei|解放碑|Liberation Monument"]`. Never loosen them to category words (`canyon`, `stone pillar`, `ancient town`, `bridge`, `temple`); those belong in the query, and a small or local attraction that neither metadata nor visual verification can confirm ends in `Needs-Manual` or a user `--from-url`, never a plausible image of the wrong place. Never use them for generic mood rows ("modern city skyline", "team collaboration"). **Forbidden — negative words** (`not tourist snapshot`, `no amateur photo`): keyword APIs search them literally.

| §VIII Reference (intent) | Provider query |
|---|---|
| "Offshore wind farm at dusk, aerial view, quiet sky on the left for safe crop" | `offshore wind farm` |
| "Diverse engineering team around a laptop, modern office, natural light" | `engineering team laptop` |
| "Chongqing Jiefangbei monument, full structure visible, landscape frame" | `Chongqing Jiefangbei monument` |

---

## 5. Running `image_search.py`

```bash
python3 "${SKILL_DIR}/scripts/image_search.py" "<query>" --filename <name>.jpg --slide <slide_id> \
  --orientation landscape --purpose background -o <project_path>/images
```

Every flag, its default, and its exact behavior: [`image.md`](../scripts/docs/image.md) § `image_search.py`.

**Batch mode (≥2 web rows) — preferred**: write every row into `image_queries.json` and run one concurrent batch (the web sister of `image_gen.py --manifest`); add `--save-candidates` whenever the agent can inspect images:

```bash
python3 "${SKILL_DIR}/scripts/image_search.py" --batch <project_path>/images/image_queries.json -o <project_path>/images --save-candidates
```

```json
{ "items": [ {
  "filename": "jiefangbei.jpg",
  "query": "Jiefangbei Chongqing downtown monument",
  "query_variants": ["Chongqing Liberation Monument", "重庆 解放碑"],
  "slide": "03_landmark", "purpose": "exact landmark photo", "orientation": "landscape",
  "required_terms": ["Chongqing", "Jiefangbei|Liberation Monument"],
  "status": "Pending"
} ] }
```

Required per item: `filename`, `query`, `status`; optional: `query_variants`, `candidate_page`, `slide`, `purpose`, `orientation`, `provider`, `strict_no_attribution`, `min_width`, `min_height`, `required_terms`. The runner revalidates `Sourced` rows, searches every `Pending` / `Failed` row concurrently, writes `Needs-Selection` with paging fields in thumbnail mode, and saves status after each completion; ranking orders provider metadata, never pixels, and is not a taste engine — exact runner and ranking behavior: [`image.md`](../scripts/docs/image.md).

**Suitability review** — a top hit is downloadable and token-relevant, not visually suitable (the reviewer receives only the locked row intent plus candidate sidecars/sheets, never the full planning or acquisition context):

- **With vision**: `--save-candidates` saves up to 8 ranked previews under `candidates/<stem>/review/` and a sheet. Run [`web-image-review.md`](../workflows/stages/web-image-review.md) with one isolated reviewer for the batch when available, otherwise locally. Only the image owner promotes the winner. On `no-pass` follow the replacement ladder below. Never promote the least-bad candidate.
- **Exact entities with vision**: `required_terms` gates metadata; when metadata evidence is partial, candidate mode may flag `visual-verification-required` — confirm subject, focus, and crop visually in [`web-image-review.md`](../workflows/stages/web-image-review.md) (matching `Ground Fissure` can return an unrelated station named Yunlong).
- **Without vision**: omit `--save-candidates`; the tool excludes near matches, downloads only the first candidate passing every strict metadata, license, and dimension gate, and records `selection_method: metadata-ranked` — never described as visual confirmation. With no strict candidate, or an intent that needs a viewpoint, crop, expression, or fine identity metadata cannot establish, mark `Needs-Manual`; Standard Mode opens no interaction.

**Replacement ladder** — Stop after one successful promotion per row.

1. With vision, promote one passing thumbnail. On `no-pass`, advance only for `next-page` with `has_more_candidates` when on-subject hits failed framing, crop or quality (page 2 starts at `candidate_09`; in batch mode, never pass global `--candidate-page N` for one row because it advances every `Needs-Selection` row — instead set `candidate_page = next_candidate_page` and `status = Pending` on the target row only, then re-run batch `--save-candidates` without `--candidate-page`). Off-subject sheets stop immediately as `pool-exhausted`. Cap each pool at **2 ranked pages** (top 16 hits), or **3** (top 24) for local review or a reusable reviewer.
2. At the cap or pool exhaustion, revise the query or provider using materially different identity, translation, alias, viewpoint or disambiguation terms (in batch mode reset only the target row to `candidate_page = 1` and `status = Pending` before re-running without global `--candidate-page`). Limit each row to **2 search pools** including the first.
3. With vision, if search fails and an adopted `source_url` exists, fetch just one as a Markdown + companion-image package under [`topic-research`](../workflows/stages/topic-research.md) § Hand-off. Copy one passing image into `images/` and reconcile the row and `image_sources.json` from its `image_manifest.json` entry with `license_tier: manual`. Never auto-expand facts URLs or promote the whole package.
4. For authoritative primary-source/museum/archive originals located via host web search or user-supplied links, run `python3 "${SKILL_DIR}/scripts/image_search.py" --from-url <image-url> --filename <name>.jpg -o <project_path>/images [--referer <page-url>] [--source-page <page-url>] [--attribution "<credit>"] [--archival]` (Standard Mode requires an already supplied or directly verified public URL). This validates the public host, updates the image and `image_sources.json` (`manual`) only; validate the file and reconcile `image_queries.json` and the roster to `Sourced` before export ([`executor-web-image.md`](./executor-web-image.md) §1).
5. Otherwise mark `Needs-Manual` without acquisition-time interaction ([`image-base.md`](./image-base.md) §3). Advanced Mode may continue to Step 6 with a placeholder. Standard Mode blocks direct export for required images.

**Standalone thumbnail selection**: single-row search accepts `--save-candidates`, `--candidate-page N`, and `--promote candidate_XX.jpg [--batch <queries.json>]` (previews land in `images/candidates/<stem>/review/` leaving target and manifest untouched until promotion).

---

## 6. Manifest (`image_sources.json`)

Each successful download appends or replaces one entry keyed on `filename` (written atomically; an unreadable existing manifest blocks the write). `license_tier` drives Executor's attribution, `attribution_text` is the canonical credit source, `width` / `height` are measured from the saved file, and `selection_method` records `visual-thumbnail` or `metadata-ranked`. Complete field list and example: [`image.md`](../scripts/docs/image.md).

---

## 7. On-Slide Attribution Contract

For `license_tier: attribution-required`, every slide using the asset carries a visible, readable credit bound unambiguously to it, preserving author, source/provider, and — for a CC licence — the CC BY / CC BY-SA fact from `attribution_text`. Position, size, color, per-image vs combined layout, and contrast scrim belong to the page.

---

## 8. Failure Handling & Handoff

Extends [`image-base.md`](./image-base.md) §3 through the §5 replacement ladder (exhausted candidates → `Needs-Manual`; provider/network failures → retryable `Failed`; failed promoted original → `Needs-Selection`; exit codes in [`image.md`](../scripts/docs/image.md)). Never rewrite locked §VIII `Reference` after search; record actual details in `image_sources.json` (Executor enforces `license_tier` per §1 and §7; `svg_quality_checker.py` verifies author on `attribution-required` images and requires the CC license token in the same visible text block for CC licenses, while non-CC license terms and provider/source fidelity remain editorial checks).

## 9. Task Completion Checkpoint

Beyond [`image-base.md`](./image-base.md) §4, verify each required web row is `Sourced` (original at `project/images/<filename>` — provider picks via winning vision selection or strict `metadata-ranked` without vision, or `manual` via adopted-page fallback / `--from-url`) or `Needs-Manual` with a reason (never `Needs-Selection`), and for every `Sourced` row confirm valid `license_tier`, non-empty `attribution_text` (except `manual`), required SVG credits, and any `metadata_dimensions` warnings surfaced.
