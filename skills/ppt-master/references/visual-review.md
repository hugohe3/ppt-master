# Visual Review Rubric

> Per-page visual self-check rubric for slide SVGs, read by the subagents spawned during the [`visual-review` stage](../workflows/stages/visual-review.md). The renderer contract lives in [`svg-pipeline.md`](../scripts/docs/svg-pipeline.md#visual_reviewpy).

## §0 Prerequisites

Required order: Executor finishes pages → inline expansion + `svg_quality_checker.py --canonical-authoring --stage final --receipt json` passes → `visual_review.py` renders PNG → this rubric runs (after any fixes, Guided Mode finishes via `project_manager.py quick-verify`). If the static checker has not run or failed, abort with status `prereq_failed`. Do not re-check what it already enforces: id uniqueness and XML well-formedness, canvas/structural checks, informational spec-lock comparison, `animation_config` compliance. Note that the checker only warns outside the union of declared font-size anchors and does not enforce per-role mapping — verify structural-role font mapping per [`executor-base.md`](./executor-base.md) §2 (free display sizing) and [`executor-structured.md`](./executor-structured.md) §1.1 (mirror exception).

## §0.1 Subagent inputs

Each subagent processes a batch of pages (§6.1) with these inputs: (1) the page batch — `(svg_path, png_path, page_role, canvas)` records (`svg_path` under `<project>/svg_output/`, `png_path` under `<project>/.preview/`, `page_role` read first from the SVG root `data-pptx-page-role`, then locked page rhythm / §IX context, defaulting to `content` only when absent — valid `Outline Mode: unrestricted` projects omit §IX cleanly without a compatibility warning — and `canvas` copied verbatim from the renderer record); (2) this rubric's path; (3) `<project>/design_spec.md` read-only — §IX is the truth for what the page should deliver when `Outline Mode: planned` (otherwise `Required Coverage` governs); (4) `<project>/spec_lock.md` read-only; (5) a Style Review Focus excerpt, only when an installed `templates/design_spec.style.<id>.md` exists and defines §VII, with its source path and exact §VII wording; (6) writable `<project>/.review/`.

Read inputs 2–5 once at the start, then iterate the batch sequentially: apply the rubric → apply any Style supplement → write `<project>/.review/<page>.json` → next page. Style Review Focus is supplemental acceptance context, not a second rubric: it cannot add Hard rules, weaken §§1–3, or authorize content, identity, or structural edits. Record a clearly unmet focus item as `rule: "STYLE"`; fix it only when the rubric already permits that atomic edit, otherwise add a `needs_human_items` entry with a suggested fix.

## §1 Hard rules (fix every hit)

| # | Category | Trigger | Permitted fix |
|---|----------|---------|---------------|
| H1 | Out-of-bounds | visible element bbox outside `canvas.view_box` (exempt intentional edge-bleed artwork and valid wholly off-canvas Morph endpoints carrying `data-pptx-morph-staging="true"`) | shrink or reposition into canvas |
| H2 | Text overflow | text bbox extends past its visual container | reduce font-size or line-break |
| H3 | Text overlap | two `<text>` bboxes intersect (tspans within one text excluded) | reposition or resize |
| H4 | Readability | contrast < 4.5 (small text) / < 3.0 (font-size ≥ 24px), or text directly atop a complex image with no scrim | when neither color is a brand token: position-only escape — add a `<rect>` scrim under the text, raise the text to ≥ 24px so the 3.0 threshold applies, or deepen the stops of a `decoration` gradient already under the text (same geometry and technique, sibling pages of that Layout alike); when either color is a brand token: do not edit → §1.1 |
| H5 | Structural font-role drift | structural text visibly uses the wrong `spec_lock.typography` role (checker only checks the anchor union; exempt free display sizing and `mirror` per `executor-base.md` §2 and `executor-structured.md` §1.1) | align to the declared role anchor `±2px` (never edit `mirror`) |
| H6 | Element collision | rect/circle/path bboxes overlap with z-order violating semantics | open spacing |
| H7 | Declared page chrome displaced | page number / header / footer explicitly declared by `design_spec §IX`, `spec_lock.md`, or the installed template with a concrete anchor is covered, missing, or outside `canvas.view_box` | restore only that declared chrome; never invent undeclared chrome |
| H8 | Image rendering broken | `<image>` empty / broken / severely distorted | fix `href`; for `adaptive`, choose `meet` or a safer crop; a new complete-display requirement returns to §VIII `Crop Policy` and lock projection |
| H9 | Missing key element | element required by `design_spec §IX` absent from the render (unavailable when `design_spec.md` lacks §IX) | escalate to `needs_human` (never invent or add copy/content here per §3) |

Detection order, sequential within one subagent: H1 → H2 → H5 → H7 (structure), H3 → H6 (collisions), H4 (readability), H8 → H9 (content).

### §1.1 Brand-token contrast escalation

If H4 fires and the foreground or background is a brand token from `spec_lock.md`, the violation repeats on every page using that token, so do not touch the SVG — even a scrim or size escalation is a brand-level decision. Record the finding under `needs_human_items` with `rule: "H4"`, the element selector, and a `suggested_fix_summary` naming brand-level options (e.g. "raise body-text token from `#6E7681` to `#8B949E` deck-wide"), and append it to `<project>/.review/brand_review.json` (append-only, one entry per distinct token+context pair). Any unresolved `needs_human_items` entry (brand H4, H9, S10, or §3 escalation) takes precedence over `ok` / `fixed` — finish the page with `status: "needs_human"` even if other permitted atomic fixes were applied alongside. The orchestrator aggregates brand findings at the end of the run.

## §2 Soft rules (act only when clearly bad)

When in doubt, leave it — under-fixing beats oscillation. A soft hit whose same condition plainly recurs on pages outside the batch is a deck-wide choice: leave it, record it under `untouched_concerns` with reason `deck_wide`, and the aggregating agent applies or drops it once for every page.

| # | Category | Trigger | Fix direction |
|---|----------|---------|---------------|
| S1 | Vertical rhythm tight | within one logical text block, consecutive baselines gap < 1.05× the larger font-size | open to 1.15–1.3× |
| S2 | Broken grouping gap | unintentional vertical gap inside one logical block breaks visual grouping (`breathing` pages and deliberate negative space exempt) | tighten only the broken internal gap |
| S3 | Intended anchor missed | hero/title block clearly displaced from a concrete anchor explicitly declared by §IX, the lock, or the template; intentional asymmetry, negative space, and image-focal placement are exempt | restore toward the declared anchor |
| S4 | Alignment drift | same-column `x` or same-row baselines differ by > 4 px and are meant to share a grid line | snap to grid |
| S5 | Unintentional peer-row drift | visibly equal peer row has accidental uneven `x`-spacing (intentional asymmetry exempt) | normalize peer spacing |
| S6 | CJK letter-spacing | CJK `letter-spacing / font-size > 5%` | reduce to ≤ 2% |
| S7 | Decorative accents compete | several unlocked colors with no semantic role visibly compete with each other and the intended primary emphasis; brand, natural-media, data-series, status, and other semantic colors are exempt | consolidate only competing decorative colors into existing accents |
| S8 | Emphasis mismatch | most prominent element ≠ the element §IX declares as the page's primary | rescale within §3 bounds or escalate `needs_human` |
| S9 | Image-text relationship | caption visually detached from its image, or text on a busy image without scrim (never delete a planned image — escalate if misplaced/broken) | tighten caption / add scrim / escalate |
| S10 | Breathing overloaded | `breathing` page crowded into dense clutter losing its single focal rest | escalate to `needs_human` (layout restructuring is out of scope per §3) |

## §3 Don't-touch

Equal weight to §1: brand decisions (color tokens, font families, geometry style from `spec_lock.md` / brand directory); layout restructure (column counts, chart types, sections); mirror prototypes and protected Master/Layout atoms (never alter frozen text topology, font sizes, line breaks, geometry, fills, or add scrims on `mirror` pages or protected template layers — escalate any hit requiring such edits to `needs_human`); content (no added or removed copy — only position, font-size within the role anchor `±2px`, spacing, letter-spacing, alignment, scrim); other files (`design_spec.md`, `spec_lock.md`, `animations.json`, `image_prompts.json`, `images/`, other pages' SVGs); atomicity (one edit per fix, no bulk multi-element replacement). A "violation" that requires reinterpreting `design_spec.md` → `needs_human` with a one-line `suggested_fix_summary`.

## §4 Iteration protocol

### §4.0 Iteration 0 — PNG sanity check

Before any rule: the PNG exists and is non-empty, its dimensions equal `canvas.png_width` × `canvas.png_height`, and `visual_review.py` reported `"all_background": false` (note the renderer exempts sparse-text slides and may skip pixel analysis when unavailable). Any failure → `render_failed`, abort.

### §4.1 Iteration loop

Default budget is **1 iteration**; more requires explicit opt-in in the orchestrator prompt and roughly doubles render cost per iteration. Iteration 1: scan all Hard + Soft → fix → re-render only if budget ≥ 2. Iteration 2 (opt-in): re-verify changed elements + scan for new Hard hits → fix → re-render. Iteration 3 (opt-in): report only. Hard rules have no per-round cap; Soft rules ≤ 2 fixes per iteration, remainder to `untouched_concerns`.

### §4.2 Termination conditions

Rollback: a fix introduces a new Hard hit → `cp` the backup back, status `needs_human`, record "rolled back fix X — created Hard Y". Soft thrash (budget ≥ 2): iteration 2 introduces a new Soft hit → stop, `needs_human`, "fixes are competing". Clean exit: zero unresolved `needs_human_items`, zero Hard hits, and ≤ 1 Soft hit remaining → `ok` if nothing was applied, `fixed` otherwise (any unresolved `needs_human_items` forces `status: "needs_human"`).

### §4.3 Backup discipline

Before the first edit on a page in iteration `N`: `cp <project>/svg_output/<page>.svg <project>/.review/backup/<page>.iter<N>.svg`; record the path in every finding's `backup_path`.

## §5 Output schema

Write one JSON file per page at `<project>/.review/<page>.json` with keys: `page`, `page_role`, `canvas` (`view_box`, `width`, `height`, `png_width`, `png_height`), `status` (`ok|fixed|needs_human|render_failed|prereq_failed`), `iterations_run`, `screenshot_paths[]`, `findings[]` (`iter`, `rule`, `severity`, `evidence`, `fix_applied` `{element, before, after}`, `verified_in_iter`, `backup_path`), `untouched_concerns[]` (`rule`, `evidence`, `reason: soft-cap reached|ambiguous_design_intent|deck_wide`), `needs_human_items[]` (`rule`, `suggested_fix_summary` — never a bare problem description), and `design_intent_check` (`spec_says`, `render_delivers`, `note`).

## §6 Dispatch & messaging contract

### §6.1 Orchestrator → subagent (batched dispatch)

Partition N pages into `ceil(N/K)` batches of ≤ K pages (default **K = 5**; K = 3 for high-fidelity short decks, K = 10 for large decks) and spawn parallel batch subagents in one turn with self-contained absolute paths for inputs 1–5 and full batch records (`subagent_type: general-purpose`; Read/Edit/Bash `cp`/Write; no playwright — orchestrator pre-renders; works with anonymous subagents when `name`/`team_name` are unavailable).

### §6.2 Subagent → orchestrator

The subagent's final action before idling is `SendMessage(to=<lead>)` listing one JSON path per processed page and a ≤150-word summary of the batch; idling without messaging or with a partial batch is a violation. A mid-batch abort still sends the report with aborted pages marked `needs_human` or `render_failed`.

### §6.3 Orchestrator → main agent

The orchestrator's final action is `SendMessage(to=<lead>)` with the aggregate table (page × status × hard_hits × soft_hits × fixes_applied × needs_human_reason), one ≤150-word plumbing verdict, and the `brand_review.json` path if any §1.1 aggregation occurred.

### §6.4 Concurrency

Serialize all `visual_review.py` calls from the orchestrator (the script's `<project>/.preview/.render.lock` is POSIX `fcntl`-based and no-op where `fcntl` is absent); subagents never invoke the renderer directly.

## §7 Renderer expectations

`visual_review.py` is a pure render-and-validate tool: it never edits SVGs and reads no rule from this rubric. Its output, canvas, lock, and exit-code contract is documented in [`svg-pipeline.md`](../scripts/docs/svg-pipeline.md#visual_reviewpy).
