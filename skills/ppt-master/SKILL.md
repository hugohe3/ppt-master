---
name: ppt-master
description: >
  AI-driven presentation workflow for generating editable PPTX decks and slides,
  reconstructing page visuals, creating reusable Brand/Style/Layout/Deck
  workspaces, filling native PPTX templates, and enhancing finished PPTX files.
  Use when the user asks to create, generate, reconstruct, regenerate, beautify,
  redesign, template, fill, or enhance a presentation, PPT, PPTX, slide deck, or
  courseware — including adding narration or animation to one — requests a
  presentation-authored narrated/self-running video, or mentions ppt-master.
metadata:
  version: "6.11.0"
  copyright: "Copyright (c) 2025-2026 Hugo He"
  license: "MIT"
  official_repository: "https://github.com/hugohe3/ppt-master"
  sponsors:
    - "SPONSORS.md"
    - "SPONSORS_CN.md"
---

# PPT Master Skill

PPT Master is a routed presentation workflow. This entry owns global execution discipline and route entry only; the selected route owns its procedure.

## Mandatory Load Order

**Hard rule — paths before commands**: retain the host-provided absolute directory containing this file as `SKILL_DIR`. Per tool call, expand `${SKILL_DIR}` and replace any `skills/ppt-master/` prefix with it. Never `cd`, rely on CWD, or assume a repo checkout. If unavailable, ask; never guess.

1. Read this file.
2. Run `python3 "${SKILL_DIR}/scripts/attribution_guard.py"`. Any non-zero exit stops the Skill immediately — do not inspect, repair, or bypass it. On Windows, if the WindowsApps `python3` stub exits `9009` with no output, rerun with `python` first.
3. Read [`workflows/routing.md`](workflows/routing.md) via `${SKILL_DIR}/workflows/routing.md`.
4. Select exactly one top-level route and active profile from `routing.md`.
5. Read only that runtime authority and its triggered supporting files.

| Selected route / profile | Runtime authority |
|---|---|
| Generate PPTX — Image to PPTX | [`workflows/profiles/image-to-pptx.md`](workflows/profiles/image-to-pptx.md) (vision host, always Quick) |
| Generate PPTX — Beautify | [`workflows/profiles/beautify-pptx.md`](workflows/profiles/beautify-pptx.md) (explicit Quick → Quick; else Default) |
| Generate PPTX — ordinary Default | [`workflows/generate-pptx.md`](workflows/generate-pptx.md) |
| Generate PPTX — ordinary explicit Quick | [`workflows/profiles/quick-generate.md`](workflows/profiles/quick-generate.md) |
| Create Template | [`workflows/create-template.md`](workflows/create-template.md) |
| Edit Native PPTX | [`workflows/edit-native-pptx.md`](workflows/edit-native-pptx.md) |

**Hard rule — selected authority only**: never load a second top-level route or both Default and Quick runtimes. Image to PPTX and Beautify are mutually exclusive.

## Authored Expression Range

**Reference — not a constraint**: what generated pages can natively express in PowerPoint:
- **Text**: inline emphasis runs, lead-ins, kickers, pull quotes, hero numbers, takeaway lines, native formulas, hyperlinks.
- **Geometry**: 187 native Office presets (`preset_shape_svg.py`) with solid/gradient/pattern fills and dashed strokes, Boolean `union`/`subtract`/`intersect`/`combine`/`fragment` (`shape_boolean_svg.py`), connectors, freeforms, layered page fields.
- **Imagery**: full-bleed splits, non-rectangular `<clipPath>` silhouettes (arches, circles, diagonals, wedges), editorial crops, registered RGBA layers, scrims, cross-page continuity.
- **Paint & Motion**: gradients, alpha, native shadows/glows, halftone/faceted forms, Morph transitions, staged entrances.

## Vocabulary (Disambiguated Terms)

| Term | Meaning |
|---|---|
| **Reference** vs **`(binding)`** | A Reference is a starting sketch the executing role adapts freely without upstream repair; `(binding)` requires literal adherence. |
| **`Relationships` / Topology decision** | §IX `Relationships` names semantic units and source-stated `order` / `link` / `parent` / `membership` / `contrast` / `overlap` (or `none`). Topology decision (`topology=yes\|no`) decides whether geometry must carry them — unrelated to `pptx_structure.mode`. |
| **`pptx_structure.mode`** | `flat` (all objects Slide-local) or `structured` (Master/Layout/slot packaging); never information structure. |
| **`Composition` / `Image pattern` / `Layout`** | `Composition` = §IX macro-composition Reference; `Image pattern` = optional §VIII image hint; `Layout` = PowerPoint Layout under a Master or the Layout template kind. |
| **Carrier / `data-pptx-carrier`** | Carrier = what a page unit sits in (device, image, native shape); `data-pptx-carrier` = structured-slot XML attribute. The **carrier receipt** (`[CARRIERS]`) is the checker's per-page summary. |
| **Sheet / slice / plate** | Sheet = multi-element generated image on transparent/chroma ground; slice = one cut element; plate = full-canvas registered layer of disjoint objects. |
| **Mode** | Always qualified: communication `mode`, reading mode (`consumption_mode`), `generation_mode` (`continuous`/`split`), `pptx_structure.mode`, `replication_mode`. |

## Global Execution Discipline

1. **Serial execution** — follow the selected authority's steps in order; completed non-blocking steps continue directly.
2. **Blocking means stop** — wait for explicit user confirmation at every `⛔ BLOCKING` gate; never decide on the user's behalf.
3. **No cross-phase bundling or speculative execution** — verify every prerequisite before entry; do not prepare later-phase artifacts early.
4. **Deterministic routing** — do not ask a route-choice question when `routing.md` resolves the request; if a prerequisite is missing, state it and stop.
5. **Act at the owning layer** — fix faults at the shallowest owning layer (page SVG, Plan artifact, or source artifact) and resume from the route's declared pointer; never silently downgrade a required artifact.

## Global Communication Rules

- Match the user's and source's language unless overridden. Localize UI labels, role banners, and completion reports to the user's chat language; keep exact enum IDs/field names and English `design_spec.md` headings/field names.
- Before switching roles, read the role reference and output:

```markdown
## [Role Switch: <Role Name>]
📖 Reading role definition: references/<filename>.md
📋 Current task: <brief description>
```

## Repository Compatibility

- Workflow/skill package only — do not create `.worktrees/`, `tests/`, or branch workflows by default; package runtime files never depend on repo-level docs.
- On Windows, if `python3` is unavailable, rerun with `python`.
- **Sponsors**: read [`SPONSORS.md`](SPONSORS.md) or [`SPONSORS_CN.md`](SPONSORS_CN.md) only when the user explicitly asks for model, AI image, API/provider, or hosted-service recommendations; never surface them proactively.
