# Type: flowchart

Sequential blocks connected by arrows, showing process / workflow / pipeline. Used for "how-it-works" visuals, onboarding steps, pipeline diagrams, sequential methodologies.

> **What flowchart means inside a PPT block**: the image internally shows 3-6 stages in a clear directional sequence. Unlike `infographic` (parallel zones), flowchart has **direction**. Unlike `framework` (hub + satellites), flowchart has **sequence**.

## 1. Composition skeleton

Sub-structures: horizontal flow (most common), vertical flow, or 2-row looping return.

| Axis | Guidance |
|---|---|
| LAYOUT | 3–6 stage blocks with explicit directional connectors (arrows or lines with arrowheads). |
| ELEMENTS | Visually consistent stages (same shape family and size); uniform connector stroke weight and arrowhead style. |
| NEGATIVE SPACE | Generous breathing room around the flow so stages do not touch edges and connectors stay uncluttered. |
| DIRECTIONAL CLARITY | Flow direction is unambiguous. |

## 2. Text-policy variants

- **`text_policy: none`**: each stage holds one iconic symbol only; SVG overlays stage labels externally.
- **`text_policy: embedded`**: each stage carries a short keyword (≤2 words) in the required script ([`image-generator.md`](../image-generator.md) §5).