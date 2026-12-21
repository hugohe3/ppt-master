---
description: Cross-route stop/continue governance with a concrete recovery matrix and resume map for Generate PPTX.
---

# Failure Recovery Governance

Global stop/continue rules for all three routes plus concrete Generate PPTX handling. §2 applies across routes; §1 and §3 apply only to Generate PPTX. Owning route and stage documents may add narrower handling but never weaken these rules or duplicate the matrix.

**Hard rule**: a failed required artifact blocks the next gate. A failed convenience surface falls back to the canonical channel and does not block the route.

---

## 1. Generate PPTX Recovery Matrix

| Failure point | Blocking | Automatic recovery | User intervention | Resume entry |
|---|---:|---|---|---|
| Confirm UI launch failure | No | Re-check `result.json` once, then chat fallback | No | [`generate-pptx`](../generate-pptx.md) Step 4 chat |
| Confirm UI wait timeout | No (if no final result) | Re-check `result.json` once; server cleanup stays mandatory | Only if page still wanted | Step 4 same stage or chat |
| UI → chat mid-stage switch | Yes until stage confirmed | Per [`confirm-surface.md`](../../references/confirm-surface.md): keep persisted confirmed stages, continue in chat, never relaunch UI | Confirm in chat unless delegated | Step 4 current chat stage |
| Stage 1 done, interrupted with UI selected | Yes until final Stage 2 | Read Stage 1 `result.json` + `template_selection.json`, verify/finish template install if `templates`, write fresh `recommendations.stage2.json`, `--wait-only` | Usually no | Step 4 install / Stage 2 |
| Missing final confirmation | Yes | None | User confirms or adjusts | Step 4 final confirmation |
| Confirmed value / later override missing or weakened in `design_spec.md` | Yes | Repair from retained confirmation + newer instruction (only a fresh stateless recovery reads persisted evidence once) | Only if value cannot be honored | Step 4 Gate 1 |
| `spec_lock.md` changes identity or omits a required anchor or routing | Yes | Repair `design_spec.md` if needed, then rerun `project_manager.py compile-lock` and validate | Only if Design Spec incomplete | Step 4 Gate 2 |
| Execution exposes missing required plan detail | Yes (page) | Repair `design_spec.md` and recompile the lock for binding omissions per [`executor-base.md`](../../references/executor-base.md) §2 | Only if intent changes | Step 4 Gate 1/2 → Step 6 page |
| Fresh / resumed / compacted / unknown context | Yes until rebuilt | Advanced Mode: read Design Spec, then lock, once; reload triggered inputs + latest SVG when mid-deck. Standard Mode: restart cleanly (`quick-generate.md` §1) | No | Advanced Mode: Step 6 page; Standard Mode: §2 |
| `apply-template-workspace` rejects legacy/incomplete template | Yes | Stop; create a new workspace via Create Template from original PPTX/reference and return with its exact root | Only if source/choices missing | Create Template → Step 4 Stage 1 |
| Native formula validation or LaTeX failure | Yes (page) | Repair marker or LaTeX and rerun checker; no formula-image fallback | Only if equation ambiguous | Active SVG authoring |
| AI image generation failure | Advanced Mode: yes; Standard Mode: no (except Image to PPTX required/occluding layers) | Advanced Mode `auto`: try A → B, then ask once to repair/retry, generate manually, or cancel/replan; explicit `api`/`host-native`: retry that path, then ask. Standard Mode drops exhausted AI/slice jobs and replans with native text/SVG or non-AI assets — except Image to PPTX required/occluding layers, which block export ([`image-to-pptx.md`](../profiles/image-to-pptx.md) §§4, 7) | Advanced Mode chooses one outcome; manual files block export | Advanced Mode: Step 5, Step 4 repair, or Step 7 gate; Standard Mode: resource plan |
| Web image search/download failure | No | Adjust query/source per image-searcher rules, then `Needs-Manual` if unresolved | Only if required with no substitute | Step 5 |
| Slice sheet missing | Yes for derived slice rows | Wait for the parent sheet; run `slice_images.py`; rerun image analysis | Yes when the sheet was manual/offline | Step 5 slice handling / Step 7 image readiness gate |
| Strict-alpha slice failure | Yes for every named output | Return the parent to preparation; correct an evidenced key/tolerance mismatch, then enlarge cells or split incompatible shape families and regenerate; a parent never substitutes for its slices | Only after automated recovery is exhausted | Standard Mode §2 resource closure / Advanced Mode Step 5 |
| Scripted visual (`script`) or map coords JSON missing/invalid | Yes for the row | Reset to `Pending`, rerun `geo_map.py` or `project/scripts/<name>.py`, verify image + any named coords JSON before setting `Rendered` (else `Needs-Manual` with target path and §VIII spec) | Only if manual or plan change | Advanced Mode Step 5 / Standard Mode §2 |
| Residual `Pending` or `Failed` image row before Executor | Yes | Re-run the owning path; Advanced Mode AI follows its three-outcome decision and reaches `Needs-Manual` only after manual confirmation; Standard Mode follows its no-AI replan | Only when the owning rule requires a new choice or file | Step 5 terminal-state check |
| User replaces/adds images after analysis | No | Re-run `analyze_images.py` before reading image facts | No | Step 4/5/6 image-fact read |
| Live preview fails to start / closed by user | No | Continue generation; report unavailability | Only if the user requires browser preview | Step 6, or `live-preview` Step 1 on request |
| Browser annotations submitted during generation | No | Defer application until after Step 7 | User asks to apply | `live-preview` Step 2 |
| `svg_quality_checker.py` error | Yes | Inspect the complete issue set from one unfiltered run; fix all errors and chosen warnings in one batch, then verify once — never check between individual fixes | Only if an asset is missing | Step 6 early/final gate |
| `svg_quality_checker.py` warning | No | Continue; preserve compatible user syntax and report material advice | No | Step 6 advisory |
| Missing `notes/total.md` while Speaker Notes is enabled | Yes | Generate notes before Step 7 | No | Step 6 Speaker Notes |
| Step 7 image readiness missing manual files | Yes | None; list exact required filenames and prompts | Yes | Step 7 readiness gate |
| `total_md_split.py` / `finalize_svg.py` failure | Yes | Fix notes or SVG/assets, rerun the failed step | Only if a source asset is missing | Step 7.1 / 7.2 |
| `svg_to_pptx.py` failure | Yes | Without a current passing final report: fix blocking errors from the final checker and rerun until `passed`; otherwise fix conversion and rerun Step 7.3 | Only if a required artifact is missing | Step 6 final gate or Step 7.3 |
| Re-export browser edits after export | No | Rerun the owning final quality gate (`--canonical-authoring --stage final --receipt json`), then Steps 7.2–7.3 | No | Step 6 final gate → Step 7 |

---

## 2. Global Stop/Continue Rules

| Condition | Action |
|---|---|
| Required gate artifact missing | Stop at that gate and name it |
| Optional stage not explicitly requested | Do not run it as recovery |
| Convenience UI/server failure | Fall back to chat or continue without the surface |
| Derived artifact stale | Regenerate from its owning source |
| Required manual artifact missing | Pause and name the exact artifacts; resume only after they exist |
| Validation or export failure | Fix the owning source artifact, then rerun only the failed and affected downstream operations |
| Confirmed execution choice cannot be honored | Keep the confirmed requirement visible; retry the confirmed provider, mode, voice, effect, or path only as its owning workflow allows; if still unavailable, stop, request a new decision, or use the owning workflow's declared recovery. Standard Mode's AI-generation exception is an explicit no-AI replan that preserves the communication job and never substitutes another image source (excluding Image to PPTX required/occluding layers, which block export) |

**Missing values**: for a field in an existing artifact, follow only the requiredness, inference procedure, or fixed default declared by its owning schema or workflow; an active omission with no such rule stops at the owning boundary. Do not extend a fallback by analogy to empty values, inactive conditional fields, whole or derived artifacts, or file-format attributes. Two fallback terms are used across the repository: a **declared-inference / declared-procedure fallback** states its missing condition and a bounded procedure needing no new user decision; a **fixed compatibility default** states the exact value, applied with one warning.

**Forbidden — silent downgrade**: never skip a required gate because a downstream command might tolerate the missing file, and never change a confirmed execution value to keep the route moving. Fix, pause, request a new decision, or apply an explicit profile-owned recovery at the owning boundary.

**Proactive production resolution**: keep final Stage-2 raw fields as evidence; resolve durable outcomes as explicit instruction → final Stage 2 → defaults `enabled` / `enabled` / `disabled`. Audio enables Notes unless explicitly disabled (an explicit notes-off/audio-on conflict stops at Generate's dependency gate). Record outcomes/provenance only in Design Spec §I, never the lock.

---

## 3. Generate PPTX Resume Pointers

Advanced Mode only (Standard Mode keeps no durable planning state and restarts cleanly per [`quick-generate.md`](../profiles/quick-generate.md) §1). **Final confirmation evidence** means the explicit final confirmation in the current chat or `<project>/confirm_ui/result.json` with `status: confirmed` and `stage: final`; planning artifacts alone prove nothing. After that gate, a newer explicit instruction updates only its effective production outcome and provenance in the Design Spec; resume from the owning step without reopening Confirm UI. UI wait entries apply only while UI remains the selected surface; a newer chat-surface instruction follows the in-run switch and resumes in chat.

| Last good state | Resume from |
|---|---|
| Stage 1 confirmed, final Stage 2 missing or unconfirmed, UI selected | Verify `template_selection.json` and Step 4 template installation (for `templates` mode), derive fresh `recommendations.stage2.json` from confirmed Stage 1, then `confirm_ui/server.py <project> --wait-only` |
| Final evidence exists; `design_spec.md` missing (with or without a surviving lock) | Step 4 ([`strategist.md`](../../references/strategist.md) §6.2): read final evidence and [`design_spec_reference.md`](../../templates/design_spec_reference.md) once, author `design_spec.md`, pass Gate 1, run [`refine-spec`](../stages/refine-spec.md) to chat approval if `refine_spec: true`, then read [`spec_lock_reference.md`](../../templates/spec_lock_reference.md) and run `compile-lock` (replacing any orphan; never reconstruct the spec from an orphan lock) |
| Final evidence exists; Design Spec exists, lock missing | Step 4: read final evidence once for Gate 1, run [`refine-spec`](../stages/refine-spec.md) to chat approval if `refine_spec: true` (or `spec_review/` has pending comments/edits), then run `compile-lock` at Gate 2 |
| Both planning artifacts exist but Gate 1 fails | Read final evidence once, repair `design_spec.md`, run `refine-spec` to chat approval if `refine_spec: true` or `spec_review/` has pending comments/edits, then run `compile-lock`; never infer from the lock |
| Gate 1 passes, Gate 2 fails | If `refine_spec: true` without current-spec approval (or `spec_review/` has pending items), finish `refine-spec` approval first; then correct the offending spec fields and rerun `compile-lock` and validation |
| No final evidence | If `result.json` proves Stage 1, resume at Stage 2; else restart Step 4 at Stage 1 (never infer choices from partial artifacts) |
| Both planning artifacts complete, split mode selected | [`resume-execute`](../stages/resume-execute.md) |
| Images acquired, SVGs not started | [`generate-pptx`](../generate-pptx.md) Step 6 |
| SVGs complete; Speaker Notes enabled, notes missing or pre-SVG notes unvalidated | Confirm final checker passed on current SVGs → Step 6 Speaker Notes (author or validate pre-SVG `notes/total.md`) → unrun conditional gates (`verify-charts`, opt-in `visual-review`) → motion |
| SVGs complete; Notes off | Confirm final checker passed on current SVGs → unrun conditional gates (`verify-charts`, opt-in `visual-review`) → conditional motion → Step 7.2 and `--no-notes` export |
| SVGs and validated notes complete | Confirm final checker passed on current SVGs → unrun conditional gates (`verify-charts`, opt-in `visual-review`) → conditional motion (`animations.json` if enabled) → Step 7.1 |
| Step 7.1 complete | Step 7.2 |
| Step 7.2 complete, PPTX missing | Step 7.3 |
| Browser annotations saved after export | [`live-preview`](../stages/live-preview.md) Step 2 |

**Default — resume at the owning failed step**: do not restart planning or regenerate prior artifacts unless the owning source changed.
