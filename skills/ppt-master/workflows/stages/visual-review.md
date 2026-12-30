---
description: Optional quality-gate stage for per-page rubric-based visual review.
---

# Visual Review Stage

> Optional, opt-in Generate-PPTX quality stage: AI subagents visually self-check each rendered slide against the fixed rubric in [`references/visual-review.md`](../../references/visual-review.md) and apply atomic position/spacing fixes or flag `needs_human`. When an installed Style exists, its `Review Focus` is supplemental acceptance context. Never touches brand decisions, layout structure, or other files. Context-independent — invokable in a fresh chat with only `<project_path>`.

## When to Run

Run only in Guided Mode on explicit request, after Executor finishes all pages and runs inline expansion + pre-review static check (`svg_quality_checker.py <project_path> --canonical-authoring --stage final --receipt json`), before `project_manager.py quick-verify`. Image to PPTX uses its own recomposition check. Run [`verify-charts`](./verify-charts.md) first for data charts. Skip if `svg_output/` is incomplete, static check failed, or `live-preview` has active annotations or unapplied direct-edit drafts.

---

## Prerequisites

Requires `playwright` and Chromium installed by the user in the active environment (if missing, report `pip install playwright && python3 -m playwright install chromium` and stop — never install packages automatically), plus a running preview server:

```bash
python3 "${SKILL_DIR}/scripts/svg_editor/server.py" <project_path> --no-browser --daemon  # skip if already running
```

The renderer does not auto-start the server; it discovers the port from `live_preview/lock.json` (or an explicit `--server-url`) and validates `/api/health` against the target project. Playwright, not cairosvg, because cairo has no font-fallback chain and renders CJK as tofu; chromium output matches the live-preview browser.

---

## Step 1 — Pre-render all PNGs

Before rendering, check the running preview server for unapplied direct-edit drafts (`draft.pending[filename].edits > 0` in `/api/config`, or `undo_depth > 0` in `/api/slide/<name>`); pause affected pages until those drafts are applied to disk and the final static check is re-run, because the preview API overlays unapplied drafts onto rendered PNGs while subagents edit disk SVGs.

```bash
python3 "${SKILL_DIR}/scripts/visual_review.py" <project_path> [--contact-sheet]
```

Writes one PNG per page to `<project_path>/.preview/<page>.png` (plus an optional framed overview grid at `<project_path>/.preview/contact_sheet.png` when `--contact-sheet` is passed), sized from the root `viewBox` with icons inlined and images resolved; each successful record carries the exact canvas and raster dimensions (contract and exit codes in [`svg-pipeline.md`](../../scripts/docs/svg-pipeline.md#visual_reviewpy)).

**Mandatory — normalize partial renders before dispatch**: dispatch only records with `"ok": true`, `"all_background": false`, and a complete `canvas`. For every other page the main agent adds a `render_failed` row to the aggregate with the renderer error or blank-surface reason (a blank surface usually means a broken `<use>` reference or missing image asset). Exit `2` or `3` stops dispatch; exit `4` may review the successful subset, but the stage cannot finish until every failed page is retried or handed off per Step 4.

---

## Step 2 — Spawn the review team

Read only `## VII. Review Focus` from any `<project>/templates/design_spec.style.*.md` once when that optional section exists and include it in every batch prompt (never triggers the stage or widens edit permissions). Spawn an orchestrator (or run parallel anonymous subagents / sequential batches per host capability) following rubric §6 with absolute paths for: `<project_path>`, normalized page list (`page_role` read first from SVG root `data-pptx-page-role`, then §IX/rhythm, defaulting to `content` without warning on valid `Outline Mode: unrestricted` specs + renderer `canvas`; missing `design_spec.md` restores via [`failure-recovery.md`](../governance/failure-recovery.md) §3 first), batch size K (default 5), iteration budget (default 1; opt-in 2 re-renders edited pages via `visual_review.py --pages <token>` and scans for new Hard hits per rubric §§4.1–4.2), rubric path, optional Style Review Focus, and the §3 don't-touch forbid list.

---

## Step 3 — Aggregate findings

The orchestrator returns `| page | role | status | hard_hits | soft_hits | fixes_applied | needs_human_reason |` (`ok` / `fixed` / `needs_human` / `render_failed` / `prereq_failed`), plus `<project>/.review/brand_review.json` when §1.1 escalations occurred.

---

## Step 4 — Decide next move

`ok` / `fixed` — SVG updated in place (backup at `<project>/.review/backup/<page>.iter<N>.svg`). `needs_human` — takes precedence whenever any `needs_human_items` entry remains unresolved (even if other atomic fixes ran); review `needs_human_items[].suggested_fix_summary` with the user. `render_failed` — retry `visual_review.py --pages <token>` or hand off to manual review. `prereq_failed` — run `svg_quality_checker.py`. Apply any `brand_review.json` decision once deck-wide. Shut down the preview server if started only for this stage, then return to [`generate-pptx`](../generate-pptx.md) Step 7 (motion → `project_manager.py quick-verify` → `--publish-draft`, which automatically re-runs the final quality check on edited SVGs).

---

## Notes & invariants

- The rubric owns all review rules and don't-touch boundaries; this file owns orchestration only.
- Direct playwright MCP `browser_take_screenshot` resolves `filename` against CWD: always pass an absolute path (`/tmp/probe-<topic>-<n>.png` or `<project_path>/.preview/<page>.png`), never under the repository.
