---
description: Maintainer-only registry of PPT Master's route and supporting-workflow inventory.
---

# Workflow Registry

Maintainer-only inventory for adding, moving, or removing workflow documents. Runtime task execution does not consume this file.

## 1. Route Authorities

| ID | Class | Authority path |
|---|---|---|
| `generate-pptx` | Top-level route | Standard Mode (default) [`profiles/quick-generate.md`](./profiles/quick-generate.md) or Advanced Mode (opt-in) [`generate-pptx.md`](./generate-pptx.md) |
| `create-template` | Top-level route | [`create-template.md`](./create-template.md) |
| `edit-native-pptx` | Top-level route | [`edit-native-pptx.md`](./edit-native-pptx.md) |

## 2. Supporting Documents

| ID | Class | Path | Parent / lifecycle slot |
|---|---|---|---|
| `image-to-pptx` | Generation profile | [`profiles/image-to-pptx.md`](./profiles/image-to-pptx.md) | Standard Mode only, page-frame normalization plus text-removed base, native text, and checked registered layers |
| `beautify-pptx` | Generation profile | [`profiles/beautify-pptx.md`](./profiles/beautify-pptx.md) | Generate PPTX |
| `quick-generate` | Generation profile | [`profiles/quick-generate.md`](./profiles/quick-generate.md) | Standard Mode direct authoring and verified export |
| `apply-template-workspace` | Template-input stage | [`stages/apply-template-workspace.md`](./stages/apply-template-workspace.md) | Non-free Advanced Mode Stage-1 selection after confirmation, or Standard Mode direct exact-root input |
| `create-brand` | Template child workflow | [`create-template/create-brand.md`](./create-template/create-brand.md) | Create Template |
| `create-style` | Template child workflow | [`create-template/create-style.md`](./create-template/create-style.md) | Create Template |
| `create-layout` | Template child workflow | [`create-template/create-layout.md`](./create-template/create-layout.md) | Create Template |
| `create-deck` | Template child workflow | [`create-template/create-deck.md`](./create-template/create-deck.md) | Create Template |
| `topic-research` | Research/source-preparation stage | [`stages/topic-research.md`](./stages/topic-research.md) | Standard Mode §2 or Advanced Mode Step 1 |
| `web-image-review` | Image-review stage | [`stages/web-image-review.md`](./stages/web-image-review.md) | Standard Mode §2 or Advanced Mode Step 5, bounded multimodal review between web candidate-page save and promotion |
| `resume-execute` | Control stage | [`stages/resume-execute.md`](./stages/resume-execute.md) | Advanced Mode Step 6 resume |
| `refine-spec` | Planning stage | [`stages/refine-spec.md`](./stages/refine-spec.md) | After Design Spec Gate 1, before lock Gate 2 |
| `verify-charts` | Quality gate | [`stages/verify-charts.md`](./stages/verify-charts.md) | Standard Mode §4 or before Advanced Mode Step 7 |
| `visual-review` | Quality gate | [`stages/visual-review.md`](./stages/visual-review.md) | Before Advanced Mode Step 7 |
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
