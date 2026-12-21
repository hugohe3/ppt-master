# AGENTS.md

Project entry point for AI agents in this repository.

**You MUST read [`skills/ppt-master/SKILL.md`](skills/ppt-master/SKILL.md) before any PPT task or repo modification.** It owns global execution discipline and points to [`skills/ppt-master/workflows/routing.md`](skills/ppt-master/workflows/routing.md) (the sole top-level route selector: Generate PPTX, Create Template, Edit Native PPTX); after routing, the selected runtime authority owns its steps, gates, and commands.

**Repository execution anchor**: resolve the absolute repository root from this file's path and retain the absolute `skills/ppt-master` root before the first command. Paths here are repository-relative notation only; expand them through those absolute roots, retain the absolute project path returned by initialization, and never `cd skills/ppt-master` or `cd projects/...`. Keep stderr separate when parsing machine-readable stdout (never `2>&1` upstream of a JSON/XML parser). Invoke each tool once per concrete argument set; never encode flags in scalar shell strings, batch through a shell loop, or add a downstream parser when the tool prints a compact summary.

## Project Overview

PPT Master turns source material into natively editable DrawingML PPTX.

- **Three top-level routes, selected silently** ([`routing.md`](skills/ppt-master/workflows/routing.md)):
  - **Generate PPTX**: **Quick Mode (default)** ([`quick-generate.md`](skills/ppt-master/workflows/profiles/quick-generate.md), one-pass direct authoring with unrestricted defaults for anything left unspecified upfront, full signature native capabilities via `svg_slide.py`, auto-derived PowerPoint themes, verified `--draft`/`--publish-draft` delivery, and optional post-hoc `reconstruct-spec`) or **Guided Mode (opt-in)** ([`generate-pptx.md`](skills/ppt-master/workflows/generate-pptx.md), constraint-first two-stage Confirm UI defaulting every dimension to Unrestricted with optional user constraints or a reference document — no AI style-catalog browsing or 3 recommended directions → single-source `design_spec.md` → optional `spec_review` → deterministic `project_manager.py compile-lock` deriving `spec_lock.md` → lean unified authoring & `quick-verify`). Strict 1:1 [`beautify-pptx`](skills/ppt-master/workflows/profiles/beautify-pptx.md) uses Quick Mode unless the user requests planning or confirmation. [`image-to-pptx`](skills/ppt-master/workflows/profiles/image-to-pptx.md) requires Quick Mode and a vision host. Recorded/self-running/video runs load [`video-design.md`](skills/ppt-master/references/video-design.md) inside the selected runtime.
  - **Create Template** ([`create-template.md`](skills/ppt-master/workflows/create-template.md)): builds reusable `brand`, `style`, `layout`, or `deck` workspaces. Raw PPTX cannot enter Generate as a template workspace — run Create Template first, or route raw PPTX + new content to Edit Native PPTX.
  - **Edit Native PPTX** ([`edit-native-pptx.md`](skills/ppt-master/workflows/edit-native-pptx.md)): `pptx_to_svg.py --roundtrip` workspace preserving unchanged slides byte-for-byte (also used for notes/narration/timings/transitions with `rebuilt=0`).
- **Core authoring references**: compact `svg_slide.py`-first Executor contract in [`executor-base.md`](skills/ppt-master/references/executor-base.md); raw SVG contract in [`shared-standards-core.md`](skills/ppt-master/references/shared-standards-core.md); canvas sizes in [`canvas-formats.md`](skills/ppt-master/references/canvas-formats.md); bundled icons in [`templates/icons/README.md`](skills/ppt-master/templates/icons/README.md). Quick Mode and Guided Mode load the compact resident Executor bundle (`executor-base.md` + confirmed catalog leaves if restricted + `svg_slide.py describe`) before P01; structured-template modules (`executor-structured.md`, `pptx-structure-interface.md`), `executor-notes.md`, deep raw-SVG specialist manuals, standalone CLI docs (`scripts/docs/svg-pipeline.md`, on-demand lookup only — never preloaded for authoring or animations), supporting stages, and non-Generate routes (`Create Template`, `Edit Native PPTX`) load conditionally.

## Required Conventions

- **Style rules**: follow [`docs/rules/`](docs/rules/) when editing prompts under `skills/ppt-master/references/`, Python under `skills/ppt-master/scripts/`, or prose.
- **Prompt layers & ownership**: follow [`docs/rules/prompt-layers.md`](docs/rules/prompt-layers.md) and [`docs/rules/ownership.md`](docs/rules/ownership.md) (one owner per cross-file rule in [`docs/rules/rule-owners.md`](docs/rules/rule-owners.md); craft and minimal authoring contract in prompts, enforced grammar and importer behavior in [`scripts/docs/`](skills/ppt-master/scripts/docs/)).
- **Markdown language**: follow [`docs/rules/language.md`](docs/rules/language.md) — one language per file matching its siblings; non-English text in an English file only as quoted content (trigger text, sample values, rendered labels, proper nouns), never as rule wording. Never hard-code chat reply language.

## Compatibility Boundary

- This repository is a workflow/skill package, not an app scaffold. Do not create `.worktrees/`, CI, or mandatory branches unless requested. Tests live only in `skills/ppt-master/scripts/tests/` ([`docs/rules/code-style.md`](docs/rules/code-style.md) §11).
- On conflict with a generic coding skill, [`skills/ppt-master/SKILL.md`](skills/ppt-master/SKILL.md) wins inside this repository.
