# Surface Archetypes & Viewing-Distance Norms

> Specialist for non-slide presets, custom sizes, cross-format redesigns, and non-presentation 16:9 uses (covers, ads, signage). Geometry, safe zones, and baseline scale live in [`canvas-formats.md`](./canvas-formats.md).

## 1. Archetypes & Ownership

Consumption — not canvas ID alone — picks the archetype (`story`: static or video; `pinterest`: card or poster). **Plan** owns job, mode, count, order, assets; **Reference** guides axis/rhythm; **Executor** owns coordinates, alignment, crops, scale, carriers. Non-slide surfaces default static (`notes=OFF`, `animations=OFF`) unless noted or overridden.

- **Slides** (`ppt169`, `ppt43`, `ppt1610`): argument-driven (`text`/`balanced`/`presentation`); hierarchy & comparison axes, asymmetric spreads; full charts/tables, `notes=ON`, `animations=ON`; narrow ratios reflow columns.
- **Print & Editorial** (`a4*`, `letter*`, `ecommerce_detail`): spreads, sheets, or scroll; leans `text`, standalone; grid & reading edge guarding trim/binding; full tables, charts, captions, sources.
- **Social Cards** (`ig_portrait`, `xiaohongshu`, `moments`, `pinterest`): hook → swipe → save, standalone (Pin: 1 page); **single-subject square/vertical cards favor optical centering & symmetry**, multi-line body keeps a reading edge; one focal visual/metric per card.
- **Vertical Fullscreen** (`story`): 3 s stack, mute-legible; centered in UI-free zone; reduce concurrent dimensions; video uses [`video-design.md`](./video-design.md).
- **Covers & Links** (Covers group): 1 page/variant, thumbnail-crisp; subject + title in crop intersection, ambient wings, clear avatar zone; one grounded KPI.
- **Stationery** (`invitation`, `business_card`): 1 side or front/back, restrained; invitations use centered axis & wide margins; business cards align contacts on one edge; verify print scale.
- **Signage & LED** (`cinema219`, `ultrawide`, `rollup`): 3–12 m glance, single frame or loop; `rollup` puts identity at eye level above reel; ultra-wide splits into panels; bold KPIs; silent LED animates (`notes=OFF`, `animations=ON`).

## 2. Viewing-Distance Typography

Calibrate non-slide scale to viewing distance, print size, and line width — never slide floors or blind starts:

- **Print (`a4*`, `letter*`)**: body 26–32 px (~13–15 pt @150 DPI), subheads 36–46, display 64–96 (flyers 40–56).
- **Mobile cards/scroll**: 14–22 CJK (~30–42 Latin) chars/line; 1:1/3:4/4:5 body 32–42 px, titles 56–84; `ecommerce_detail` body 26–32, hero 56–88.
- **Story**: hero/KPI 80–124 px, caption 32–44; no prose blocks.
- **Covers & links**: headline 44–76 px, subtitle 22–30, no body (`youtube_banner` 423 px band: short titles only).
- **Stationery**: `invitation` body 28–36 px, title 56–84; `business_card` contact 26–32, name 44–56 (floor ≥22).
- **Signage & LED**: 3–12 m — primary 96–140 px, supporting 36–56, floor ≥28; no hairlines.

## 3. Principles & Adaptation

- **Static self-sufficiency**: low density and standalone clarity coexist without notes or clicks.
- **Subject-led alignment**: center single-subject vertical/square cards, invitations, and standees; keep reading edges for prose/contacts, comparison axes for data, asymmetry when contrast warrants.
- **Open carriers**: shift priority without banning Charts/Tables; single cards/covers may omit cross-page kits (`plan-core.md` §5).
- **Adaptation**: (1) extract brand DNA, claims, facts, media; (2) re-plan count, granularity, order; (3) re-crop originals for safe zones and re-typeset (never stretch); (4) surface spoken/animated beats when static; (5) export one `viewBox` per project.
