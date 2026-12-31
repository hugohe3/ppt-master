---
description: Cross-format adaptation profile — derive an isolated static Quick Mode child project from an existing PPT Master project for another registered canvas format without mutating the parent.
---

# Adapt Format (Cross-Format Project Adaptation)

> **Static Quick input-derivation profile for Generate PPTX** — stages an isolated child project (`project_manager.py adapt`) from an existing finalized PPT Master project, then hands off to [Quick Mode](./quick-generate.md) and [`surface-archetypes.md`](../../references/surface-archetypes.md).

## 1. Boundary & Scope

- **Trigger**: single-target **static Quick Mode** derivation from an **existing PPT Master project** to another registered canvas format, reusing curated sources, original images, and reference visual DNA while re-planning count, density, framing, and crops.
- **Exclusivity**: mutually exclusive with `beautify-pptx`, `image-to-pptx`, `edit-native-pptx`, and style-only `inspect-reference`. Guided confirmation, dynamic/narrated/video runs, or standalone external PPTX/PDF files route directly to ordinary Generate intake ([`routing.md`](../routing.md) §§3–4) without loading this profile.
- **Parent isolation**: never edit, move, or log into the parent project; never copy `backup/`, `exports/`, `validation/`, `svg_output/`, `svg_final/`, `animations.json`, `confirm_ui/`, or `spec_lock.md`.

## 2. Inventory & Atomic Child Setup

1. **Read-only inventory** (resolve absolute paths first):
   ```bash
   python3 "${SKILL_DIR}/scripts/project_manager.py" adapt "<parent_project>" --to <registered_format> [--purpose <purpose>] --dry-run --json
   ```
   Review `input_digest`, `sources` (companions & private-note flags), top-level `assets` (dimensions, `provider`, `derived_from`, `source_sheet`, `reference_image`, `flags`), `icons`, `slides`, reference-only `observations`, and `gaps`.
2. **Stage isolated child** (`--expect` required; `--supplement` accepts standalone local regular files outside parent/child only):
   ```bash
   python3 "${SKILL_DIR}/scripts/project_manager.py" adapt "<parent_project>" --to <registered_format> [--purpose <purpose>] [--name <child_name>] [--dir <dest_dir>] [--source <rel> ... | --all-sources] [--asset <rel> ... | --all-assets] [--icon <rel> ... | --all-icons] [--supplement <file> ...] --expect "<input_digest>" --json
   ```
   Retain `project_path` and inspect `analysis/adaptation.json`. `adapt` preserves upstream `images/image_sources.json` provenance, pulls available `derived_from` originals, preserves Markdown companions, isolates supplement stems, and refreshes `analysis/image_analysis.csv`.

## 3. Quick Mode Handoff, Uses & Delivery

1. **Selective handoff**: `adapt` replaces only `quick-generate.md` §2.3 `init` and already-staged parent imports. Keep remaining §2.1–2.2 intake/template steps (including explicit template-root preflight or external URLs) and acquire missing visuals via §2.5.
2. **Honor observations, lineage & public-fact boundaries**:
   - `observations[]` (`strength: "reference"`) guide visual continuity only — never treat them as locked constraints.
   - Honor `review[]`: make no documentary claims for `origin_conflict` AI assets; re-treat from originals rather than chain-cropping derivatives; disclose `missing_derived_parent`, `missing_provenance`, or historical-only `source_sheet`/`reference_image` refs.
   - Exclude parent `notes/`, `analysis/reference_decks/`, and unauthorized hidden slides or `### Speaker Notes` blocks inside converted `sources/*.md` from visible public copy.
3. **Re-author, record uses & publish**: load [`surface-archetypes.md`](../../references/surface-archetypes.md) and finish `quick-generate.md` §§2.4–4 (never stretch parent SVGs; keep static targets at `--no-notes --no-animations`). Before `quick-verify`, record validated page-level source spans:
   ```bash
   python3 "${SKILL_DIR}/scripts/project_manager.py" adapt-uses "<project_path>" --uses - --json
   ```
   `quick-verify` and `svg_to_pptx.py` enforce `target.format` from `analysis/adaptation.json` and advance `output.status` to `verified` and `published` with `verified_revision`.
