---
description: Main-pipeline control stage for resuming execution in a fresh chat after planning completed.
---

# Resume Execute Stage

> Generate-PPTX control stage for a fresh execution session: [`generate-pptx`](../generate-pptx.md) Steps 1–5 completed in a previous chat and the user wants SVG generation + export. Loads project state from disk and runs Steps 6–7 inside the already selected Generate route.

Context-independent: persisted project artifacts replace the planning session's confirmation dialogue and image-acquisition history. `validation/workflow.log` is a cold audit log, not planning state — never open or replay it while resuming; inspect it only when the user asks to review the prior run.

## When to Run

The user opens a new chat naming a project path with continuation intent — "继续生成 projects/<name>", "resume execution projects/<name>", or a project path plus any other request, in any language, to continue or resume. **Prerequisite**: planning completed in that project, verified by file presence in Step 1; never auto-trigger planning on missing state.

---

## Step 1: Sanity check

`<project_path>/design_spec.md` (approved restrictions, plus §IX when `Outline Mode: planned`) and `<project_path>/spec_lock.md` (compiled execution lock) must both exist; their complete reads happen after the Executor role core loads. When `<project_path>/spec_review/` exists, run `python3 ${SKILL_DIR}/scripts/check_spec_annotations.py <project_path>`; a pending comment or an unacknowledged direct edit means the Design Spec moved after the lock was compiled — return to [`refine-spec`](refine-spec.md) Step 2 before any execution. If either file is missing, stop and recover through [`failure-recovery.md`](../governance/failure-recovery.md) §3 — never enter Step 6, treat an orphan lock as authority, or invent a replacement.

---

## Step 2: Load the Generate authority, proceed from Step 6

Read `${SKILL_DIR}/workflows/generate-pptx.md` and jump to `### Step 6: Lean Unified Authoring (Executor Phase)`, which loads `executor-base.md` (plus [`surface-archetypes.md`](../../references/surface-archetypes.md) when the canvas is non-slide, custom, or cross-format) and applies its context policy: read the complete Design Spec, then the complete lock, once; resolve the effective Speaker Notes / Custom Animations / Narration Audio outcomes from `design_spec.md §I` (missing outcomes default `enabled` / `enabled` / `disabled`; never from the lock).

Before the first SVG, verify every conditional dependency discoverable from that pair:

| File / Directory | Required when | Recovery when missing |
|---|---|---|
| `notes/total.md` | §X records a pre-SVG narration script (supplied final/literal script or Guided Mode self-authored recorded/self-running narration per [`video-design.md`](../../references/video-design.md) §3) | Return to Step 4's pre-SVG narration branch; never rewrite a literal script from memory |
| `images/` plus files whose row status requires existence (`Existing` / `Generated` / `Sourced` / `Rendered`, including any companion `analysis/<name>_coords.json` named in §VIII `Reference` for `script` maps; an absent `Needs-Manual` file is allowed until the Step 7 gate) | `spec_lock images` references any image | By provenance: `Acquire Via: user` / `Existing` is a required manual artifact (`failure-recovery.md` §2, wait for the exact file); a template-bundled bitmap returns to Step 4 template installation (`apply-template-workspace.md`) to restore the workspace; AI, web, slice, or script output uses its `failure-recovery.md` §1 row. Formula markers never create a required image file |
| `templates/` | `spec_lock page_layouts` references any prototype | Restore the workspace through Step 4 template installation and [`apply-template-workspace`](apply-template-workspace.md); if unavailable or invalid, run Create Template again rather than reconstructing a template here |
| Chart/Table reference | `page_visualizations` or legacy `page_charts` references a live key | Failed, missing, or ambiguous resolution is a missing planning dependency and stops this stage |

Validate canonical `family/key` values directly and use `--legacy-bare` only for legacy `page_charts`. Follow [`executor-visualization.md`](../../references/executor-visualization.md) §1 for each result. Only `visualization-svg` requires an existing SVG. A retired Structure bare key requires sufficient meaning in §IX or a return to Step 4.

```bash
python3 "${SKILL_DIR}/scripts/visualization_recall.py" validate <family/key> [<family/key> ...]
python3 "${SKILL_DIR}/scripts/visualization_recall.py" validate --legacy-bare <legacy-key> [...]
```

Then execute [`generate-pptx.md`](../generate-pptx.md) Steps 6–7 verbatim. Resume-specific deltas: when mid-deck, read the latest completed SVG and verified image metadata after checking dependencies; when structured, read the installed template Design Spec and each selected prototype once; read any pre-SVG `notes/total.md` once before P01 (`video-design.md` §3). Use `page-context` only for explicit diagnostics or an unresolved path-SHA question ([`artifact-ownership.md`](../../references/artifact-ownership.md) §1), never as a routine pre-page load.

A newer explicit instruction after final Stage 2 updates only its effective outcome and provenance in `design_spec.md §I`, then resumes at the owning step — no Confirm UI, no lock entry; apply Generate's notes/audio dependency gate before writing and its sidecar suppression rules at export.

**Source verification**: read only the `sources/` passages needed to resolve explicit `Fact IDs` / source references or verify facts, quotes, names, and data required by the current §IX block (or `Required Coverage` in `Outline Mode: unrestricted`), under [`executor-base.md`](../../references/executor-base.md) §2 for binding decisions; verification never authorizes a second outline when `planned`. If a `planned` §IX lacks executable content, stop and return to Step 4 for Design Spec repair.

---

## Step 3: Hand-back

When Step 7 produces `exports/<project_name>_<timestamp>.pptx`, the stage ends; report the export path. Conditional late stages ([`verify-charts`](verify-charts.md), opt-in [`visual-review`](visual-review.md), [`generate-audio`](generate-audio.md)) and Beautify's final `beautify_inventory.py --verify` gate ([`beautify-pptx.md`](../profiles/beautify-pptx.md) §7) run exactly as in continuous mode.
