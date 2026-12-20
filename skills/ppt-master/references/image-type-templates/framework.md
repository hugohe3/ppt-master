# Type: framework

A central concept surrounded by related sub-concepts, or a multi-component system shown as a relational structure. Use it when the image's job is to make a relational system or architecture **legible at a glance**.

> **What framework means inside a PPT block**: the image *itself* is a small relational diagram — central hub + radiating satellites, or a labeled matrix, or a layered stack. The PPT page's slide layout (where this image sits, what text accompanies it) is a separate decision. This file only governs what's *inside* the image rectangle.

## 1. Composition skeleton

Pick one sub-structure per image; do not mix.

| Sub-structure | Layout & Elements | Negative Space & Balance |
|---|---|---|
| **Hub & spokes** (most common) | One central geometric anchor with 3–6 visually consistent satellites connected by uniform thin lines. | Generous radial breathing room; symmetric or deliberately asymmetric emphasis (never accidental imbalance). |
| **Matrix** (2×2 or 3×3) | Equal-sized cells, one icon or symbolic shape per cell unless one region is intentionally emphasized. | Generous cell padding (~70% inner occupancy). |
| **Layered stack** | 3–5 horizontal bands stacked vertically with monotonic visual-weight progression and one icon/shape per layer. | Equal-height bands with consistent gaps and outer breathing room. |

## 2. Text-policy variants

- **`text_policy: none`**: pure geometric structure with one iconic symbol per satellite/cell/layer; SVG overlays all labels externally.
- **`text_policy: embedded`**: one concise keyword (≤2 words) in the required script integrated as part of the artwork inside or beside each node ([`image-generator.md`](../image-generator.md) §5).
