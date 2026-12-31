---
description: Maintainer-only registry of PPT Master's route and supporting-workflow inventory.
---

# Workflow Registry

Maintainer-only inventory for adding, moving, or removing workflow documents. Runtime task execution does not consume this file.

## 1. Route Authorities

| ID | Class | Authority path |
|---|---|---|
| `generate-pptx` | Top-level route | Quick Mode (default) [`profiles/quick-generate.md`](./profiles/quick-generate.md) or Guided Mode (opt-in) [`generate-pptx.md`](./generate-pptx.md) |
| `create-template` | Top-level route | [`create-template.md`](./create-template.md) |

## 2. Supporting Documents

| ID | Class | Path | Parent / lifecycle slot |
|---|---|---|---|
| `edit-native-pptx` | Source-preserving profile | [`profiles/edit-native-pptx.md`](./profiles/edit-native-pptx.md) | Existing-PPTX `--roundtrip` edits & `rebuilt=0` delivery overlays (isolated workspace, never `svg_output/`) |
| `image-to-pptx` | Generation profile | [`profiles/image-to-pptx.md`](./profiles/image-to-pptx.md) | Quick Mode only, page-frame normalization plus text-removed base, native text, and checked registered layers |
| `beautify-pptx` | Generation profile | [`profiles/beautify-pptx.md`](./profiles/beautify-pptx.md) | Generate PPTX |
| `adapt-format` | Generation profile | [`profiles/adapt-format.md`](./profiles/adapt-format.md) | Cross-format project adaptation (`project_manager.py adapt` → Quick Mode + `surface-archetypes.md`) |
| `quick-generate` | Generation profile | [`profiles/quick-generate.md`](./profiles/quick-generate.md) | Quick Mode direct authoring and verified export |
| `apply-template-workspace` | Template-input stage | [`stages/apply-template-workspace.md`](./stages/apply-template-workspace.md) | Non-free Guided Mode Stage-1 selection after confirmation, or Quick Mode direct exact-root input |
| `create-brand` | Template child workflow | [`create-template/create-brand.md`](./create-template/create-brand.md) | Create Template |
| `create-style` | Template child workflow | [`create-template/create-style.md`](./create-template/create-style.md) | Create Template |
| `create-layout` | Template child workflow | [`create-template/create-layout.md`](./create-template/create-layout.md) | Create Template |
| `create-deck` | Template child workflow | [`create-template/create-deck.md`](./create-template/create-deck.md) | Create Template |
| `topic-research` | Research/source-preparation stage | [`stages/topic-research.md`](./stages/topic-research.md) | Quick Mode §2 or Guided Mode Step 1 |
| `web-image-review` | Image-review stage | [`stages/web-image-review.md`](./stages/web-image-review.md) | Quick Mode §2 or Guided Mode Step 5, bounded multimodal review between web candidate-page save and promotion |
| `resume-execute` | Control stage | [`stages/resume-execute.md`](./stages/resume-execute.md) | Guided Mode Step 6 resume |
| `refine-spec` | Planning stage | [`stages/refine-spec.md`](./stages/refine-spec.md) | After Design Spec Gate 1, before lock Gate 2 |
| `verify-charts` | Quality gate | [`stages/verify-charts.md`](./stages/verify-charts.md) | Quick Mode §4 or Guided Mode Step 7 (before `quick-verify`) |
| `visual-review` | Quality gate | [`stages/visual-review.md`](./stages/visual-review.md) | Guided Mode Step 7 (optional opt-in before `quick-verify`) |
| `live-preview` | Editor stage | [`stages/live-preview.md`](./stages/live-preview.md) | Generate preview / post-export |
| `customize-animations` | Post-processing stage | [`stages/customize-animations.md`](./stages/customize-animations.md) | Generate conditional export |
| `generate-audio` | Shared audio stage | [`stages/generate-audio.md`](./stages/generate-audio.md) | Generate / Edit Native |
| `failure-recovery` | Governance | [`governance/failure-recovery.md`](./governance/failure-recovery.md) | All routes |

## 3. Maintenance Rules

1. Add a top-level route only for a distinct artifact lifecycle and mutation model; synchronize [`routing.md`](./routing.md).
2. Register profiles, stages, governance files, and Create Template children only in §2.
3. Keep commands and trigger procedures in the owning authority, not in this registry.
4. Update `scripts/prompt_audit_manifest.json` load sets and coverage in the same change.
5. Keep this registry out of runtime load sets.
