---
description: Generate profile for 1:1, content-faithful re-layout in Quick Mode by default or Guided Mode on request.
---

# Beautify PPTX (Re-layout) Profile

> Generate profile for 1:1 verbatim re-layout (not a patch or [`edit-native-pptx.md`](./edit-native-pptx.md)): text stays verbatim, source identity seeds the palette/fonts, and layout, hierarchy, whitespace, and visuals rebuild cleanly via SVG.

**Trigger**: explicit beautify / re-layout / paste-back request with a supplied `.pptx` (never inferred).

**Hard rule — load one runtime per [`routing.md`](../routing.md) §3**. Use [Quick Mode](./quick-generate.md) by default; use [Guided Mode](../generate-pptx.md) only on a Guided trigger there. Keep the same 1:1 constraints in both.

---

## 1. Boundary & Invariants

**Hard rule — content is frozen**: every source text string is preserved exactly (no add / remove / reword / reorder); freedom lives only in layout, hierarchy, spacing, and rhythm. Run-level emphasis (words the source colors or bolds) is hierarchy to keep: the same words stand out, restyled in the effective palette. Off-canvas Morph staging copies ([`animations.md`](../../references/animations.md) §3.1) would duplicate frozen strings in the export, so a page takes the fade instead. Page chrome the source lacks — page numbers, footers, running heads — is not added either: the export then carries no character the source did not, and PowerPoint inserts numbering in one step when the user wants it.

**Hard rule — not a patch, not a fill**: this regenerates a native deck through the selected runtime; it never edits the source in place, is not Edit Native PPTX, and never parses a third-party template for text-only substitution. It is the inverse of a `replication_mode: mirror` template ([`executor-structured.md`](../../references/executor-structured.md) §1.1), which keeps layout and edits text. For a raster page roster whose visible layout must be preserved, use the Quick Mode profile [`image-to-pptx.md`](./image-to-pptx.md) instead; the two fidelity profiles never compose.

**When this profile is wrong**: it preserves page count and order 1:1. Merging, splitting, reordering, re-outlining, or re-paginating changes the page breakdown — convert with [`ppt_to_md`](../../scripts/source_to_md/ppt_to_md.py) and follow ordinary Generate routing.

---

## 2. Inputs

🚧 **GATE**: the source PPTX (required) and an optional beautify scope — density / emphasis preference, never content rewrites or page drops.

---

## 3. Create the Project Workspace

In Quick Mode, apply [`quick-generate.md`](./quick-generate.md) §1 and preflight any supplied exact workspace roots per §2 before initialization. Match the canvas to the source so 1:1 pages and paste-back align: before the project exists, run `beautify_identity.py <source.pptx>` to stdout, read `canvas.aspect`, and pick `ppt169` (≈1.778), `ppt43` (≈1.333), or the exact source `width_px`x`height_px` without `--format`.

```bash
python3 ${SKILL_DIR}/scripts/project_manager.py init <project_name> [--format <format>]                 # Guided Mode
python3 ${SKILL_DIR}/scripts/project_manager.py init <project_name> [--format <format>] --quick-generate # Quick Mode — run exactly one init
python3 ${SKILL_DIR}/scripts/project_manager.py import-sources <project_path> <source.pptx>
```

---

## 4. Extract Identity and Data; Assemble Inventory

`import-sources` runs the standard PPTX intake bundle (`analysis/` + `sources/<stem>.md` + extracted `images/` & `images/image_manifest.json`). Always verify `import-sources` `skipped`/`notes` and confirm `sources/<stem>.md`, `analysis/<stem>.identity.json`, and `analysis/<stem>.slide_library.json` exist before continuing (for an older project run `pptx_intake.py <project_path>/sources/<source.pptx> -o <project_path>/analysis` once; never re-run `ppt_to_md`). The **frozen content contract** is the visible slide copy in `sources/<stem>.md` (one source slide per block, in order; ignore `ppt_to_md` diagnostic banners, empty-text notices, and Speaker Notes sections).

**Visual identity** — read `analysis/<stem>.identity.json`: `theme.palette.background` / `text` / `primary` / `accent1..6` and `theme.fonts.title` / `body` (`latin` / `ea` / `cs`, with `scripts` mapping `Hans` / `Hant` / `Jpan` / `Hang` supplemental faces — use the matching script when `ea` is empty) are what the deck declares; `theme.sizes.title` / `body` (pt) are the master placeholder defaults, `body` being the coarse level-1 value that commonly over-reads, with `theme.sizes.body_levels` as the full ramp for reference; `observed.colors` / `observed.fonts` / `observed.sizes_pt` are frequency-ranked samples of run-level overrides (`sizes_pt` by characters carried) (not a complete style resolution — they miss `schemeClr` and inheritance and count chart/gradient fills); `layout_sizes_pt` is a reference fact only; `canvas.aspect` drove Step 3. A hand-edited deck can diverge from `theme`, and org VI colors often live in logos, emblems, or dividers; inspect them alongside `identity.json` for Step 5.

**Hard rule — regenerate visuals, do not carry them over**: charts / tables / images are rebuilt from their data in the effective style (SVG fallback plus optional `Native-ready` / `--native-charts-and-tables` native delivery), never spliced byte-for-byte; data values are frozen, only rendering is the deck's own; pictures are reused but re-laid-out. A user who wants an original element verbatim copies it across themselves.

**Optional source-SVG visual reference**: when the deck has complex vector decoration, run-level emphasis (`sources/<stem>.md` and the inventory carry no run styles), or a visual language colors/fonts cannot capture, build a read-only reference package for understanding style, not a carry-over path:

```bash
python3 ${SKILL_DIR}/scripts/pptx_to_svg.py <project_path>/sources/<source.pptx> -o <project_path>/analysis/source_svg_import
python3 ${SKILL_DIR}/scripts/extract_svg_assets.py <project_path>/analysis/source_svg_import/svg-flat --icons-dir <project_path>/analysis/source_svg_import/icons --icon-namespace imported --inplace --id-prefix source_flat --min-decoration-bytes 3000 --clean-stale
```

Use the cleaned `svg-flat/slide_*.svg` pages and `svg-flat_vector_asset_inventory.json` in Step 5; open an individual `icons/imported/*.svg` only when a candidate may be promoted or materially affects the style decision. By default do not copy candidates into `icons/`, list them as output assets, or preserve decorations byte-for-byte. **Optional reuse gate**: a non-text brand/logo/motif/decorative candidate may be promoted to `<project_path>/icons/imported/` and referenced with `<use data-icon="imported/<name>"/>` — Guided Mode lists it in Step 5 and waits for confirmation, Quick Mode decides directly and stops only when frozen facts lack a lossless path; never promote text-bearing groups, charts/tables, page layouts, or dense composites.

**Assemble the inventory** — the deterministic per-slide ledger Step 5 resolves and Step 7 verifies against:

```bash
python3 ${SKILL_DIR}/scripts/beautify_inventory.py <project_path>/analysis/<stem>.slide_library.json --images <project_path>/images/image_manifest.json -o <project_path>/analysis/beautify_inventory.json
```

Omit `--images` when no pictures were extracted. It joins `text_blocks`, `tables`, `charts`, `diagrams` (SmartArt nodes + hierarchy + source layout), and `images` (bound through `image_manifest` `occurrences[].slide_index`, with geometry and `usage_count`) per slide with frozen values inlined, and emits empty `ignored` and `needs_confirmation` arrays for human-judgment tracking (note: §7 `--verify` does **not** treat these arrays as automatic exemptions). Because `analyzer.py` and `beautify_inventory.py` do not record hidden-slide state, also inspect `python3 "${SKILL_DIR}/scripts/pptx_delivery_check.py" "<project_path>/sources/<source.pptx>"` (full default JSON, without `--json`) and record any `slides.hidden[].index` entries in `needs_confirmation`: `ignored` — hidden shapes, master-only text, full-slide template-skin or fully covered pictures (a logo baked into that skin may be cropped out as a prepared derivative; its baked slogans and URLs drop, and the delivery names them), image crop/opacity/rotation/mask; `needs_confirmation` — hidden slides (still kept in the 1:1 roster since `--verify` enforces exact slide count), unreadable SmartArt, combo / dual-axis / waterfall charts, merged-cell or multi-header tables, density outliers (overcrowded or near-empty; `--summary` counts each page's `text_char_count`). SmartArt keeps its wording and relationships and is redrawn as ordinary editable shapes, never regenerated natively.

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

### Quick Mode

Skip confirmation. Resume `quick-generate.md` §2 with §§3–4 here satisfying source intake, initialization and import. For recorded, self-running or video delivery or a final/literal script, load [`video-design.md`](../../references/video-design.md). Install any supplied roots via [`apply-template-workspace.md`](../stages/apply-template-workspace.md) and complete §2 image analysis before resolving the roster.

Apply the same inventory interpretation, identity judgment, and body-size method (the `body_size` paragraph under Guided Mode is method, not interaction — read it, `× 4/3` included) directly in active context: honor explicit requirements and installed template constraints, otherwise anchor the palette to the source hue and visible org VI/emblem colors (refine harsh defaults in-hue; never drift to an unrelated palette); resolve `ignored` and `needs_confirmation` without a payload, Design Spec, lock, or substitute plan; if a flagged complex object cannot be regenerated without losing frozen facts, stop as a hard prerequisite instead of simplifying. **Mandatory — close the transient state before §6**: exact source-order roster and one core message per page; identity, palette, fonts, body size, and type-role anchors; per-page density, body frame, primary zone, and composition direction; frozen relationships, reading path, neighbor/section rhythm, and ending; usable local resources and decided notes / motion / audio / image / icon / formula / Chart-Table / verification outcomes (notes and custom animations default to matching the source — off when absent unless requested; never inherit ordinary Quick Mode defaults). Keep it transient — no Design Spec, lock, or payload — while still recording `ignored` / `needs_confirmation` in the inventory for §7 manual review; then finish §2 resource and pre-SVG narration preparation before §6.

### Guided Mode — Recommend & Confirm

⛔ **BLOCKING** (unless explicitly delegated per [`confirm-surface.md`](../../references/confirm-surface.md) §1) — recommend each item from what the deck actually contains, present the plan, and wait for the user to confirm or adjust before writing any spec. The **visual re-confirm** goes through Generate Step 4's selected surface with the full field set seeded from the source — every open field pre-filled with the inherited default and left editable (recommend keeping identity, never remove the place to override; frozen 1:1 fidelity constraints stay locked). The **structural scope** stays in chat:

| Plan item | Recommend from | Default lean |
|---|---|---|
| Identity source | `theme` vs `observed` + org VI | Seed source colors/fonts from source hue + visible org VI (harmonizing harsh defaults in-hue); theme first when theme-driven, observed/VI first when overrides dominate; say why |
| Preserve scope | inventory `text_blocks` / `images` / `charts` / `tables` / `diagrams` | All text verbatim; data values and SmartArt relationships frozen; pictures reused |
| Ignored | inventory `ignored` | Name them so the user sees what drops |
| Needs confirmation | inventory `needs_confirmation` | Flag complex charts and overcrowded pages; ask how to handle |
| Verification level | deck size / risk | Recommend the Step 7 per-page checks; user sets strictness |

**Hard rule — content is frozen, not the scope decisions**: text and chart/table/cell values are non-negotiable; which identity to inherit, what to ignore, and how to treat flagged items must appear in the confirmation or delegated summary. **Name the v1 ceiling honestly**: an overcrowded page improves within the page as-is (no information-overload relief — flag it for manual split); paste-back keeps confirmed palette + font declarations but guarantees neither coordinate alignment nor font availability; combo / dual-axis / waterfall charts and merged-cell tables are best-effort from captured data and flagged.

**Visual re-confirm**: follow Step 4's surface decision and [`confirm-surface.md`](../../references/confirm-surface.md) §§2–3 schemas (two-stage UI or chat; omit `typography.*.english` for English sources), seeding source-derived values:
- **Stage 1**: `primary_language` = source main BCP-47 · `recommend.canvas` = Step 3 canvas id · six communication fields inferred from deck · `content_divergence: {"value": "keep source wording and page structure verbatim", "locked": true}` · `template_options` per `generate-pptx.md` Step 3.
- **Stage 2**: `page_count: {"value": "<N>", "locked": true}` (exact source slide count; if final confirmation changes slide count or structure, stop and re-route to ordinary Generate) · `outline_mode: {"value": "planned", "locked": true}` · `design_spec_depth: {"value": "complete", "locked": true}` (preservation profile; verify final confirmation keeps `complete` — return to confirmation if downgraded) · `recommend.image_usage`: `["provided"]` (or `["none"]`) · omit `design_directions` (do not manufacture 3 AI candidates); pre-seed source-inherited `color` and `typography` (editable — user may keep inherited identity, edit palette/fonts, or toggle them unrestricted) · `proactive_speaker_notes` / `proactive_custom_animations` seeded from source (`false` when absent unless requested).
- **`body_size` is load-bearing and the replica follows the source's own size**: seed it from the dominant `observed.sizes_pt` value converted to px (`× 4/3` — a 20pt body becomes `26.67`; seeding bare `20` shrinks it ~25%, the pt-as-px trap), then scaled by Step 3's canvas width ÷ `canvas.width_px` when they differ (a 960px-wide source on `ppt169` multiplies by 4/3 again); the confirm page writes that px to `result.json` and the chat branch retains it, with no second conversion and no `body_size_pt`. The most-frequent-size proxy counts titles, captions, and chart labels too, so cross-check it against the page's actual body blocks and prefer the size body paragraphs visibly render at. Seed chain: `observed` → `theme.sizes.body` (a level-1 default that over-reads; treat as an upper-ish guess) → the consumption-mode baseline (`text` 16 / `balanced` 20 / `presentation` 24 px); `body_levels` and `layout_sizes_pt` are reference context for judging a saner value, never auto-seeds. The canvas hint is a sanity range, not the seed — when the source size lands far outside it, surface that to the user rather than snapping. Alternatives may use the consumption-mode baseline.

Run Step 4's confirmation orchestration unchanged. In the UI branch read `confirm_ui/result.json` exactly once after the final wait and run `--shutdown` before Step 6; in the chat branch retain the visible final summary. Then enter Step 4 as Strategist with the plan pre-resolved under the two invariants — 1:1 verbatim content fidelity ([`strategist.md`](../../references/strategist.md) §1) and page count = source slide count — writing confirmed restrictions and §IX verbatim roster into `design_spec.md` (including confirmed color/typography and `body_size` when restricted; skip open-direction brainstorming). §VII holds only `Page | Family | Template | Usage` rows for selected `chart` / `table` references projected into `spec_lock.md page_visualizations`; qualitative relationships stay in §IX; §VIII holds source pictures for re-layout.

**Hard rule — §IX is verbatim and 1:1**: each source slide becomes exactly one page, in order, its visible slide copy transcribed word-for-word from `sources/<stem>.md` (excluding tool diagnostics, empty-text notices, and Speaker Notes). Complete Step 4, including the `design_spec.md` audit, requested `spec_review`, Gate 2 (`project_manager.py compile-lock` derives `spec_lock.md`) and any pre-SVG narration.

---

## 6. Author + Draft Verify + Publish

- **Quick Mode** — After completing [`quick-generate.md`](./quick-generate.md) §2 in §5 above, run its §§3–4 through `quick-verify` (stopping before `--publish-draft`), applying §5's source-matched notes/motion outcomes (never ordinary defaults). **Long-deck review cadence (may adapt)**: after ~5 pages or at a section boundary, reread only the inventory summary/current-page views and cross-page anchors (no extra checker call) and emit one `authored/total` status per batch.
- **Guided Mode**: run [`generate-pptx`](../generate-pptx.md) Steps 5–7 through `quick-verify` (stopping before `--publish-draft`, including Step 5 when prepared image derivatives are triggered); Executor rebuilds charts/tables from extracted data (with [`verify-charts`](../stages/verify-charts.md) and optional `--native-charts-and-tables`) and re-lays-out source pictures.
- **Publish gate**: run §7 `beautify_inventory.py --verify` against `<project_path>/validation/preview/draft.pptx` **before** calling `svg_to_pptx.py <project_path> --publish-draft` so failing fidelity never enters `exports/`.
- **Resume / revision**: any resumed run ([`resume-execute`](../stages/resume-execute.md)) or post-delivery revision must always pass §7 `beautify_inventory.py --verify` on the verified draft before publishing.

---

## 7. Validate Draft Before Publishing

`python3 "${SKILL_DIR}/scripts/beautify_inventory.py" <project_path>/analysis/beautify_inventory.json --verify <project_path>/validation/preview/draft.pptx` (run before `--publish-draft`; re-verify the published `<project_path>/exports/<output.pptx>` only if exported outside the draft flow) — verifies 1:1 page correspondence, every frozen string occurrence on its own page (paragraphs, table cells, chart titles/axis titles/categories/series names, SmartArt nodes — including multiplicity), zero unexpected added characters (`added_chars > 0` fails), row×column cell-grid parity on native OOXML tables, and ordered category plus point-by-point series/x/y/size parity on native OOXML charts; exits `1` on any missing occurrence, ambiguous placement limit, added text, page mismatch, native table mismatch, or native chart mismatch. Note that `--verify` normalizes whitespace and does **not** verify `ignored`/`needs_confirmation` dispositions, raw whitespace, within-page reading order, run-level emphasis, or hidden-slide state — cross-check those manually (compare output `slides.hidden[]` from `pptx_delivery_check.py` against any confirmed hidden-slide disposition, disclosing explicitly when hidden status cannot be preserved). When a slide exports charts or tables as DrawingML shapes (without `--native-charts-and-tables`), or uses an unreadable native cache such as ChartEx, `--verify` prints explicit unverified notes (`shape chart values unverified` / `chart values unverified` / `cell grid unverified`): cross-check those values and cell grids against `analysis/beautify_inventory.json` (remember `verify_charts.py`'s automated check covers native SVG data↔geometry consistency only, not source-deck equality) or re-export with `--native-charts-and-tables` for machine read-back. Beyond that read-back: slide count equals the source; charts/tables use the effective palette (native objects when requested, editable SVG shapes otherwise); text and shapes use the effective colors and fonts; paste-back elements retain palette and font declarations (alignment and font availability not guaranteed).

```markdown
## ✅ Beautify Complete
- [x] Text presence & multiplicity verified (`--verify` passed, zero added text) + manual check of raw whitespace, within-page order, run-level emphasis, and `ignored`/`needs_confirmation` (incl. hidden slides)
- [x] Chart / table data attribution verified (native `--verify` read-back, or checked against source inventory + `verify-charts`; note any remaining unverified items honestly)
- [x] 1:1 page count preserved
- [x] Effective colors + fonts applied consistently
- [x] Charts / tables rebuilt in the effective style (editable SVG shapes or `--native-charts-and-tables`)
- [x] Native PPTX exported to `exports/`
```

---

## Out of Scope

Re-pagination, batch/multi-deck beautification, byte-for-byte carry-over (user copies originals manually), or silent identity drift.
