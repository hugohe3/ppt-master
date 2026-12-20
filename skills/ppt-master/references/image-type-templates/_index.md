# Type Templates — Index

A **type** optionally describes the **internal geometric composition skeleton** of a local infographic image block — decided **per image**, not per deck.

**Reference — when to skip type**: Every `hero_page` omits type and uses the prose primitives in [`image-generator.md`](../image-generator.md) §4.1. A local single-subject or single-person region omits type and uses Primitive A/B sized to that region. A local structural visual with no genuine catalog match omits type and uses custom Primitive E prose. The 11 types below are recall tools for confirmed AI rows, not a closed set.

---

## 1. Catalog (11 types)

Each type file holds a composition skeleton (`LAYOUT` / `ELEMENTS` / `NEGATIVE SPACE`) and `text_policy` variants.

| Type | Internal composition | Typical use |
|---|---|---|
| [`infographic`](./infographic.md) | 2-5 parallel ordered zones with icons + minimal labels | Data summary / step list / KPI rundown |
| [`flowchart`](./flowchart.md) | Sequential blocks connected by directional arrows | Process / workflow / pipeline |
| [`framework`](./framework.md) | Central node + radiating satellites (hub-spoke) | Relational system / architecture |
| [`matrix`](./matrix.md) | 2×2 quadrant grid with two perpendicular axes | Priority / risk / effort-impact regions |
| [`cycle`](./cycle.md) | Closed loop, 3-6 steps with arrows returning to start | Iteration / lifecycle / continuous improvement |
| [`funnel`](./funnel.md) | Top-wide bottom-narrow conversion stack | Marketing funnel / sales pipeline / hiring funnel |
| [`pyramid`](./pyramid.md) | Bottom-wide top-narrow hierarchical tiers | Capability stack / value hierarchy |
| [`comparison`](./comparison.md) | Symmetric split (left vs right, before vs after) | A/B / pros-cons / Before-After |
| [`timeline`](./timeline.md) | Linear axis with milestone markers | History / roadmap / evolution |
| [`map`](./map.md) | Stylized geographic outline with annotated markers | Offices / market presence / regional data / supply chain |
| [`scene`](./scene.md) | Atmospheric environment with narrative | Story / lifestyle / case study |

---

## 2. Selection & Non-Type Routes

**Reference — not a constraint**: For a `page_role: local` row in `design_spec.md §VIII`, match `Purpose` against §1's `Typical use` column only when it genuinely fits; otherwise omit `type` and write the intended composition directly. Always omit `type` for:
- Cover, divider, mood transition, big number, hero quote, or single-subject hero → `page_role: hero_page` + [`image-generator.md`](../image-generator.md) §4.1 primitives.
- Local single object or single-person portrait → `page_role: local` + §4.1 Primitive A/B for the region.

`text_policy` and `page_role` are decided per image; rendering and deck colors stay fixed while type varies per image. Load only the type file(s) actually used in this deck per [`image-generator.md`](../image-generator.md) §2 & §4.

---

## 3. Default container sizes (when not specified by Image Resource List)

The Resource List's `Dimensions` column is authoritative. If absent, use these defaults for prompt assembly:

| Type | Default container | Aspect ratio |
|---|---|---|
| infographic | 600×500 or 700×700 | ~1.2 / 1 |
| flowchart | 1200×400 (horizontal banner) | 3:1 |
| framework | 700×700 square | 1:1 |
| matrix | 800×800 or 1280×720 | 1:1 / 16:9 |
| cycle | 700×700 or 800×800 square | 1:1 |
| funnel | 600×800 portrait | 3:4 |
| pyramid | 600×800 portrait | 3:4 |
| comparison | 1200×500 split / 600×500 each | 2.4 / 1.2 |
| timeline | 1200×350 banner | 3.4:1 |
| map | 1280×720 or 1200×500 | 16:9 / 2.4:1 |
| scene | 1200×720 wide / 800×600 | 16:10 / 4:3 |

For `page_role: hero_page` images, default container is the slide canvas (e.g. 1280×720 for 16:9) — see §4.1 primitives in [`image-generator.md`](../image-generator.md).
