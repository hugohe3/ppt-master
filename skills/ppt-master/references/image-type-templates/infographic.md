# Type: infographic

2-5 ordered zones, each with an icon and minimal label/keyword. Used for data summaries, KPI rundowns, step lists, feature highlights, value propositions presented visually. **Used as a local block** — the AI image is a small information panel embedded in a slide.

> **What infographic means inside a PPT block**: the image internally is a 2-5-zone information panel. Unlike `framework` (hub + radiating satellites) or `flowchart` (sequential with arrows), infographic has **parallel zones** without strict ordering or directional flow.

## 1. Composition skeleton

Sub-structures: grid (2×2 or 3×1, most common) or radial (4–5 equal zones around a small center point).

| Axis | Guidance |
|---|---|
| LAYOUT | 2–5 equal-weight zones in grid or radial arrangement — visually distinct (own tint/icon) but structurally equal. |
| ELEMENTS | One iconic symbol per zone + optional short keyword; connecting lines not required. |
| NEGATIVE SPACE | Comfortable gutters between zones and breathing room inside each zone without artificial outer borders. |
| BALANCE | Zones carry equal visual weight; none dominates unless deliberately highlighted. |

## 2. Text-policy variants

- **`text_policy: none`**: each zone holds one simple iconic symbol only; SVG overlays labels externally.
- **`text_policy: embedded`**: each zone carries an icon + one short keyword (1–2 words) in the required script ([`image-generator.md`](../image-generator.md) §5).