> See [`image-base.md`](./image-base.md) for the common framework. Technical SVG/PPT constraints are in [`shared-standards-core.md`](./shared-standards-core.md).

# Image_Searcher Reference Manual

Translate the resource owner's intent into queries, select a provider image or public original, and record its provenance and license in `image_sources.json`.

**Trigger**: the Guided Mode resource list contains `Acquire Via: web`, or Quick Mode has resolved a required web image in active context.

---

## 1. License Tier Discipline

Provider results and explicitly licensed URLs must qualify for one of the first two tiers. Downstream consumers use `license_tier` without reinterpreting raw terms.

| Tier | Licenses | On-slide attribution |
|---|---|---|
| `no-attribution` | CC0, Public Domain, Pexels License, Pixabay Content License | None |
| `attribution-required` | CC BY, CC BY-SA, publisher terms that require a source credit | Inline credit `<text>` on the slide (the CC token only for a CC licence) |
| `manual` | Directly selected URL or adopted-page image, license unverified | None — rights and any credit are the user's responsibility |

**Forbidden** — CC BY-NC, CC BY-NC-SA, CC BY-ND, CC BY-NC-ND, All Rights Reserved, unknown explicit terms or missing provider licenses. Never retry rejected terms as `manual`.

---

## 2. Search Strategy

Use `--batch` for moods, stock, generic scenes/people, and landscapes. For named real people, Chinese landmarks, contemporary buildings, companies, exact products, current events, and museum objects, pin `wikimedia` or try one bounded host web search and one authoritative page per subject if available — never fall back to AI fabrication for documentary real people or products. Add aliases to `query_variants`.

Verify identity and open terms before one `--from-url --batch` attempt (`--license`, `--author`, `--license-url`). Unverified, blocked or failed → providers.

**Default** — Choose quality across allowed tiers. Never prefer CC0 over a better CC BY image.

---

## 3. Providers

| Provider | Config | Strength |
|---|---|---|
| Pexels | `PEXELS_API_KEY` (free, [signup](https://www.pexels.com/api/)) | modern stock photography, people, workplace, lifestyle |
| Pixabay | `PIXABAY_API_KEY` (free, [signup](https://pixabay.com/api/docs/)) | broad coverage including illustrations; its API serves at most a 1280 px long edge, so prefer Wikimedia or Pexels for full-bleed heroes |
| Openverse | zero-config | fallback aggregator: Wikimedia + Flickr + museums + rawpixel |
| Wikimedia Commons | zero-config | educational, scientific, geographic, historical. Consider `provider: wikimedia` for murals, manuscripts, artworks and museum objects often confused with tourist snapshots |

Default chain: `pexels` → `pixabay` (each when keyed) → `openverse` → `wikimedia`; a keyed provider without a key is silently skipped. Configure Pexels or Pixabay when stock coverage serves the brief; their absence is never a failure.

---

## 4. Intent → Query Translation

| Layer | Owner and grammar |
|---|---|
| Guided Mode `design_spec.md §VIII Reference` / Quick Mode active `Reference` | The owner's complete visual intent — exact subject, view/mood, focal or quiet region, crop safety, positive quality cues — fixed for the run and never rewritten by this role |
| `image_queries.json.items[].query` / positional query | This role's concrete entity keyword string: the shortest phrase that preserves identity, keeping exact multi-word names and disambiguators even beyond four words; no mood, quality, composition, HEX, or negative wording |

Web APIs match metadata, not intent: providers try each explicit query, then progressively simplified four/three/two/one-word variants, so keep a concise primary `query` plus `query_variants` for materially different official translations, spellings, aliases, or Chinese names (never cosmetic word-order changes); for Chinese landmarks pair the Wikimedia Chinese name with compact English identity terms. Follow the §5 replacement ladder. Never loosen `required_terms`, the license policy, or the intent to manufacture a match.

**Hard rule — `required_terms` for exact entities** (landmarks, people, companies, products, venues, named artworks and institutions): write them with the query — one group per identity anchor, `|` for aliases, e.g. `["Chongqing|Chungking", "Jiefangbei|Liberation Monument"]`. Never loosen them to category words (`canyon`, `stone pillar`, `ancient town`, `bridge`, `temple`); those belong in the query, and a small or local attraction that neither metadata nor visual verification can confirm ends in `Needs-Manual` or a user `--from-url`, never a plausible image of the wrong place. Never use them for generic mood rows ("modern city skyline", "team collaboration"). **Forbidden — negative words** (`not tourist snapshot`, `no amateur photo`): keyword APIs search them literally.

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

**License filter** — For decks that cannot carry credits, opt into `--strict-no-attribution` throughout. Only `no-attribution` qualifies. Skip all `manual` sources, including companion images.

**Direct originals (§2 or fallback)** — Quick Mode accepts only supplied or directly verified public URLs. Check every `required_terms` group and the requested view visually when possible. Without vision, require conclusive source metadata. Record the source page and its image-specific terms. Early acceptance requires a non-`manual` tier.

```bash
python3 "${SKILL_DIR}/scripts/image_search.py" --from-url <image-url> --filename <name>.jpg \
  --batch <project_path>/images/image_queries.json --source-page <page-url> \
  --license "<name>" [--author "<creator>"] [--license-url <terms-url>] -o <project_path>/images
```

**Batch mode** — Write `image_queries.json` before acquisition. Reconcile direct picks by filename. Return any rejected download to `Pending`. Batch remaining provider rows with `--save-candidates` whenever vision is available.

```bash
python3 "${SKILL_DIR}/scripts/image_search.py" --batch <project_path>/images/image_queries.json -o <project_path>/images --save-candidates
```

```json
{ "items": [ {
  "filename": "jiefangbei.jpg",
  "query": "Jiefangbei Chongqing downtown monument",
  "query_variants": ["Chongqing Liberation Monument", "Chongqing Jiefangbei"],
  "slide": "03_landmark", "purpose": "exact landmark photo", "orientation": "landscape",
  "required_terms": ["Chongqing", "Jiefangbei|Liberation Monument"],
  "status": "Pending"
} ] }
```

Required per item: `filename`, `query`, `status`; optional: `query_variants`, `candidate_page`, `slide`, `purpose`, `orientation`, `provider`, `strict_no_attribution`, `min_width`, `min_height`, `required_terms`. The runner revalidates `Sourced` rows, searches every `Pending` / `Failed` row concurrently, writes `Needs-Selection` with paging fields in thumbnail mode, and saves status after each completion; ranking orders provider metadata, never pixels, and is not a taste engine — exact runner and ranking behavior: [`image.md`](../scripts/docs/image.md).

**Provider suitability review** — Check visual fit separately from ranking. Give the reviewer only the locked row intent and candidate sidecars/sheets, never the full planning or acquisition context.

- **With vision**: `--save-candidates` saves up to 8 ranked previews under `candidates/<stem>/review/` and a sheet. Run [`web-image-review.md`](../workflows/stages/web-image-review.md) with one isolated reviewer for the batch when available, otherwise locally. Only the image owner promotes the winner. On `no-pass` follow the replacement ladder below. Never promote the least-bad candidate.
- **Exact entities with vision**: `required_terms` gates metadata; when metadata evidence is partial, candidate mode may flag `visual-verification-required` — confirm subject, focus, and crop visually in [`web-image-review.md`](../workflows/stages/web-image-review.md) (matching `Ground Fissure` can return an unrelated station named Yunlong).
- **Without vision**: omit `--save-candidates`; the tool excludes near matches, downloads only the first candidate passing every strict metadata, license, and dimension gate, and records `selection_method: metadata-ranked` — never described as visual confirmation. With no strict candidate, or an intent that needs a viewpoint, crop, expression, or fine identity metadata cannot establish, mark `Needs-Manual`; Quick Mode opens no interaction.

**Replacement ladder** — Stop at the first accepted original per row. Never repeat a spent host search, page visit or direct download attempt from §2.

1. With vision, promote one passing thumbnail. On `no-pass`, advance only for `next-page` with `has_more_candidates` when on-subject hits failed framing, crop or quality (page 2 starts at `candidate_09`; in batch mode, never pass global `--candidate-page N` for one row because it advances every `Needs-Selection` row — instead set `candidate_page = next_candidate_page` and `status = Pending` on the target row only, then re-run batch `--save-candidates` without `--candidate-page`). Off-subject sheets stop immediately as `pool-exhausted`. Cap each pool at **2 ranked pages** (top 16 hits), or **3** (top 24) for local review or a reusable reviewer.
2. At the cap or pool exhaustion, revise the query or provider using materially different identity, translation, alias, viewpoint or disambiguation terms (in batch mode reset only the target row to `candidate_page = 1` and `status = Pending` before re-running without global `--candidate-page`). Limit each row to **2 search pools** including the first.
3. With vision and `manual` allowed, if search exhausts and an adopted `source_url` exists, fetch just one as a Markdown + companion-image package under [`topic-research`](../workflows/stages/topic-research.md) § Hand-off. Copy one passing image into `images/` and reconcile the row and `image_sources.json` from its `image_manifest.json` entry with `license_tier: manual`. Never auto-expand facts URLs or promote the whole package.
4. Use the direct command above for an untried authoritative original or user-supplied link within §2's limits. Omit `--license` only for an unverified `manual` fallback. Use `--referer`, `--attribution` or `--archival` as needed ([`image.md`](../scripts/docs/image.md) § Direct URLs). Verify the file and reconcile the roster to `Sourced`.
5. Otherwise mark `Needs-Manual` without acquisition-time interaction ([`image-base.md`](./image-base.md) §3). Guided Mode may continue to Step 6 with a placeholder. Quick Mode blocks direct export for required images.

**Standalone thumbnail selection**: single-row search accepts `--save-candidates`, `--candidate-page N`, and `--promote candidate_XX.jpg --filename <target> [--batch <queries.json>]` (or `--promote-batch - --batch <queries.json>` for multiple rows; previews land in `images/candidates/<stem>/review/` leaving target and manifest untouched until promotion).

---

## 6. Manifest (`image_sources.json`)

Each successful download atomically records the filename, measured dimensions, `license_tier`, canonical `attribution_text` and `selection_method` (`visual-thumbnail`, `metadata-ranked` or `direct-url`). An unreadable manifest blocks replacement. See [`image.md`](../scripts/docs/image.md) for fields and examples.

---

## 7. On-Slide Attribution Contract

For `license_tier: attribution-required`, every slide using the asset carries a visible, readable credit bound unambiguously to it, preserving author, source/provider, and — for a CC licence — the CC BY / CC BY-SA fact from `attribution_text`. Position, size, color, per-image vs combined layout, and contrast scrim belong to the page.

---

## 8. Failure Handling & Handoff

Extends [`image-base.md`](./image-base.md) §3 through the §5 replacement ladder (exhausted candidates → `Needs-Manual`; provider/network failures → retryable `Failed`; failed promoted original → `Needs-Selection`; exit codes in [`image.md`](../scripts/docs/image.md)). When a provider reports rate-limiting or temporary server busy (`HTTP 429`, `cirrussearch-too-busy-error`, `ratelimited`), switch providers, use already-fetched candidates, or replan within the workflow instead of writing custom scraping scripts or repeatedly retrying the throttled provider. Never rewrite locked §VIII `Reference` after search; record actual details in `image_sources.json` (Executor enforces `license_tier` per §1 and §7; `svg_quality_checker.py` verifies author on `attribution-required` images and requires the CC license token in the same visible text block for CC licenses, while non-CC license terms and provider/source fidelity remain editorial checks).

## 9. Task Completion Checkpoint

Beyond [`image-base.md`](./image-base.md) §4, verify each required web row is `Sourced` (accepted original at `project/images/<filename>`) or `Needs-Manual` with a reason, never `Needs-Selection`. For every `Sourced` row confirm valid `license_tier`, non-empty `attribution_text` (except `manual`), required SVG credits and any `metadata_dimensions` warnings surfaced.
