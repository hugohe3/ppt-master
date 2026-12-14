---
description: Generate profile for 1:1, content-faithful re-layout of an existing deck through Default or explicit Quick execution.
---

# Beautify PPTX (Re-layout) Profile

> Generate profile, not a top-level route. [`edit-native-pptx.md`](../edit-native-pptx.md) keeps a deck's native design and edits selected pages; this profile keeps a deck's content and redoes its layout: text verbatim, source palette/fonts as the preselected recommendation (only explicit user requirements or final confirmation override them), layout, hierarchy, whitespace, and visual treatment rebuilt into a new native deck through the SVG pipeline — not a patch over the original.

**Trigger**: the user supplies a `.pptx` and asks, in any language, to beautify or re-layout it while keeping the content — explicit intent plus a provided file, never inferred.

**Hard rule — follow the runtime resolved by [`routing.md`](../routing.md) §3**: load [`quick-generate.md`](./quick-generate.md) (not `generate-pptx.md`) only when `routing.md` selects Quick (explicit Quick without a preview or `visual-review` fallback to Default); otherwise load [`generate-pptx.md`](../generate-pptx.md) and not Quick. The 1:1 constraints below apply in either runtime.

---

## 1. When to Run

Existing `.pptx` + beautify intent ("把这份 PPT 美化一下" / "make this deck look better"), re-layout intent ("重新排版这份 PPT，内容别动"), or paste-back intent ("重排后我要把元素贴回原来的模板").

**Hard rule — content is frozen**: every source text string is preserved exactly (no add / remove / reword / reorder); freedom lives only in layout, hierarchy, spacing, and rhythm. Run-level emphasis (words the source colors or bolds) is hierarchy to keep: the same words stand out, restyled in the effective palette. Off-canvas Morph staging copies ([`animations.md`](../../references/animations.md) §3.1) would duplicate frozen strings in the export, so a page takes the fade instead. Page chrome the source lacks — page numbers, footers, running heads — is not added either: the export then carries no character the source did not, and PowerPoint inserts numbering in one step when the user wants it.

**Hard rule — not a patch, not a fill**: this regenerates a native deck through the selected runtime; it never edits the source in place, is not Edit Native PPTX, and never parses a third-party template for text-only substitution (the rejected #53 direction). It is the inverse of a `replication_mode: mirror` template ([`executor-structured.md`](../../references/executor-structured.md) §1.1), which keeps layout and edits text. When the authoritative input is a raster page roster whose visible layout must be preserved, activate the Quick-only [`image-to-pptx.md`](./image-to-pptx.md) instead; the two fidelity profiles never compose.

**When this profile is wrong**: it preserves page count and order 1:1 — "keep this deck, lay it out better". Merging, splitting, reordering, re-outlining, or re-paginating for fit ("keep every word but split a crowded page") changes the page breakdown: convert with [`ppt_to_md`](../../scripts/source_to_md/ppt_to_md.py) and use ordinary Quick or Default instead. The deciding question: is the source's page split information to preserve, or the previous author's structure to improve?

---

## 2. Inputs

🚧 **GATE**: the source PPTX (required) and an optional beautify scope — density / emphasis preference, never content rewrites or page drops.

---

## 3. Create the Project Workspace

Match the canvas to the source so 1:1 pages and paste-back align: before the project exists, run `beautify_identity.py <source.pptx>` to stdout, read `canvas.aspect`, and pick `ppt169` (≈1.778), `ppt43` (≈1.333), or the exact source `width_px`x`height_px` without `--format`.

```bash
python3 ${SKILL_DIR}/scripts/project_manager.py init <project_name> [--format <format>]                 # Default
python3 ${SKILL_DIR}/scripts/project_manager.py init <project_name> [--format <format>] --quick-generate # Quick — run exactly one init
python3 ${SKILL_DIR}/scripts/project_manager.py import-sources <project_path> <source.pptx>
```

---

## 4. Extract Identity and Data; Assemble Inventory

`import-sources` already wrote the standard PPTX intake bundle under `analysis/` (for an older project, `pptx_intake.py <project_path>/sources/<source.pptx> -o <project_path>/analysis` once) and ran `ppt_to_md`, so the **frozen content contract** is `sources/<stem>.md` (one source slide per block, in order) and extracted pictures are in `images/` with per-slide binding in `images/image_manifest.json` (`occurrences[].slide_index`); never re-run `ppt_to_md`.

**Visual identity** — read `analysis/<stem>.identity.json`: `theme.palette.background` / `text` / `primary` / `accent1..6` and `theme.fonts.title` / `body` (`latin` / `ea` / `cs`, with `scripts` mapping `Hans` / `Hant` / `Jpan` / `Hang` supplemental faces — use the matching script when `ea` is empty) are what the deck declares; `theme.sizes.title` / `body` (pt) are the master placeholder defaults, `body` being the coarse level-1 value that commonly over-reads, with `theme.sizes.body_levels` as the full ramp for reference; `observed.colors` / `observed.fonts` / `observed.sizes_pt` are frequency-ranked samples of run-level overrides (`sizes_pt` by characters carried) (not a complete style resolution — they miss `schemeClr` and inheritance and count chart/gradient fills); `layout_sizes_pt` is a reference fact only; `canvas.aspect` drove Step 3. A hand-edited deck can diverge from `theme`; Step 5 resolves which to use.

**Hard rule — regenerate visuals, do not carry them over**: charts / tables / images are rebuilt from their data in the effective style (SVG fallback plus optional `Native-ready` / `--native-charts-and-tables` native delivery), never spliced byte-for-byte; data values are frozen, only rendering is the deck's own; pictures are reused but re-laid-out. A user who wants an original element verbatim copies it across themselves.

**Optional source-SVG visual reference**: when the deck has complex vector decoration, run-level emphasis (`sources/<stem>.md` and the inventory carry no run styles), or a visual language colors/fonts cannot capture, build a read-only reference package for understanding style, not a carry-over path:

```bash
python3 ${SKILL_DIR}/scripts/pptx_to_svg.py <project_path>/sources/<source.pptx> -o <project_path>/analysis/source_svg_import
python3 ${SKILL_DIR}/scripts/extract_svg_assets.py <project_path>/analysis/source_svg_import/svg-flat --icons-dir <project_path>/analysis/source_svg_import/icons --icon-namespace imported --inplace --id-prefix source_flat --min-decoration-bytes 3000 --clean-stale
```

Use the cleaned `svg-flat/slide_*.svg` pages and `svg-flat_vector_asset_inventory.json` in Step 5; open an individual `icons/imported/*.svg` only when a candidate may be promoted or materially affects the style decision. By default do not copy candidates into `icons/`, list them as output assets, or preserve decorations byte-for-byte. **Optional reuse gate**: a non-text brand/logo/motif/decorative candidate may be promoted to `<project_path>/icons/imported/` and referenced with `<use data-icon="imported/<name>"/>` — Default lists it in Step 5 and waits for confirmation, Quick decides directly and stops only when frozen facts lack a lossless path; never promote text-bearing groups, charts/tables, page layouts, or dense composites.

**Assemble the inventory** — the deterministic per-slide ledger Step 5 resolves and Step 7 verifies against:

```bash
python3 ${SKILL_DIR}/scripts/beautify_inventory.py <project_path>/analysis/<stem>.slide_library.json --images <project_path>/images/image_manifest.json -o <project_path>/analysis/beautify_inventory.json
```

Omit `--images` when no pictures were extracted. It joins `text_blocks`, `tables`, `charts`, `diagrams` (SmartArt nodes + hierarchy + source layout), and `images` (bound through `image_manifest` `occurrences[].slide_index`, with geometry and `usage_count`) per slide with frozen values inlined, and emits empty `ignored` and `needs_confirmation` arrays to fill with judgment: `ignored` — hidden slides/shapes, master-only text, full-slide template-skin or fully covered pictures (a logo baked into that skin may be cropped out as a prepared derivative; its baked slogans and URLs drop, and the delivery names them), image crop/opacity/rotation/mask; `needs_confirmation` — unreadable SmartArt, combo / dual-axis / waterfall charts, merged-cell or multi-header tables, density outliers (overcrowded or near-empty; `--summary` counts each page's `text_char_count`). SmartArt keeps its wording and relationships and is redrawn as ordinary editable shapes, never regenerated natively.

**Mandatory — bounded inventory reads**: the complete inventory is the validation ledger, not the authoring prompt. Read `beautify_inventory.py <inventory> --summary`, then `--page <N>`, adding `--with-geometry` only for structural ambiguity; never bulk-read either complete file during authoring.

```markdown
## ✅ Extraction Complete
- [x] `sources/<stem>.md` holds every slide's text in order; pictures in `images/` + `image_manifest.json`
- [x] `analysis/<stem>.identity.json`, `<stem>.slide_library.json`, `source_profile.json` present
- [x] `analysis/beautify_inventory.json` ledgers per-slide text / images / data + ignored + needs-confirmation
- [ ] **Next**: Step 5 — resolve Beautify decisions in the selected runtime
```

---

## 5. Beautify Decisions

### Quick branch

Do not run the Default confirmation flow. Apply the same inventory interpretation, identity judgment, and body-size method (the `body_size` paragraph under the Default branch is method, not interaction — read it, `× 4/3` included) directly in active context: explicit user requirements are authoritative, otherwise the source identity is the default; resolve `ignored` and `needs_confirmation` without a payload, Design Spec, lock, or substitute plan; if a flagged complex object cannot be regenerated without losing frozen facts, stop as a hard prerequisite instead of simplifying. **Mandatory — close the transient state before §6**: exact source-order roster and one core message per page; identity, palette, fonts, body size, and type-role anchors; per-page density, body frame, primary zone, and composition direction; frozen relationships, reading path, neighbor/section rhythm, and ending; usable local resources and decided notes / motion / audio / image / icon / formula / Chart-Table / verification outcomes (notes and custom animations default to matching the source — off when absent unless requested; never inherit ordinary Quick defaults). Keep it transient — no Design Spec, lock, or payload — while still filling the inventory's `ignored` / `needs_confirmation` arrays, which §7 verifies against; then continue to §6 Quick.

### Default branch — Recommend & Confirm

⛔ **BLOCKING**: recommend each item from what the deck actually contains, present the plan, and wait for the user to confirm or adjust before writing any spec. The **visual re-confirm** goes through Generate Step 4's selected surface with the full field set seeded from the source — every field pre-filled with the inherited default and left editable (recommend keeping identity, never remove the place to override). The **structural scope** stays in chat:

| Plan item | Recommend from | Default lean |
|---|---|---|
| Identity source | `theme` vs `observed` | Present both as color / typography candidates; theme first when the deck is theme-driven, observed first when slides override heavily; say why |
| Preserve scope | inventory `text_blocks` / `images` / `charts` / `tables` / `diagrams` | All text verbatim; data values and SmartArt relationships frozen; pictures reused |
| Ignored | inventory `ignored` | Name them so the user sees what drops |
| Needs confirmation | inventory `needs_confirmation` | Flag complex charts and overcrowded pages; ask how to handle |
| Verification level | deck size / risk | Recommend the Step 7 per-page checks; user sets strictness |

**Hard rule — content is frozen, not the scope decisions**: text and chart/table/cell values are non-negotiable; which identity to inherit, what to ignore, and how to treat flagged items are recommend-then-confirm, never silently decided. **Name the v1 ceiling honestly**: an overcrowded page improves within the page as-is (no information-overload relief — flag it for manual split); paste-back keeps confirmed palette + font declarations but guarantees neither coordinate alignment nor font availability; combo / dual-axis / waterfall charts and merged-cell tables are best-effort from captured data and flagged.

**Visual re-confirm**: apply Step 4's surface decision; in the UI branch author the exact two-stage schemas in [`confirm-surface.md`](../../references/confirm-surface.md) §§2–3 (`recommendations.stage1.json`, then `recommendations.stage2.json` with `selection_sha256` and all required production fields) at the same two handoffs and server; in the chat branch present the same two stages without a server or `result.json`. Seed Beautify's source-derived fields as follows (write display text once in the confirmed UI language; omit `typography.*.english` for English sources):

| Stage | Beautify source-seeded values (all other fields follow `confirm-surface.md` §§2–3) |
|---|---|
| **Stage 1** (`stage: "stage1"`) | `primary_language`: source main BCP-47 language · `recommend.canvas`: Step 3 canvas id · six communication fields: inferred from deck · `content_divergence`: `{"value": "keep source wording and page structure verbatim", "locked": true}` · `template_options`: per `generate-pptx.md` Step 3 |
| **Stage 2** (`stage: "stage2"`) | `page_count.value`: exact source slide count · `recommend.image_usage`: `["provided"]` (or `["none"]` when no pictures) · `recommend.mode` / `visual_style` / `image_strategy`: `"custom"` · `design_directions`: `selected: 0` with **exactly 3** complete candidates (each carrying `id`, `name`, `mode: "custom"`, `mode_behavior`, `visual_style: "custom"`, `visual_style_behavior`, `icons`, `color.palette`, `typography` incl. `css` & px `body_size`, and complete `image_strategy`) · `proactive_speaker_notes` / `proactive_custom_animations`: seeded from source notes/motion (`false` when absent unless requested) |

- **Recommend keep, allow override**: pre-fill Stage 1 from the source's apparent audience and purpose (composite purposes in prose, never a `primary_job` selector) and Stage 2 with the source-faithful default (`briefing` basis with 1:1 verbatim structure, `image_usage` `provided`). The only true non-choices are frozen text and strict 1:1 page count; `content_divergence` is seeded verbatim with `locked: true` (the UI renders it read-only and restores it on every submit). A request to reshape wording or structure routes to the main pipeline.
- **The pre-selected default is the source replica** (`selected: 0`): candidate 0 replicates the source's `theme` / `observed` style. Author candidates 1 and 2 with the same content-driven judgment Strategist uses from scratch (color §e, typography §g) — **exactly 3** complete, distinct candidates matching `confirm-surface.md` §3 (`primary` follows the source language; `english` only when non-English).
- **`body_size` is load-bearing and the replica follows the source's own size**: seed it from the dominant `observed.sizes_pt` value converted to px (`× 4/3` — a 20pt body becomes `26.67`; seeding bare `20` shrinks it ~25%, the pt-as-px trap), then scaled by Step 3's canvas width ÷ `canvas.width_px` when they differ (a 960px-wide source on `ppt169` multiplies by 4/3 again); the confirm page writes that px to `result.json` and the chat branch retains it, with no second conversion and no `body_size_pt`. The most-frequent-size proxy counts titles, captions, and chart labels too, so cross-check it against the page's actual body blocks and prefer the size body paragraphs visibly render at. Seed chain: `observed` → `theme.sizes.body` (a level-1 default that over-reads; treat as an upper-ish guess) → the consumption-mode baseline (`text` 20 / `balanced` 24 / `presentation` 32 px); `body_levels` and `layout_sizes_pt` are reference context for judging a saner value, never auto-seeds. The canvas hint is a sanity range, not the seed — when the source size lands far outside it, surface that to the user rather than snapping. Alternatives may use the consumption-mode baseline.

Run Step 4's confirmation orchestration unchanged. In the UI branch read `confirm_ui/result.json` exactly once after the final wait and run `--shutdown` before Step 6; in the chat branch retain the visible final summary. Then enter Step 4 as Strategist with the plan pre-resolved under the two invariants — the content-faithful clause ([`strategist.md`](../../references/strategist.md) §d Layer 1) and page count = source slide count — writing the confirmed state completely into `design_spec.md` (mode, canvas, visual style, color + typography incl. `body_size`; skip both recommendation flows). §VII holds only `Page | Family | Template | Usage` rows for selected `chart` / `table` references projected into `spec_lock.md page_visualizations`; qualitative relationships stay in §IX; §VIII holds source pictures for re-layout.

**Hard rule — §IX is verbatim and 1:1**: each source slide becomes exactly one page, in order, its text transcribed word-for-word from `sources/<stem>.md`. Complete and audit `design_spec.md`, then author `spec_lock.md` per `strategist.md` §6 before handing off.

---

## 6. Author + Export

**Quick**: follow [`quick-generate.md`](./quick-generate.md) §3–4 with the inventory as the exact roster and frozen-content contract; keep source order, hand-author every page, apply §5's notes/motion outcomes in Quick §4 (never inherit ordinary Quick defaults), run Quick's checker gates (early on rosters of seven or more pages, lockless final), export with `--quick-generate`; no Confirm UI, Design Spec, lock, or `finalize_svg.py`. **Long-deck review cadence (may adapt)**: after about five pages or at a section boundary, reread only the inventory summary/current-page views and cross-page anchors — a reread, not an extra checker call — and send one `authored/total` status per batch.

**Default**: run [`generate-pptx`](../generate-pptx.md) Steps 6–7. The Executor re-lays-out each page from the lock's semantic anchors plus page/source/template context (page-local colors, gradients, effects, and export-safe faces need no lock rows), rebuilds charts/tables from the extracted data (with [`verify-charts`](../stages/verify-charts.md) for data charts and `--native-charts-and-tables` when native editable objects are requested), and re-lays-out the source pictures. Step 7 owns the serial post-processing commands, gates, and artifacts.

---

## 7. Validate Output

`python3 "${SKILL_DIR}/scripts/beautify_inventory.py" <project_path>/analysis/beautify_inventory.json --verify <project_path>/exports/<output.pptx>` — verifies 1:1 page correspondence, every frozen string occurrence on its own page (paragraphs, table cells, chart titles/axis titles/categories/series names, SmartArt nodes — including multiplicity), zero unexpected added characters (`added_chars > 0` fails), row×column cell-grid parity on native OOXML tables, and ordered category plus point-by-point series/x/y/size parity on native OOXML charts; exits `1` on any missing occurrence, ambiguous placement limit, added text, page mismatch, native table mismatch, or native chart mismatch. When a slide exports charts or tables as DrawingML shapes (without `--native-charts-and-tables`), or uses an unreadable native cache such as ChartEx, `--verify` prints explicit unverified notes (`shape chart values unverified` / `chart values unverified` / `cell grid unverified`): cross-check those values and cell grids against `analysis/beautify_inventory.json` (remember `verify-charts` checks SVG data↔geometry consistency, not source equality) or re-export with `--native-charts-and-tables` for machine read-back. Beyond that read-back: slide count equals the source; charts/tables use the effective palette (native objects when requested, editable SVG shapes otherwise); text and shapes use the effective colors and fonts; paste-back elements retain palette and font declarations (alignment and font availability not guaranteed).

```markdown
## ✅ Beautify Complete
- [x] Verbatim text & multiplicity verified (`--verify` passed, zero added text)
- [x] Chart / table data attribution verified (native `--verify` read-back, or checked against source inventory + `verify-charts`; note any remaining unverified items honestly)
- [x] 1:1 page count preserved
- [x] Effective colors + fonts applied consistently
- [x] Charts / tables rebuilt in the effective style (editable SVG shapes or `--native-charts-and-tables`)
- [x] Native PPTX exported to `exports/`
```

---

## Current Boundary

Supported: re-layout with verbatim text; source palette/fonts as the preselected recommendation with user-approved overrides; strict 1:1 pages; charts/tables regenerated from extracted data; re-laid-out source pictures. Not in v1: re-pagination; batch / multi-deck beautification. Out of scope: carrying charts / tables / images over byte-for-byte (the user copies originals manually); silent visual-style or identity deviation.
