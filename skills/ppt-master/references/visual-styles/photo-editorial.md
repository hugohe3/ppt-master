# Visual style: photo-editorial

Photo-led editorial — large full-bleed photography dominates the page, text points and captions. The big image speaks; words title it. Magazine photo-essay rhythm. For architecture, design, fashion, culture, photography-forward long-reads.

---

## 1. Shape & decoration

- Shape language: large full-bleed, edge-to-edge, or subject-shaped image fields are the page's spine; text sits in restrained columns, caption blocks, kickers, overlay headlines, or direct evidence callouts on the photograph. Minimal chrome — the photograph carries the page; restraint governs visual weight, never excluding purposeful native contours, shaped photo clips, on-image evidence leaders/lenses, or tonal derivatives when they sharpen the photograph's argument.
- Composition geometry: an L-shaped text zone carved out of the full bleed; a headline straddling the photo edge; native callouts or detail lenses anchored directly to visible photographic evidence; a diptych / triptych or purposeful cutout opening; one floating caption block breaking the image boundary — moves that serve the photograph, never bury it.
- Decoration: thin rules, section numbering, small figure notes; nothing competes with the image.
- Whitespace: generous around text; the photo fills, the type breathes beside it. Asymmetric magazine composition.

> **No planned image → fall back to `editorial`.** This style's spine is the photograph; when no photograph is planned for the page, render it with `editorial` typographic and structural hierarchy. For declared assets (`Needs-Manual`, `Placeholder`, etc.), follow [`svg-image-embedding.md`](../svg-image-embedding.md) § Image Status Enum. A deterministic, observable condition, not a judgment call.

## 2. Typography character

- Editorial serif / CJK title × clean sans body; magazine-column cadence; small precise captions and figure notes. Words are concise — they point, they don't fill.

> Families are chosen at confirmation `g`; this style asks for an editorial serif-title × clean-sans-body *character*. This governs editable native text; decorative-lettering eligibility remains a separate carrier decision.

## 3. Using the deck's colors

- The photograph carries the color; the text-side field stays a quiet neutral so imagery dominates; one restrained accent marks numbering, rules, or a key word.
- Deliberately understated on the type side — the image is the loudest element, by design.

> HEX values come from confirmation `e`; this style only governs the image-dominant, understated-type discipline — it names no colors.

## 4. Texture / elevation

- Uncluttered print elevation — use directional scrims, tonal washes, crisp offset framing, or subtle lift only where overlay legibility or physical artifact presence calls for it. Photography supplies the primary texture.

## 5. Paired image-rendering

`corporate-photo` — real editorial photography as the hero imagery the layout is built around.

## 6. Illustration propensity

**sparse** — photography leads. Use illustration selectively when it frames, connects, or extends the photographic composition without displacing factual or visual authority; form and scale follow the page job. An explicit user request wins either way, and `image_usage: none` writes no illustration rows.
