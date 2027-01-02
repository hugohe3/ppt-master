# From Purpose to Pictures

## 1. Infer the brief

Apply user constraints first. For open choices infer from the request, then the source genre and material (cultural, heritage, art or brand sources take an expressive register over a corporate summary). Identify the audience; keep guesses revisable — never promote them to facts, permissions, confirmed fields or extra coverage. Preserve fixed wording, order, identity and image restrictions.

Decide what viewers must remember, feel, decide or do, and what convinces them; let occasion and later use decide what must stand alone. Apply production directions silently unless asked; move presenter cues to notes. On weak signals, back the strongest supported point without inventing stakeholders or decisions.

## 2. Design the moments

Even from text alone, picture the opening, key visual and resolution for the target surface. Compare answers to one question side by side or across pages. Keep reference decks navigable and verifiable without narration.

**Choose by use.** Decide what a cut, overlap or reorder would hide (a single sweep for an anniversary vs intact edges and adjacent labels for a sign inspection).

**Composition recall** — Before finalizing §IX compositions or sourcing covers, TOCs, dividers, pauses, endings or open spreads, run `python3 "${SKILL_DIR}/scripts/composition_recall.py"` with `--role cover|toc|section|content|ending --tone restrained|expressive --sample [--images N]` or `--job JOB --items N --tone ... [--sample]`. Skip ordinary data/whiteboard slides.

**Continuity** — For rotating collections or shifting focus, check required views with `--motion carousel|focus-swap|orbit` before sourcing.

| What has to become visible? | Jobs |
|---|---|
| Subject, detail or uses | `overview`, `inspect`, `features`, `product`, `device` |
| Peers, grouped evidence or lead | `collection`, `channels`, `compare`, `team`, `lead`, `partners`, `proof` |
| Progression, place or decision | `sequence`, `timeline`, `process`, `schedule`, `geography`, `metrics`, `review` |

**Composition studies** — On vision hosts inspect each `--preview <new.png>` before choosing or rejecting. Otherwise read `contour`, `tone`, `roles`, `framing`, `cue`. Check `photo_inputs`, `flexible`, `asset_needs`, `caution`. Test fit via `--aspects`, `--reserve` or `--page HANDLE --frame`. If nothing fits, retry once with `--exclude` or adjusted filters. Repeat after style or layout changes.
Match **register × role**: for **formal/executive** topics (finance, policy, medical, engineering, legal, academic), use `--tone restrained` and favor full-bleed photos, whitespace or restrained contours; for **cultural/brand/creative** topics, use `--tone expressive` and treat fitting sculpted silhouettes as the benchmark on `cover|section|ending` — reject only when a bespoke layout genuinely beats them on focus, reading order or identity, never because a plain rectangle feels faster than `svg_slide.py`. Use index contours for `toc`; on `content`, keep standalone buildings, products, tools or portraits unclipped while allowing framed or responsive contours on cultural photography. Never clip canonical fine art, classical paintings, scrolls, calligraphy, seals, or historical documents with decorative silhouettes or waves — frame them in intact rectangular, scroll, screen, or detail-loupe views.
Align horizons, scale/light and contrast; reuse for continuity or vary via `--exclude`. On `flexible` (`1..W`) studies, use `panorama=True/False`, `slot_groups`, varied crops or `study.clip()`, never identical repeats. Adapt per [`image-layout-patterns.md`](./image-layout-patterns.md) §7.1; pick `picture_treatments`.

**Visual hierarchy** — Check fixation and reading order with `design_test`. Use alignment, proximity, rules or placement on the subject instead of boxes. Give peers equal weight. For live talks, let visuals carry the claim and move spoken context/caveats to notes. Recompute rates from source counts.

Keep effects that clarify at target viewing size and check fades against lettering/subjects. Studies are references only — never activate templates, read private decks or reuse source content.

**Reference — choose by job.** Combine distinct media (detail photo, illustration, map, chart, typographic pause); keep labels editable and motion readable when static. Plan viewpoint, landmarks and copy space before sourcing; derive close-ups from one source, change only the proposed feature in variants, label illustrative proposals, and never invent evidence.

If an image adds neither meaning nor atmosphere, reconsider framing, medium or open order. Apply directly without forms, quotas or approvals.
