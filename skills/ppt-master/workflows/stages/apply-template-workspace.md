---
description: Generate-PPTX runbook for validating and installing selected Brand, Style, Layout, and Deck workspaces as separate project-local specs.
---

# Apply Template Workspace Stage

> Run from [`generate-pptx.md`](../generate-pptx.md) Step 4 only after Stage 1 confirms at least one exact template workspace; [`quick-generate`](../profiles/quick-generate.md) enters only for exact roots or a current Create Template handoff. Never load for free design, bare names, or style descriptions. This stage applies the completed selection; it never chooses a workspace or changes the communication contract.

## 1. Gate and Normalize Inputs

🚧 **GATE**: Guided Mode Stage 1 confirmed a non-free selection, or Quick Mode received exact roots directly from the user/current Create Template handoff — in Quick Mode that input is the complete selection authority (no Confirm UI recommendations or selection receipt). Every selected input resolves to one current contract:

| Input shape | Spec and SVG source | Asset source |
|---|---|---|
| Current workspace root | `<root>/templates/design_spec.md`, or one `design_spec.<kind>.<id>.md` per kind, plus `<root>/templates/` | Existing `<root>/images/` and `<root>/icons/` |
| Current Create Template handoff | Its exact validated library or project workspace root | Portable sibling `images/` and `icons/`; already installed only when the root is the target project |

Spec naming and kind declaration follow [`templates/README.md`](../../templates/README.md); a root exposing several kind-qualified specs contributes all of them. Never accept only another project's inner `templates/` directory — that omits sibling assets.

| Source label | Resolution rule |
|---|---|
| `library` | The normalized root matches a registered entry at `templates/<kind_dir>/<id>/` or `templates/local/<kind_dir>/<id>/` |
| `explicit` | The user or Create Template supplied an exact root not registered at that canonical index-derived root |

Discovery follows [`routing.md`](../routing.md) §7; labels affect provenance only, never validation, precedence, or installation.

**Selection cardinality**: at most one root per kind; all four kinds may coexist. A multi-kind explicit root contributes all its specs atomically and combines only with non-overlapping kinds; reject duplicate kinds before validation.

**Hard rule — raw source boundary**: a raw PPTX is not a template workspace. Follow [`routing.md`](../routing.md) §4's three-way boundary: reference 1–N raw PPTXs for one-off style/layout inspiration with new content → Generate PPTX + `project_manager.py inspect-reference` (out of `sources/`); explicitly keep one raw PPTX shell intact with targeted edits → [`edit-native-pptx`](../profiles/edit-native-pptx.md); build a recurring reusable template → [`create-template`](../create-template.md) first. Never add Master/Layout/placeholder structure directly to an existing PPTX or SVG project.

**Current-contract gate**: reject a flat-root, semantic-legacy, or incomplete structured package under [`pptx-structure-interface.md`](../../references/pptx-structure-interface.md) §3; a new workspace comes from Create Template.

## 2. Read the Matching Schema

Read [`templates/README.md`](../../templates/README.md), then only the README for each supplied kind:

| Kind | Schema | Owned segment |
|---|---|---|
| `brand` | [`templates/brands/README.md`](../../templates/brands/README.md) | Identity: color, typography, logo, voice/tone, icon style |
| `style` | [`templates/styles/README.md`](../../templates/styles/README.md) | Direction/method: communication method, visual language, composition, information-expression defaults |
| `layout` | [`templates/layouts/README.md`](../../templates/layouts/README.md) | Structure: canvas, page structure, semantic text roles, page types, SVG roster |
| `deck` | [`templates/decks/README.md`](../../templates/decks/README.md) | Application plus integrated identity and structure |

A Layout created with `mirror` stays eligible only when its source is brand-neutral and application-neutral; keep a branded or application-bearing source as a Deck or re-author it through `standard` / `fidelity`. Validation runs automatically inside `apply_template.py` in §4 (run `svg_quality_checker.py "<workspace_root>/templates" --template-mode --canonical-authoring` separately only when pre-validating before install, and pass `--skip-validation` to §4 only when every `--root` in that command already passed this check in this turn).

## 3. Structured Preflight

Before copying a Deck or Layout workspace (Brand and Style skip this), inspect every SVG root and slot against [`pptx-structure-interface.md`](../../references/pptx-structure-interface.md) §2, and reject a legacy contract (§3) instead of repairing it in the target project.

## 4. Install Each Distinct Root Once

Validate each normalized root once. The effective structural owner is Layout when selected, otherwise Deck; install only its SVG/non-bitmap structural payload, but install every selected spec. A library root's bare `templates/design_spec.md` installs as `design_spec.<kind>.<id>.md` (`<id>` from its frontmatter); a project root's qualified specs keep their validated filenames. Never merge spec bodies, and never copy one multi-kind root's shared SVG or asset pool once per kind. `templates/design_spec.md` is never valid beside qualified project specs. Prepend exactly one provenance line under each copied spec's H1 and leave the rest untouched (an in-place root is not rewritten):

```markdown
> **Installed from**: `skills/ppt-master/templates/brands/mckinsey/` (library)
```

**Root mapping & command**: `apply_template.py` validates each root (use `--skip-validation` only when every `--root` in that invocation already passed §2's checker in this turn; add `--dry-run` to inspect first), checks collisions and duplicate kinds before writing, copies each spec to its qualified destination with its provenance line, copies only the effective structural owner's roster/non-bitmap files (including mirror `source_themes.json`, preserving inline `<metadata type="application/json">` and `data-pptx-native-authority="json"`) plus package-owned `images/` and `icons/` once (rejecting assets/exports in Style-only library packages; ignoring `exports/`), handles in-place staged replacement when Layout supersedes an in-place Deck roster, and emits the completion receipt ([`template-tools.md`](../../scripts/docs/template-tools.md#apply_templatepy)):

```bash
python3 ${SKILL_DIR}/scripts/apply_template.py <project_path> --root <workspace_root> [--root <workspace_root> ...]
```

**Hard rule — project-local consumer boundary**: after installation, Guided Mode final Stage 2, Quick Mode's agent before authoring, and every later role read only `<project_path>/templates/` and the project-local `images/` / `icons/` pools; the library or external root is installation input only.

Template SVGs are complete Slide authoring prototypes (Master + Layout context already resolved), so `page_layouts` selects one directly; standalone Master/Layout definition SVGs are invalid, and an unselected authored prototype may still back a reusable Layout definition. Guided Mode records `page_layouts` and the structure lock; Quick Mode freezes the natural-language application paragraph in active context and writes the Master/Layout/slot contract directly into the output SVGs, staying flat only without a structure owner or under an explicit visual-only instruction. For a template-owned Chart/Table carrying `data-pptx-native-authority="json"`, the installed inline JSON remains the object's authority: a page may keep or regenerate the preview from that JSON but never derives replacement JSON from the preview.

## 5. Segment Precedence Is Resolved While Reading

Installation copies specs; it never merges them. The consuming role — Guided Mode final Stage 2 through [`strategist-template.md`](../../references/strategist-template.md), or Quick Mode's agent before authoring — reads every installed `design_spec.<kind>.<id>.md` and resolves the segments in context; asset collisions are rejected at install time (§4), segment conflicts are a reading decision. Never reinterpret the confirmed Stage-1 contract here: Guided Mode obtains any additional material conflict decision through chat after Stage 1 without reopening selection; Quick Mode follows explicit conflict instructions, and an unresolved material conflict is a hard prerequisite handled in chat, never by Confirm UI or path order.

### 5.1 Different Kinds

| Segment | Starting owner |
|---|---|
| Identity | Brand, otherwise Deck, otherwise unresolved until the consuming plan; Style color/type/icon/image values are direction candidates, never identity truth |
| Structure | Layout when present, otherwise Deck, otherwise free design until the consuming plan; Style owns no canvas, prototype, Master/Layout, slot, or page mapping |
| Reusable application context | Deck only; preserved for comparison, never the current project's application contract |
| Direction / method | Style when present, otherwise unresolved; Deck prototypes and Signature facts inform compatibility but do not own this segment |

Apply each segment wholesale; never mix fields implicitly. **Constraint-first propagation**: only sections and fields explicitly locked in an installed template populate Guided Mode's Stage-2 constraint board / `spec_lock.md` (or Quick Mode's active constraints); any dimension omitted or left `unrestricted` in the template (such as unstated typography, voice, icons, image sourcing, or visual styling) remains **Unrestricted** downstream — never invent fake locks from template omissions. Brand or Deck identity overrides Style's identity-adjacent defaults; a Style direction adapts to that identity but cannot relabel its candidates as brand facts. **Hard rule — an owned segment governs visual weight, not only values**: when an owner declares how a value dominates, recedes, or stays rare, that instruction carries the value's authority; a Style's whitespace tendency never demotes a Brand's dominant color to an accent. Before Style overlays Layout or Deck guidance, verify its method fits the structure (and, for Deck, its reusable context); on mismatch require omitting Style or choosing a compatible pair, never silently weakening a segment. Field-level micro-adjustments such as a primary-color override are not a workspace selection: Guided Mode carries them into the Stage-2 confirmation fields, Quick Mode treats them as direct authoring constraints.

### 5.2 Selection Conflicts

Duplicate kinds are selection errors: Guided Mode returns them to Stage 1, Quick Mode asks for narrower roots. Layout plus Deck is valid — Layout owns structure, Deck keeps its other segments. Never split a multi-kind root, average same-kind specs, or choose by path order.

### 5.3 Installed Set

Each installed file keeps its own frontmatter `kind` and `<id>`; nothing is relabelled or merged. Routing is derived while reading — structure from Layout, else Deck; identity from Brand or Deck; direction from Style. A project-local Brand + Layout pair does not become a reusable library Deck.

**Completion receipt**: retain `apply_template.py`'s structured receipt (`roots`, `sources`, `kinds`, `segments`, `active_roster`, `install`, `installed_specs`).

## ✅ Template Workspace Applied

- [x] Every selected input was an index-derived library root or an exact explicit/Create Template root satisfying a listed contract
- [x] Every kind schema passed preflight; structured SVG checks ran only for Layout/Deck inputs
- [x] Duplicate kinds and destination collisions were rejected before one atomic install; Layout-over-Deck precedence selected exactly one active roster
- [x] `<project_path>/templates/` and portable sibling assets are complete and the only downstream template source
- [ ] **Next**: Guided Mode continues [`generate-pptx.md`](../generate-pptx.md) Step 4 Stage 2 (UI branch after server selection/install verification; chat branch with its confirmed summary); Quick Mode returns to [`quick-generate`](../profiles/quick-generate.md) §2
