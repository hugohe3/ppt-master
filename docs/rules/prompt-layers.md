# Prompt Content Layers

> Which content belongs in a prompt file at all, and where each kind lives. Applies to every file the runtime loads: `skills/ppt-master/references/`, `skills/ppt-master/workflows/`, `skills/ppt-master/templates/*.md`, `SKILL.md`, and `AGENTS.md`. [`prompt-style.md`](prompt-style.md) governs how those files are written; this rule governs what goes into them.

The prompt files are read by a model before it plans a deck and hand-writes SVG slides. Everything in them competes for the model's attention with the design decisions it is about to make. A paragraph earns its place only by being craft, minimal contract, or the owning statement of a procedure; the fourth kind never enters a prompt file.

---

## 1. The three kinds

| Kind | Test | Lives in | Example |
|---|---|---|---|
| **Craft** — design judgment | Changes the choice or relationship of visual elements, or what a page communicates | Once, in the phase that decides it | Focal hierarchy, continuity, use of negative space, subject fit, and consistent light direction |
| **Contract** — minimal form | Native authoring differs from ordinary SVG or requires non-obvious tool parameters | Beside the craft that uses it, in the shortest precise form | Same-`x` paragraph continuations, a nested picture-crop wrapper, or a shared Boolean cutter |
| **Procedure** — what to run, in what order, with which gate | It is a step, command, gate, or checkpoint of one route or stage, and the model executes it rather than judges it | The route authority or stage runbook that owns that step, once; every other file points to the step | `project_manager.py init` in Generate Step 2, the early/final gate commands and their cadence, the confirm-server launch/wait/shutdown sequence, `[TEMPLATE_BRIEF_CONFIRMED]` |
| **Tool documentation** — converter and importer behavior | The checker or exporter already enforces it, or it describes import/normalization/`--strict` behavior, or it restates a procedure another file already owns | `skills/ppt-master/scripts/docs/`, never a prompt file | Accepted-but-warned spellings, DrawingML numeric ranges, crop-transport quantization, closed transform/path grammars, server lifecycle, sidecar schemas |

**Hard rule — enforced grammar is not prose**: a rule that `svg_quality_checker.py` or `svg_to_pptx` preflight already rejects needs nothing in the prompt beyond its canonical form. The failing check teaches the boundary at the moment it matters, with the exact message; a paragraph read before authoring cannot compete with that.

**Hard rule — retain selection cues** — Keep the condition that changes a construction choice, including native mapping differences that affect fidelity. Show syntax only where native authoring diverges from ordinary SVG or requires non-obvious helper parameters. Leave elementary visual recipes, preset shortlists, sample palettes, and canned combinations out of role prompts.

---

## 2. Where each kind lives

| Location | Holds | Loaded by |
|---|---|---|
| `references/<role>*.md` | Craft and contract, one owner per rule, organized by the phase that decides it (Guided Mode Strategist / Executor or Quick Mode §§2–4) | The runtime load sets in `scripts/prompt_audit_manifest.json` |
| `workflows/**.md` | Procedure — the route's steps, commands, gates, and checkpoints — plus the craft that only that route decides; the owner of each cross-file rule is recorded in [`rule-owners.md`](rule-owners.md) | The runtime load sets |
| `scripts/docs/<topic>.md` | Tool documentation. A contract reference that mirrors a prompt file keeps that file's section numbers (`svg-contract.md` §1.1–§2.2 mirror `shared-standards-core.md`, Part II §6.2–§6.10 mirror `svg-effects.md`) so a pointer resolves in either direction | Nobody during generation; `coverage.exempt` in the manifest with a reason |
| `templates/*_reference.md`, `templates/schemas/*.json` | Artifact grammar for the authored `design_spec.md` and the deterministically compiled `spec_lock.md` (`compile-lock` output contract) | `design_spec_reference.md` is read at authoring time; `spec_lock_reference.md` and schemas are on-demand/diagnostic references |

**Hard rule — recall first, craft second, boundary last** — Start with the full capability vocabulary or routes to it. Keep the choice and its test together, then state the boundary the tools cannot enforce. Use one labelled paragraph or table per decision. A capability index tells the author what is available without assigning a visual treatment to each page type.

**Hard rule — one owner, pointers elsewhere**: a rule is stated in full in exactly one file. Every other file that needs it carries a pointer naming the file and section, not a paraphrase. A paraphrase is a second owner: it drifts, contradicts the original after the next edit, and doubles the tokens. The cross-file duplicate check in `prompt_audit.py` catches verbatim copies only; paraphrases are caught by reading.

**Hard rule — compact capability menus stay resident; deep raw-SVG and stage-specific manuals load conditionally**: Guided Mode planning reads its compact confirmation bundle plus the three catalog `_index.md` files (`modes/`, `visual-styles/`, `image-renderings/`, without preloading detail leaf files or Executor's raw-SVG manuals), and Generate Executor loads the compact `svg_slide.py`-first authority plus the four lightweight capability menus (`executor-base.md`, `preset-shape-vocabulary.md`, `chart-vocabulary.md`, `table-vocabulary.md`, `icons/README.md`, confirmed or on-demand selected mode/style leaves, plus `svg_slide.py describe`) before P01, so every native PowerPoint capability is known upfront without preloading heavy raw-SVG XML manuals. Mutually-exclusive structured-template references (`executor-structured.md`, `pptx-structure-interface.md`), `executor-notes.md`, raw-SVG core (`shared-standards-core.md`, `semantic-svg.md` for structured/OCR/raw authoring), deep specialist manuals (`svg-effects.md`, `native-shape-authoring.md`, `native-data-interface.md`, `executor-image.md`, `svg-image-embedding.md`, `executor-web-image.md`, `image-layout-patterns.md`, `image-layout-spec.md`, `executor-chart.md`, `executor-table.md`, `executor-visualization.md`, `executor-structure.md`, `topology-assembly.md`, `native-formula.md`, `native-hyperlinks.md`), resolved Chart/Table catalog files, and independent pre/post stages (acquisition, video, animation, chart verification, visual review) load conditionally in their owning route step or on demand.

---

## 3. Moving content out of a prompt file

Run this procedure paragraph by paragraph; do not classify by section heading.

1. **Verify enforcement.** `grep` `scripts/svg_quality/` and `scripts/svg_to_pptx/` for the rule's tokens. Enforced → the whole paragraph moves to `scripts/docs/`. Unenforced but export-affecting → one line stays. Unenforced and not export-affecting → it was never a contract; decide whether it is craft or noise.
2. **Extract the selection cue** before moving the rest (§1 above).
3. **Keep the canonical form** in the generated spelling. Show a minimal example only when §1 calls for syntax.
4. **Sweep references** after removing or renumbering a section: `grep -rn "<file>.*§<n>"` across `skills/` and `docs/`. A pointer to a section that no longer exists is a silent loss.
5. **Update the manifest**: move the file between load sets if its role changed, add a `coverage.exempt` entry with a reason for a new tool document, lower the file budget to the new size (budgets are fixed upper bounds; 1000-token increments for large files), and refresh or remove any `schema_grammars` projection whose paragraph you edited.
6. **Run `python3 skills/ppt-master/scripts/prompt_audit.py`** and record the per-file and per-load-set numbers in the commit message.
7. **Review for strength and reach** ([`prompt-style.md`](prompt-style.md) §13): a `Hard rule` that vanished from both the prompt and the tool document, a positive capability statement that no loaded file carries any more, and a gap specific to Quick Mode (which loads no Strategist module) are the three regressions this kind of edit produces.

---

## 4. What this rule does not permit

- Deleting craft to hit a token target. The ceiling in [`ownership.md`](ownership.md) is met by moving the other kinds, never by thinning design judgment.
- Compressing several rules into one sentence to save lines. Length is counted in decisions per paragraph ([`prompt-style.md`](prompt-style.md) §3.1); a long sentence with nested exceptions is bloat in a different shape.
- Turning a `Hard rule` into a pointer to a tool document when no tool enforces it.
- Restating a moved rule "briefly" in the file it left. Brief restatements are the mechanism that produced the bloat.
