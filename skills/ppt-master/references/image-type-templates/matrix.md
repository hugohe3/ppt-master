# Type: matrix

A **2×2 quadrant grid** (occasionally 3×3) where each cell carries its own label, color, or icon. Use it wherever two orthogonal axes divide the image into discrete qualitative zones.

> **What matrix means inside a PPT block**: the canvas is **rigorously divided into equal quadrants** by perpendicular axes. Unlike `framework` (central hub + radiating satellites), matrix has no center — meaning lives in the four cells. Unlike `comparison` (two side-by-side zones), matrix splits **both** horizontally and vertically.

---

## 1. Composition skeleton

| Axis | Guidance |
|---|---|
| LAYOUT | Two perpendicular axes crossing at canvas center, dividing the canvas into 4 equal quadrants. |
| ELEMENTS | One simple iconic symbol per quadrant + optional axis-end indicators; each quadrant uses a distinct tint from deck color roles. |
| NEGATIVE SPACE | Generous inside each quadrant — icon occupies ~40–60% of its cell. |
| BALANCE | Equal visual weight across all four quadrants unless one is intentionally highlighted. |

## 2. Text-policy variants

- **`text_policy: none`**: quadrants carry iconic symbols only; SVG overlays axis labels and quadrant names (lower-risk when exact alignment matters).
- **`text_policy: embedded`**: concise, stable axis/quadrant keywords in the required script echoing deck typography only when lettering belongs to the artwork; move exact/editable labels to SVG ([`image-generator.md`](../image-generator.md) §5).
