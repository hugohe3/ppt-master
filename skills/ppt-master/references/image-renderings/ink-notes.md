# Rendering: ink-notes

Crisp paper with confident dark hand-ink linework and sparse semantic accents — sharp, editorial sketchnote clarity for ideas and visual essays.

## 1. Medium & material anchor (~40 words)

> Crisp editorial hand-ink illustration on a clean light paper field. Confident dark fineliner strokes carry slight organic hand-drawn character with open uncolored interiors, punctuated sparingly by one or two semantic accent highlights for immediate conceptual focus and manifesto-like clarity.

---

## 2. Line, texture, depth

| Aspect | Treatment |
|---|---|
| Line quality | Confident medium-fine dark ink strokes with subtle natural hand-drawn character |
| Texture | Crisp clean paper ground without heavy grain |
| Depth | Flat graphic line drawing with selective hatching or sparse accent highlight |
| Material | Fineliner ink on clean paper |
| Mood | Crisp, intellectual, direct, manifesto-like |

## 3. Using the deck's HEX values

ink-notes has a near-fixed material language: **dark ink + light background + sparse semantic accents**. It never overrides `design_spec.colors`; offer it only when the confirmed roles can support that contrast:

- Background: use the deck's `background` / `secondary_bg`
- Lines and text: use the deck's `body_text`
- Semantic accents: derive from the deck's `accent` / `secondary_accent` roles and preserve their established meaning; contextual ink/paper tonal variants are allowed

Offer it only when the background / text / accent anchors support that contrast; never substitute an unrelated stock palette.

---

## 4. Fewshot prompt snippets

**Snippet A — conceptual transition sketch, text_policy: embedded**

> Crisp editorial hand-ink illustration on clean off-white paper `#FAFAF8` (deck background), drawn in confident deep charcoal fineliner ink `#1F2428` (deck body text) with sparse semantic highlights in terracotta `#C85A32` (deck accent) and slate teal `#2D6A73` (deck secondary accent). On the left, tangled hand-drawn knotted cables surround a small expressive stick figure beside the clean hand-lettered label "MANUAL" marked with a sparse terracotta underline; a bold sweeping ink arrow highlighted in slate teal bridges across to the right, where orderly parallel tracks glide beneath the label "FLOW" and a neat slate-teal checkmark. Open paper breathes naturally around the sketch with no outer box or artificial border. Composed as a 1200×500 local editorial strip. Keep hand-lettered text strictly to the two quoted words. Color values are rendering guidance only — do not display HEX codes or color names as text.
