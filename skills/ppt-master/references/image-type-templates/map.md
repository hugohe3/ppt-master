# Type: map

A **stylized geographic outline** (country / region / continent / world) with annotated markers — pins, dots, highlighted regions, connection lines. Used for office locations, market presence, regional data distribution, supply-chain routes, expansion roadmaps, go-to-market geographies.

> **What map means inside a PPT block**: a **schematic geographic visualization**, not a photorealistic globe view. Stylized landmasses with simplified outlines, deliberate marker placement, and minimal cartographic detail. Unlike `infographic` (abstract data zones), map has **real geographic shape** anchoring the composition.

---

## 1. Composition skeleton

| Axis | Guidance |
|---|---|
| LAYOUT | Simplified landmass outline(s) with marker dots/pins at meaningful geographic positions and optional thin route arcs. |
| ELEMENTS | Landmass silhouettes (flat fill or stylized outline) + 3–12 markers + optional highlighted regions or connection arcs. |
| NEGATIVE SPACE | At least 25% calm ocean/surrounding negative space; keep markers clear of crowded coastlines. |
| BALANCE | Approximate but immediately recognizable regional geography. |

## 2. Text-policy variants

- **`text_policy: none`**: dots/pins only with no country or city names; SVG overlays all labels externally.
- **`text_policy: embedded`**: place names typeset into the map only when lettering is part of the artwork (e.g., vintage cartography) and reviewed for spelling/placement; exact/editable labels belong in SVG ([`image-generator.md`](../image-generator.md) §5).
